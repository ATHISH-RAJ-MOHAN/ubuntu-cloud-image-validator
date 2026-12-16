from pathlib import Path
from unittest.mock import patch

import pytest

from ubuntu_validator.cli import build_parser, main


BASE_ARGS = [
    "validate",
    "--release", "24.04",
    "--region", "us-west-2",
    "--subnet-id", "subnet-1",
    "--security-group-id", "sg-1",
    "--key-name", "key",
    "--ssh-key-file", "key.pem",
    "--known-hosts-file", "known_hosts",
]


def runnable_args(tmp_path: Path) -> list[str]:
    key = tmp_path / "key.pem"
    hosts = tmp_path / "known_hosts"
    key.write_text("key", encoding="utf-8")
    hosts.write_text("hosts", encoding="utf-8")
    args = list(BASE_ARGS)
    args[12] = str(key)
    args[14] = str(hosts)
    return args


def test_parser_accepts_required_configuration():
    args = build_parser().parse_args(BASE_ARGS + ["--ami-id", "ami-custom", "--private-ip"])
    assert args.ami_id == "ami-custom"
    assert args.private_ip is True
    assert args.release == "24.04"


def test_parser_rejects_unsupported_release():
    args = list(BASE_ARGS)
    args[2] = "20.04"
    with pytest.raises(SystemExit):
        build_parser().parse_args(args)


def test_main_writes_reports_and_returns_success(tmp_path: Path):
    with patch("ubuntu_validator.cli.run_validation", return_value={"overall_status": "PASS"}) as run, patch(
        "ubuntu_validator.cli.write_reports",
        return_value=(tmp_path / "report.json", tmp_path / "report.html"),
    ) as write:
        exit_code = main(runnable_args(tmp_path) + ["--output-dir", str(tmp_path)])
    assert exit_code == 0
    assert run.call_args.args[0].region == "us-west-2"
    write.assert_called_once()


def test_main_returns_failure_for_failed_validation(tmp_path: Path):
    with patch("ubuntu_validator.cli.run_validation", return_value={"overall_status": "FAIL"}), patch(
        "ubuntu_validator.cli.write_reports",
        return_value=(Path("report.json"), Path("report.html")),
    ):
        assert main(runnable_args(tmp_path)) == 1

