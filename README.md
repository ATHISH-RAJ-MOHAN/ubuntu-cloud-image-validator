# Ubuntu Cloud Image Validator

## Project overview and motivation

Ubuntu Cloud Image Validator is a small Python application that checks whether an Ubuntu Amazon Machine Image (AMI) is ready for use on AWS EC2. It supports Ubuntu 22.04 LTS and Ubuntu 24.04 LTS.

The application runs on the engineer's local computer. It discovers or accepts an AMI, creates one temporary EC2 instance, performs seven checks through SSH, writes JSON and HTML reports, and terminates the instance. It does not need permanent AWS hosting, a database, a web server, or a background service.

## Problem statement

A cloud image can boot successfully while still having problems with cloud-init, package repositories, DNS, services, or reboot behavior. Checking these areas manually is repetitive and makes results difficult to compare. This project provides one repeatable workflow with explicit PASS or FAIL results and recorded cleanup status.

Every check is mandatory. A failed or missing check, failed SSH cleanup, or unconfirmed EC2 termination prevents a PASS result.

## How the application works

1. The CLI reads the requested Ubuntu release and AWS/network configuration.
2. Boto3 creates authenticated SSM and EC2 clients using the selected AWS profile.
3. The official Canonical AMI is discovered from the public SSM parameter, unless a custom AMI is supplied.
4. One tagged EC2 instance is launched in the selected subnet and security group.
5. The application waits for EC2 status checks, then retrieves SHA256 SSH host fingerprints from authenticated EC2 console output.
6. Paramiko connects only when the presented host key matches a console fingerprint.
7. The seven checks run in order, including a real reboot and reconnection.
8. A `finally` cleanup path closes SSH and terminates the EC2 instance.
9. Static JSON and HTML reports are written locally.

## Simple system architecture

```text
Local Windows computer / VS Code
        |
        | ubuntu-validator CLI
        v
  Boto3 AWS clients ----------> Canonical public SSM parameter
        |
        +---------------------> EC2 launch, status and console output
                                      |
                                      | verified SSH host fingerprint
                                      v
                              Temporary Ubuntu instance
                                      |
                                      | Paramiko checks and reboot
                                      v
                              Automatic EC2 termination
                                      |
                                      v
                              JSON and HTML reports
```

## Technology stack

- Python 3.12 or newer
- Boto3 and Botocore with CRT support
- Paramiko
- Argparse
- Jinja2
- Pytest and `unittest.mock`
- GitHub Actions

## Seven automated validation checks

1. **Instance boot and SSH connectivity** — waits for EC2 health checks, verifies the SSH host key, and connects.
2. **Ubuntu version verification** — confirms both `ID=ubuntu` and the requested `VERSION_ID`.
3. **Cloud-init completion** — waits for cloud-init and fails on an unsuccessful result.
4. **APT update and package installation** — treats repository errors as failures, installs or reinstalls `jq`, and executes it.
5. **Network and DNS connectivity** — checks DNS separately from HTTPS transport while preserving TLS verification.
6. **System service health** — checks for failed systemd services and fails if `systemctl` itself cannot run.
7. **Reboot and reconnection** — reboots, reconnects, and confirms that the Linux boot ID changed.

## Project structure

```text
ubuntu-cloud-image-validator/
├── src/ubuntu_validator/
│   ├── __init__.py
│   ├── aws.py
│   ├── cli.py
│   ├── report.py
│   ├── ssh.py
│   ├── validators.py
│   └── workflow.py
├── tests/
├── docs/live-results/       # Sanitized reports safe to publish
├── reports/                 # Local reports; ignored by Git
├── .github/workflows/ci.yml
├── .gitignore
├── pyproject.toml
└── README.md
```

## Local installation

