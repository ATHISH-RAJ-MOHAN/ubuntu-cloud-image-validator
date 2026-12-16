"""The individual Ubuntu system validation checks."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Callable

import paramiko

from .ssh import run_command


@dataclass(slots=True)
class CheckResult:
    """Serializable result for one mandatory validation check."""

    name: str
    passed: bool
    duration_seconds: float
    details: str
    failure_reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _check(name: str, action: Callable[[], tuple[bool, str]]) -> CheckResult:
    started = time.monotonic()
    try:
        passed, details = action()
        return CheckResult(
            name=name,
            passed=passed,
            duration_seconds=round(time.monotonic() - started, 3),
            details=details,
            failure_reason=None if passed else details,
        )
    except Exception as exc:  # Each check should report failure, not abort cleanup.
        return CheckResult(
            name=name,
            passed=False,
            duration_seconds=round(time.monotonic() - started, 3),
            details="Check raised an exception",
            failure_reason=f"{type(exc).__name__}: {exc}",
        )


def command_check(
    client: paramiko.SSHClient,
    name: str,
    command: str,
    success_detail: str,
    *,
    timeout: int = 120,
) -> CheckResult:
    """Build a check result from a command exit status."""
    def action() -> tuple[bool, str]:
        status, stdout, stderr = run_command(client, command, timeout=timeout)
        if status == 0:
            return True, stdout or success_detail
        return False, stderr or stdout or f"Command exited with status {status}"

    return _check(name, action)


def verify_ubuntu_version(client: paramiko.SSHClient, release: str) -> CheckResult:
    """Verify the guest's declared Ubuntu release exactly matches the request."""
    def action() -> tuple[bool, str]:
        status, stdout, stderr = run_command(
            client, ". /etc/os-release && printf '%s' \"$VERSION_ID\""
        )
        if status != 0:
            return False, stderr or "Could not read /etc/os-release"
        actual = stdout.strip().strip('"')
        return actual == release, f"Expected {release}; found {actual}"

    return _check("Ubuntu version verification", action)


def check_cloud_init(client: paramiko.SSHClient) -> CheckResult:
    return command_check(
        client,
        "Cloud-init completion",
        "cloud-init status --wait --long",
        "Cloud-init completed",
        timeout=300,
    )


def check_apt(client: paramiko.SSHClient) -> CheckResult:
    return command_check(
        client,
        "APT update and package installation",
        "sudo -n apt-get update -q && sudo -n apt-get install -y -q jq",
        "APT updated and jq installed",
        timeout=600,
    )


def check_network(client: paramiko.SSHClient) -> CheckResult:
    return command_check(
        client,
        "Network and DNS connectivity",
        "getent ahostsv4 archive.ubuntu.com >/dev/null && "
        "curl --fail --silent --show-error --max-time 20 https://archive.ubuntu.com/ >/dev/null",
        "DNS resolution and HTTPS connectivity succeeded",
        timeout=30,
    )


def check_services(client: paramiko.SSHClient) -> CheckResult:
    command = (
        "failed=$(systemctl --failed --no-legend --plain); "
        "test -z \"$failed\" || { printf '%s\\n' \"$failed\"; exit 1; }"
    )
    return command_check(
        client, "System service health", command, "No failed systemd services"
    )

