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
    name=f"/ecs/{config.instance_name}",
    retention_in_days=config.log_retention_days,
    tags={"Name": f"{config.instance_name}-log-group"},
)

cluster = aws.ecs.Cluster(
    "openhands-cluster", name=config.instance_name, tags={"Name": f"{config.instance_name}-cluster"}
)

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
    name=f"{config.instance_name}-ecs-execution",
    assume_role_policy=_ecs_tasks_assume_role_policy,
    tags={"Name": f"{config.instance_name}-ecs-execution-role"},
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
    name=f"{config.instance_name}-ecs-task",
    assume_role_policy=_ecs_tasks_assume_role_policy,
    tags={"Name": f"{config.instance_name}-ecs-task-role"},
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

    environment = [
        # AUTOMATION_WORKSPACE_BASE stays on the EFS mount by default: unlike
        # Azure's AzureFile (SMB/CIFS, where a prior deployment hit a uv-venv
        # symlink failure), EFS is NFS-backed and supports symlinks -- see
        # CLAUDE.md for the verification note. config.automation_workspace_base
        # overrides this per-instance for cases where EFS's NFS small-file
        # write latency (not a symlink failure, just slow) matters more than
        # cross-run cache persistence -- see config.py's comment.
        {"name": "AUTOMATION_DB_SSL_MODE", "value": "require"},
        {"name": "AUTOMATION_RUN_MIGRATIONS_ON_STARTUP", "value": "true"},
        # Back to 4 (from 2), paired with doubling task_cpu/task_memory
        # to 8192/16384 (8 vCPU/16GB) in the same change. Previously, 4
        # concurrent sbt/JVM builds pegged this task at 90-99% CPU even
        # at 4 vCPU/8GB, causing a growing automation run queue (runs
        # sitting PENDING 25-30+ minutes) and, as a direct consequence,
        # confusing stale-context duplicate-merge commits in scala3-aoc.
        # Dropping to 2 (without more CPU) fixed that, but even at 2
        # this task was still regularly hitting 98-99% CPU -- so simply
        # raising concurrency back to 4 without more headroom would
        # reproduce the original backlog, just faster. oh-aoc-solver-
        # scala's git-branch claim protocol stays correct at any
        # concurrency level either way; this is a pure throughput/cost
        # tradeoff. Automation cadence was separately slowed to */15 to
        # match realistic run durations regardless of this value.
        {
            "name": "AUTOMATION_MAX_CONCURRENT_RUNS",
            "value": str(config.automation_max_concurrent_runs),
        },
    ]
    if config.automation_workspace_base:
        environment.append({"name": "AUTOMATION_WORKSPACE_BASE", "value": config.automation_workspace_base})

    # Opens CORS for the separate, static frontend (the `webui` stack's S3 +
    # CloudFront origin) now that this instance's backend is split from the
    # frontend bundle it used to serve inline -- see config.py's comment.
    # The two env vars use two different formats, not interchangeable:
    # OH_ALLOW_CORS_ORIGINS is parsed by the agent-server SDK's EnvParser as
    # a JSON array (a bare origin string here crashes agent-server on boot
    # with a JSONDecodeError -- confirmed in practice); AUTOMATION_CORS_ORIGINS
    # is a comma-separated string (see scripts/dev-with-automation.mjs's
    # buildAutomationCorsOrigins in the openhands repo).
    if config.frontend_origin:
        environment.append({
            "name": "OH_ALLOW_CORS_ORIGINS",
            "value": json.dumps([config.frontend_origin]),
        })
        environment.append({"name": "AUTOMATION_CORS_ORIGINS", "value": config.frontend_origin})

    return json.dumps([{
        "name": f"{config.instance_name}-service",
        "image": image_uri,
        "essential": True,
        "portMappings": [{"containerPort": 8000, "protocol": "tcp"}],
        "environment": environment,
        "secrets": container_secrets,
        "mountPoints": [{"sourceVolume": "openhands-data", "containerPath": "/home/openhands/.openhands", "readOnly": False}],
        "healthCheck": {
            # Checks both proxied services, not just the static/proxy process
            # on 8000: that process stays up (and /health keeps returning ok)
            # even after the automation server behind it (port 18001) has
            # been OOM-killed, which otherwise leaves ECS reporting the task
            # HEALTHY forever while every automation call 502s. Confirmed via
            # the watchdog instance getting stuck exactly this way -- only a
            # manual `aws ecs stop-task` recovered it, since ECS had no
            # signal that anything was wrong. /api/automation/health is
            # unauthenticated, same as /health.
            "command": [
                "CMD-SHELL",
                "curl -f http://localhost:8000/health && "
                "curl -f http://localhost:8000/api/automation/health || exit 1",
            ],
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
    family=f"{config.instance_name}-service",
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
    tags={"Name": f"{config.instance_name}-task"},
    opts=pulumi.ResourceOptions(depends_on=_secret_version_resources),
)
