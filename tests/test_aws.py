from unittest.mock import MagicMock, call, patch

import pytest

from ubuntu_validator import aws


def test_create_aws_clients_uses_region_and_profile():
    session = MagicMock()
    with patch("ubuntu_validator.aws.boto3.Session", return_value=session) as factory:
        ec2, ssm = aws.create_aws_clients("us-west-2", "dev")
    factory.assert_called_once_with(region_name="us-west-2", profile_name="dev")
    assert session.client.call_args_list == [call("ec2"), call("ssm")]
    assert (ec2, ssm) == tuple(session.client.return_value for _ in range(2))


def test_discover_ami_uses_canonical_parameter():
    ssm = MagicMock()
    ssm.get_parameter.return_value = {"Parameter": {"Value": "ami-123"}}
    assert aws.discover_ubuntu_ami(ssm, "24.04") == "ami-123"
    assert "/24.04/" in ssm.get_parameter.call_args.kwargs["Name"]


def test_discover_ami_rejects_unsupported_release():
    with pytest.raises(ValueError, match="Unsupported"):
        aws.discover_ubuntu_ami(MagicMock(), "20.04")


def test_discover_ami_rejects_invalid_response():
    ssm = MagicMock()
    ssm.get_parameter.return_value = {"Parameter": {"Value": "not-an-ami"}}
    with pytest.raises(ValueError, match="invalid"):
        aws.discover_ubuntu_ami(ssm, "22.04")


def test_launch_instance_passes_network_configuration():
    ec2 = MagicMock()
    ec2.run_instances.return_value = {"Instances": [{"InstanceId": "i-123"}]}
    result = aws.launch_instance(
        ec2,
        ami_id="ami-123",
        instance_type="t3.micro",
        subnet_id="subnet-1",
        security_group_id="sg-1",
        key_name="key",
    )
    assert result == "i-123"
    assert ec2.run_instances.call_args.kwargs["SecurityGroupIds"] == ["sg-1"]


def test_get_instance_address_selects_private_ip():
    ec2 = MagicMock()
    ec2.describe_instances.return_value = {
        "Reservations": [{"Instances": [{"PrivateIpAddress": "10.0.0.4"}]}]
    }
    assert aws.get_instance_address(ec2, "i-1", True) == "10.0.0.4"


def test_get_instance_address_fails_when_missing():
    ec2 = MagicMock()
    ec2.describe_instances.return_value = {"Reservations": [{"Instances": [{}]}]}
    with pytest.raises(RuntimeError, match="PublicIpAddress"):
        aws.get_instance_address(ec2, "i-1", False)


def test_terminate_waits_for_confirmation():
    ec2 = MagicMock()
    aws.terminate_instance(ec2, "i-1")
    ec2.terminate_instances.assert_called_once_with(InstanceIds=["i-1"])
    ec2.get_waiter.assert_called_once_with("instance_terminated")
    ec2.get_waiter.return_value.wait.assert_called_once()

