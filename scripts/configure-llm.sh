#!/usr/bin/env bash
# Replays the LLM profile setup against a running OpenHands instance.
#
# OpenHands has no env-var path for pre-seeding an LLM profile — profiles
# live in its own Postgres-backed settings (see /api/profiles), not in the
# container's environment, so `pulumi up` alone can't apply this. Run this
# script once after every fresh deploy (or after an EFS/RDS teardown +
# recreate, or whenever the OpenRouter key rotates).
#
# Reads:
#   - instance_name, hostname/enable_ingress, and the OpenRouter API key
#     from Pulumi config (`openrouter_api_key` must be set with
#     `pulumi config set --secret openrouter_api_key <key>`)
#   - the LOCAL_BACKEND_API_KEY from AWS Secrets Manager
#     (<instance_name>/local-backend-api-key, written by src/secrets.py)
#
# For an enable_ingress=false instance (no ALB/hostname), set FQDN_OVERRIDE
# to the task's own public IP:8000 and SCHEME_OVERRIDE=http -- see
# pulumi-openhands's "Deploying a second, independent instance" in README.md.
#
# Usage:
#   ./scripts/configure-llm.sh
#   ./scripts/configure-llm.sh --model openrouter/deepseek/deepseek-v4.1-flash-1214 --name openrouter-deepseek-v4-flash
#   FQDN_OVERRIDE=34.254.174.70:8000 SCHEME_OVERRIDE=http ./scripts/configure-llm.sh
set -euo pipefail

# Pinned to a dated snapshot on purpose -- the bare `deepseek-v4-flash` alias
# silently drifts to whatever OpenRouter currently resolves it to, which is
# only captured once at save time and never re-resolved by OpenHands.
MODEL="openrouter/deepseek/deepseek-v4.1-flash-1214"
PROFILE_NAME="openrouter-deepseek-v4-flash"

while [ $# -gt 0 ]; do
  case "$1" in
    --model) MODEL="$2"; shift 2 ;;
    --name) PROFILE_NAME="$2"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

for bin in pulumi aws curl jq; do
  command -v "$bin" >/dev/null 2>&1 || { echo "error: $bin is required but not on PATH" >&2; exit 1; }
done

REGION="$(pulumi config get aws:region)"
INSTANCE_NAME="$(pulumi config get instance_name 2>/dev/null || echo openhands)"
FQDN="${FQDN_OVERRIDE:-$(pulumi config get hostname 2>/dev/null || echo openhands.tritsch.org)}"
SCHEME="${SCHEME_OVERRIDE:-https}"
OPENROUTER_API_KEY="$(pulumi config get openrouter_api_key 2>/dev/null || true)"

if [ -z "$OPENROUTER_API_KEY" ]; then
  echo "error: openrouter_api_key is not set. Run:" >&2
  echo "  pulumi config set --secret openrouter_api_key <key>" >&2
  exit 1
fi

LOCAL_BACKEND_API_KEY="$(aws secretsmanager get-secret-value \
  --secret-id "${INSTANCE_NAME}/local-backend-api-key" \
  --region "$REGION" \
  --query SecretString --output text)"

BASE_URL="${SCHEME}://${FQDN}"

echo "Validating ${MODEL} against ${BASE_URL} ..."
VALIDATE_RESPONSE="$(curl -sS -X POST \
  -H "X-Session-API-Key: ${LOCAL_BACKEND_API_KEY}" \
  -H "Content-Type: application/json" \
  "${BASE_URL}/api/profiles/${PROFILE_NAME}/validate" \
  -d "{\"llm\": {\"model\": \"${MODEL}\", \"api_key\": \"${OPENROUTER_API_KEY}\"}}" \
  --max-time 30)"

VALID="$(echo "$VALIDATE_RESPONSE" | jq -r '.valid')"
if [ "$VALID" != "true" ]; then
  echo "error: profile validation failed: $VALIDATE_RESPONSE" >&2
  exit 1
fi
echo "Valid."

echo "Saving profile '${PROFILE_NAME}' ..."
curl -sS -X POST \
  -H "X-Session-API-Key: ${LOCAL_BACKEND_API_KEY}" \
  -H "Content-Type: application/json" \
  "${BASE_URL}/api/profiles/${PROFILE_NAME}" \
  -d "{\"llm\": {\"model\": \"${MODEL}\", \"api_key\": \"${OPENROUTER_API_KEY}\"}, \"include_secrets\": true}" \
  --max-time 30 | jq .

echo "Activating profile '${PROFILE_NAME}' ..."
curl -sS -X POST \
  -H "X-Session-API-Key: ${LOCAL_BACKEND_API_KEY}" \
  "${BASE_URL}/api/profiles/${PROFILE_NAME}/activate" \
  --max-time 30 | jq .
