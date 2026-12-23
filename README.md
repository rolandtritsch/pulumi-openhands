# pulumi-openhands

Three [Pulumi][] stacks that together deploy [OpenHands][] (agent-canvas) to AWS:

- **`webui`** — the shared, static frontend at `openhands.tritsch.org`: [S3][] (private, origin-locked) behind a [CloudFront][] distribution with an [ACM][] certificate and a [Route 53][] alias record. No compute, no database — genuinely stateless static files.
- **`openhands`** — the AoC-solver backend, at `oh-aoc-solver-scala.openhands.tritsch.org`: [ECS Fargate][] (compute), [RDS][] Postgres 17 (automation database), [EFS][] (persistent instance storage), and an [ALB][] with its own ACM certificate for HTTPS.
- **`watchdog`** — a second, fully independent backend instance (same program as `openhands`, different `instance_name`), at `oh-watchdog.openhands.tritsch.org`, monitoring the solver fleet's health.

Each backend stack has no built-in authentication (unlike [pulumi-paperclip][]'s app-level SSO) — access is gated at the network layer via an IP allowlist (`allowed_cidrs`) on its ALB security group. See [CLAUDE.md][] for the repo structure and how to make changes.

## Prerequisites

- [Pulumi][] installed and configured
- [uv][] installed (Python toolchain)
- AWS credentials configured (e.g. via [aws-cli][]), with access to the same account as `pulumi-aws`
- A published, public backend-only image (e.g. `ghcr.io/rolandtritsch/openhands-backend`) for the `openhands`/`watchdog` stacks, and a built static frontend bundle (`../openhands`'s `npm run build:app`) for `webui`

## Setup

### Backend stacks (`openhands`, `watchdog`)

Install Python dependencies into the local virtual environment:

```bash
uv sync
```

Create or select a Pulumi stack:

```bash
pulumi stack init openhands
# or, for an existing stack:
pulumi stack select rolandtritsch/openhands/openhands
```

Set the region (not committed — `Pulumi.<stack>.yaml` is gitignored). Use the same region as `pulumi-aws` (`eu-west-1`) — that's where the default VPC this stack looks up actually lives:

```bash
pulumi config set aws:region eu-west-1
```

`AUTOMATION_DB_URL` and `LOCAL_BACKEND_API_KEY` are generated automatically and stored in AWS Secrets Manager. These are the only secrets injected at container startup — there is no app-level encrypted vault here (OpenHands has no equivalent of Paperclip's secrets provider).

LLM provider credentials are **not** managed by `pulumi up` — OpenHands has no env-var path for pre-seeding an LLM profile, so this stack can't inject one into the container at deploy time. Instead:

```bash
pulumi config set --secret openrouter_api_key <key>
make configure-llm
```

`scripts/configure-llm.sh` validates the model against the live instance (a real 1-token completion, so a bad model ID or key fails loudly before saving), then saves and activates it as a named profile via OpenHands' `/api/profiles` REST API. It defaults to OpenRouter's `deepseek/deepseek-v4-flash`; override with `--model`/`--name`. Re-run it after every fresh deploy, after an EFS/RDS teardown + recreate, or whenever the key rotates — none of that is automatic.

### The `webui` stack

A separate, independent Pulumi project in `webui/` (its own `Pulumi.yaml`, own `.venv`) — it has no ECS/RDS/EFS/Secrets Manager machinery to share with the backend stacks:

```bash
cd webui
uv sync
pulumi stack init webui
pulumi config set aws:region eu-west-1
pulumi config set hostname openhands.tritsch.org
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland pulumi up --yes
```

Once applied, push the built frontend to it:

```bash
./scripts/deploy-webui.sh
```

`scripts/deploy-webui.sh` builds the static bundle from the sibling `../openhands` repo (`npm run build:app`) and syncs it to the stack's S3 bucket + invalidates its CloudFront distribution. See the script's header comment for prerequisites and overrides.

## Configuration

All deployment settings use `pulumi config`; there are no deployment settings to edit in source.

### Backend stacks (`openhands`, `watchdog`)

| Key | Required | Default | Description |
| --- | --- | --- | --- |
| `aws:region` | Yes | None | AWS region for the stack. |
| `hostname` | No | `openhands.tritsch.org` | Public hostname for this backend instance, e.g. `oh-aoc-solver-scala.openhands.tritsch.org`. Must be a subdomain of a zone `pulumi-aws` hosts in Route 53. |
| `image_repository` | No | `ghcr.io/rolandtritsch/openhands` | Backend-only container repository ECS pulls directly from (e.g. `ghcr.io/rolandtritsch/openhands-backend`). |
| `image_tag` | Yes | None | Published image tag, for example `sha-264a9a4`. |
| `task_cpu` / `task_memory` | No | `2048` / `4096` | Fargate task size (2 vCPU / 4 GB). Must be a [valid Fargate pairing][fargate-sizing]. |
| `db_instance_class` | No | `db.t4g.micro` | RDS instance class. |
| `db_allocated_storage` | No | `20` | RDS storage in GiB. |
| `log_retention_days` | No | `30` | CloudWatch Logs retention. |
| `desired_count` | No | `1` | ECS service desired task count. |
| `allowed_cidrs` | Yes | None | JSON array of CIDR blocks allowed to reach the ALB on 80/443 (or, with `enable_ingress=false`, the task's own port 8000 directly), e.g. `["203.0.113.4/32"]`. Required — deploy fails closed without it either way. |
| `openrouter_api_key` | No | None | OpenRouter API key, set with `--secret`. Only read by `scripts/configure-llm.sh` — `pulumi up` never touches it. |
| `instance_name` | No | `openhands` | Distinguishes physical AWS resource names (IAM roles, RDS identifier, Secrets Manager paths, ECS cluster/service/log-group names) between multiple deployments of this program under different stacks — e.g. a second, independent `watchdog` instance. Lowercase alphanumeric/hyphen, 1-20 chars. |
| `enable_ingress` | No | `true` | Whether this instance gets a public ALB + ACM cert + DNS record. Both `openhands` and `watchdog` set this `true` today — nothing in this codebase assumes only one ingress-enabled stack exists (every physical resource name is already keyed by `instance_name`). |
| `frontend_origin` | No | None | Origin of the separate `webui` stack's frontend (e.g. `https://openhands.tritsch.org`) that talks to this backend cross-origin. Sets `OH_ALLOW_CORS_ORIGINS`/`AUTOMATION_CORS_ORIGINS` on the container when set; leave unset for a backend with no browser frontend pointed at it. |

Set a list-valued config with `--path`:

```bash
pulumi config set --path allowed_cidrs[0] "203.0.113.4/32"
```

### The `webui` stack

| Key | Required | Default | Description |
| --- | --- | --- | --- |
| `aws:region` | Yes | None | Region for the stack's default provider (S3, Route 53 lookups). The CloudFront-facing ACM certificate always goes to `us-east-1` regardless of this value — see `webui/src/providers.py`. |
| `hostname` | No | `openhands.tritsch.org` | Public hostname for the shared frontend. Must be a subdomain of a zone `pulumi-aws` hosts in Route 53. |
| `price_class` | No | `PriceClass_100` | CloudFront price class (which edge-location tiers serve the distribution). |

## Usage

Run tests, then preview and deploy:

```bash
pulumi config set image_tag sha-264a9a4
make test
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
curl -sf https://oh-aoc-solver-scala.openhands.tritsch.org/health
```

### Deploying an update

```bash
pulumi config set image_tag <published-tag>
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
```

ECS pulls the public GHCR image directly; no local build, ECR repository, or registry credentials are needed. Updating the tag creates a new task definition and rolls out the service. The deployment circuit breaker rolls back automatically if the new task fails its health check.

### Deploying a second, independent backend instance

The same program can stand up a fully separate OpenHands backend — its own ECS task/cluster, RDS, EFS, and ALB/cert/DNS — under a different `instance_name`, via a second Pulumi stack. This is exactly how `watchdog` is deployed today:

```bash
pulumi stack init <name>           # e.g. watchdog
pulumi config set aws:region eu-west-1
pulumi config set instance_name <name>
pulumi config set hostname <name>.openhands.tritsch.org
pulumi config set task_cpu 1024
pulumi config set task_memory 2048
pulumi config set image_tag <published-tag>
pulumi config set --path allowed_cidrs[0] "<your-ip>/32"
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
```

`enable_ingress=false` is still supported (skip ALB/ACM/DNS for a no-UI-need instance, reached directly on the task's own public IP, port 8000, still gated by `allowed_cidrs`) — but is no longer how `watchdog` itself is configured, since it now gets its own hostname like every other backend instance.

**Don't forget `configure-llm` on the new instance too** — LLM profiles live in each instance's own Postgres-backed settings, never shared, and skipping this step is why a brand-new instance's automations will fail every conversation with a 422 on `POST /api/conversations` (confirmed in practice: the error is silent from the automation's side, it just never produces a real result).

### Logs

```bash
aws logs tail /ecs/<instance_name> --follow --region eu-west-1 --profile roland
```

### Tear down

`webui` has no stateful data and no `protect`ed resources, so it tears down directly:

```bash
cd webui
AWS_PROFILE=roland pulumi destroy
```

`openhands` and `watchdog` protect their RDS instance and EFS filesystem by default (`protect=not allow_data_replacement`, see `src/database.py`/`src/storage.py`) — `pulumi destroy` fails on those resources until you opt in per stack:

```bash
pulumi stack select <openhands|watchdog>
pulumi config set allow_data_replacement true
AWS_PROFILE=roland pulumi destroy
```

RDS is created with `skip_final_snapshot=False`, so destroying `openhands`/`watchdog` leaves a final snapshot (`<instance_name>-db-final`) behind — it's not covered by `pulumi destroy` and keeps costing storage until removed:

```bash
aws rds delete-db-snapshot --db-snapshot-identifier <instance_name>-db-final --region eu-west-1 --profile roland
```

**Rebooting after a full teardown:** nothing beyond what's already in [Setup](#setup) and [Deploying a second, independent backend instance](#deploying-a-second-independent-backend-instance) is required — those sections stand up all three stacks from zero. Two things to check before you do: `image_tag` needs a currently-published tag (GHCR doesn't retain images forever, so re-verify the last one still resolves, or publish a fresh one), and `configure-llm` must be re-run for every backend instance since LLM profiles live in the instance's own Postgres and don't survive an RDS teardown.

[Pulumi]: https://www.pulumi.com
[OpenHands]: ../openhands
[pulumi-paperclip]: ../pulumi-paperclip
[ECS Fargate]: https://aws.amazon.com/fargate/
[RDS]: https://aws.amazon.com/rds/
[EFS]: https://aws.amazon.com/efs/
[ALB]: https://aws.amazon.com/elasticloadbalancing/application-load-balancer/
[ACM]: https://aws.amazon.com/certificate-manager/
[S3]: https://aws.amazon.com/s3/
[CloudFront]: https://aws.amazon.com/cloudfront/
[Route 53]: https://aws.amazon.com/route53/
[uv]: https://docs.astral.sh/uv/
[aws-cli]: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
[fargate-sizing]: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-cpu-memory-error.html
[CLAUDE.md]: CLAUDE.md
