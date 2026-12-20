import pulumi_aws as aws

from . import config
from . import network
from . import security

# No ALB/ACM/DNS at all when config.enable_ingress is False -- a watchdog-
# style instance with no human-facing UI need doesn't get one; every name
# below is still None so downstream modules (service.py, dns.py) can check
# config.enable_ingress rather than guessing from these being absent.
if config.enable_ingress:
    _zone = aws.route53.get_zone(name=config.zone_name)

    certificate = aws.acm.Certificate(
        "openhands-cert",
        domain_name=config.hostname,
        validation_method="DNS",
        tags={"Name": f"{config.instance_name}-cert"},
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
        name=f"{config.instance_name}-alb",
        load_balancer_type="application",
        security_groups=[security.alb_security_group.id],
        subnets=network.subnet_ids,
        tags={"Name": f"{config.instance_name}-alb"},
    )

    target_group = aws.lb.TargetGroup(
        "openhands-tg",
        name=f"{config.instance_name}-tg",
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
        tags={"Name": f"{config.instance_name}-tg"},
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
else:
    certificate = None
    load_balancer = None
    target_group = None
    https_listener = None
    http_listener = None
