import pulumi
import pulumi_aws as aws

from . import compute
from . import config
from . import loadbalancer
from . import network
from . import security

_service_kwargs = {
    "name": f"{config.instance_name}-service",
    "cluster": compute.cluster.id,
    "task_definition": compute.task_definition.arn,
    "desired_count": config.desired_count,
    "launch_type": "FARGATE",
    "enable_execute_command": True,
    "health_check_grace_period_seconds": config.health_check_grace_seconds,
    "deployment_circuit_breaker": {"enable": True, "rollback": True},
    "network_configuration": {
        "subnets": network.subnet_ids,
        "security_groups": [security.ecs_security_group.id],
        "assign_public_ip": True,
    },
}

if config.enable_ingress:
    _service_kwargs["load_balancers"] = [{
        "target_group_arn": loadbalancer.target_group.arn,
        "container_name": f"{config.instance_name}-service",
        "container_port": 8000,
    }]
    _service_opts = pulumi.ResourceOptions(depends_on=[loadbalancer.https_listener])
else:
    _service_opts = pulumi.ResourceOptions()

service = aws.ecs.Service(
    "openhands-service",
    opts=_service_opts,
    **_service_kwargs,
)
