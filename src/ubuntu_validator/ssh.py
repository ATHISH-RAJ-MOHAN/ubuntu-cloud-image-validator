"""Paramiko-based SSH connection and command helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from pathlib import Path
from typing import Callable, Collection

import paramiko


class FingerprintPolicy(paramiko.MissingHostKeyPolicy):
    """Accept only host keys pinned by authenticated EC2 console fingerprints."""

    def __init__(self, expected_fingerprints: Collection[str]) -> None:
        self.expected_fingerprints = {
            fingerprint.rstrip("=") for fingerprint in expected_fingerprints
        }

    def missing_host_key(
        self, client: paramiko.SSHClient, hostname: str, key: paramiko.PKey
    ) -> None:
        digest = hashlib.sha256(key.asbytes()).digest()
        presented = "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")
        if not any(
            hmac.compare_digest(presented, expected)
            for expected in self.expected_fingerprints
        ):
            raise paramiko.SSHException(
                f"SSH host key fingerprint mismatch for {hostname}"
            )


def connect_ssh(
    host: str,
    username: str,
    key_file: Path,
    expected_fingerprints: Collection[str],
    *,
    timeout: int = 15,
) -> paramiko.SSHClient:
    """Connect only when the server key matches an EC2-console fingerprint."""
    if not key_file.is_file():
        raise FileNotFoundError(f"SSH private key not found: {key_file}")
    if not expected_fingerprints:
        raise ValueError("No trusted SSH host fingerprints were provided")

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(FingerprintPolicy(expected_fingerprints))
    try:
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
    except Exception:
        client.close()
        raise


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
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
    raise TimeoutError(f"SSH connection timed out after {timeout}s") from last_error


def run_command(
    client: paramiko.SSHClient, command: str, *, timeout: int = 120
) -> tuple[int, str, str]:
    """Run a command, concurrently draining output until a hard deadline."""
    deadline = time.monotonic() + timeout
    channel = None
    try:
        _stdin, stdout, _stderr = client.exec_command(command, timeout=timeout)
        channel = stdout.channel
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"SSH command timed out after {timeout}s: {command}")

            if channel.recv_ready():
                chunk = channel.recv(65536)
                if chunk:
                    stdout_chunks.append(chunk)
            if channel.recv_stderr_ready():
                chunk = channel.recv_stderr(65536)
                if chunk:
                    stderr_chunks.append(chunk)

            if (
                channel.exit_status_ready()
                and not channel.recv_ready()
                and not channel.recv_stderr_ready()
            ):
                break

            time.sleep(min(0.01, remaining))

        exit_status = channel.recv_exit_status()
        return (
            exit_status,
            b"".join(stdout_chunks).decode("utf-8", errors="replace").strip(),
            b"".join(stderr_chunks).decode("utf-8", errors="replace").strip(),
        )
    except Exception:
        if channel is not None:
            channel.close()
        client.close()
        raise

