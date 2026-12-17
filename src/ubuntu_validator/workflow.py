"""End-to-end orchestration with guaranteed connection and EC2 cleanup."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

import paramiko

from . import aws
from .ssh import connect_ssh, run_command, wait_for_ssh
from .validators import (
    CheckResult,
    check_apt,
    check_cloud_init,
    check_network,
    check_services,
    verify_ubuntu_version,
)


CHECK_NAMES = [
    "Instance boot and SSH connectivity",
    "Ubuntu version verification",
    "Cloud-init completion",
    "APT update and package installation",
    "Network and DNS connectivity",
    "System service health",
    "Reboot and reconnection",
]


@dataclass(slots=True)
class WorkflowConfig:
    release: str
    region: str
    subnet_id: str
    security_group_id: str
    key_name: str
    ssh_key_file: Path
    profile: str | None = None
    ami_id: str | None = None
    instance_type: str = "t3.micro"
    ssh_user: str = "ubuntu"
    use_private_ip: bool = False
    ssh_timeout: int = 300
    execution_mode: str = "live"


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _result(name: str, passed: bool, started: float, details: str) -> CheckResult:
    return CheckResult(
        name=name,
        passed=passed,
        duration_seconds=round(time.monotonic() - started, 3),
        details=details,
        failure_reason=None if passed else details,
    )


def _wait_for_new_boot(
    connector: Callable[[], paramiko.SSHClient], previous_boot_id: str, timeout: int
) -> paramiko.SSHClient:
    """Reconnect only after Linux reports a different boot ID."""
    def verified_connector() -> paramiko.SSHClient:
        client = connector()
        try:
            status, current_boot_id, error = run_command(
                client, "cat /proc/sys/kernel/random/boot_id", timeout=10
            )
            if status != 0 or not current_boot_id:
                raise paramiko.SSHException(error or "Could not read boot ID after reboot")
            if current_boot_id == previous_boot_id:
                raise paramiko.SSHException("Instance is still running the previous boot")
            return client
        except Exception:
            client.close()
            raise

    return wait_for_ssh(verified_connector, timeout=timeout)


def run_validation(
    config: WorkflowConfig,
    *,
    progress: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Run all checks and always close SSH and terminate a launched instance."""
    started_at = _now()
    workflow_started = time.monotonic()
    checks: list[CheckResult] = []
    ec2_client: Any | None = None
    ssh_client: paramiko.SSHClient | None = None
    instance_id: str | None = None
    address: str | None = None
    ami_id = config.ami_id
    cleanup = {"ssh_closed": False, "instance_terminated": False, "errors": []}
    fatal_error: str | None = None

    try:
        progress("Creating AWS clients...")
        ec2_client, ssm_client = aws.create_aws_clients(config.region, config.profile)
        if ami_id:
            progress(f"Using custom AMI {ami_id}")
        else:
            progress(f"Discovering official Ubuntu {config.release} AMI...")
            ami_id = aws.discover_ubuntu_ami(ssm_client, config.release)

        progress(f"Launching validation instance from {ami_id}...")
        instance_id = aws.launch_instance(
            ec2_client,
            ami_id=ami_id,
            instance_type=config.instance_type,
            subnet_id=config.subnet_id,
            security_group_id=config.security_group_id,
            key_name=config.key_name,
        )

        boot_started = time.monotonic()
        aws.wait_for_instance(ec2_client, instance_id)
        progress("Retrieving SSH host fingerprints from EC2 console output...")
        host_fingerprints = aws.get_ssh_host_fingerprints(
            ec2_client,
            instance_id,
            timeout=config.ssh_timeout,
            progress=progress,
        )
        address = aws.get_instance_address(ec2_client, instance_id, config.use_private_ip)
        connector = lambda: connect_ssh(
            address,
            config.ssh_user,
            config.ssh_key_file,
            host_fingerprints,
        )
        progress("Waiting for SSH connectivity...")
        ssh_client = wait_for_ssh(connector, timeout=config.ssh_timeout)
        checks.append(
            _result(
                CHECK_NAMES[0], True, boot_started, f"Connected to {address} over SSH"
            )
        )

        validation_steps = [
            lambda: verify_ubuntu_version(ssh_client, config.release),
            lambda: check_cloud_init(ssh_client),
            lambda: check_apt(ssh_client),
            lambda: check_network(ssh_client),
            lambda: check_services(ssh_client),
        ]
        for step in validation_steps:
            progress(f"Running {CHECK_NAMES[len(checks)]}...")
            checks.append(step())

        progress("Running reboot and reconnection...")
        reboot_started = time.monotonic()
        try:
            status, previous_boot_id, error = run_command(
                ssh_client, "cat /proc/sys/kernel/random/boot_id", timeout=10
            )
            if status != 0 or not previous_boot_id:
                raise RuntimeError(error or "Could not read boot ID before reboot")
            # Do not wait for an exit status: the server is expected to drop the session.
            ssh_client.exec_command("sudo -n reboot", timeout=10)
            ssh_client.close()
            cleanup["ssh_closed"] = True
            ssh_client = None
            ssh_client = _wait_for_new_boot(
                connector, previous_boot_id, config.ssh_timeout
            )
            checks.append(
                _result(
                    CHECK_NAMES[6], True, reboot_started, "Reconnected after reboot"
                )
            )
        except Exception as exc:
            checks.append(
                _result(
                    CHECK_NAMES[6],
                    False,
                    reboot_started,
                    f"{type(exc).__name__}: {exc}",
                )
            )
    except Exception as exc:
        fatal_error = f"{type(exc).__name__}: {exc}"
        progress(f"Validation stopped: {fatal_error}")
    finally:
        if ssh_client is not None:
            try:
                ssh_client.close()
                cleanup["ssh_closed"] = True
            except Exception as exc:
                cleanup["errors"].append(f"SSH close failed: {exc}")
        if instance_id and ec2_client is not None:
            progress(f"Terminating instance {instance_id}...")
            try:
                aws.terminate_instance(ec2_client, instance_id)
                cleanup["instance_terminated"] = True
            except Exception as exc:
                cleanup["errors"].append(f"Instance termination failed: {exc}")

    completed_names = {check.name for check in checks}
    for name in CHECK_NAMES:
        if name not in completed_names:
            reason = fatal_error or "Check was not executed"
            checks.append(CheckResult(name, False, 0.0, "Not executed", reason))
    checks.sort(key=lambda item: CHECK_NAMES.index(item.name))

    all_checks_passed = len(checks) == len(CHECK_NAMES) and all(
        check.passed for check in checks
    )
    cleanup_passed = bool(cleanup["ssh_closed"] and cleanup["instance_terminated"])
    overall_passed = all_checks_passed and cleanup_passed
    return {
        "schema_version": 1,
        "execution_mode": config.execution_mode,
        "started_at": started_at,
        "completed_at": _now(),
        "duration_seconds": round(time.monotonic() - workflow_started, 3),
        "release": config.release,
        "region": config.region,
        "ami": {
            "id": ami_id,
            "source": "custom" if config.ami_id else "Canonical public SSM parameter",
        },
        "instance": {"id": instance_id, "address": address},
        "checks": [check.to_dict() for check in checks],
        "cleanup": cleanup,
        "fatal_error": fatal_error,
        "overall_status": "PASS" if overall_passed else "FAIL",
        "release_ready": overall_passed,
        "configuration": {
            "instance_type": config.instance_type,
            "use_private_ip": config.use_private_ip,
            "ssh_user": config.ssh_user,
        },
    }

