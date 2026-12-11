#!/usr/bin/env python3
"""One-command acceptance run for the week-11 demo.

Read-only. Verifies the running stack, the review store, the graph, the Ask
page, the boundary probes, the D6 v2 receipt, the demo package hashes, and the
image contents. Prints one line per check and writes a JSON receipt.

Exit codes:
  0  every check passed
  1  at least one check failed
  2  setup error (missing file, docker unavailable)

Example:
  python3 tools/week11_acceptance.py \
    --output ~/Study/Thesis/generated/week11-acceptance-2026-11-16/acceptance.json
"""

from __future__ import annotations

import argparse
import hashlib
import http.cookiejar
import importlib.util
import json
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY = REPO_ROOT / "deploy"
COMPOSE = DEPLOY / "compose.yml"
ENV_FILE = DEPLOY / ".env"
PACKAGE = Path.home() / "Study" / "Thesis" / "generated" / "week11-demo-package-2026-11-16"
MINI_V2 = Path.home() / "Study" / "Thesis" / "generated" / "week11-mini-study-v2-2026-11-16"
TOOLS = Path(__file__).resolve().parent

_CONTEXT_SPEC = importlib.util.spec_from_file_location(
	"wikikg_acceptance_context", TOOLS / "acceptance_context.py" )
if _CONTEXT_SPEC is None or _CONTEXT_SPEC.loader is None:
	raise SystemExit( "setup error: cannot load acceptance context module" )
acceptance_context = importlib.util.module_from_spec( _CONTEXT_SPEC )
sys.modules[ _CONTEXT_SPEC.name ] = acceptance_context
_CONTEXT_SPEC.loader.exec_module( acceptance_context )

_SELECTED = None
_OBSERVED: dict = {}


def context():
	if _SELECTED is None:
		raise RuntimeError( "acceptance context is not selected" )
	return _SELECTED


def select_context( selected ):
	global _SELECTED
	_SELECTED = selected

EXPECTED_IMAGE = "sha256:49ae780e68b5c5492fc2659c61c83447d5096b5c23f7f40609ca4d1c2253bda9"
EXPECTED_ASKER_SHA = "4ecb162ad22109f2a8fd4f3b94cd694f1ddb5b860f8048d3601b45d2632c3474"
EXPECTED_QUESTION_HASH = "71fbbc7e54cc0f13459be529500f17406b72c267ffc35b33b9cd88ad2bb094f1"
# The package pins its manifest and receipt in MANIFEST.sha256. Reading them
# there instead of hardcoding them here is what stops this tool from failing
# after a package reissue (E-16). No fallback: a package without the record is
# a setup error, not a package to guess at.
PACKAGE_PIN_FILE = PACKAGE / "MANIFEST.sha256"
PAGES = [ "Main_Page", "Special:WikiKGReview", "Special:WikiKGAsk", "Special:WikiKGReviewedGraph" ]

# The declared four-claim demo surface, one row per catalog question: id,
# rendered status, citation count. The catalog contract expects Q3 answered;
# in the four-claim scope Q3 is refused and jasmine85-parents is refused for
# its own reason, which is why the surface is five of six and the tool exits 1.
# If Josh authorizes a fifth approval, this table and EXPECTED_ASK_EXIT change
# in the same commit, or the acceptance run is measuring a scope that no longer
# exists.
EXPECTED_ASK = [
	( "om5451-parents", "answered", 2 ),
	( "omcs2000-parents", "answered", 2 ),
	( "om5451-growth-duration", "refused", 0 ),
	( "jasmine85-descendant-under-100-days-blast-resistance", "partial", 1 ),
	( "jasmine85-parents", "refused", 0 ),
	( "om5451-market-price", "out_of_scope", 0 ),
]
EXPECTED_ASK_EXIT = 1

