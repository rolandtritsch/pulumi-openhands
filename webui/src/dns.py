import pulumi_aws as aws

from . import cdn
from . import config

_zone = aws.route53.get_zone(name=config.zone_name)

# CloudFront's hosted-zone ID for alias records is a fixed, documented AWS
# constant -- the same value for every CloudFront distribution in every
# account, not account- or distribution-specific. See:
# https://docs.aws.amazon.com/general/latest/gr/cloudfront_region.html
_CLOUDFRONT_HOSTED_ZONE_ID = "Z2FDTNDATAQYW2"

record = aws.route53.Record(
    "webui-dns-record",
    zone_id=_zone.zone_id,
    name=config.hostname,
    type="A",
    aliases=[{
        "name": cdn.distribution.domain_name,
        "zone_id": _CLOUDFRONT_HOSTED_ZONE_ID,
        "evaluate_target_health": False,
    }],
)
