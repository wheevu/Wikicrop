#!/usr/bin/env bash
# End-to-end health, DB table, Neo4j active generation, and REST verification.
set -euo pipefail

DEPLOY_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$DEPLOY_DIR"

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

curl -fsS "http://127.0.0.1:${WIKI_PORT:-8080}/w/api.php?action=query&meta=siteinfo&format=json" >/dev/null

"${DC[@]}" exec -T assistant \
  python3 -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/healthz').read().decode()); print(urllib.request.urlopen('http://127.0.0.1:8000/readyz').read().decode())"

# shellcheck disable=SC2016
TABLE_COUNT=$("${DC[@]}" exec -T db \
  sh -c 'mariadb -N -B -u"$MARIADB_USER" -p"$MARIADB_PASSWORD" "$MARIADB_DATABASE" -e "SHOW TABLES LIKE '\''wikikg_%'\'';"' | wc -l | tr -d ' ')
if [ "$TABLE_COUNT" -lt 9 ]; then
  echo "Expected at least 9 wikikg_* tables, found $TABLE_COUNT" >&2
  exit 1
fi
echo "Schema tables OK: $TABLE_COUNT"

"${DC[@]}" exec -T wiki \
  php maintenance/run.php WikiKGExtractor:manageRelease --action=status

"${DC[@]}" exec -T -e WIKIKG_NEO4J_PASSWORD="$NEO4J_PASSWORD" -e WIKIKG_ALLOW_DOCKER_GRAPH=1 wiki \
  python3 extensions/WikiKGExtractor/tools/reviewed_projection.py status --uri bolt://graph:7687

echo "STACK VERIFY PASS"
