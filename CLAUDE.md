# Developer Guide

This guide describes repository structure and verification. See [README.md][]
for deployment and operator usage.

## Project structure

This repo holds **two separate Pulumi projects**: the root project (backend
stacks `openhands`/`watchdog`, ECS/RDS/EFS/ALB) and `webui/` (the `webui`
stack, S3/CloudFront/ACM/Route53 only — no ECS/RDS/EFS/Secrets Manager at
all, deliberately kept out of the root project's dependency graph below).

```text
pulumi-openhands/
├── Pulumi.yaml          # root Pulumi project metadata (backend stacks)
├── pyproject.toml       # root Python dependencies
├── openhands.py         # root entry point and stack outputs
├── Makefile             # operator and verification commands
├── scripts/
│   ├── configure-llm.sh  # replays the active-LLM-profile API call (not Pulumi-managed)
│   └── deploy-webui.sh    # builds + syncs the static frontend to the webui stack (not Pulumi-managed)
├── tests/                 # config validation tests (root project)
├── src/                    # root project modules (see below)
└── webui/                   # a SEPARATE Pulumi project
    ├── Pulumi.yaml            # its own project metadata
    ├── pyproject.toml          # its own Python dependencies, own .venv
    ├── webui.py                # its entry point and stack outputs
    └── src/
        ├── validation.py          # hostname/zone validation (duplicated from root — see below)
        ├── config.py               # hostname, price_class config
        ├── providers.py             # the us-east-1 provider CloudFront/ACM require
        ├── storage.py                # private S3 bucket (OAC-only access)
        ├── cdn.py                     # ACM cert (us-east-1), CloudFront distribution, bucket policy
        └── dns.py                     # Route53 alias record
```

Root project's `src/`:

```text
pulumi-openhands/src/
├── config.py         # Pulumi configuration
├── validation.py      # Pure configuration validation helpers
├── network.py         # Default VPC and public subnet lookup
├── security.py         # ALB / ECS / RDS / EFS security groups
├── storage.py           # EFS filesystem and mount targets
├── database.py           # RDS Postgres instance
├── secrets.py             # Secrets Manager entries
├── compute.py              # Log group, IAM roles, ECS cluster + task definition
├── loadbalancer.py          # ALB, ACM certificate (DNS-validated), listeners
├── dns.py                    # Route53 record for the public hostname
└── service.py                 # ECS service wiring task def + ALB + network
```

The root project's resource dependency graph is:

```text
validation → config
                ↓
           network → security
                ↓         ↓
           storage    database
                            ↓
                         secrets
                            ↓
                         compute → loadbalancer → dns
                            ↓
                         service
                            ↓
                      openhands.py
```

`webui/`'s is much shallower (no network/security/database/secrets/compute at
all):

```text
validation → config
                ↓
           storage    providers
                ↓         ↓
                 cdn
                  ↓
                 dns
                  ↓
               webui.py
```

Keep implementation files under 400 lines (per the user's global file-size
convention).

## Three stacks, three jobs

