# Ubuntu Cloud Image Validator

A small Python 3.12 application that launches a disposable EC2 instance and runs seven release-readiness checks against Ubuntu 22.04 or 24.04 LTS. It discovers official images through Canonical's public AWS SSM parameter, or accepts a candidate AMI ID.

The validator makes **real AWS calls only when you explicitly run `ubuntu-validator validate`**. The automated test suite mocks every AWS and SSH interaction. Development and test execution do not read AWS credentials or create resources.

## What it checks

1. EC2 boot and SSH connectivity
2. Exact Ubuntu version from `/etc/os-release`
3. Cloud-init completion
4. `apt-get update` and installation of `jq`
5. DNS resolution and HTTPS access to the Ubuntu archive
6. Failed systemd services
7. Reboot and SSH reconnection, proven by a changed Linux boot ID

Every check is mandatory. A missing or failed check, an SSH cleanup failure, or an unconfirmed instance termination produces `FAIL` and `release_ready: false`.

## Architecture

- `aws.py` — SSM discovery and minimal EC2 lifecycle operations
- `ssh.py` — strict host-key-verified Paramiko connections and commands
- `validators.py` — individual guest checks and serializable results
- `workflow.py` — orchestration, progress output, reboot, and `finally` cleanup
- `report.py` — escaped static HTML and machine-readable JSON output
- `cli.py` — argument parsing and process exit status

There is no server, database, background service, or state beyond the two report files.

## Install on Windows

From PowerShell in the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
pytest
```

The repository's local `.venv` has already been created when developing this checkout. It is ignored by Git.

## AWS preparation

Complete these steps manually before live validation:

- Configure an AWS CLI profile or another normal Boto3 credential provider. Never put credentials in this repository or CLI arguments.
- Create an EC2 key pair and keep its private key locally with restrictive permissions.
- Choose a subnet that provides a reachable public IP, or use a private subnet reachable from your laptop and pass `--private-ip`.
- Choose a security group allowing inbound TCP 22 only from your trusted source address. The instance also needs outbound DNS, HTTPS, and access to Ubuntu package repositories.
- Ensure the selected instance type is available and your account has capacity.
- Give the operator these minimum capabilities, scoped more tightly to your account where practical:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["ssm:GetParameter"],
      "Resource": "arn:aws:ssm:*::parameter/aws/service/canonical/ubuntu/server/*"
    },
    {
      "Effect": "Allow",
      "Action": [
        "ec2:RunInstances",
        "ec2:DescribeInstances",
        "ec2:DescribeInstanceStatus",
        "ec2:CreateTags",
        "ec2:TerminateInstances"
      ],
      "Resource": "*"
    }
  ]
}
```

`RunInstances` IAM resource scoping is account-specific and commonly needs permissions for the AMI, subnet, security group, key pair, instance, and volume resources. Review the policy with your AWS administrator.

### SSH host verification

Unknown SSH hosts are rejected. `--known-hosts-file` must contain a trusted entry matching the instance address; the validator never uses `AutoAddPolicy` and never silently accepts a new key. Because ordinary Ubuntu cloud images generate host keys on first boot and EC2 addresses may be dynamic, securely establishing that entry requires an environment-specific process—for example, a pre-baked/pinned host key, SSH host certificates backed by a trusted CA, or an independently verified fingerprint. Do not populate it from an unauthenticated `ssh-keyscan` result alone.

This trust bootstrap is intentionally not automated in the MVP. Resolve it before live use; otherwise the SSH connectivity check will fail safely and the instance will still be terminated.

## Usage

Discover Canonical's current official 24.04 AMI:

```powershell
ubuntu-validator validate `
  --release 24.04 `
  --region us-west-2 `
  --profile canonical-dev `
  --subnet-id subnet-0123456789abcdef0 `
  --security-group-id sg-0123456789abcdef0 `
  --key-name ubuntu-validation `
  --ssh-key-file C:\keys\ubuntu-validation.pem `
  --known-hosts-file C:\keys\validation-known-hosts
```

Validate a candidate AMI and connect over its private IP:

```powershell
ubuntu-validator validate `
  --release 22.04 `
  --region us-west-2 `
  --ami-id ami-0123456789abcdef0 `
  --subnet-id subnet-0123456789abcdef0 `
  --security-group-id sg-0123456789abcdef0 `
  --key-name ubuntu-validation `
  --ssh-key-file C:\keys\ubuntu-validation.pem `
  --known-hosts-file C:\keys\validation-known-hosts `
  --private-ip `
  --output-dir reports
```

Use `ubuntu-validator validate --help` for all options. The command returns exit code 0 only for `PASS`, and 1 for validation or cleanup failure. Reports are written as `validation-report.json` and `validation-report.html`.

## Reports and execution mode

Both reports include AMI/source details, region and release, timestamps, total and per-check durations, failure reasons, cleanup outcomes, overall status, and release readiness. Reports produced by the real CLI say `execution_mode: "live"`. Mocked workflow tests explicitly use `execution_mode: "simulated"`, preventing test fixtures from being mistaken for live evidence.

## Cleanup behavior

The workflow closes an open SSH client and requests EC2 termination in a `finally` block. It waits for AWS to confirm the terminated state. If launch succeeds but a later discovery, boot, SSH, command, or reboot step fails, termination is still attempted and its result is recorded. A process kill, laptop shutdown, lost AWS permissions, or prolonged AWS outage can prevent cleanup; always confirm the instance state in the EC2 console after an interrupted run.

## Testing and CI

```powershell
pytest
pytest --cov=ubuntu_validator --cov-report=term-missing
```

The suite contains 34 unit tests covering successful and failed discovery, launch parameters, SSH retry/timeout behavior, strict host-key policy, every check category, report escaping, custom AMIs, reboot/reconnection, incomplete workflows, and cleanup failures. GitHub Actions runs the mocked suite on Python 3.12. No CI job needs AWS credentials.

## MVP limitations

- AMD64, HVM, EBS gp2 Canonical public parameters only
- One instance and one region per run; no parallel matrix execution
- No automated SSH trust bootstrap
- No retry of guest validation commands beyond SSH connection/reconnection
- No recovery if the validator process itself is forcibly stopped
- Live AWS behavior has deliberately not been exercised in development

Before release use, have an AWS administrator review IAM/networking, establish trusted host keys, run one controlled validation in a non-production account, inspect both reports, and independently verify that the instance terminated.
