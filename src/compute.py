import json

import pulumi
import pulumi_aws as aws

from . import config
from . import secrets
from . import storage

_region = aws.get_region()

image_uri = f"{config.image_repository}:{config.image_tag}"

log_group = aws.cloudwatch.LogGroup(
    "openhands-log-group",
    name="/ecs/openhands",
    retention_in_days=config.log_retention_days,
    tags={"Name": "openhands-log-group"},
)

cluster = aws.ecs.Cluster("openhands-cluster", name="openhands", tags={"Name": "openhands-cluster"})

_ecs_tasks_assume_role_policy = json.dumps({
    "Version": "2012-10-17",
    "Statement": [{
        "Effect": "Allow",
        "Principal": {"Service": "ecs-tasks.amazonaws.com"},
        "Action": "sts:AssumeRole",
    }],
})

execution_role = aws.iam.Role(
    "openhands-ecs-execution-role",
    name="openhands-ecs-execution",
    assume_role_policy=_ecs_tasks_assume_role_policy,
    tags={"Name": "openhands-ecs-execution-role"},
)

execution_role_policy_attachment = aws.iam.RolePolicyAttachment(
    "openhands-ecs-execution-role-policy",
    role=execution_role.name,
    policy_arn="arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy",
)

_managed_secret_arns = [
    secrets.database_url_secret.arn,
    secrets.local_backend_api_key_secret.arn,
]

execution_role_secrets_policy = aws.iam.RolePolicy(
    "openhands-ecs-execution-secrets-policy",
    role=execution_role.id,
    policy=pulumi.Output.all(*_managed_secret_arns).apply(lambda arns: json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Action": ["secretsmanager:GetSecretValue"],
            "Resource": arns,
        }],
    })),
)

task_role = aws.iam.Role(
    "openhands-ecs-task-role",
    name="openhands-ecs-task",
    assume_role_policy=_ecs_tasks_assume_role_policy,
    tags={"Name": "openhands-ecs-task-role"},
)

# Required for `aws ecs execute-command` (ECS Exec) — Fargate has no SSH/host
# access, so this is the only way to run one-off diagnostics inside the task.
task_role_exec_policy = aws.iam.RolePolicy(
    "openhands-ecs-task-exec-policy",
    role=task_role.id,
    policy=json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Action": [
                "ssmmessages:CreateControlChannel",
                "ssmmessages:CreateDataChannel",
                "ssmmessages:OpenControlChannel",
                "ssmmessages:OpenDataChannel",
            ],
            "Resource": "*",
        }],
    }),
)

# Required because the EFS volume's authorization_config sets iam=ENABLED
# (needed to use the access point in src/storage.py).
task_role_efs_policy = aws.iam.RolePolicy(
    "openhands-ecs-task-efs-policy",
    role=task_role.id,
    policy=pulumi.Output.all(storage.filesystem.arn, storage.access_point.arn).apply(
        lambda args: json.dumps({
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Action": ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"],
                "Resource": args[0],
                "Condition": {"StringEquals": {"elasticfilesystem:AccessPointArn": args[1]}},
            }],
        })
    ),
)


def _render_container_definitions(args: dict) -> str:
    container_secrets = [
        {"name": "AUTOMATION_DB_URL", "valueFrom": args["database_url_arn"]},
        {"name": "LOCAL_BACKEND_API_KEY", "valueFrom": args["local_backend_api_key_arn"]},
    ]

    return json.dumps([{
        "name": "openhands-service",
        "image": image_uri,
        "essential": True,
        "portMappings": [{"containerPort": 8000, "protocol": "tcp"}],
        "environment": [
            # AUTOMATION_WORKSPACE_BASE stays on the EFS mount: unlike Azure's
            # AzureFile (SMB/CIFS, where a prior deployment hit a uv-venv
            # symlink failure), EFS is NFS-backed and supports symlinks — see
            # CLAUDE.md for the verification note.
            {"name": "AUTOMATION_DB_SSL_MODE", "value": "require"},
            {"name": "AUTOMATION_RUN_MIGRATIONS_ON_STARTUP", "value": "true"},
            # Dropped from 4 to 2 after observing this task (even at 4
            # vCPU/8GB) sustain 90-99% CPU with 4 concurrent sbt/JVM builds,
            # causing a growing automation run queue (runs sitting PENDING
            # for 25-30+ minutes before even starting) and, as a direct
            # consequence, confusing stale-context duplicate-merge commits
            # in scala3-aoc (oh-aoc-solver-scala's claim protocol tolerates
            # these safely, but they're still noise worth avoiding). 2
            # matches what this task size can actually sustain without
            # queueing; oh-aoc-solver-scala's git-branch claim protocol
            # still coordinates correctly at any concurrency level, so this
            # is a pure throughput/cost tradeoff, not a correctness one.
            {"name": "AUTOMATION_MAX_CONCURRENT_RUNS", "value": "2"},
        ],
        "secrets": container_secrets,
        "mountPoints": [{"sourceVolume": "openhands-data", "containerPath": "/home/openhands/.openhands", "readOnly": False}],
        "healthCheck": {
            "command": ["CMD-SHELL", "curl -f http://localhost:8000/health || exit 1"],
            "interval": 30,
            "timeout": 5,
            "retries": 3,
            "startPeriod": 60,
        },
        "logConfiguration": {
            "logDriver": "awslogs",
            "options": {
                "awslogs-group": args["log_group_name"],
                "awslogs-region": _region.name,
                "awslogs-stream-prefix": "server",
            },
        },
    }])


_container_definition_inputs = {
    "log_group_name": log_group.name,
    "database_url_arn": secrets.database_url_secret.arn,
    "local_backend_api_key_arn": secrets.local_backend_api_key_secret.arn,
}

container_definitions = pulumi.Output.all(**_container_definition_inputs).apply(_render_container_definitions)

# See pulumi-paperclip/src/compute.py for why this explicit depends_on is
# needed: Pulumi's Output dependency tracking on the "secrets" block doesn't
# force the ECS service to wait for the SecretVersion (not just the empty
# Secret) to exist, so the task can start before AUTOMATION_DB_URL is
# actually readable.
_secret_version_resources = [
    secrets.database_url_secret_version,
    secrets.local_backend_api_key_secret_version,
]

task_definition = aws.ecs.TaskDefinition(
    "openhands-task",
    family="openhands-service",
    network_mode="awsvpc",
    requires_compatibilities=["FARGATE"],
    cpu=config.task_cpu,
    memory=config.task_memory,
    execution_role_arn=execution_role.arn,
    task_role_arn=task_role.arn,
    container_definitions=container_definitions,
    volumes=[{
        "name": "openhands-data",
        "efs_volume_configuration": {
            "file_system_id": storage.filesystem.id,
            "transit_encryption": "ENABLED",
            "authorization_config": {
                "access_point_id": storage.access_point.id,
                "iam": "ENABLED",
            },
        },
    }],
    tags={"Name": "openhands-task"},
    opts=pulumi.ResourceOptions(depends_on=_secret_version_resources),
)
