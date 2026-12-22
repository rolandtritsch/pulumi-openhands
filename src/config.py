import pulumi

from .validation import derive_zone_name
from .validation import positive_int
from .validation import validate_cidrs
from .validation import validate_db_instance_class
from .validation import validate_hostname
from .validation import validate_instance_name
from .validation import validate_log_retention
from .validation import validate_task_size

cfg = pulumi.Config()

# Distinguishes physical AWS resource names (IAM roles, RDS identifier,
# Secrets Manager paths, ECS cluster/service/log-group names) between
# multiple deployments of this same Pulumi program under different stacks
# (e.g. "openhands" for the solver instance, "watchdog" for a second,
# independent one) -- without this, a second stack's `pulumi up` would
# collide on every one of those account/region-unique names.
instance_name = validate_instance_name(cfg.get("instance_name") or "openhands")

# Whether this instance gets a public ALB + ACM cert + DNS record at all.
# A watchdog-style instance with no human-facing UI need doesn't -- see
# security.py for how it's still reachable (directly on the task's own
# public IP, allowlisted) when this is False.
enable_ingress = cfg.get_bool("enable_ingress")
if enable_ingress is None:
    enable_ingress = True

if enable_ingress:
    hostname = validate_hostname(cfg.get("hostname") or "openhands.tritsch.org")
    zone_name = derive_zone_name(hostname)
else:
    hostname = None
    zone_name = None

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

# Optional override moving AUTOMATION_WORKSPACE_BASE off the EFS mount onto
# ephemeral container storage. Unset (None) for the solver instance, which
# deliberately keeps its automation workspace on EFS so each run reuses the
# previous run's sbt/coursier caches persisted there. The watchdog instance
# sets this instead: its runs are stateless pip installs with no cache to
# preserve, and EFS/NFS small-file write latency was observed to blow a
# 300s setup timeout where ephemeral storage does not -- see CLAUDE.md.
automation_workspace_base = cfg.get("automation_workspace_base")

# How many automation runs this instance's agent-server will execute at
# once. Defaults to 4 (the solver instance's long-standing value, sized for
# its 8 vCPU / 16GB task). A small instance like watchdog (1 vCPU / 2GB)
# needs this overridden lower -- 4 concurrent pip-install sandboxes starved
# each other on that task size, timing out most runs (confirmed live: 3 of
# watchdog's 4 checks sat at 85-91% historical failure rates, almost all
# "Installing dependencies"/"Configuring agent" timeouts, until a manually
# dispatched run was observed colliding with a cron-triggered run of the
# same automation at the same instant).
automation_max_concurrent_runs = positive_int(
    "automation_max_concurrent_runs", cfg.get_int("automation_max_concurrent_runs") or 4, 1
)

# Origin of the separate, static frontend (the `webui` Pulumi stack's S3 +
# CloudFront distribution, e.g. "https://openhands.tritsch.org") that talks
# to *this* backend instance cross-origin. Unset (None) by default -- a
# backend instance with no browser-based frontend pointed at it doesn't need
# CORS opened up at all. Set per-stack in each backend stack's
# Pulumi.<stack>.yaml once the frontend is split out; see src/compute.py for
# how it's threaded into the container's environment.
frontend_origin = cfg.get("frontend_origin")
