import re

# Duplicated from the parent pulumi-openhands project's src/validation.py
# rather than imported: this stack is deliberately a separate Pulumi project
# (its own Pulumi.yaml/main, no ECS/RDS/EFS/Secrets Manager) so it can be
# applied, previewed, and reasoned about independently of the backend
# stacks' machinery. Keep these two in sync if the hostname rules ever
# change -- they're small and unlikely to drift.
_HOSTNAME_PATTERN = re.compile(
    r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$"
)


def validate_hostname(value: str) -> str:
    if not _HOSTNAME_PATTERN.match(value):
        raise ValueError(f"hostname {value!r} is not a valid DNS hostname")
    return value


def derive_zone_name(hostname: str) -> str:
    labels = hostname.split(".")
    if len(labels) < 3:
        raise ValueError(f"hostname {hostname!r} must be a subdomain of a registered domain")
    return ".".join(labels[-2:])
