# pulumi-openhands

A [Pulumi][] stack that deploys [OpenHands][] (agent-canvas) to AWS: [ECS Fargate][] (compute), [RDS][] Postgres 17 (automation database), [EFS][] (persistent instance storage), and an [ALB][] with an [ACM][] certificate for HTTPS. Reachable at `openhands.tritsch.org`, restricted to an IP allowlist.

OpenHands has no built-in authentication (unlike [pulumi-paperclip][]'s app-level SSO). Access is instead gated at the network layer: the ALB security group only accepts traffic from the CIDRs listed in the `allowed_cidrs` config. See [CLAUDE.md][] for the repo structure and how to make changes.

## Prerequisites

- [Pulumi][] installed and configured
- [uv][] installed (Python toolchain)
- AWS credentials configured (e.g. via [aws-cli][]), with access to the same account as `pulumi-aws`
- A published public image in `ghcr.io/rolandtritsch/openhands`

## Setup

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

## Configuration

All deployment settings use `pulumi config`; there are no deployment settings to edit in source.

| Key | Required | Default | Description |
| --- | --- | --- | --- |
| `aws:region` | Yes | None | AWS region for the stack. |
| `hostname` | No | `openhands.tritsch.org` | Public hostname. Must be a subdomain of a zone `pulumi-aws` hosts in Route 53. |
| `image_repository` | No | `ghcr.io/rolandtritsch/openhands` | Container repository ECS pulls directly from. |
| `image_tag` | Yes | None | Published image tag, for example `sha-264a9a4`. |
| `task_cpu` / `task_memory` | No | `2048` / `4096` | Fargate task size (2 vCPU / 4 GB). Must be a [valid Fargate pairing][fargate-sizing]. |
| `db_instance_class` | No | `db.t4g.micro` | RDS instance class. |
| `db_allocated_storage` | No | `20` | RDS storage in GiB. |
| `log_retention_days` | No | `30` | CloudWatch Logs retention. |
| `desired_count` | No | `1` | ECS service desired task count. |
| `allowed_cidrs` | Yes | None | JSON array of CIDR blocks allowed to reach the ALB on 80/443 (or, with `enable_ingress=false`, the task's own port 8000 directly), e.g. `["203.0.113.4/32"]`. Required — deploy fails closed without it either way. |
| `openrouter_api_key` | No | None | OpenRouter API key, set with `--secret`. Only read by `scripts/configure-llm.sh` — `pulumi up` never touches it. |
| `instance_name` | No | `openhands` | Distinguishes physical AWS resource names (IAM roles, RDS identifier, Secrets Manager paths, ECS cluster/service/log-group names) between multiple deployments of this program under different stacks — e.g. a second, independent `watchdog` instance. Lowercase alphanumeric/hyphen, 1-20 chars. |
| `enable_ingress` | No | `true` | Whether this instance gets a public ALB + ACM cert + DNS record. Set `false` for an instance with no human-facing UI need (e.g. a watchdog) — it's then reached directly on the task's own public IP, port 8000, still gated by `allowed_cidrs`. |

Set a list-valued config with `--path`:

```bash
pulumi config set --path allowed_cidrs[0] "203.0.113.4/32"
```

## Usage

Run tests, then preview and deploy:

```bash
pulumi config set image_tag sha-264a9a4
make test
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
curl -sf https://openhands.tritsch.org/health
```

### Deploying an update

```bash
pulumi config set image_tag <published-tag>
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
```

ECS pulls the public GHCR image directly; no local build, ECR repository, or registry credentials are needed. Updating the tag creates a new task definition and rolls out the service. The deployment circuit breaker rolls back automatically if the new task fails its health check.

### Deploying a second, independent instance

The same program can stand up a fully separate OpenHands deployment — its own ECS task/cluster, RDS, EFS, and (if `enable_ingress=true`) ALB/cert/DNS — under a different `instance_name`, via a second Pulumi stack:

```bash
pulumi stack init <name>           # e.g. watchdog
pulumi config set aws:region eu-west-1
pulumi config set instance_name <name>
pulumi config set enable_ingress false   # skip ALB/ACM/DNS for a no-UI-need instance
pulumi config set task_cpu 512
pulumi config set task_memory 1024
pulumi config set image_tag <published-tag>
pulumi config set --path allowed_cidrs[0] "<your-ip>/32"
AWS_PROFILE=roland pulumi preview
AWS_PROFILE=roland make up
```

With `enable_ingress=false` there's no hostname to curl — reach its API directly on the task's own public IP, port 8000 (still gated by `allowed_cidrs`), the same way `oh-aoc-solver-scala`'s `apply.sh` reaches the main instance's hostname; find the task's current IP via `aws ecs describe-tasks`/`describe-network-interfaces`, or use `aws ecs execute-command` for one-off diagnostics. `instance_name` defaults to `openhands`/`enable_ingress` to `true`, so the original stack's physical resource names are unaffected by any of this.

**Don't forget `configure-llm` on the new instance too** — LLM profiles live in each instance's own Postgres-backed settings, never shared, and skipping this step is why a brand-new instance's automations will fail every conversation with a 422 on `POST /api/conversations` (confirmed in practice: the error is silent from the automation's side, it just never produces a real result). For a no-ALB instance, override the hostname/scheme:

```bash
FQDN_OVERRIDE=<task's public IP>:8000 SCHEME_OVERRIDE=http ./scripts/configure-llm.sh
```

### Logs

```bash
aws logs tail /ecs/<instance_name> --follow --region eu-west-1 --profile roland
```

### Tear down

```bash
AWS_PROFILE=roland pulumi destroy
```

RDS is created with `skip_final_snapshot=False`, so `pulumi destroy` leaves a final snapshot (`<instance_name>-db-final`) behind — delete it manually in the RDS console once you're sure it's not needed.

[Pulumi]: https://www.pulumi.com
[OpenHands]: ../openhands
[pulumi-paperclip]: ../pulumi-paperclip
[ECS Fargate]: https://aws.amazon.com/fargate/
[RDS]: https://aws.amazon.com/rds/
[EFS]: https://aws.amazon.com/efs/
[ALB]: https://aws.amazon.com/elasticloadbalancing/application-load-balancer/
[ACM]: https://aws.amazon.com/certificate-manager/
[uv]: https://docs.astral.sh/uv/
[aws-cli]: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
[fargate-sizing]: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-cpu-memory-error.html
[CLAUDE.md]: CLAUDE.md