- **`webui`** (separate Pulumi project, `webui/`) — the shared, static
  frontend at `openhands.tritsch.org`. S3 (private, OAC-only) + CloudFront +
  ACM (always `us-east-1`, regardless of this stack's own `aws:region`) +
  Route53. No compute, no database, no Secrets Manager — if a change needs
  any of those, it almost certainly belongs in a backend stack instead.
- **`openhands`** (root project, default `instance_name`) — the AoC-solver
  backend, now at `oh-aoc-solver-scala.openhands.tritsch.org` (not
  `openhands.tritsch.org` — that hostname moved to the `webui` stack).
- **`watchdog`** (root project, `instance_name=watchdog`) — a second,
  independent backend instance, at `oh-watchdog.openhands.tritsch.org`. Now
  runs with `enable_ingress=true` (it used to run `false`, reached only on
  the task's bare public IP — see "History" below).

All three backend-facing hostnames (`openhands.tritsch.org` for `webui`,
`oh-aoc-solver-scala.openhands.tritsch.org` for `openhands`,
`oh-watchdog.openhands.tritsch.org` for `watchdog`) are independent subdomains
in the same `tritsch.org`/`openhands.tritsch.org` DNS tree — each stack only
ever touches its own `hostname` config value and its own Route53 record; none
of them look up or depend on another stack's DNS record.

## Making changes

Edit the layer that owns the behavior:

### Backend stacks (`openhands`, `watchdog`) — root project

- Networking (VPC/subnets): `src/network.py`
- Security group rules, including the IP allowlist: `src/security.py`
- Persistent instance storage (EFS): `src/storage.py`
- Database: `src/database.py`
- Secrets Manager entries: `src/secrets.py`
- IAM roles, ECS cluster, task definition (container env/secrets/health
  check, including the `OH_ALLOW_CORS_ORIGINS`/`AUTOMATION_CORS_ORIGINS`
  env vars driven by `config.frontend_origin`): `src/compute.py`
- ALB, ACM certificate, listeners: `src/loadbalancer.py`
- DNS: `src/dns.py`
- ECS service (desired count, load balancer attachment): `src/service.py`

### The `webui` stack — separate project in `webui/`

- Hostname/price class config: `webui/src/config.py`
- The S3 bucket (private, no website hosting, no public policy):
  `webui/src/storage.py`
- The us-east-1 provider CloudFront/ACM require: `webui/src/providers.py`
- ACM certificate, CloudFront distribution (including the SPA-fallback
  `custom_error_responses` and the bucket policy granting CloudFront's OAC
  read access): `webui/src/cdn.py`
- DNS: `webui/src/dns.py`
- Building and pushing the actual static files (not a Pulumi resource):
  `scripts/deploy-webui.sh`

Deployment settings belong in Pulumi config (`src/config.py` /
`webui/src/config.py` + `pulumi config set`), not environment-variable or
source-edit configuration.

The container's secrets list in `src/compute.py`
(`_render_container_definitions`) injects only `AUTOMATION_DB_URL` and
`LOCAL_BACKEND_API_KEY`. Both values are generated by Pulumi and stored in
AWS Secrets Manager. LLM provider credentials are never injected here —
OpenHands' Profile UI handles that post-deploy, same as the Azure deployment.

### Why `webui` is a separate Pulumi project, not a third stack of the root program

The root program (`openhands.py`) unconditionally wires up ECS/RDS/EFS/ALB
for every stack of that project — there is no branch that skips them. Giving
the static frontend its own `Pulumi.yaml`/`webui.py` (own `.venv`, own `uv
sync`) keeps it genuinely minimal: a `pulumi preview`/`up` on `webui` can
never touch compute/database/storage/secrets, and vice versa. The two
projects share no Pulumi state or `StackReference` — same decoupling
reasoning as the "DNS lookup, not a StackReference" section below, just
between projects instead of between stacks.

`webui/src/validation.py` duplicates (not imports) the two functions it
needs from the root project's `src/validation.py` (`validate_hostname`,
`derive_zone_name`) rather than depending on it across the project boundary.
Keep them in sync if the hostname rules ever change; they're small and
unlikely to drift.

### Why there's no app secrets vault

Unlike `pulumi-paperclip` (which layers its own encrypted-vault master key on
top of the two Secrets Manager entries), OpenHands has no equivalent
app-level secrets provider. The two Secrets Manager entries here are the
entire secret surface Pulumi itself manages — see the next section for the
one secret that's deliberately outside that surface. (`webui` has no Secrets
Manager entries at all — it has nothing to put in one.)

## LLM profile configuration is not Pulumi-managed

`openrouter_api_key` (`pulumi config set --secret`) and
`scripts/configure-llm.sh` exist because OpenHands has no env-var path for
pre-seeding an LLM profile — profiles live in its own Postgres-backed
settings (`/api/profiles`), not in the container's environment, so there is
no `compute.py` env var or Secrets Manager entry to add here. `pulumi up`
never touches the LLM profile; running `make configure-llm` is a separate,
manual step. It's idempotent (safe to re-run) and must be re-run after every
fresh deploy, after an EFS/RDS teardown + recreate (the profile lives in the
automation DB and/or `/home/openhands/.openhands`, both of which are wiped
by `database_generation`/`allow_data_replacement`-driven replacement), or
whenever the OpenRouter key rotates.

The script validates before saving (`POST .../validate` fires a real 1-token
completion), so a bad model ID or revoked key fails loudly instead of
silently saving a broken profile. If OpenRouter renames/retires
`deepseek/deepseek-v4-flash`, re-check the live catalog
(`curl https://openrouter.ai/api/v1/models`) rather than guessing an alias —
the `~`-prefixed `-latest` aliases shown there are not valid model IDs for
API calls, only doc/UI labels.

