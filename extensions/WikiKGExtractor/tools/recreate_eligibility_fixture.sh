#!/usr/bin/env bash
# Recreate the disposable eligibility fixture used for the C-18 schema and
# review-transition evidence.
#
# Why this exists: the earlier evidence cited a temporary SQLite wiki that a
# later shell cleanup could remove. A pass that cannot be reproduced is not
# evidence, so this script rebuilds the same fixture from scratch with fixed,
# fictional rows and proves the migrated schema.
#
# It never touches the canonical stack, the canonical database or any Docker
# volume. Everything lives in the target directory you pass.
#
# Usage:
#   tools/recreate_eligibility_fixture.sh <target-dir>
#   tools/recreate_eligibility_fixture.sh --host-overlay <target-dir>
#   tools/recreate_eligibility_fixture.sh --control-open-read <existing-fixture>
#
# --host-overlay tests the current host source mounted over the baked extension.
# The default mode uses only the baked image, so a pass describes the frozen
# candidate and not the working tree.
#
# --control-open-read runs the store read alone and is expected to FAIL on an
# unmigrated fixture. On a migrated fixture it exits 1 on purpose: it proves the
# harness rejects a pre-migration read that unexpectedly succeeds.
#
# Environment:
#   FROZEN_IMAGE     image whose extension predates wikikg_flags
#                    default: wikicrop-week11-wiki:latest
#   CANDIDATE_IMAGE  image that runs the migration and the store read
#                    default: wikicrop-week11-wiki:candidate-20261117
#   STORE_MODE       baked (default) or host; --host-overlay sets host
#   TARGET           alternative to the positional argument
#
# Exit codes:
#   0  fixture built, refused before migration, migrated and verified
#   1  a verification step failed
#   2  usage or environment problem
#   3  target already exists and --force was not passed
set -euo pipefail

FROZEN_IMAGE=${FROZEN_IMAGE:-wikicrop-week11-wiki:latest}
CANDIDATE_IMAGE=${CANDIDATE_IMAGE:-wikicrop-week11-wiki:candidate-20261117}
STORE_MODE=${STORE_MODE:-baked}
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
EXT_DIR=$(cd "$SCRIPT_DIR/.." && pwd)

FORCE=0
CONTROL=0
TARGET=${TARGET:-}
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --host-overlay) STORE_MODE=host ;;
    --control-open-read) CONTROL=1 ;;
    -h|--help) sed -n '2,40p' "$0"; exit 0 ;;
    -*) echo "unknown flag: $arg" >&2; exit 2 ;;
    *) TARGET=$arg ;;
  esac
done

if [ -z "$TARGET" ]; then
  echo "usage: $0 [--force] [--host-overlay|--control-open-read] <target-dir>" >&2
  exit 2
fi
case "$STORE_MODE" in
  baked|host) ;;
  *) echo "STORE_MODE must be baked or host, got: $STORE_MODE" >&2; exit 2 ;;
esac

for command in docker sqlite3 awk; do
  command -v "$command" >/dev/null 2>&1 || { echo "missing command: $command" >&2; exit 2; }
done

SETTINGS="$TARGET/LocalSettings.php"
DB="$TARGET/db/wikicrop_fixture.sqlite"
PROBE="$TARGET/c18_probe_store_read.php"

