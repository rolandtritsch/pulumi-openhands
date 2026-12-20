import pulumi
import pulumi_aws as aws
import pulumi_random as random

from . import config
from . import network
from . import security

master_password = random.RandomPassword(
    "openhands-db-password",
    length=32,
    special=False,
)

subnet_group = aws.rds.SubnetGroup(
    "openhands-db-subnet-group",
    subnet_ids=network.subnet_ids,
    tags={"Name": "openhands-db-subnet-group"},
)

instance = aws.rds.Instance(
    "openhands-db",
    identifier=f"{config.instance_name}-db",
    engine="postgres",
    engine_version="17",
    instance_class=config.db_instance_class,
    allocated_storage=config.db_allocated_storage,
    storage_type="gp3",
    db_name="openhands_automation",
    username="openhands",
    password=master_password.result,
    db_subnet_group_name=subnet_group.name,
    vpc_security_group_ids=[security.rds_security_group.id],
    publicly_accessible=False,
    backup_retention_period=7,
    multi_az=False,
    skip_final_snapshot=False,
    final_snapshot_identifier=f"{config.instance_name}-db-final",
    tags={"Name": f"{config.instance_name}-db"},
    opts=pulumi.ResourceOptions(protect=not config.allow_data_replacement),
)

# asyncpg scheme, matching what openhands-automation expects for
# AUTOMATION_DB_URL (see docker/entrypoint.sh's sqlite+aiosqlite fallback —
# the Postgres equivalent is postgresql+asyncpg). SSL is requested via the
# separate AUTOMATION_DB_SSL_MODE env var (src/compute.py), not a URL param.
database_url = pulumi.Output.all(instance.endpoint, master_password.result).apply(
    lambda args: f"postgresql+asyncpg://openhands:{args[1]}@{args[0]}/openhands_automation"
)