BASE_URL = "http://127.0.0.1:8080"
USER_AGENT = "WikiCropWeek11Acceptance/1.0 (thesis audit; read-only)"
SPECIAL_PAGES = { page for page in PAGES if page.startswith( "Special:" ) }
GATE_MARKER = "Permission error"
# One content marker per page, read from the rendered page as the demo account.
PAGE_MARKERS = {
	"Main_Page": 'id="firstHeading"',
	"Special:WikiKGReview": "wikikgreview",
	"Special:WikiKGAsk": "wikikg-ask-question",
	"Special:WikiKGReviewedGraph": "wikikg-graph-canvas",
}


def run( cmd: list[str], cwd: Path | None = None ) -> subprocess.CompletedProcess:
	return subprocess.run( cmd, cwd=cwd, capture_output=True, text=True, timeout=300 )


def compose( args: list[str] ) -> subprocess.CompletedProcess:
	return run( [ "docker", "compose", "-f", str( COMPOSE ), "--env-file", str( ENV_FILE ), *args ], cwd=DEPLOY )


def sha256( path: Path ) -> str:
	return hashlib.sha256( path.read_bytes() ).hexdigest()


def fetch( opener, url: str ) -> tuple[int, str]:
	try:
		with opener.open( url, timeout=20 ) as response:
			return response.status, response.read().decode( "utf-8", "replace" )
	except ( urllib.error.URLError, OSError ) as error:
		return 0, f"error: {error}"


def api_json( opener, params: dict, post: bool = False ) -> dict:
	url = context().base_url + "/w/api.php"
	if post:
		request = urllib.request.Request( url, data=urllib.parse.urlencode( params ).encode(),
			headers={ "Content-Type": "application/x-www-form-urlencoded" } )
	else:
		request = urllib.request.Request( url + "?" + urllib.parse.urlencode( params ) )
	with opener.open( request, timeout=20 ) as response:
		return json.loads( response.read().decode( "utf-8" ) )


def login( opener, user: str, password: str ) -> None:
	token = api_json( opener, {
		"action": "query", "meta": "tokens", "type": "login", "format": "json",
	} )["query"]["tokens"]["logintoken"]
	result = api_json( opener, {
		"action": "login", "lgname": user, "lgpassword": password,
		"lgtoken": token, "format": "json",
	}, post=True )
	status = result.get( "login", {} ).get( "result" )
	if status != "Success":
		raise RuntimeError( f"login failed: {status}" )


def page_verdict( page: str, anonymous: tuple[int, str], authed: tuple[int, str] ) -> tuple[bool, str]:
	"""Decide one page from its anonymous and authenticated responses.

	The anonymous special pages must show the permission wall, not the content,
	and the demo account must see that page's own marker. 200 alone proves
	nothing because MediaWiki returns 200 for the permission page too.
	"""
	anon_code, anon_body = anonymous
	auth_code, auth_body = authed
	marker = PAGE_MARKERS[ page ]
	whoops = "Whoops" in anon_body or "Whoops" in auth_body
	if page in SPECIAL_PAGES:
		anon_ok = anon_code == 200 and GATE_MARKER in anon_body and marker not in anon_body
		anon_detail = f"anon={anon_code}/{'gate' if anon_ok else 'gate-broken'}"
	else:
		anon_ok = anon_code == 200 and marker in anon_body
		anon_detail = f"anon={anon_code}/{'content' if anon_ok else 'content-missing'}"
	auth_ok = auth_code == 200 and marker in auth_body
	ok = anon_ok and auth_ok and not whoops
	detail = ( f"{anon_detail} authed={auth_code}/"
		f"{'marker' if auth_ok else 'marker-missing'} whoops={whoops}" )
	return ok, detail


def check_compose( results: list ) -> None:
	done = compose( [ "config", "--quiet" ] )
	results.append( (
		"compose-config",
		done.returncode == 0,
		f"exit={done.returncode} {done.stderr.strip()[:120]}",
	) )

	done = compose( [ "ps", "--format", "{{.Service}} {{.Status}}" ] )
	lines = [ line for line in done.stdout.splitlines() if line.strip() ]
	healthy = all( "healthy" in line for line in lines if line.startswith( ( "db ", "graph " ) ) )
	wiki = any( line.startswith( "wiki " ) and "Up" in line for line in lines )
	results.append( (
		"compose-ps",
		done.returncode == 0 and healthy and wiki,
		"; ".join( lines ),
	) )


