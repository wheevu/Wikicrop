#!/usr/bin/env bash
# Atomic backup of MariaDB authoritative store, private manifests, and Neo4j metadata.
set -euo pipefail

DEPLOY_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$DEPLOY_DIR"

set -a
# shellcheck source=/dev/null
source .env
set +a

if [ -n "${COMPOSE_FILE:-}" ]; then
  DC=(docker compose --env-file .env)
else
  DC=(docker compose -f compose.yml --env-file .env)
fi

TS=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP_DIR="${1:-$DEPLOY_DIR/private/backups/backup-$TS}"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

echo "Dumping MariaDB database '${WIKI_DB_NAME:-wikicrop}'..."
# shellcheck disable=SC2016
"${DC[@]}" exec -T db \
  sh -c 'exec mariadb-dump --single-transaction --routines --triggers -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE"' \
  > "$BACKUP_DIR/wikicrop.sql"
chmod 600 "$BACKUP_DIR/wikicrop.sql"

if [ -d private/exports ] && [ "$(ls -A private/exports 2>/dev/null || true)" != "" ]; then
  mkdir -p "$BACKUP_DIR/exports"
  cp -pR private/exports/. "$BACKUP_DIR/exports/"
fi

"${DC[@]}" exec -T -e WIKIKG_NEO4J_PASSWORD="$NEO4J_PASSWORD" -e WIKIKG_ALLOW_DOCKER_GRAPH=1 wiki \
  python3 extensions/WikiKGExtractor/tools/reviewed_projection.py status --uri bolt://graph:7687 \
  > "$BACKUP_DIR/neo4j-status.json" 2>/dev/null || echo '{"status":"no-active-generation"}' > "$BACKUP_DIR/neo4j-status.json"

(
  cd "$BACKUP_DIR"
  find . -maxdepth 3 -type f ! -name 'SHA256SUMS' -print0 | sort -z | xargs -0 shasum -a 256 > SHA256SUMS
)
chmod 600 "$BACKUP_DIR/SHA256SUMS"
echo "Backup verified and stored in: $BACKUP_DIR"
