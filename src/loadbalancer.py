import pulumi_aws as aws

from . import config
from . import network
from . import security

_zone = aws.route53.get_zone(name=config.zone_name)

certificate = aws.acm.Certificate(
    "openhands-cert",
    domain_name=config.hostname,
    validation_method="DNS",
    tags={"Name": "openhands-cert"},
)

_validation_record = aws.route53.Record(
    "openhands-cert-validation",
    zone_id=_zone.zone_id,
    name=certificate.domain_validation_options[0].resource_record_name,
    type=certificate.domain_validation_options[0].resource_record_type,
    records=[certificate.domain_validation_options[0].resource_record_value],
    ttl=300,
)

certificate_validation = aws.acm.CertificateValidation(
    "openhands-cert-validation-wait",
    certificate_arn=certificate.arn,
    validation_record_fqdns=[_validation_record.fqdn],
)

load_balancer = aws.lb.LoadBalancer(
    "openhands-alb",
    name="openhands-alb",
    load_balancer_type="application",
    security_groups=[security.alb_security_group.id],
    subnets=network.subnet_ids,
    tags={"Name": "openhands-alb"},
)

target_group = aws.lb.TargetGroup(
    "openhands-tg",
    name="openhands-tg",
    port=8000,
    protocol="HTTP",
    vpc_id=network.vpc.id,
    target_type="ip",
    health_check={
        "path": "/health",
        "interval": 30,
        "healthy_threshold": 2,
        "unhealthy_threshold": 3,
    },
    tags={"Name": "openhands-tg"},
)

https_listener = aws.lb.Listener(
    "openhands-https-listener",
    load_balancer_arn=load_balancer.arn,
    port=443,
    protocol="HTTPS",
    certificate_arn=certificate_validation.certificate_arn,
    default_actions=[{"type": "forward", "target_group_arn": target_group.arn}],
)

http_listener = aws.lb.Listener(
    "openhands-http-listener",
    load_balancer_arn=load_balancer.arn,
    port=80,
    protocol="HTTP",
    default_actions=[{
        "type": "redirect",
        "redirect": {"protocol": "HTTPS", "port": "443", "status_code": "HTTP_301"},
    }],
)
