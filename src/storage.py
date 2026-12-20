import pulumi
import pulumi_aws as aws

from . import config
from . import network
from . import security

filesystem = aws.efs.FileSystem(
    "openhands-efs",
    encrypted=True,
    tags={"Name": f"{config.instance_name}-efs"},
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

# The container runs as non-root uid/gid 10001 ("openhands" user, per the
# Dockerfile) — a bare EFS root mount is owned by uid 0 and isn't writable.
# An access point with matching POSIX ownership fixes this, same fix the
# Azure deployment needed on its AzureFile mount.
access_point = aws.efs.AccessPoint(
    "openhands-efs-access-point",
    file_system_id=filesystem.id,
    posix_user={"uid": 10001, "gid": 10001},
    root_directory={
        "path": "/openhands",
        "creation_info": {"owner_uid": 10001, "owner_gid": 10001, "permissions": "0755"},
    },
    tags={"Name": f"{config.instance_name}-efs-access-point"},
)
