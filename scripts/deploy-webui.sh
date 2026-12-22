#!/usr/bin/env bash
# Builds the OpenHands static frontend from the sibling ../openhands repo
# and syncs it to the live `webui` stack's S3 bucket + CloudFront
# distribution. This is NOT a Pulumi-managed step -- the `webui` Pulumi
# stack (webui/) only provisions the bucket/distribution/DNS, same as
# oh-aoc-solver-scala's scripts/apply.sh pushes application content to an
# already-deployed OpenHands instance rather than that being Pulumi's job.
#
# Idempotent, safe to re-run. `aws s3 sync --delete` removes anything in the
# bucket that's no longer in the build output, so a file removed from the
# frontend build is also removed from the live bucket.
#
# Prerequisites:
#   - the `webui` Pulumi stack already applied (`pulumi up` in webui/)
#   - AWS credentials with s3:PutObject/DeleteObject on the webui bucket and
#     cloudfront:CreateInvalidation on its distribution
#   - the sibling ../openhands repo present with its frontend deps installed
#     (npm install)
#
# Usage:
#   ./scripts/deploy-webui.sh
#
# Optional env vars:
#   OPENHANDS_REPO   path to the sibling frontend repo (default: ../openhands)
#   PULUMI_STACK     webui stack to read bucket/distribution outputs from
#                    (default: webui)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OPENHANDS_REPO="${OPENHANDS_REPO:-$REPO_ROOT/../openhands}"
PULUMI_STACK="${PULUMI_STACK:-webui}"

if [ ! -d "$OPENHANDS_REPO" ]; then
  echo "error: frontend repo not found at $OPENHANDS_REPO (set OPENHANDS_REPO)" >&2
  exit 1
fi

echo "==> Building static frontend in $OPENHANDS_REPO"
( cd "$OPENHANDS_REPO" && npm run build:app )

# react-router's SSR-disabled ("ssr: false") build unpacks the client bundle
# directly into build/ (see ../openhands/react-router.config.ts's
# buildEnd/unpackClientDirectory) -- there is no separate build/client/ to
# point at once that step has run.
BUILD_DIR="$OPENHANDS_REPO/build"
if [ ! -d "$BUILD_DIR" ]; then
  echo "error: expected build output at $BUILD_DIR, not found" >&2
  echo "       (check ../openhands's react-router.config.ts / build:app script" >&2
  echo "       if its build output location has changed)" >&2
  exit 1
fi

echo "==> Reading webui stack outputs (stack: $PULUMI_STACK)"
cd "$REPO_ROOT/webui"
BUCKET_NAME="$(pulumi stack output bucketName --stack "$PULUMI_STACK")"
DISTRIBUTION_ID="$(pulumi stack output distributionId --stack "$PULUMI_STACK")"

echo "==> Syncing $BUILD_DIR to s3://$BUCKET_NAME"
aws s3 sync "$BUILD_DIR" "s3://$BUCKET_NAME" --delete

echo "==> Invalidating CloudFront distribution $DISTRIBUTION_ID"
aws cloudfront create-invalidation --distribution-id "$DISTRIBUTION_ID" --paths '/*'

echo "==> Done. https://$(pulumi stack output hostname --stack "$PULUMI_STACK")"
