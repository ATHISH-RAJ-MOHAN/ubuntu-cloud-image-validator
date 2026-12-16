import base64
import hashlib
from pathlib import Path
from unittest.mock import MagicMock, patch

import paramiko
import pytest

from ubuntu_validator.ssh import FingerprintPolicy, connect_ssh, run_command, wait_for_ssh


def test_connect_requires_existing_key(tmp_path: Path):
    with pytest.raises(FileNotFoundError, match="private key"):
        connect_ssh("host", "ubuntu", tmp_path / "missing.pem", {"SHA256:test"})


def test_connect_rejects_missing_trusted_fingerprints(tmp_path: Path):
    key = tmp_path / "key.pem"
    key.write_text("key", encoding="utf-8")
    with pytest.raises(ValueError, match="No trusted"):
        connect_ssh("host", "ubuntu", key, set())


def test_connect_uses_console_fingerprint_policy(tmp_path: Path):
    key = tmp_path / "key.pem"
    key.write_text("key", encoding="utf-8")
    client = MagicMock()
    with patch("ubuntu_validator.ssh.paramiko.SSHClient", return_value=client):
        connect_ssh("1.2.3.4", "ubuntu", key, {"SHA256:trusted"})
    policy = client.set_missing_host_key_policy.call_args.args[0]
    assert isinstance(policy, FingerprintPolicy)
    assert client.connect.call_args.kwargs["look_for_keys"] is False


def test_fingerprint_policy_accepts_match_and_rejects_mismatch():
    key = MagicMock()
    key.asbytes.return_value = b"server-host-key"
    digest = base64.b64encode(hashlib.sha256(b"server-host-key").digest()).decode().rstrip("=")
    FingerprintPolicy({f"SHA256:{digest}"}).missing_host_key(
        MagicMock(), "host", key
    )
    with pytest.raises(paramiko.SSHException, match="mismatch"):
        FingerprintPolicy({"SHA256:not-the-key"}).missing_host_key(
            MagicMock(), "host", key
        )


def test_failed_connect_closes_client(tmp_path: Path):
    key = tmp_path / "key.pem"
    key.write_text("key", encoding="utf-8")
    client = MagicMock()
    client.connect.side_effect = paramiko.SSHException("fingerprint mismatch")
    with patch("ubuntu_validator.ssh.paramiko.SSHClient", return_value=client):
        with pytest.raises(paramiko.SSHException):
            connect_ssh("host", "ubuntu", key, {"SHA256:trusted"})
    client.close.assert_called_once()


def test_wait_for_ssh_retries_then_succeeds():
    expected = MagicMock()
    connector = MagicMock(side_effect=[OSError("booting"), expected])
    with patch("ubuntu_validator.ssh.time.sleep"):
        assert wait_for_ssh(connector, timeout=10, interval=0) is expected
    assert connector.call_count == 2


def test_wait_for_ssh_times_out():
    connector = MagicMock(side_effect=paramiko.SSHException("no route"))
    with patch("ubuntu_validator.ssh.time.monotonic", side_effect=[0, 0, 2]), patch(
        "ubuntu_validator.ssh.time.sleep"
    ):
        with pytest.raises(TimeoutError):
            wait_for_ssh(connector, timeout=1, interval=0)


def test_run_command_drains_stdout_and_stderr():
    client = MagicMock()
    stdout = MagicMock()
    channel = stdout.channel
    channel.recv_ready.side_effect = [True, False, False]
    channel.recv_stderr_ready.side_effect = [True, False, False]
    channel.exit_status_ready.side_effect = [False, True]
    channel.recv.return_value = b" hello\n"
    channel.recv_stderr.return_value = b" warning\n"
    channel.recv_exit_status.return_value = 0
    client.exec_command.return_value = (MagicMock(), stdout, MagicMock())
    with patch("ubuntu_validator.ssh.time.monotonic", side_effect=[0, 0, 0]), patch(
        "ubuntu_validator.ssh.time.sleep"
    ):
        assert run_command(client, "true") == (0, "hello", "warning")


def test_run_command_timeout_closes_channel_and_client():
    client = MagicMock()
    stdout = MagicMock()
    channel = stdout.channel
    channel.recv_ready.return_value = False
    channel.recv_stderr_ready.return_value = False
    channel.exit_status_ready.return_value = False
    client.exec_command.return_value = (MagicMock(), stdout, MagicMock())
    with patch("ubuntu_validator.ssh.time.monotonic", side_effect=[0, 2]):
        with pytest.raises(TimeoutError, match="timed out"):
            run_command(client, "sleep 10", timeout=1)
    channel.close.assert_called_once()
    client.close.assert_called_once()

