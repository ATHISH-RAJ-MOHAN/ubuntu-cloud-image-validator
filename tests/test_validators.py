from unittest.mock import MagicMock, patch

from ubuntu_validator.validators import (
    check_apt,
    check_network,
    check_services,
    command_check,
    verify_ubuntu_version,
)


def test_version_matches():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "ubuntu\n24.04", "")):
        result = verify_ubuntu_version(MagicMock(), "24.04")
    assert result.passed is True
    assert result.failure_reason is None


def test_version_mismatch_fails():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "ubuntu\n22.04", "")):
        result = verify_ubuntu_version(MagicMock(), "24.04")
    assert result.passed is False
    assert "found ubuntu 22.04" in result.failure_reason


def test_non_ubuntu_identity_fails_even_when_version_matches():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "debian\n24.04", "")):
        result = verify_ubuntu_version(MagicMock(), "24.04")
    assert result.passed is False
    assert "debian 24.04" in result.failure_reason


def test_command_failure_uses_stderr():
    with patch("ubuntu_validator.validators.run_command", return_value=(1, "", "broken")):
        result = command_check(MagicMock(), "check", "false", "ok")
    assert result.passed is False
    assert result.failure_reason == "broken"


def test_command_exception_becomes_failed_result():
    with patch("ubuntu_validator.validators.run_command", side_effect=TimeoutError("slow")):
        result = command_check(MagicMock(), "check", "slow", "ok")
    assert result.passed is False
    assert "TimeoutError" in result.failure_reason


def test_apt_has_bounded_long_timeout():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "", "")) as run:
        assert check_apt(MagicMock()).passed is True
    assert run.call_args.kwargs["timeout"] == 600
    command = run.call_args.args[1]
    assert "APT::Update::Error-Mode=any" in command
    assert "install --reinstall" in command
    assert "jq --version" in command


def test_apt_repository_error_is_a_failed_check():
    with patch(
        "ubuntu_validator.validators.run_command",
        return_value=(100, "", "Failed to fetch repository metadata"),
    ):
        result = check_apt(MagicMock())
    assert result.passed is False
    assert "Failed to fetch" in result.failure_reason


def test_network_checks_dns_and_https_separately_without_failing_on_http_status():
    with patch(
        "ubuntu_validator.validators.run_command",
        side_effect=[(0, "", ""), (0, "", "")],
    ) as run:
        assert check_network(MagicMock()).passed is True
    dns_command = run.call_args_list[0].args[1]
    https_command = run.call_args_list[1].args[1]
    assert "getent" in dns_command
    assert "https://archive.ubuntu.com" in https_command
    assert "--fail" not in https_command
    assert "--insecure" not in https_command


def test_network_reports_dns_failure_without_running_https():
    with patch(
        "ubuntu_validator.validators.run_command",
        return_value=(2, "", "Name or service not known"),
    ) as run:
        result = check_network(MagicMock())
    assert result.passed is False
    assert "DNS resolution failed" in result.failure_reason
    run.assert_called_once()


def test_network_reports_https_transport_failure():
    with patch(
        "ubuntu_validator.validators.run_command",
        side_effect=[(0, "", ""), (7, "", "Failed to connect")],
    ):
        result = check_network(MagicMock())
    assert result.passed is False
    assert "HTTPS connectivity failed: Failed to connect" == result.failure_reason


def test_failed_service_causes_failure():
    with patch(
        "ubuntu_validator.validators.run_command",
        return_value=(1, "failed.service loaded failed", ""),
    ):
        result = check_services(MagicMock())
    assert result.passed is False
    assert "failed.service" in result.failure_reason


def test_service_command_preserves_systemctl_execution_failure():
    with patch("ubuntu_validator.validators.run_command", return_value=(1, "", "not booted")) as run:
        result = check_services(MagicMock())
    assert "|| exit $?" in run.call_args.args[1]
    assert result.passed is False

