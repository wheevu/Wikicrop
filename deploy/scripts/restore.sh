#!/usr/bin/env bash
# Verified restore drill from a backup directory created by backup.sh.
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <backup-dir>" >&2
  exit 1
fi

BACKUP_DIR=$(cd "$1" && pwd)
DEPLOY_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$DEPLOY_DIR"

if [ ! -f "$BACKUP_DIR/SHA256SUMS" ] || [ ! -f "$BACKUP_DIR/wikicrop.sql" ]; then
  echo "Error: incomplete backup directory (missing SHA256SUMS or wikicrop.sql)" >&2
  exit 1
fi

(
  cd "$BACKUP_DIR"
  shasum -a 256 -c SHA256SUMS
)

set -a
# shellcheck source=/dev/null
source .env
set +a

if [ -n "${COMPOSE_FILE:-}" ]; then
  DC=(docker compose --env-file .env)
else
  DC=(docker compose -f compose.yml --env-file .env)
fi

"${DC[@]}" up -d db graph assistant wiki

echo "Restoring MariaDB database '${WIKI_DB_NAME:-wikicrop}'..."
# shellcheck disable=SC2016
"${DC[@]}" exec -T db \
  sh -c 'exec mariadb -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' < "$BACKUP_DIR/wikicrop.sql"

"${DC[@]}" exec -T wiki \
  php maintenance/run.php update --quick

TS=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p private/receipts
chmod 700 private/receipts
cat > "private/receipts/restore-${TS}.json" <<EOF
{
  "timestamp_utc": "${TS}",
  "backup_source": "${BACKUP_DIR}",
  "checksum_verified": true,
  "status": "restored"
}
EOF
echo "Restore complete and verified. Receipt: private/receipts/restore-${TS}.json"