def check_pages( results: list, user: str, password: str ) -> None:
	"""Check the four demo pages as the demo account, and the anonymous gate.

	HTTP 200 alone is not evidence: MediaWiki serves the permission-error page
	with status 200, so the old check passed while every special page was a wall.
	Each page must be reachable and carry its own content marker as the sysop,
	and every special page must be gated for an anonymous visitor.
	"""
	anonymous = urllib.request.build_opener()
	anonymous.addheaders = [ ( "User-Agent", USER_AGENT ) ]
	authed = urllib.request.build_opener(
		urllib.request.HTTPCookieProcessor( http.cookiejar.CookieJar() ) )
	authed.addheaders = [ ( "User-Agent", USER_AGENT ) ]
	try:
		login( authed, user, password )
	except ( urllib.error.URLError, OSError, RuntimeError, KeyError, json.JSONDecodeError ) as error:
		for page in PAGES:
			results.append( ( f"http-{page}", False, f"auth error: {error}" ) )
		return

	for page in PAGES:
		url = f"{context().base_url}/w/index.php/{page}"
		ok, detail = page_verdict( page, fetch( anonymous, url ), fetch( authed, url ) )
		results.append( ( f"http-{page}", ok, detail ) )


def _db_query( sql: str ) -> subprocess.CompletedProcess:
	return compose( [ "exec", "-T", "db", "sh", "-c",
		f'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE" -N -e "{sql}"' ] )


def check_store( results: list ) -> None:
	selected = context()
	sql = ( "SELECT (SELECT COUNT(*) FROM page), (SELECT COUNT(*) FROM wikikg_claim), "
		"(SELECT COUNT(*) FROM wikikg_snapshot), (SELECT COUNT(*) FROM wikikg_review_event);" )
	done = _db_query( sql )
	values = done.stdout.split()
	expected = [ str( value ) for value in selected.expected_store_counts ]
	ok = done.returncode == 0 and values == expected
	results.append( ( "store-counts", ok, f"page,claim,snapshot,event={values}" ) )

	if selected.schema_requires_flags:
		done = _db_query(
			"SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() "
			"AND table_name = 'wikikg_review_event' AND column_name = 'wikikg_flags';" )
		count = done.stdout.strip()
		results.append( ( "store-schema-flags", done.returncode == 0 and count == "1",
			f"wikikg_flags_columns={count or 'none'}" ) )

	done = _db_query(
		"SELECT e.wikikg_snapshot_id, e.wikikg_version FROM wikikg_review_event e "
		"JOIN (SELECT wikikg_snapshot_id AS s, MAX(wikikg_version) AS v "
		"FROM wikikg_review_event GROUP BY wikikg_snapshot_id) m "
		"ON e.wikikg_snapshot_id = m.s AND e.wikikg_version = m.v "
		"WHERE e.wikikg_status = 'approved' ORDER BY e.wikikg_snapshot_id;" )
	rows = [ line.split( "\t" ) for line in done.stdout.splitlines() if line.strip() ]
	if done.returncode == 0:
		digest = hashlib.sha256(
			json.dumps( rows, ensure_ascii=False, separators=( ",", ":" ) ).encode()
		).hexdigest()
		_OBSERVED[ "approved_set_sha256" ] = digest
		_OBSERVED[ "approved_count" ] = len( rows )
		if selected.approved_set_sha256 is not None:
			results.append( ( "store-approved-set", digest == selected.approved_set_sha256,
				f"approved={len( rows )} sha256={digest[:12]}" ) )
	else:
		results.append( ( "store-approved-set", False,
			f"query failed: {done.stderr.strip()[:100]}" ) )


