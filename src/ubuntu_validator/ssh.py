"""Paramiko-based SSH connection and command helpers."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable

import paramiko


def connect_ssh(
    host: str,
    username: str,
    key_file: Path,
    known_hosts_file: Path,
    *,
    timeout: int = 15,
) -> paramiko.SSHClient:
    """Connect using a trusted known-hosts entry and public-key authentication."""
    if not key_file.is_file():
        raise FileNotFoundError(f"SSH private key not found: {key_file}")
    if not known_hosts_file.is_file():
        raise FileNotFoundError(f"Known-hosts file not found: {known_hosts_file}")

    client = paramiko.SSHClient()
    client.load_host_keys(str(known_hosts_file))
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(
        hostname=host,
        username=username,
        key_filename=str(key_file),
        timeout=timeout,
        banner_timeout=timeout,
        auth_timeout=timeout,
        look_for_keys=False,
        allow_agent=False,
    )
    return client


def wait_for_ssh(
    connector: Callable[[], paramiko.SSHClient],
    *,
    timeout: int = 300,
    interval: float = 5,
) -> paramiko.SSHClient:
    """Retry an SSH connector until it succeeds or the deadline expires."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            return connector()
        except (OSError, paramiko.SSHException) as exc:
            last_error = exc
            time.sleep(interval)
    raise TimeoutError(f"SSH connection timed out after {timeout}s") from last_error


def run_command(
    client: paramiko.SSHClient, command: str, *, timeout: int = 120
) -> tuple[int, str, str]:
    """Run a command and return its exit status, stdout, and stderr."""
    _stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
    exit_status = stdout.channel.recv_exit_status()
    return (
        exit_status,
        stdout.read().decode("utf-8", errors="replace").strip(),
        stderr.read().decode("utf-8", errors="replace").strip(),
    )

