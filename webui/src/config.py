import pulumi

from .validation import derive_zone_name
from .validation import validate_hostname

cfg = pulumi.Config()

# Public hostname this CloudFront distribution answers for. This is the
# *shared* frontend hostname (e.g. "openhands.tritsch.org") -- distinct from
# the backend stacks' own hostnames (e.g.
# "oh-aoc-solver-scala.openhands.tritsch.org",
# "oh-watchdog.openhands.tritsch.org"), which live in the sibling
# pulumi-openhands backend stacks, not here.
hostname = validate_hostname(cfg.get("hostname") or "openhands.tritsch.org")
zone_name = derive_zone_name(hostname)

# CloudFront price class controls which edge-location tiers serve this
# distribution. PriceClass_100 (US/Canada/Europe only) is the cheapest tier
# and is plenty for this UI's expected traffic; widen it later if latency
# from other regions becomes a real complaint.
price_class = cfg.get("price_class") or "PriceClass_100"