def check_graph( results: list ) -> None:
	password = ""
	for line in ENV_FILE.read_text().splitlines():
		if line.startswith( "NEO4J_PASSWORD=" ):
			password = line.split( "=", 1 )[1]
	done = compose( [ "exec", "-T", "graph", "cypher-shell", "-u", "neo4j", "-p", password,
		"MATCH (c:WikiKGReviewedProjectionClaim) RETURN count(c) AS claims;" ] )
	claims = re.search( r"^\s*(\d+)\s*$", done.stdout, re.M )
	expected = str( context().expected_graph_claims )
	ok = done.returncode == 0 and claims is not None and claims.group( 1 ) == expected
	results.append( ( "graph-claims", ok, f"claims={claims.group(1) if claims else 'none'}" ) )

	done = compose( [ "exec", "-T", "graph", "cypher-shell", "-u", "neo4j", "-p", password,
		"MATCH (a:WikiKGReviewedProjectionActive {key: 'wikikg.reviewed-projection.active.v1'}) "
		"RETURN a.generation AS generation;" ] )
	generation = re.search( r'^\s*"?([0-9a-f]{64})"?\s*$', done.stdout, re.M )
	if done.returncode == 0 and generation is not None:
		_OBSERVED[ "active_generation" ] = generation.group( 1 )
		if context().active_generation is not None:
			results.append( ( "graph-active-generation",
				generation.group( 1 ) == context().active_generation,
				f"generation={generation.group(1)[:12]}" ) )


def ask_verdict( payload: dict, exit_code: int, surface, expected_exit: int ) -> list[tuple[str, bool, str]]:
	"""Compare an ask_live_check payload with the declared demo surface.

	Counting five matches is not evidence that the right five matched: moving the
	refusal to another question keeps the count at five and changes the demo. So
	every question's rendered status and citation count is compared, and the
	scope note is only allowed to appear when the surface is the declared one.
	"""
	questions = payload.get( "questions" )
	summary = payload.get( "summary" )
	if not isinstance( questions, list ) or not isinstance( summary, dict ):
		return [ ( "ask-live", False, f"exit={exit_code} payload has no questions or summary" ) ]

	by_id = {}
	for row in questions:
		if isinstance( row, dict ) and isinstance( row.get( "id" ), str ):
			by_id[ row["id"] ] = ( row.get( "actual" ), row.get( "citations" ) )

	matched = summary.get( "matched" )
	total = summary.get( "total" )
	mismatched = [ row["id"] for row in questions
		if isinstance( row, dict ) and row.get( "match" ) is False ]
	tool_ok = (
		exit_code == expected_exit
		and matched == 5
		and total == 6
		and summary.get( "all_match" ) is False
		and mismatched == [ "om5451-growth-duration" ]
	)
	note = " (Q3 refused by four-claim scope; expected 5 of 6)" if tool_ok else ""
	results = [ (
		"ask-live",
		tool_ok,
		f"exit={exit_code} matched={matched}/{total} "
		f"all_match={summary.get('all_match')} mismatch={mismatched}{note}",
	) ]

	drift = []
	for question_id, status, citations in surface:
		actual = by_id.get( question_id )
		if actual != ( status, citations ):
			drift.append(
				f"{question_id}: expected {status}/{citations} "
				f"actual {actual[0] if actual else 'missing'}/{actual[1] if actual else '-'}"
			)
	extra = sorted( set( by_id ) - { question_id for question_id, _, _ in surface } )
	statuses_ok = not drift and not extra
	detail = "; ".join( drift ) if drift else ", ".join(
		f"{question_id}={by_id[question_id][0]}/{by_id[question_id][1]}"
		for question_id, _, _ in surface
	)
	if extra:
		detail = f"{detail}; unexpected_ids={extra}" if detail else f"unexpected_ids={extra}"
	results.append( ( "ask-statuses", statuses_ok, detail ) )
	return results


def check_ask( results: list ) -> None:
	done = run( [ sys.executable, "-B", str( TOOLS / "ask_live_check.py" ),
		"--base-url", context().base_url,
		"--user", context().user,
		"--password-file", context().password_file, "--json" ] )
	try:
		payload = json.loads( done.stdout )
	except json.JSONDecodeError:
		results.append( ( "ask-live", False, f"exit={done.returncode} unparsable output" ) )
		results.append( ( "ask-statuses", False, "no payload" ) )
		return
	results.extend( ask_verdict( payload, done.returncode,
		context().ask_surface, context().ask_exit ) )


