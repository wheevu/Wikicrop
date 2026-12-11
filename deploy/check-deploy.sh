#!/usr/bin/env bash
# Validate the deploy files without starting or stopping anything.
# Default: syntax and merged config only.
# --release: also require the build inputs to match build-inputs.sha256.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"

yamllint -d relaxed compose.yml compose.prebuilt.yml
yq -e '.services.wiki.image, .services.wiki.pull_policy' compose.prebuilt.yml >/dev/null
yq -e '.services.wiki.build.context' compose.yml >/dev/null
docker compose -f compose.yml -f compose.prebuilt.yml --env-file .env config --quiet

if [ "${1:-}" = "--release" ]; then
  ./build-manifest.sh --check
else
  echo "release inputs: skipped (use --release); the candidate tree is still moving"
fi

echo "DEPLOY CHECK PASS"
