import pulumi
import pulumi_aws as aws

from . import config
from . import network
from . import security

filesystem = aws.efs.FileSystem(
    "openhands-efs",
    encrypted=True,
    tags={"Name": "openhands-efs"},
    opts=pulumi.ResourceOptions(protect=not config.allow_data_replacement),
)

mount_targets = [
    aws.efs.MountTarget(
        f"openhands-efs-mount-{i}",
        file_system_id=filesystem.id,
        subnet_id=subnet_id,
        security_groups=[security.efs_security_group.id],
    )
    for i, subnet_id in enumerate(network.subnet_ids)
]