def check_boundary( results: list ) -> None:
	done = run( [ sys.executable, "-B", str( TOOLS / "ask_boundary_check.py" ),
		"--base-url", context().base_url,
		"--user", context().user,
		"--password-file", context().password_file ] )
	summary = next( ( line for line in done.stdout.splitlines() if line.startswith( "SUMMARY" ) ), "no summary" )
	passed = re.search( r"SUMMARY (\d+) of (\d+) boundary probes pass", summary )
	ok = (
		done.returncode == 0
		and passed is not None
		and passed.group( 1 ) == passed.group( 2 )
		and int( passed.group( 1 ) ) > 0
	)
	results.append( ( "ask-boundary", ok, summary ) )


def check_mini_v2( results: list ) -> None:
	receipt = json.loads( ( Path( context().mini_study_root ) / "mini-study-receipt.json" ).read_text() )
	canonical = json.dumps( receipt["questions"], ensure_ascii=False, sort_keys=True, separators=( ",", ":" ) )
	ok = (
		receipt["question_count"] == 16
		and receipt["question_set_sha256"] == context().study_sha256
		and hashlib.sha256( canonical.encode() ).hexdigest() == context().study_sha256
		and receipt["counts"]["graph"]["refused"] == 7
		and receipt["counts"]["text"]["refused"] == 6
	)
	results.append( (
		"mini-study-v2",
		ok,
		f"questions={receipt['question_count']} hash={receipt['question_set_sha256'][:12]} "
		f"graph={receipt['counts']['graph']['answered']}/{receipt['counts']['graph']['refused']} "
		f"text={receipt['counts']['text']['answered']}/{receipt['counts']['text']['refused']}",
	) )


def read_pins( root: Path = PACKAGE ) -> dict[str, str]:
	"""Read the file/sha256 pairs from the package's MANIFEST.sha256."""
	record = root / "MANIFEST.sha256"
	pins: dict[str, str] = {}
	name = None
	for line in record.read_text( encoding="utf-8" ).splitlines():
		line = line.strip()
		if line.startswith( "file:" ):
			name = line.split( ":", 1 )[ 1 ].strip()
		elif line.startswith( "sha256:" ) and name:
			pins[ name ] = line.split( ":", 1 )[ 1 ].strip()
			name = None
	return pins


def package_verdict( root: Path = PACKAGE ) -> list[tuple[str, bool, str]]:
	"""Verify a package against its own anchored pins, not against constants.

	The receipt hash and the file count live in MANIFEST.sha256, generated after
	the manifest and receipt. Hardcoding them in this tool meant a reissued
	package failed its own acceptance run (E-14, E-15). Reading the record makes
	the tool track a reissue and still fail on a tampered package, because the
	record is part of what ships.
	"""
	try:
		pins = read_pins( root )
	except OSError as error:
		return [
			( "package-manifest", False, f"unreadable MANIFEST.sha256: {error}" ),
			( "package-receipt", False, "no pin" ),
		]
	if not pins.get( "manifest.json" ) or not pins.get( "receipt.json" ):
		return [
			( "package-manifest", False, "MANIFEST.sha256 lacks a manifest or receipt pin" ),
			( "package-receipt", False, "no pin" ),
		]

	manifest_path = root / "manifest.json"
	receipt_path = root / "receipt.json"
	manifest_sha = sha256( manifest_path ) if manifest_path.is_file() else ""
	receipt_sha = sha256( receipt_path ) if receipt_path.is_file() else ""
	try:
		manifest = json.loads( manifest_path.read_text( encoding="utf-8" ) )
	except ( OSError, json.JSONDecodeError ) as error:
		return [
			( "package-manifest", False, f"manifest unreadable: {error}" ),
			( "package-receipt", receipt_sha == pins[ "receipt.json" ],
				f"receipt_sha256={receipt_sha[:16]}" ),
		]

	bad = [ item[ "path" ] for item in manifest[ "files" ]
		if not ( root / item[ "path" ] ).is_file()
		or sha256( root / item[ "path" ] ) != item[ "sha256" ] ]
	screenshots = [ item[ "path" ] for item in manifest[ "files" ]
		if item[ "path" ].startswith( "screenshots/" ) and item[ "path" ].endswith( ".png" ) ]
	manifest_ok = (
		manifest_sha == pins[ "manifest.json" ]
		and not bad
		and len( screenshots ) == 8
		and manifest[ "file_count" ] == len( manifest[ "files" ] )
	)
	return [
		( "package-manifest", manifest_ok,
			f"files={manifest.get('file_count')} screenshots={len(screenshots)} "
			f"mismatches={len(bad)} {bad[:3]} anchored={manifest_sha == pins['manifest.json']}" ),
		( "package-receipt", receipt_sha == pins[ "receipt.json" ],
			f"receipt_sha256={receipt_sha[:16]} pinned={pins['receipt.json'][:16]}" ),
	]