Install Python 3.12 and the AWS CLI on Windows. Then run the following commands from PowerShell in the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
pytest
```

The virtual environment, local reports, private keys, caches, and coverage files are excluded from Git.

## AWS setup

The live validation environment was prepared manually as follows. Replace every placeholder with a value from your own non-production AWS account.

1. Install the AWS CLI on Windows.
2. Create a dedicated IAM user for local validation.
3. Attach `SignInLocalDevelopmentAccess` to support temporary local sign-in.
4. Create and attach restricted EC2 and SSM permissions. The application needs SSM AMI discovery and the EC2 lifecycle and console-output actions shown below.
5. Configure temporary authentication with `aws login`; do not store permanent access keys in this repository.
6. Verify the signed-in IAM identity and EC2 access.
7. Create an RSA EC2 key pair and store its private key outside the repository.
8. Select the default VPC and a public subnet whose route table reaches an internet gateway.
9. Create a security group that permits inbound TCP port 22 only from your current public IP address. Allow the outbound HTTP, HTTPS, and DNS traffic required by Ubuntu repositories and connectivity checks.
10. Run the Python application locally from VS Code or PowerShell.
11. Let the application provision, validate, and terminate each temporary EC2 instance automatically.

Example temporary sign-in and verification commands:

```powershell
aws login --profile canonical-dev
aws sts get-caller-identity --profile canonical-dev
aws ec2 describe-instances --region us-west-2 --profile canonical-dev
```

The returned account should be your expected placeholder account, such as `<AWS_ACCOUNT_ID>`. Do not copy identity output or credentials into the repository.

The following restricted policy example is based on the tested configuration. It limits requests to `us-west-2`, permits only `t3.micro` launches, requires the application's `ManagedBy=ubuntu-image-validator` tag on new instances, and permits console-output retrieval and termination only for instances carrying that tag. Replace every account-specific placeholder before use.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "DiscoverCanonicalUbuntuAmi",
      "Effect": "Allow",
      "Action": "ssm:GetParameter",
      "Resource": "arn:aws:ssm:us-west-2::parameter/aws/service/canonical/ubuntu/server/*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2"
        }
      }
    },
    {
      "Sid": "DescribeInstances",
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeInstanceStatus"
      ],
      "Resource": "*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2"
        }
      }
    },
    {
      "Sid": "UseApprovedLaunchResources",
      "Effect": "Allow",
      "Action": "ec2:RunInstances",
      "Resource": [
        "arn:aws:ec2:us-west-2::image/ami-*",
        "arn:aws:ec2:us-west-2::snapshot/*",
        "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:network-interface/*",
        "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:volume/*",
        "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:key-pair/<EC2_KEY_PAIR_NAME>",
        "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:security-group/sg-xxxxxxxxxxxxxxxxx",
        "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:subnet/subnet-xxxxxxxxxxxxxxxxx"
      ],
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2"
        }
      }
    },
    {
      "Sid": "LaunchTaggedMicroInstance",
      "Effect": "Allow",
      "Action": "ec2:RunInstances",
      "Resource": "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:instance/*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2",
          "ec2:InstanceType": "t3.micro",
          "aws:RequestTag/ManagedBy": "ubuntu-image-validator"
        },
        "ForAllValues:StringEquals": {
          "aws:TagKeys": ["Name", "ManagedBy"]
        }
      }
    },
    {
      "Sid": "TagInstanceOnlyDuringLaunch",
      "Effect": "Allow",
      "Action": "ec2:CreateTags",
      "Resource": "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:instance/*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2",
          "ec2:CreateAction": "RunInstances",
          "aws:RequestTag/ManagedBy": "ubuntu-image-validator"
        },
        "ForAllValues:StringEquals": {
          "aws:TagKeys": ["Name", "ManagedBy"]
        }
      }
    },
    {
      "Sid": "ReadConsoleAndTerminateOnlyManagedValidationInstances",
      "Effect": "Allow",
      "Action": [
        "ec2:GetConsoleOutput",
        "ec2:TerminateInstances"
      ],
      "Resource": "arn:aws:ec2:us-west-2:<AWS_ACCOUNT_ID>:instance/*",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "us-west-2",
          "ec2:ResourceTag/ManagedBy": "ubuntu-image-validator"
        }
      }
    }
  ]
}
```

`DescribeInstances` and `DescribeInstanceStatus` use `Resource: "*"` because EC2 Describe actions do not support resource-level permissions. In this restricted example, `GetConsoleOutput` and `TerminateInstances` are scoped to instance resources in `us-west-2` and require the `ManagedBy=ubuntu-image-validator` resource tag.

Use placeholders in shared instructions and screenshots:

- Account: `<AWS_ACCOUNT_ID>`
- Subnet: `subnet-xxxxxxxxxxxxxxxxx`
- Security group: `sg-xxxxxxxxxxxxxxxxx`
- Private key: `C:\path\outside-repository\ubuntu-validator.pem`

The application does not create IAM users, key pairs, VPCs, subnets, routes, or security groups. Those resources remain under manual administrator control.

## Running the application

### Ubuntu 24.04 LTS

```powershell
ubuntu-validator validate `
  --release 24.04 `
  --region us-west-2 `
  --profile canonical-dev `
  --subnet-id subnet-xxxxxxxxxxxxxxxxx `
  --security-group-id sg-xxxxxxxxxxxxxxxxx `
  --key-name ubuntu-validation `
  --ssh-key-file "C:\path\outside-repository\ubuntu-validator.pem" `
  --output-dir reports\ubuntu-24.04
```

### Ubuntu 22.04 LTS

```powershell
ubuntu-validator validate `
  --release 22.04 `
  --region us-west-2 `
  --profile canonical-dev `
  --subnet-id subnet-xxxxxxxxxxxxxxxxx `
  --security-group-id sg-xxxxxxxxxxxxxxxxx `
  --key-name ubuntu-validation `
  --ssh-key-file "C:\path\outside-repository\ubuntu-validator.pem" `
  --output-dir reports\ubuntu-22.04
```

Add `--ami-id ami-xxxxxxxxxxxxxxxxx` to validate a candidate image instead of the official SSM image. Add `--private-ip` only when the local computer has a trusted route to the private subnet.

The command exits with status 0 only for PASS. Validation or cleanup failure returns status 1.

## Actual live validation results

The following values come from the live JSON reports generated on 2026-12-17 in `us-west-2`. Both final runs used `t3.micro` instances and completed with successful SSH closure and confirmed EC2 termination.

