from unittest.mock import MagicMock, patch

from ubuntu_validator.validators import (
    check_apt,
    check_network,
    check_services,
    command_check,
    verify_ubuntu_version,
)


def test_version_matches():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "24.04", "")):
        result = verify_ubuntu_version(MagicMock(), "24.04")
    assert result.passed is True
    assert result.failure_reason is None


def test_version_mismatch_fails():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "22.04", "")):
        result = verify_ubuntu_version(MagicMock(), "24.04")
    assert result.passed is False
    assert "found 22.04" in result.failure_reason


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


def test_network_checks_dns_and_https():
    with patch("ubuntu_validator.validators.run_command", return_value=(0, "", "")) as run:
        assert check_network(MagicMock()).passed is True
    command = run.call_args.args[1]
    assert "getent" in command and "https://archive.ubuntu.com" in command


def test_failed_service_causes_failure():
    with patch(
        "ubuntu_validator.validators.run_command",
        return_value=(1, "failed.service loaded failed", ""),
    ):
        result = check_services(MagicMock())
    assert result.passed is False
    assert "failed.service" in result.failure_reason