def check_package( results: list ) -> None:
	results.extend( package_verdict( Path( context().package_root ) ) )


def check_image( results: list ) -> None:
	selected = context()
	done = run( [ "docker", "image", "inspect", selected.image, "--format", "{{.Id}}" ] )
	image_id = done.stdout.strip()
	results.append( ( "image-id", done.returncode == 0 and image_id == selected.image, image_id[:19] ) )

	done = run( [ "docker", "run", "--rm", "--entrypoint", "md5sum", selected.image,
		"/var/www/html/w/extensions/WikiKGExtractor/src/AskAnswerer.php" ] )
	md5 = done.stdout.split()[0] if done.stdout.split() else "none"
	results.append( ( "image-asker-md5", done.returncode == 0 and md5 == selected.asker_md5, md5 ) )


def observe_environment() -> dict:
	"""Read the running target without trusting the selection."""
	observed: dict = {}
	done = compose( [ "ps", "-q", "wiki" ] )
	container = done.stdout.strip().splitlines()[0] if done.stdout.strip() else ""
	if container:
		info = run( [ "docker", "inspect", "--format",
			'{{.Image}}|{{index .Config.Labels "com.docker.compose.project"}}',
			container ] )
		if info.returncode == 0 and "|" in info.stdout:
			image, project = info.stdout.strip().split( "|", 1 )
			observed[ "image" ] = image
			observed[ "project" ] = project
	done = compose( [ "exec", "-T", "db", "sh", "-c", 'printf "%s" "$MARIADB_DATABASE"' ] )
	if done.returncode == 0:
		observed[ "database" ] = done.stdout.strip()
	done = compose( [ "port", "wiki", "80" ] )
	if done.returncode == 0 and done.stdout.strip():
		port = done.stdout.strip().splitlines()[0].rsplit( ":", 1 )[ -1 ]
		observed[ "base_url" ] = f"http://127.0.0.1:{port}"
	return observed


def write_setup_receipt( out_path: Path, selected, problems: list[str] ) -> None:
	out_path.parent.mkdir( parents=True, exist_ok=True )
	out_path.write_text( json.dumps( {
		"schema_version": "wikikg.week11.acceptance.receipt.v1",
		"generated_at": datetime.now( timezone.utc ).strftime( "%Y-%m-%dT%H:%M:%SZ" ),
		"overall": "setup_error",
		"passed": 0,
		"total": 0,
		"checks": [],
		"setup_error": problems,
		"inputs": {
			"image": selected.image,
			"asker_md5": selected.asker_md5,
			"study_sha256": selected.study_sha256,
			"context": acceptance_context.receipt_inputs( selected, _OBSERVED ),
		},
	}, ensure_ascii=False, indent=2 ) + "\n", encoding="utf-8" )


