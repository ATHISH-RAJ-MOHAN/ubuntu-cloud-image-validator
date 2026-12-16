from pathlib import Path
from unittest.mock import MagicMock, patch

import paramiko
import pytest

from ubuntu_validator.ssh import connect_ssh, run_command, wait_for_ssh


def test_connect_requires_existing_key(tmp_path: Path):
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("host key", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="private key"):
        connect_ssh("host", "ubuntu", tmp_path / "missing.pem", known_hosts)


def test_connect_uses_reject_policy(tmp_path: Path):
    key = tmp_path / "key.pem"
    hosts = tmp_path / "known_hosts"
    key.write_text("key", encoding="utf-8")
    hosts.write_text("hosts", encoding="utf-8")
    client = MagicMock()
    with patch("ubuntu_validator.ssh.paramiko.SSHClient", return_value=client):
        connect_ssh("1.2.3.4", "ubuntu", key, hosts)
    client.load_host_keys.assert_called_once_with(str(hosts))
    assert isinstance(client.set_missing_host_key_policy.call_args.args[0], paramiko.RejectPolicy)
    assert client.connect.call_args.kwargs["look_for_keys"] is False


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


def test_run_command_decodes_output():
    client = MagicMock()
    stdout = MagicMock()
    stderr = MagicMock()
    stdout.channel.recv_exit_status.return_value = 0
    stdout.read.return_value = b" hello\n"
    stderr.read.return_value = b""
    client.exec_command.return_value = (MagicMock(), stdout, stderr)
    assert run_command(client, "true") == (0, "hello", "")

