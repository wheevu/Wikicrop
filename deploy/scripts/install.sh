#!/usr/bin/env bash
# Clean installation script for the WikiCrop full-product Docker stack.
set -euo pipefail

DEPLOY_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$DEPLOY_DIR"

if [ ! -f .env ]; then
  echo "Error: deploy/.env not found. Copy .env.example and set secrets first." >&2
  exit 1
fi

_CALLER_WIKI_PORT="${WIKI_PORT:-}"
set -a
# shellcheck source=/dev/null
source .env
set +a
[ -n "$_CALLER_WIKI_PORT" ] && WIKI_PORT="$_CALLER_WIKI_PORT"

if [ -n "${COMPOSE_FILE:-}" ]; then
  DC=(docker compose --env-file .env)
else
  DC=(docker compose -f compose.yml --env-file .env)
fi

mkdir -p private/images private/cache private/exports private/backups private/receipts
chmod 700 private private/exports private/backups private/receipts

if [ ! -f private/LocalSettings.php ]; then
  cp wiki/LocalSettings.php.template private/LocalSettings.php
  chmod 644 private/LocalSettings.php
fi

"${DC[@]}" build assistant wiki
"${DC[@]}" up -d db graph assistant wiki

echo "Waiting for wiki HTTP endpoint..."
for _ in $(seq 1 45); do
  if curl -fsS "http://127.0.0.1:${WIKI_PORT:-8080}/w/api.php?action=query&meta=siteinfo&format=json" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

if [ -n "${WIKICROP_SQL_DUMP:-}" ] && [ -f "${WIKICROP_SQL_DUMP}" ]; then
  echo "Loading SQL snapshot into MariaDB..."
  # shellcheck disable=SC2016
  "${DC[@]}" exec -T db \
    sh -c 'exec mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' < "${WIKICROP_SQL_DUMP}"
fi

"${DC[@]}" exec -T wiki \
  php maintenance/run.php update --quick

TS=$(date -u +%Y%m%dT%H%M%SZ)
cat > "private/receipts/install-${TS}.json" <<EOF
{
  "timestamp_utc": "${TS}",
  "wiki_port": "${WIKI_PORT:-8080}",
  "wiki_db": "${WIKI_DB_NAME:-wikicrop}",
  "status": "installed"
}
EOF
echo "Install complete. Receipt written to private/receipts/install-${TS}.json"