def main( argv: list[str] | None = None ) -> int:
	parser = argparse.ArgumentParser( description=__doc__ )
	parser.add_argument( "--output", default=str( Path.home() / "Study" / "Thesis" / "generated"
		/ "week11-acceptance-2026-11-16" / "acceptance.json" ) )
	parser.add_argument( "--user", default=None,
		help="must match the selected context; default is the context value" )
	parser.add_argument( "--password-file", default=None,
		help="must match the selected context; default is the context value" )
	parser.add_argument( "--context", default="",
		help="selected run context JSON; default is the frozen canonical demo" )
	args = parser.parse_args( argv )

	try:
		selected = ( acceptance_context.load_context( args.context )
			if args.context else acceptance_context.canonical_context() )
	except ValueError as error:
		print( f"setup error: {error}", file=sys.stderr )
		return 2
	select_context( selected )
	out = Path( args.output )

	credential_problems = acceptance_context.credential_mismatches(
		selected, args.user, args.password_file )
	if credential_problems:
		print( "setup error: credential override does not match the selected context",
			file=sys.stderr )
		for problem in credential_problems:
			print( f"setup error: {problem}", file=sys.stderr )
		write_setup_receipt( out, selected, credential_problems )
		print( f"receipt={out}" )
		return 2

	for required in ( COMPOSE, ENV_FILE, Path( selected.package_root ) / "manifest.json",
		Path( selected.package_root ) / "MANIFEST.sha256",
		Path( selected.mini_study_root ) / "mini-study-receipt.json",
		Path( selected.password_file ) ):
		if not required.exists():
			print( f"setup error: missing {required}", file=sys.stderr )
			return 2

	_OBSERVED.update( observe_environment() )
	problems = acceptance_context.binding_mismatches( selected, _OBSERVED )
	if problems:
		print( "setup error: selected context does not match the running environment", file=sys.stderr )
		for problem in problems:
			print( f"setup error: {problem}", file=sys.stderr )
		write_setup_receipt( out, selected, problems )
		print( f"receipt={out}" )
		return 2

	results: list[tuple[str, bool, str]] = []
	steps = [
		check_compose,
		# Schema and store identity are a precondition. They run before any
		# HTTP page traffic, so a candidate cannot be exercised against an
		# unmigrated database and then reported as a product failure.
		check_store,
		lambda r: check_pages( r, selected.user,
			Path( selected.password_file ).read_text( encoding="utf-8" ).strip() ),
		check_graph,
		check_ask,
		check_boundary,
		check_mini_v2,
		check_package,
		check_image,
	]
	try:
		for step in steps:
			step( results )
	except ( OSError, subprocess.SubprocessError, KeyError, json.JSONDecodeError ) as error:
		print( f"setup error: {error}", file=sys.stderr )
		return 2

	for name, ok, detail in results:
		print( f"{'PASS' if ok else 'FAIL'} {name}: {detail}" )

	passed = sum( 1 for _, ok, _ in results if ok )
	overall = passed == len( results )
	print( f"SUMMARY {passed} of {len(results)} checks pass" )

	receipt = {
		"schema_version": "wikikg.week11.acceptance.receipt.v1",
		"generated_at": datetime.now( timezone.utc ).strftime( "%Y-%m-%dT%H:%M:%SZ" ),
		"overall": "pass" if overall else "fail",
		"passed": passed,
		"total": len( results ),
		"checks": [ { "name": n, "pass": ok, "detail": d } for n, ok, d in results ],
		"inputs": {
			"image": selected.image,
			"asker_md5": selected.asker_md5,
			"study_sha256": selected.study_sha256,
			"package_receipt_sha256": read_pins(
				Path( selected.package_root ) ).get( "receipt.json", "" ),
			"context": acceptance_context.receipt_inputs( selected, _OBSERVED ),
		},
	}

	out.parent.mkdir( parents=True, exist_ok=True )
	out.write_text( json.dumps( receipt, ensure_ascii=False, indent=2 ) + "\n", encoding="utf-8" )
	print( f"receipt={out}" )
	return 0 if overall else 1


if __name__ == "__main__":
	raise SystemExit( main() )
