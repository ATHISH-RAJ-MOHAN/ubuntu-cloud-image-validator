import base64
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


@pytest.mark.parametrize(
    ("release", "volume_type"),
    [("22.04", "ebs-gp2"), ("24.04", "ebs-gp3")],
)
def test_discover_ami_uses_release_volume_type(release, volume_type):
    ssm = MagicMock()
    ssm.get_parameter.return_value = {"Parameter": {"Value": "ami-123"}}
    assert aws.discover_ubuntu_ami(ssm, release) == "ami-123"
    parameter = ssm.get_parameter.call_args.kwargs["Name"]
    assert f"/{release}/" in parameter
    assert f"/{volume_type}/" in parameter


def test_discover_ami_rejects_unsupported_release():
    with pytest.raises(ValueError, match="Unsupported"):
        aws.discover_ubuntu_ami(MagicMock(), "20.04")


def test_discover_ami_rejects_invalid_response():
    ssm = MagicMock()
    ssm.get_parameter.return_value = {"Parameter": {"Value": "not-an-ami"}}
    with pytest.raises(ValueError, match="invalid"):
        aws.discover_ubuntu_ami(ssm, "22.04")


def encoded_console(body: str) -> str:
    return base64.b64encode(body.encode()).decode()


CONSOLE_OUTPUT = """<14>Dec 17 00:36:49 cloud-init: -----BEGIN SSH HOST KEY FINGERPRINTS-----
<14>Dec 17 00:36:49 cloud-init: 256 SHA256:l4UB/neBad9tvkgJf1QZWxheQmR59WgrgzEimCG6kZY root@ubuntu (ECDSA)
<14>Dec 17 00:36:49 cloud-init: 256 SHA256:kpEa+rw/Uq3zxaYZN8KT501iBtJOIdHG52dFi66EEfQ root@ubuntu (ED25519)
<14>Dec 17 00:36:49 cloud-init: 3072 SHA256:L8l6pepcA7iqW/jBecQjVZClUrKY+o2cHLI0iHerbVc root@ubuntu (RSA)
<14>Dec 17 00:36:49 cloud-init: -----END SSH HOST KEY FINGERPRINTS-----
"""
EXPECTED_FINGERPRINTS = {
    "SHA256:l4UB/neBad9tvkgJf1QZWxheQmR59WgrgzEimCG6kZY",
    "SHA256:kpEa+rw/Uq3zxaYZN8KT501iBtJOIdHG52dFi66EEfQ",
    "SHA256:L8l6pepcA7iqW/jBecQjVZClUrKY+o2cHLI0iHerbVc",
}


def test_console_fingerprints_accept_botocore_plaintext():
    ec2 = MagicMock()
    progress = MagicMock()
    ec2.get_console_output.return_value = {"Output": CONSOLE_OUTPUT}
    fingerprints = aws.get_ssh_host_fingerprints(
        ec2, "i-1", timeout=10, interval=0, progress=progress
    )
    assert fingerprints == EXPECTED_FINGERPRINTS
    ec2.get_console_output.assert_called_once_with(InstanceId="i-1", Latest=True)
    assert "Found 3" in progress.call_args.args[0]


def test_console_fingerprints_fall_back_to_buffered_plaintext():
    ec2 = MagicMock()
    ec2.get_console_output.side_effect = [
        {"Output": ""},
        {"Output": CONSOLE_OUTPUT},
    ]
    fingerprints = aws.get_ssh_host_fingerprints(ec2, "i-1", timeout=10)
    assert fingerprints == EXPECTED_FINGERPRINTS
    assert ec2.get_console_output.call_args_list == [
        call(InstanceId="i-1", Latest=True),
        call(InstanceId="i-1", Latest=False),
    ]


def test_console_fingerprints_still_accept_base64_output():
    ec2 = MagicMock()
    ec2.get_console_output.return_value = {"Output": encoded_console(CONSOLE_OUTPUT)}
    assert aws.get_ssh_host_fingerprints(ec2, "i-1", timeout=10) == EXPECTED_FINGERPRINTS


def test_console_fingerprints_fail_after_bounded_timeout():
    ec2 = MagicMock()
    ec2.get_console_output.return_value = {"Output": "booting"}
    with patch("ubuntu_validator.aws.time.monotonic", side_effect=[0, 0, 0.5, 1.1]), patch(
        "ubuntu_validator.aws.time.sleep"
    ):
        with pytest.raises(TimeoutError, match="not found"):
            aws.get_ssh_host_fingerprints(ec2, "i-1", timeout=1)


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

