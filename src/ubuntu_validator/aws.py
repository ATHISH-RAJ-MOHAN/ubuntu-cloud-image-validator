"""Small AWS helpers used by the validation workflow."""

from __future__ import annotations

import base64
import binascii
import re
import time
from typing import Any

import boto3


SUPPORTED_RELEASES = {"22.04", "24.04"}
SSM_VOLUME_TYPES = {"22.04": "ebs-gp2", "24.04": "ebs-gp3"}
SSM_AMI_PATH = (
    "/aws/service/canonical/ubuntu/server/{release}/stable/current/amd64/hvm/"
    "{volume_type}/ami-id"
)
_HOST_KEY_BLOCK = re.compile(
    r"-----BEGIN SSH HOST KEY FINGERPRINTS-----"
    r"(?P<body>.*?)"
    r"-----END SSH HOST KEY FINGERPRINTS-----",
    re.DOTALL,
)
_SHA256_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{20,}={0,2}")


def create_aws_clients(region: str, profile: str | None = None) -> tuple[Any, Any]:
    """Create EC2 and SSM clients without reading credentials directly."""
    session = boto3.Session(region_name=region, profile_name=profile)
    return session.client("ec2"), session.client("ssm")


def discover_ubuntu_ami(ssm_client: Any, release: str) -> str:
    """Return Canonical's current Ubuntu AMI ID from public SSM parameters."""
    if release not in SUPPORTED_RELEASES:
        raise ValueError(f"Unsupported Ubuntu release: {release}")
    response = ssm_client.get_parameter(
        Name=SSM_AMI_PATH.format(
            release=release, volume_type=SSM_VOLUME_TYPES[release]
        )
    )
    ami_id = response["Parameter"]["Value"]
    if not ami_id.startswith("ami-"):
        raise ValueError("SSM returned an invalid AMI ID")
    return ami_id


def _parse_console_fingerprints(encoded_output: str) -> set[str]:
    """Decode EC2 console output and extract cloud-init's host fingerprints."""
    try:
        compact_output = "".join(encoded_output.split())
        console = base64.b64decode(compact_output, validate=True).decode(
            "utf-8", errors="replace"
        )
    except (binascii.Error, ValueError) as exc:
        raise ValueError("EC2 console output was not valid Base64") from exc

    block = _HOST_KEY_BLOCK.search(console)
    if not block:
        return set()
    return {
        fingerprint.rstrip("=")
        for fingerprint in _SHA256_FINGERPRINT.findall(block.group("body"))
    }


def get_ssh_host_fingerprints(
    ec2_client: Any,
    instance_id: str,
    *,
    timeout: int = 180,
    interval: float = 5,
) -> set[str]:
    """Poll authenticated EC2 console output for cloud-init host fingerprints."""
    if timeout <= 0:
        raise ValueError("Fingerprint timeout must be greater than zero")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = ec2_client.get_console_output(InstanceId=instance_id, Latest=True)
        encoded_output = response.get("Output")
        if encoded_output:
            try:
                fingerprints = _parse_console_fingerprints(encoded_output)
            except ValueError:
                fingerprints = set()
            if fingerprints:
                return fingerprints
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(interval, remaining))

    raise TimeoutError(
        f"SSH host fingerprints were not found in EC2 console output within {timeout}s"
    )


def launch_instance(
    ec2_client: Any,
    *,
    ami_id: str,
    instance_type: str,
    subnet_id: str,
    security_group_id: str,
    key_name: str,
) -> str:
    """Launch one disposable validation instance and return its ID."""
    response = ec2_client.run_instances(
        ImageId=ami_id,
        InstanceType=instance_type,
        MinCount=1,
        MaxCount=1,
        SubnetId=subnet_id,
        SecurityGroupIds=[security_group_id],
        KeyName=key_name,
        TagSpecifications=[
            {
                "ResourceType": "instance",
                "Tags": [
                    {"Key": "Name", "Value": "ubuntu-image-validator"},
                    {"Key": "ManagedBy", "Value": "ubuntu-image-validator"},
                ],
            }
        ],
    )
    return response["Instances"][0]["InstanceId"]


def wait_for_instance(ec2_client: Any, instance_id: str) -> None:
    """Wait until EC2 reports the instance running and status checks passing."""
    ec2_client.get_waiter("instance_running").wait(
        InstanceIds=[instance_id], WaiterConfig={"Delay": 5, "MaxAttempts": 60}
    )
    ec2_client.get_waiter("instance_status_ok").wait(
        InstanceIds=[instance_id], WaiterConfig={"Delay": 10, "MaxAttempts": 30}
    )


def get_instance_address(ec2_client: Any, instance_id: str, use_private_ip: bool) -> str:
    """Get the selected public or private IPv4 address."""
    response = ec2_client.describe_instances(InstanceIds=[instance_id])
    instance = response["Reservations"][0]["Instances"][0]
    field = "PrivateIpAddress" if use_private_ip else "PublicIpAddress"
    address = instance.get(field)
    if not address:
        raise RuntimeError(f"Instance has no {field}")
    return address


def terminate_instance(ec2_client: Any, instance_id: str) -> None:
    """Terminate an instance and wait until AWS confirms termination."""
    ec2_client.terminate_instances(InstanceIds=[instance_id])
    ec2_client.get_waiter("instance_terminated").wait(
        InstanceIds=[instance_id], WaiterConfig={"Delay": 5, "MaxAttempts": 60}
    )

