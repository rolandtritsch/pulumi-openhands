import json

import pulumi
import pulumi_aws as aws

from . import config
from . import providers
from . import storage

# Read-only lookup against the zone pulumi-aws already owns (tritsch.org),
# same pattern as pulumi-openhands's src/loadbalancer.py/dns.py: this stack
# only ever adds its own record/validation entries, never the zone's
# lifecycle.
_zone = aws.route53.get_zone(name=config.zone_name)

# Must be issued via the us-east-1 provider -- CloudFront requires this
# regardless of the stack's own aws:region config. See providers.py.
certificate = aws.acm.Certificate(
    "webui-cert",
    domain_name=config.hostname,
    validation_method="DNS",
    tags={"Name": f"{config.hostname}-webui-cert"},
    opts=pulumi.ResourceOptions(provider=providers.us_east_1),
)

_validation_record = aws.route53.Record(
    "webui-cert-validation",
    zone_id=_zone.zone_id,
    name=certificate.domain_validation_options[0].resource_record_name,
    type=certificate.domain_validation_options[0].resource_record_type,
    records=[certificate.domain_validation_options[0].resource_record_value],
    ttl=300,
)

certificate_validation = aws.acm.CertificateValidation(
    "webui-cert-validation-wait",
    certificate_arn=certificate.arn,
    validation_record_fqdns=[_validation_record.fqdn],
    opts=pulumi.ResourceOptions(provider=providers.us_east_1),
)

# Origin Access Control: CloudFront signs requests to S3 with SigV4 instead
# of the bucket being public or using the older, deprecated Origin Access
# Identity. Paired with the bucket policy below, which is the only grant of
# access to the bucket at all.
origin_access_control = aws.cloudfront.OriginAccessControl(
    "webui-oac",
    origin_access_control_origin_type="s3",
    signing_behavior="always",
    signing_protocol="sigv4",
)

_origin_id = "webui-s3-origin"

# AWS managed "CachingOptimized" cache policy -- a fixed, documented AWS
# constant ID (same in every account), not something this stack creates.
# See https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-cache-policies.html
_CACHING_OPTIMIZED_POLICY_ID = "658327ea-f89d-4fab-a63d-7e88639e58f6"

distribution = aws.cloudfront.Distribution(
    "webui-distribution",
    enabled=True,
    is_ipv6_enabled=True,
    default_root_object="index.html",
    aliases=[config.hostname],
    price_class=config.price_class,
    origins=[{
        "origin_id": _origin_id,
        "domain_name": storage.bucket.bucket_regional_domain_name,
        "origin_access_control_id": origin_access_control.id,
    }],
    default_cache_behavior={
        "target_origin_id": _origin_id,
        "viewer_protocol_policy": "redirect-to-https",
        "allowed_methods": ["GET", "HEAD"],
        "cached_methods": ["GET", "HEAD"],
        "cache_policy_id": _CACHING_OPTIMIZED_POLICY_ID,
        "compress": True,
    },
    # SPA fallback: a client-side route like /conversations/123 has no
    # matching S3 object, so S3 (behind OAC) returns 403 -- CloudFront
    # rewrites both 403 and 404 to /index.html with a real 200 so the SPA's
    # own router can take over.
    custom_error_responses=[
        {"error_code": 403, "response_code": 200, "response_page_path": "/index.html"},
        {"error_code": 404, "response_code": 200, "response_page_path": "/index.html"},
    ],
    restrictions={"geo_restriction": {"restriction_type": "none"}},
    viewer_certificate={
        "acm_certificate_arn": certificate_validation.certificate_arn,
        "ssl_support_method": "sni-only",
        "minimum_protocol_version": "TLSv1.2_2021",
    },
    tags={"Name": f"{config.hostname}-webui-distribution"},
)

_bucket_policy_document = pulumi.Output.all(storage.bucket.arn, distribution.arn).apply(
    lambda args: json.dumps({
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "cloudfront.amazonaws.com"},
            "Action": "s3:GetObject",
            "Resource": f"{args[0]}/*",
            "Condition": {"StringEquals": {"AWS:SourceArn": args[1]}},
        }],
    })
)

bucket_policy = aws.s3.BucketPolicy(
    "webui-bucket-policy",
    bucket=storage.bucket.id,
    policy=_bucket_policy_document,
)
