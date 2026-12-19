import pulumi_aws as aws

from . import config
from . import network

_egress_all = [{"protocol": "-1", "from_port": 0, "to_port": 0, "cidr_blocks": ["0.0.0.0/0"]}]

# OpenHands has no built-in authentication, so unlike pulumi-paperclip the
# ALB only accepts traffic from the configured IP allowlist rather than
# 0.0.0.0/0.
alb_security_group = aws.ec2.SecurityGroup(
    "openhands-alb-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 80, "to_port": 80, "cidr_blocks": config.allowed_cidrs},
        {"protocol": "tcp", "from_port": 443, "to_port": 443, "cidr_blocks": config.allowed_cidrs},
    ],
    egress=_egress_all,
    tags={"Name": "openhands-alb-sg"},
)

ecs_security_group = aws.ec2.SecurityGroup(
    "openhands-ecs-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 8000, "to_port": 8000, "security_groups": [alb_security_group.id]},
    ],
    egress=_egress_all,
    tags={"Name": "openhands-ecs-sg"},
)

rds_security_group = aws.ec2.SecurityGroup(
    "openhands-rds-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 5432, "to_port": 5432, "security_groups": [ecs_security_group.id]},
    ],
    egress=_egress_all,
    tags={"Name": "openhands-rds-sg"},
)

efs_security_group = aws.ec2.SecurityGroup(
    "openhands-efs-sg",
    vpc_id=network.vpc.id,
    ingress=[
        {"protocol": "tcp", "from_port": 2049, "to_port": 2049, "security_groups": [ecs_security_group.id]},
    ],
    egress=_egress_all,
    tags={"Name": "openhands-efs-sg"},
)