stage() { printf '== %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; exit 1; }

# One PHP path for both modes: baked image only, or host extension mounted over it.
run_php() {
  if [ "$STORE_MODE" = "host" ]; then
    docker run --rm --platform linux/amd64 -v "$TARGET:/fixture" \
      -v "$SETTINGS:/var/www/html/w/LocalSettings.php:ro" \
      -v "$EXT_DIR:/var/www/html/w/extensions/WikiKGExtractor:ro" \
      --entrypoint php "$CANDIDATE_IMAGE" "$@"
  else
    docker run --rm --platform linux/amd64 -v "$TARGET:/fixture" \
      -v "$SETTINGS:/var/www/html/w/LocalSettings.php:ro" \
      --entrypoint php "$CANDIDATE_IMAGE" "$@"
  fi
}

if [ "$CONTROL" -eq 1 ]; then
  [ -f "$DB" ] || { echo "control needs an existing fixture at $TARGET" >&2; exit 2; }
  stage "control: store read on an existing fixture (mode=$STORE_MODE)"
  control_out=$(mktemp)
  if run_php /fixture/c18_probe_store_read.php >"$control_out" 2>&1; then
    printf 'CONTROL FAIL read succeeded where the harness requires refusal\n'
    grep -o 'READ_OK.*' "$control_out" | head -1 || true
    rm -f "$control_out"
    exit 1
  fi
  if grep -q 'no such column: wikikg_flags' "$control_out"; then
    printf 'CONTROL PASS read refused with no such column: wikikg_flags\n'
    rm -f "$control_out"
    exit 0
  fi
  printf 'CONTROL INCONCLUSIVE unexpected failure\n'
  head -3 "$control_out" || true
  rm -f "$control_out"
  exit 2
fi

if [ -e "$TARGET" ]; then
  if [ "$FORCE" -ne 1 ]; then
    echo "target exists: $TARGET (pass --force to replace it)" >&2
    exit 3
  fi
  rm -rf "$TARGET"
fi
mkdir -p "$TARGET/db"

stage "images"
frozen_id=$(docker image inspect "$FROZEN_IMAGE" --format '{{.Id}}' 2>/dev/null) \
  || { echo "missing frozen image: $FROZEN_IMAGE" >&2; exit 2; }
candidate_id=$(docker image inspect "$CANDIDATE_IMAGE" --format '{{.Id}}' 2>/dev/null) \
  || { echo "missing candidate image: $CANDIDATE_IMAGE" >&2; exit 2; }
printf 'frozen    %s\ncandidate %s\n' "$frozen_id" "$candidate_id"
if [ "$STORE_MODE" = "host" ]; then
  printf 'store source host overlay %s\n' "$EXT_DIR"
else
  printf 'store source baked image %s\n' "$candidate_id"
fi

stage "install old-schema wiki from the frozen image"
docker run --rm --platform linux/amd64 -v "$TARGET:/fixture" \
  --entrypoint php "$FROZEN_IMAGE" \
  /var/www/html/w/maintenance/run.php install \
  --dbtype=sqlite --dbpath=/fixture/db --dbname=wikicrop_fixture \
  --confpath=/fixture --server=http://127.0.0.1:8099 --scriptpath=/w \
  --lang=en --pass='FixtureOnlyPass!' 'WikiCrop Fixture' 'WikiCropAdmin' >/dev/null \
  || fail "fresh wiki install"

[ -f "$SETTINGS" ] || fail "install did not write LocalSettings.php"
grep -q 'wfLoadExtension( "WikiKGExtractor" );' "$SETTINGS" \
  || printf '\nwfLoadExtension( "WikiKGExtractor" );\n' >> "$SETTINGS"

stage "create the pre-migration schema"
docker run --rm --platform linux/amd64 -v "$TARGET:/fixture" \
  -v "$SETTINGS:/var/www/html/w/LocalSettings.php:ro" \
  --entrypoint php "$FROZEN_IMAGE" \
  /var/www/html/w/maintenance/run.php update --quick \
  --conf /var/www/html/w/LocalSettings.php >/dev/null \
  || fail "old-schema update"

[ -f "$DB" ] || fail "sqlite database missing"

flags_before=$(sqlite3 "$DB" "SELECT COUNT(*) FROM pragma_table_info('wikikg_review_event') WHERE name='wikikg_flags';")
if [ "$flags_before" = "1" ]; then
  fail "frozen image unexpectedly already has wikikg_flags; no old schema to migrate"
fi

stage "seed fictional snapshot and review history"
sqlite3 "$DB" <<'SQL'
INSERT INTO wikikg_snapshot
  (wikikg_snapshot_id, wikikg_snapshot_hash, wikikg_schema_version,
   wikikg_metadata, wikikg_created, wikikg_claim_count, wikikg_source_count)
VALUES
  ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
   'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
   '1.0', '{}', '20261117090000', 0, 0);

INSERT INTO wikikg_review_event
  (wikikg_snapshot_id, wikikg_version, wikikg_reviewer_id, wikikg_status, wikikg_reason, wikikg_timestamp)
VALUES
  ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 1, 7, 'approved', 'first review', '20261117090000'),
  ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 2, 8, 'rejected', 'second review', '20261117090100');
SQL
rows_before=$(sqlite3 "$DB" "SELECT group_concat(wikikg_version || '|' || wikikg_reviewer_id || '|' || wikikg_status || '|' || wikikg_reason || '|' || wikikg_timestamp, ';') FROM wikikg_review_event ORDER BY wikikg_version;")
printf 'rows %s\n' "$rows_before"

# A real store read, not an updater that could migrate as a side effect.
cat > "$PROBE" <<'PHP'
<?php
$IP = getenv( 'MW_INSTALL_PATH' );
if ( $IP === false || $IP === '' ) {
	$IP = '/var/www/html/w';
}
require_once "$IP/maintenance/Maintenance.php";

use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWiki\Maintenance\Maintenance;
use MediaWiki\MediaWikiServices;