## Access control: IP allowlist, not OIDC

OpenHands ships with no built-in login. On the Azure deployment
(`OS.Infrastructure`, `~/Development/Work/transit9`) this was solved with
Container Apps' native "Easy Auth". ECS/Fargate has no direct equivalent.
ALB does support an `authenticate-oidc` listener action, but this stack
deliberately doesn't use it — access is restricted purely by security-group
CIDR allowlist (`config.allowed_cidrs`, required, fails closed if empty).
If you need per-user auth later, revisit `src/loadbalancer.py`'s listener
actions. This does not apply to `webui`: it's public static assets behind
CloudFront, no IP allowlist, same threat model as any public website — the
backends it talks to (not the frontend bundle) are where access actually
needs to be gated.

## Multiple instances from one program

`config.instance_name` (default `openhands`) and `config.enable_ingress`
(default `true`) let a second Pulumi stack deploy a fully independent
OpenHands instance without colliding with the first on any account/region-
unique AWS name (IAM roles, RDS identifier, Secrets Manager paths, ECS
cluster/service/log-group names — see `src/validation.py`'s
`validate_instance_name` and every module that threads `config.instance_name`
into a physical `name=`/`identifier=`/`family=` kwarg). `enable_ingress=false`
skips `src/loadbalancer.py`/`src/dns.py` entirely (both export `None` for
their resources in that case — check `config.enable_ingress`, not for `None`,
before touching them) and `src/security.py` instead opens the ECS task's own
port 8000 directly to `config.allowed_cidrs`, since this VPC has no NAT
gateway and a Fargate task in a public subnet needs a public IP (hence a
directly-reachable port) for any internet egress at all. See README.md's
"Deploying a second, independent instance" for the concrete `pulumi stack
init` + config sequence. **Always confirm `pulumi preview` shows zero diff
against the original `openhands` stack after touching any of these modules**
— `instance_name`/`enable_ingress` defaulting is what keeps the original
stack's physical names byte-identical to before this existed.

### Audited: no single-ingress-stack assumption anywhere in this codebase

Moving `watchdog` to `enable_ingress=true` alongside `openhands` (two
ingress-enabled backend stacks simultaneously, for the first time) was
checked against every module for a hardcoded assumption that only one such
stack would ever exist, since nothing in this codebase had exercised that
combination before. None was found: every ALB/TG/SG/cert/DNS-record physical
name in `src/loadbalancer.py`, `src/security.py`, and `src/dns.py` is already
keyed by `config.instance_name` or `config.hostname` (not a fixed string), so
two simultaneous `enable_ingress=true` stacks get fully independent physical
resources with no name collisions. `pulumi preview` on `watchdog` with
`enable_ingress` flipped confirms this: it creates a new ALB/TG/cert/DNS
record set cleanly, with zero unexpected diff against the unrelated
`openhands` stack. The only genuinely hardcoded `openhands.tritsch.org`
string that existed before this change was `src/config.py`'s *default*
`hostname` value (and the corresponding `tests/test_validation.py` example) —
both are plain defaults/examples, not an assumption baked into resource
logic, and both are now overridden per-stack by each stack's
`Pulumi.<stack>.yaml`.

## Verifying changes

### Syntax and unit tests

```bash
make test
uv run python -m compileall -q openhands.py src tests webui
```

