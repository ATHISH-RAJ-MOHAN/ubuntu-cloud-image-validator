"""Small AWS helpers used by the validation workflow."""

from __future__ import annotations

from typing import Any

import boto3


SUPPORTED_RELEASES = {"22.04", "24.04"}
SSM_AMI_PATH = (
    "/aws/service/canonical/ubuntu/server/{release}/stable/current/"
    "amd64/hvm/ebs-gp2/ami-id"
)


def create_aws_clients(region: str, profile: str | None = None) -> tuple[Any, Any]:
    """Create EC2 and SSM clients without reading credentials directly."""
    session = boto3.Session(region_name=region, profile_name=profile)
    return session.client("ec2"), session.client("ssm")


def discover_ubuntu_ami(ssm_client: Any, release: str) -> str:
    """Return Canonical's current Ubuntu AMI ID from public SSM parameters."""
    if release not in SUPPORTED_RELEASES:
        raise ValueError(f"Unsupported Ubuntu release: {release}")
    response = ssm_client.get_parameter(Name=SSM_AMI_PATH.format(release=release))
    ami_id = response["Parameter"]["Value"]
    if not ami_id.startswith("ami-"):
        raise ValueError("SSM returned an invalid AMI ID")
    return ami_id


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

