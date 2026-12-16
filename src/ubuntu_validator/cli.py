"""Command-line interface for Ubuntu cloud image validation."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from .aws import SUPPORTED_RELEASES
from .report import write_reports
from .workflow import WorkflowConfig, run_validation


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ubuntu-validator")
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate", help="launch and validate an Ubuntu AMI")
    validate.add_argument("--release", required=True, choices=sorted(SUPPORTED_RELEASES))
    validate.add_argument("--region", required=True)
    validate.add_argument("--profile")
    validate.add_argument("--ami-id", help="candidate AMI; skips SSM discovery")
    validate.add_argument("--subnet-id", required=True)
    validate.add_argument("--security-group-id", required=True)
    validate.add_argument("--key-name", required=True, help="EC2 key-pair name")
    validate.add_argument("--ssh-key-file", required=True, type=Path)
    validate.add_argument("--known-hosts-file", required=True, type=Path)
    validate.add_argument("--ssh-user", default="ubuntu")
    validate.add_argument("--instance-type", default="t3.micro")
    validate.add_argument("--private-ip", action="store_true")
    validate.add_argument("--ssh-timeout", type=int, default=300)
    validate.add_argument("--output-dir", type=Path, default=Path("reports"))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.ssh_timeout <= 0:
        parser.error("--ssh-timeout must be greater than zero")
    if not args.ssh_key_file.is_file():
        parser.error(f"SSH private key not found: {args.ssh_key_file}")
    if not args.known_hosts_file.is_file():
        parser.error(f"Known-hosts file not found: {args.known_hosts_file}")
    if args.ami_id and not args.ami_id.startswith("ami-"):
        parser.error("--ami-id must start with 'ami-'")

    config = WorkflowConfig(
        release=args.release,
        region=args.region,
        profile=args.profile,
        ami_id=args.ami_id,
        subnet_id=args.subnet_id,
        security_group_id=args.security_group_id,
        key_name=args.key_name,
        ssh_key_file=args.ssh_key_file,
        known_hosts_file=args.known_hosts_file,
        ssh_user=args.ssh_user,
        instance_type=args.instance_type,
        use_private_ip=args.private_ip,
        ssh_timeout=args.ssh_timeout,
    )
    report = run_validation(config)
    json_path, html_path = write_reports(report, args.output_dir)
    print(f"Overall result: {report['overall_status']}")
    print(f"JSON report: {json_path}")
    print(f"HTML report: {html_path}")
    return 0 if report["overall_status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