class C18ProbeStoreRead extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Read one reviewed record through ClaimReviewStore.' );
	}

	public function execute() {
		$store = new ClaimReviewStore( MediaWikiServices::getInstance()->getConnectionProvider() );
		// getLatestReview reads wikikg_flags directly and does not require a
		// claim row, so a failure here is the schema and nothing else.
		$latest = $store->getLatestReview( str_repeat( 'a', 64 ) );
		if ( $latest === null ) {
			$this->output( "READ_EMPTY\n" );
			return true;
		}
		$this->output(
			"READ_OK version=" . (int)$latest['version'] . " status=" . $latest['status'] . "\n"
		);
		return true;
	}
}

$maintClass = C18ProbeStoreRead::class;
require_once RUN_MAINTENANCE_IF_MAIN;
PHP

stage "candidate store read must fail closed on the old schema (mode=$STORE_MODE)"
pre_out=$(mktemp)
if run_php /fixture/c18_probe_store_read.php >"$pre_out" 2>&1; then
  rm -f "$pre_out"
  fail "store read succeeded before migration; refusing to continue"
fi
if ! grep -q 'no such column: wikikg_flags' "$pre_out"; then
  head -3 "$pre_out" || true
  rm -f "$pre_out"
  fail "pre-migration read failed for an unexpected reason"
fi
flags_after_read=$(sqlite3 "$DB" "SELECT COUNT(*) FROM pragma_table_info('wikikg_review_event') WHERE name='wikikg_flags';")
[ "$flags_after_read" = "0" ] \
  || fail "pre-migration read changed the schema (wikikg_flags columns=$flags_after_read)"
printf 'refused: no such column: wikikg_flags; flags columns 0\n'
rm -f "$pre_out"

stage "migrate with the selected source (mode=$STORE_MODE)"
run_php /var/www/html/w/maintenance/run.php update --quick \
  --conf /var/www/html/w/LocalSettings.php >/dev/null \
  || fail "candidate migration"

flags_after=$(sqlite3 "$DB" "SELECT COUNT(*) FROM pragma_table_info('wikikg_review_event') WHERE name='wikikg_flags';")
[ "$flags_after" = "1" ] || fail "migration did not add exactly one wikikg_flags column (found $flags_after)"
printf 'wikikg_flags columns %s\n' "$flags_after"

rows_after=$(sqlite3 "$DB" "SELECT group_concat(wikikg_version || '|' || wikikg_reviewer_id || '|' || wikikg_status || '|' || wikikg_reason || '|' || wikikg_timestamp, ';') FROM wikikg_review_event ORDER BY wikikg_version;")
[ "$rows_after" = "$rows_before" ] || fail "migration changed review history: $rows_before -> $rows_after"
printf 'history preserved\n'

stage "store read succeeds after migration and returns the latest event"
post_out=$(mktemp)
if ! run_php /fixture/c18_probe_store_read.php >"$post_out" 2>&1; then
  head -3 "$post_out" || true
  rm -f "$post_out"
  fail "post-migration store read failed"
fi
if ! grep -q 'READ_OK version=2 status=rejected' "$post_out"; then
  head -3 "$post_out" || true
  rm -f "$post_out"
  fail "post-migration read did not return the latest seeded event"
fi
grep -o 'READ_OK.*' "$post_out" | head -1
rm -f "$post_out"

stage "repeat update is a no-op"
run_php /var/www/html/w/maintenance/run.php update --quick \
  --conf /var/www/html/w/LocalSettings.php >/dev/null \
  || fail "repeat update"
flags_repeat=$(sqlite3 "$DB" "SELECT COUNT(*) FROM pragma_table_info('wikikg_review_event') WHERE name='wikikg_flags';")
rows_repeat=$(sqlite3 "$DB" "SELECT COUNT(*) FROM wikikg_review_event;")
[ "$flags_repeat" = "1" ] || fail "repeat update changed the column count ($flags_repeat)"
[ "$rows_repeat" = "2" ] || fail "repeat update changed the row count ($rows_repeat)"
printf 'columns %s rows %s\n' "$flags_repeat" "$rows_repeat"

stage "suite entry point"
printf 'docker run --rm --platform linux/amd64 \\\n'
printf '  -v %s:/fixture \\\n' "$TARGET"
printf '  -v %s/LocalSettings.php:/var/www/html/w/LocalSettings.php:ro \\\n' "$TARGET"
printf '  --entrypoint php %s \\\n' "$CANDIDATE_IMAGE"
printf '  /var/www/html/w/tests/phpunit/phpunit.php \\\n'
printf '  /var/www/html/w/extensions/WikiKGExtractor/tests/phpunit/integration/CurrentEvidenceGateIntegrationTest.php\n'

stage "fixture identity"
sqlite_hash=$(shasum -a 256 "$DB" | awk '{print $1}')
probe_hash=$(shasum -a 256 "$PROBE" | awk '{print $1}')
printf 'db        %s\nprobe     %s\n' "$sqlite_hash" "$probe_hash"
printf 'RESULT PASS fixture ready at %s\n' "$TARGET"