| Validation item | Ubuntu 22.04 LTS | Ubuntu 24.04 LTS |
|---|---:|---:|
| Instance boot and SSH connectivity | PASS — 220.843s | PASS — 168.250s |
| Ubuntu version verification | PASS — 0.907s | PASS — 1.235s |
| Cloud-init completion | PASS — 0.609s | PASS — 0.500s |
| APT update and package installation | PASS — 35.656s | PASS — 31.172s |
| Network and DNS connectivity | PASS — 0.766s | PASS — 0.531s |
| System service health | PASS — 0.141s | PASS — 0.140s |
| Reboot and reconnection | PASS — 19.468s | PASS — 19.079s |
| **Overall status** | **PASS** | **PASS** |
| **Total duration** | **319.938s** | **261.156s** |
| SSH closed | true | true |
| Instance terminated | true | true |
| Cleanup errors | none | none |

Sanitized reports:

- Ubuntu 22.04: [JSON](docs/live-results/ubuntu-22.04.json) | [HTML](docs/live-results/ubuntu-22.04.html)
- Ubuntu 24.04: [JSON](docs/live-results/ubuntu-24.04.json) | [HTML](docs/live-results/ubuntu-24.04.html)
- Historical Ubuntu 24.04 pre-network-fix run: [JSON](docs/live-results/ubuntu-24.04-historical-failed.json) | [HTML](docs/live-results/ubuntu-24.04-historical-failed.html)

The historical report is retained because it records a real integration issue. Six checks passed, cleanup succeeded, and the network check failed only because an HTTP 403 response was incorrectly treated as a transport failure.

During the successful Ubuntu 24.04 reboot, transient connection-reset and SSH banner exceptions were visible while the machine restarted. The bounded retry logic recovered, verified a changed boot ID, and returned PASS. Ubuntu 22.04 completed without visible exceptions.

## Unit testing and GitHub Actions

Run the complete mocked test suite locally:

```powershell
pytest
```

The final suite contains 49 tests. AWS and SSH operations are mocked, so unit tests do not require credentials and do not provision resources.

The workflow in `.github/workflows/ci.yml` runs on pushes and pull requests. It uses Python 3.12, installs the project with development dependencies, and runs Pytest with a terminal coverage report. The CI workflow does not use AWS credentials or execute live validation.

## Error handling, security and automatic cleanup

- AWS credentials are obtained through normal Boto3 providers and are never accepted as CLI arguments.
- Temporary `aws login` authentication avoids permanent credentials in the repository.
- SSH host keys are pinned to SHA256 fingerprints retrieved through authenticated EC2 console output. Latest and buffered console output are supported with bounded retries.
- Unknown, missing, or mismatched host fingerprints fail safely. Host verification is never disabled.
- SSH command output is drained without stdout/stderr deadlocks and commands have execution deadlines.
- DNS and HTTPS transport failures are reported separately. TLS certificate verification remains enabled.
- Each check converts command failures and timeouts into an explicit failed result.
- SSH is closed and EC2 termination is attempted in a `finally` block, even after validation failure.
- The report records whether termination was confirmed and prevents release readiness when cleanup fails.

An operating-system process kill, laptop shutdown, network loss, expired AWS session, or revoked termination permission can interrupt cleanup. After an interrupted run, confirm instance state in the EC2 console.

## Real-world debugging findings

Live integration testing found several issues that mocked tests did not expose:

- Temporary AWS authentication required the Botocore CRT extra, so `botocore[crt]` was added.
- Botocore returned already-decoded EC2 console text in the live environment, requiring plaintext fingerprint parsing.
- `Latest=True` console output could be empty, so retrieval now falls back to buffered console output.
- The cloud-init fingerprint block included timestamp and facility prefixes, which the parser now supports.
- `curl --fail` classified an HTTP 403 response as a network failure even though DNS, TCP, and TLS worked. DNS and HTTPS transport are now validated separately.
- Ubuntu 24.04 already contained `jq`, so the APT check now performs a reinstall and executes `jq --version`.
- Reboot temporarily produced connection resets and SSH banner exceptions. Bounded reconnect retries handled the expected outage and verified the new boot.

Mocked tests remain useful for predictable success, failure, timeout, reporting, and cleanup paths. Live testing was still necessary to observe AWS console behavior, real package state, HTTP server responses, and reboot timing.

## Current limitations

- Only Ubuntu 22.04 LTS and Ubuntu 24.04 LTS are supported.
- Official discovery is limited to AMD64 HVM images: EBS gp2 for 22.04 and EBS gp3 for 24.04.
- One instance, release, and region are validated per command.
- Candidate images must emit cloud-init SSH host fingerprints to EC2 console output.
- The operator must configure IAM, networking, the EC2 key pair, and trusted local access manually.
- The validator cannot guarantee cleanup if its process or AWS session is forcibly interrupted.
- Local reports may contain instance identifiers and addresses and must remain under the ignored `reports/` directory.
- This repository does not include a license. Do not assume permission beyond the repository owner's stated terms.
