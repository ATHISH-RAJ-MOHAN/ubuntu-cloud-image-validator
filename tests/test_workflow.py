from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ubuntu_validator.validators import CheckResult
from ubuntu_validator.workflow import (
    CHECK_NAMES,
    WorkflowConfig,
    _wait_for_new_boot,
    run_validation,
)


@pytest.fixture
def config(tmp_path: Path) -> WorkflowConfig:
    return WorkflowConfig(
        release="24.04",
        region="us-west-2",
        subnet_id="subnet-1",
        security_group_id="sg-1",
        key_name="key",
        ssh_key_file=tmp_path / "key.pem",
        execution_mode="simulated",
    )


def passed(name: str) -> CheckResult:
    return CheckResult(name, True, 0.01, "ok")


def workflow_patches():
    return (
        patch("ubuntu_validator.workflow.aws.create_aws_clients"),
        patch("ubuntu_validator.workflow.aws.discover_ubuntu_ami", return_value="ami-1"),
        patch("ubuntu_validator.workflow.aws.launch_instance", return_value="i-1"),
        patch("ubuntu_validator.workflow.aws.wait_for_instance"),
        patch(
            "ubuntu_validator.workflow.aws.get_ssh_host_fingerprints",
            return_value={"SHA256:trusted"},
        ),
        patch("ubuntu_validator.workflow.aws.get_instance_address", return_value="1.2.3.4"),
        patch("ubuntu_validator.workflow.wait_for_ssh"),
        patch("ubuntu_validator.workflow.aws.terminate_instance"),
        patch("ubuntu_validator.workflow.verify_ubuntu_version", return_value=passed(CHECK_NAMES[1])),
        patch("ubuntu_validator.workflow.check_cloud_init", return_value=passed(CHECK_NAMES[2])),
        patch("ubuntu_validator.workflow.check_apt", return_value=passed(CHECK_NAMES[3])),
        patch("ubuntu_validator.workflow.check_network", return_value=passed(CHECK_NAMES[4])),
        patch("ubuntu_validator.workflow.check_services", return_value=passed(CHECK_NAMES[5])),
        patch(
            "ubuntu_validator.workflow.run_command",
            return_value=(0, "boot-before", ""),
        ),
        patch("ubuntu_validator.workflow._wait_for_new_boot"),
    )


def run_with_success_mocks(config, mutation=None):
    patches = workflow_patches()
    mocks = [item.start() for item in patches]
    try:
        ec2, ssm = MagicMock(), MagicMock()
        mocks[0].return_value = (ec2, ssm)
        first_ssh, second_ssh = MagicMock(), MagicMock()
        mocks[6].return_value = first_ssh
        mocks[14].return_value = second_ssh
        if mutation:
            mutation(mocks)
        report = run_validation(config, progress=lambda _message: None)
        return report, mocks, first_ssh, second_ssh
    finally:
        for item in reversed(patches):
            item.stop()


def test_success_runs_seven_checks_and_cleanup(config):
    report, mocks, first_ssh, second_ssh = run_with_success_mocks(config)
    assert report["overall_status"] == "PASS"
    assert report["execution_mode"] == "simulated"
    assert [item["name"] for item in report["checks"]] == CHECK_NAMES
    first_ssh.exec_command.assert_called_once_with("sudo -n reboot", timeout=10)
    first_ssh.close.assert_called_once()
    second_ssh.close.assert_called_once()
    mocks[4].assert_called_once()
    assert mocks[4].call_args.args == (mocks[0].return_value[0], "i-1")
    assert mocks[4].call_args.kwargs["timeout"] == config.ssh_timeout
    assert callable(mocks[4].call_args.kwargs["progress"])
    mocks[7].assert_called_once()


def test_mandatory_check_failure_prevents_pass(config):
    def fail_network(mocks):
        mocks[11].return_value = CheckResult(CHECK_NAMES[4], False, 0.1, "offline", "offline")

    report, *_ = run_with_success_mocks(config, fail_network)
    assert report["overall_status"] == "FAIL"
    assert report["release_ready"] is False


def test_launch_failure_adds_all_missing_checks(config):
    with patch("ubuntu_validator.workflow.aws.create_aws_clients") as clients, patch(
        "ubuntu_validator.workflow.aws.discover_ubuntu_ami", return_value="ami-1"
    ), patch(
        "ubuntu_validator.workflow.aws.launch_instance", side_effect=RuntimeError("quota")
    ), patch("ubuntu_validator.workflow.aws.terminate_instance") as terminate:
        clients.return_value = (MagicMock(), MagicMock())
        report = run_validation(config, progress=lambda _message: None)
    assert report["overall_status"] == "FAIL"
    assert len(report["checks"]) == 7
    assert all(not item["passed"] for item in report["checks"])
    assert "quota" in report["fatal_error"]
    terminate.assert_not_called()


def test_ssh_timeout_still_terminates_instance(config):
    patches = workflow_patches()
    mocks = [item.start() for item in patches]
    try:
        mocks[0].return_value = (MagicMock(), MagicMock())
        mocks[6].side_effect = TimeoutError("SSH unavailable")
        report = run_validation(config, progress=lambda _message: None)
        assert report["overall_status"] == "FAIL"
        mocks[7].assert_called_once_with(mocks[0].return_value[0], "i-1")
    finally:
        for item in reversed(patches):
            item.stop()


def test_termination_failure_prevents_release_readiness(config):
    def fail_cleanup(mocks):
        mocks[7].side_effect = RuntimeError("AWS timeout")

    report, *_ = run_with_success_mocks(config, fail_cleanup)
    assert all(item["passed"] for item in report["checks"])
    assert report["overall_status"] == "FAIL"
    assert "termination failed" in report["cleanup"]["errors"][0]


def test_reboot_requires_changed_boot_id(config):
    def unchanged_boot(mocks):
        mocks[14].side_effect = TimeoutError("Instance is still running the previous boot")

    report, *_ = run_with_success_mocks(config, unchanged_boot)
    reboot = report["checks"][6]
    assert reboot["passed"] is False
    assert "previous boot" in reboot["failure_reason"]
    assert report["overall_status"] == "FAIL"


def test_reconnect_retries_until_boot_id_changes():
    stale_client, restarted_client = MagicMock(), MagicMock()
    connector = MagicMock(side_effect=[stale_client, restarted_client])

    def exercise_connector(callback, *, timeout):
        with patch(
            "ubuntu_validator.workflow.run_command",
            side_effect=[(0, "old", ""), (0, "new", "")],
        ):
            with pytest.raises(Exception):
                callback()
            return callback()

    with patch("ubuntu_validator.workflow.wait_for_ssh", side_effect=exercise_connector):
        result = _wait_for_new_boot(connector, "old", 30)
    assert result is restarted_client
    stale_client.close.assert_called_once()


def test_custom_ami_skips_ssm_discovery(config):
    config.ami_id = "ami-custom"
    report, mocks, *_ = run_with_success_mocks(config)
    mocks[1].assert_not_called()
    assert report["ami"] == {"id": "ami-custom", "source": "custom"}


def test_missing_console_fingerprint_fails_safely_and_terminates(config):
    def fail_fingerprint_lookup(mocks):
        mocks[4].side_effect = TimeoutError("fingerprints missing")

    report, mocks, *_ = run_with_success_mocks(config, fail_fingerprint_lookup)
    assert report["overall_status"] == "FAIL"
    assert "fingerprints missing" in report["fatal_error"]
    mocks[6].assert_not_called()
    mocks[7].assert_called_once()

