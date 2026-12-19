import pulumi

from .validation import derive_zone_name
from .validation import positive_int
from .validation import validate_cidrs
from .validation import validate_db_instance_class
from .validation import validate_hostname
from .validation import validate_log_retention
from .validation import validate_task_size

cfg = pulumi.Config()

hostname = validate_hostname(cfg.get("hostname") or "openhands.tritsch.org")
zone_name = derive_zone_name(hostname)

image_repository = cfg.get("image_repository") or "ghcr.io/rolandtritsch/openhands"
image_tag = cfg.require("image_tag")

task_cpu, task_memory = validate_task_size(
    cfg.get("task_cpu") or "2048",
    cfg.get("task_memory") or "4096",
)

db_instance_class = validate_db_instance_class(cfg.get("db_instance_class") or "db.t4g.micro")
db_allocated_storage = positive_int(
    "db_allocated_storage", cfg.get_int("db_allocated_storage") or 20, 20
)

log_retention_days = validate_log_retention(cfg.get_int("log_retention_days") or 30)

desired_count = positive_int("desired_count", cfg.get_int("desired_count") or 1, 0)

_configured_grace = cfg.get_int("health_check_grace_seconds")
health_check_grace_seconds = positive_int(
    "health_check_grace_seconds", 300 if _configured_grace is None else _configured_grace, 0
)

# Fails closed: an empty or missing allowlist raises during `pulumi preview`
# rather than silently deploying wide open. OpenHands has no built-in auth,
# so the security-group CIDR allowlist is the only access control.
allowed_cidrs = validate_cidrs(cfg.require_object("allowed_cidrs"))

allow_data_replacement = cfg.get_bool("allow_data_replacement") or False
