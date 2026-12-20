import pulumi_aws as aws

from . import config
from . import network

_egress_all = [{"protocol": "-1", "from_port": 0, "to_port": 0, "cidr_blocks": ["0.0.0.0/0"]}]

# OpenHands has no built-in authentication, so unlike pulumi-paperclip access
# is restricted purely by security-group CIDR allowlist rather than
# 0.0.0.0/0 -- either on the ALB (config.enable_ingress=True) or, when there's
# no ALB, directly on the ECS task's own public IP (this VPC has no NAT
# gateway, so a Fargate task in a public subnet needs a public IP for any
# internet egress at all, which also means its port is directly reachable
# unless a security group blocks it).
if config.enable_ingress:
    alb_security_group = aws.ec2.SecurityGroup(
        f"{config.instance_name}-alb-sg",
        vpc_id=network.vpc.id,
        ingress=[
            {"protocol": "tcp", "from_port": 80, "to_port": 80, "cidr_blocks": config.allowed_cidrs},
            {"protocol": "tcp", "from_port": 443, "to_port": 443, "cidr_blocks": config.allowed_cidrs},
        ],
        egress=_egress_all,
        tags={"Name": f"{config.instance_name}-alb-sg"},
    )
    ecs_security_group = aws.ec2.SecurityGroup(
        f"{config.instance_name}-ecs-sg",
        vpc_id=network.vpc.id,
        ingress=[
            {"protocol": "tcp", "from_port": 8000, "to_port": 8000, "security_groups": [alb_security_group.id]},
        ],
        egress=_egress_all,
        tags={"Name": f"{config.instance_name}-ecs-sg"},
    )
else:
    alb_security_group = None
    ecs_security_group = aws.ec2.SecurityGroup(
        f"{config.instance_name}-ecs-sg",
        vpc_id=network.vpc.id,
        ingress=[
            {"protocol": "tcp", "from_port": 8000, "to_port": 8000, "cidr_blocks": config.allowed_cidrs},
        ],
        egress=_egress_all,
        tags={"Name": f"{config.instance_name}-ecs-sg"},
    )

rds_security_group = aws.ec2.SecurityGroup(
    f"{config.instance_name}-rds-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 5432, "to_port": 5432, "security_groups": [ecs_security_group.id]},
    ],
    egress=_egress_all,
    tags={"Name": f"{config.instance_name}-rds-sg"},
)

efs_security_group = aws.ec2.SecurityGroup(
    f"{config.instance_name}-efs-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 2049, "to_port": 2049, "security_groups": [ecs_security_group.id]},
    ],
    egress=_egress_all,
    tags={"Name": f"{config.instance_name}-efs-sg"},
)