(`webui` is a separate Pulumi project with its own `uv sync`/`.venv`; there
is currently no dedicated unit test suite for it — it imports only
`pulumi`/`pulumi-aws` resources plus the two duplicated validation helpers
already covered by the root project's `tests/test_validation.py`.)

### Pulumi preview (no AWS changes)

```bash
pulumi stack select rolandtritsch/openhands/openhands
pulumi config set aws:region eu-west-1   # only needed once per checkout; Pulumi.<stack>.yaml is gitignored; must match pulumi-aws's region (default VPC lookup)
pulumi preview
```

For `webui`:

```bash
cd webui
pulumi stack select rolandtritsch/openhands-webui/webui
pulumi config set aws:region eu-west-1
pulumi preview
```

The root project's stacks always create two Secrets Manager secrets
(`<instance_name>/automation-db-url` and `<instance_name>/local-backend-api-key`)
and grant the ECS execution role read access to those ARNs. `webui` creates
no secrets at all.

### Gotcha: the `[build-system]` table in `pyproject.toml` is required

Pulumi's Python runtime (with `toolchain: uv`) invokes the venv's interpreter
directly rather than through `uv run`, so it does **not** add the project
root to `sys.path`. Without a `[build-system]` table, `uv sync` treats this
as a non-buildable project and never installs `src` into the venv, so `from
src import compute` fails with `ModuleNotFoundError` only when run through
`pulumi preview`/`pulumi up` — plain `uv run python openhands.py` will not
reproduce it, since `uv run` does add the project root. Keep `[build-system]`
in place so `uv sync` installs this project (and `src`) as an editable
package. This applies to `webui/pyproject.toml` too — it has its own
`[build-system]` table for the same reason.

### DNS lookup, not a StackReference

`src/loadbalancer.py` and `src/dns.py` (and `webui/src/cdn.py` and
`webui/src/dns.py`) each call `aws.route53.get_zone(name=config.zone_name)`
as a read-only data source against the zone `pulumi-aws` already owns
(`tritsch.org`), rather than a `pulumi.StackReference`. This keeps every
stack decoupled from every other: `pulumi-aws` never needs to export
anything, and each stack only ever adds its own record(s) into a zone it
doesn't manage the lifecycle of. Same reasoning as `pulumi-paperclip`'s
`dns.py`, and this stack's own RDS instance is deliberately **not** shared
with `pulumi-paperclip`'s RDS for the same decoupling reason.

### CloudFront + ACM: why `webui/src/providers.py` exists

CloudFront only ever accepts an ACM certificate issued in `us-east-1`,
regardless of which region the rest of a stack runs in. `webui/src/
providers.py` creates an explicit `aws.Provider("webui-us-east-1",
region="us-east-1")` and `webui/src/cdn.py` passes it via
`opts=pulumi.ResourceOptions(provider=providers.us_east_1)` on both the
`aws.acm.Certificate` and `aws.acm.CertificateValidation` resources — every
other resource in that stack (the S3 bucket, the CloudFront distribution
itself, the Route53 records) uses the stack's normal default provider
(`aws:region`, same `eu-west-1` as the backend stacks). Don't move those two
resources off that explicit provider even if the stack's own `aws:region`
config is ever changed to `us-east-1` — be explicit, don't rely on the
default happening to match.

### EFS access point: required for the uid 10001 container user

The container runs as non-root uid/gid 10001 (the "openhands" user, per the
Dockerfile). A bare EFS root mount is owned by uid 0 and isn't writable by
that user — confirmed in practice: the first deploy crash-looped with
`ERROR: Persistence directory is not writable: /home/openhands/.openhands`
/ `mktemp: ... Permission denied`, the same uid-mismatch class of failure
Azure's AzureFile mount needed `uid=1000,gid=1000`-equivalent options for.
`src/storage.py`'s `aws.efs.AccessPoint` sets POSIX ownership
(`posix_user`/`root_directory.creation_info`) to 10001:10001 and
`src/compute.py` references it via
`efs_volume_configuration.authorization_config` with `iam: "ENABLED"` —
which in turn requires the task role grant in `compute.py`
(`task_role_efs_policy`, `elasticfilesystem:ClientMount`/`ClientWrite`
scoped to that access point ARN). Don't revert to a bare `root_directory`
mount without re-adding one of these two fixes. (`webui` has no EFS at all —
irrelevant to that stack.)

### Verify: EFS and the automation workspace directory

`src/compute.py` mounts the EFS volume at `/home/openhands/.openhands` and
leaves `AUTOMATION_WORKSPACE_BASE` at its container default (under that same
mount). Azure's AzureFile mount (SMB/CIFS) reportedly broke `uv venv`'s
symlink step when workspaces lived on it; EFS is NFS-backed and supports
symlinks, so this constraint is not expected to apply — but this was not
re-verified against OpenHands' actual automation-run behavior. If automation
runs fail with symlink errors, move `AUTOMATION_WORKSPACE_BASE` off the EFS
mount (e.g. to ephemeral container storage) as Azure's deployment did.

## Dependencies

Managed via [uv][], per project:

```bash
uv add <package>           # root project
cd webui && uv add <package>  # webui project
```

[README.md]: README.md
[uv]: https://docs.astral.sh/uv/
