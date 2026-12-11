"""Run one catalog question once and emit one auditable, immutable record.

This is the deterministic engineering harness for the arm that answers through
the in-wiki Ask page. It runs exactly one login, one CSRF token read and one
question post. It never retries and never hides a failure: an exception is
recorded as status "error", timing is retained, and the process exits non-zero.

Records are append-only. An existing output path is refused before any network
call, so a later run cannot overwrite a success or a failure. The answer and
its evidence are captured as sanitized text so a second person can rescore the
case without the password, the CSRF token or the original HTML.

The fixed catalog is engineering evidence until a baseline or GraphRAG adapter
exists; this tool does not claim to be that adapter.

Example:
    python3 tools/question_run.py --question-id om5451-parents --attempt 1 \
        --identity /tmp/run-identity.json \
        --output /tmp/om5451-parents-a1.json
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import importlib.util
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
DEFAULT_CATALOG = TOOLS.parent / "protocol" / "week-11-questions.v1.json"
DEFAULT_PASSWORD_FILE = TOOLS.parents[2] / "deploy" / "private" / "sysop.txt"
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
HARNESS_VERSION = "wikikg.question-run.v2"
SUPPORTED_ARMS = ("ask-page",)
MAX_SENTENCES = 50
MAX_CITATIONS = 100
MAX_TEXT = 2000
TAG_RE = re.compile(r"<[^>]+>")


def _load_live_check():
    path = TOOLS / "ask_live_check.py"
    spec = importlib.util.spec_from_file_location("_wikikg_live_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


live = _load_live_check()


def catalog_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def configuration(base_url: str, catalog: Path, arm: str, user: str) -> dict[str, Any]:
    return {
        "arm": arm,
        "endpoint": base_url.rstrip("/"),
        "user": user,
        "catalog_sha256": catalog_digest(catalog),
        "catalog_name": catalog.name,
        "harness_version": HARNESS_VERSION,
    }


def _digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def case_identifier(question_id: str, config: dict[str, Any]) -> str:
    """Logical case: arm, question and configuration, never the attempt."""
    return _digest(
        {
            "arm": config["arm"],
            "question_id": question_id,
            "configuration": config,
        }
    )


def attempt_identifier(case_id: str, attempt: int, started_at: str) -> str:
    """Physical attempt: the logical case plus this run's attempt and start."""
    return _digest({"case_id": case_id, "attempt": attempt, "started_at": started_at})


def _text(fragment: str) -> str:
    return html_module.unescape(TAG_RE.sub("", fragment)).strip()[:MAX_TEXT]


def parse_answer(html_text: str) -> dict[str, Any]:
    """Extract bounded, sanitized answer text and evidence from the page."""
    sentences = [
        _text(fragment)
        for fragment in re.findall(
            r'<p class="wikikg-ask-sentence"[^>]*>(.*?)</p>', html_text, re.S
        )
    ]
    missing: list[str] = []
    reasons = re.search(
        r'<ul class="wikikg-question-reasons">(.*?)</ul>', html_text, re.S
    )
    if reasons is not None:
        missing = [
            _text(fragment)
            for fragment in re.findall(r"<li>(.*?)</li>", reasons.group(1), re.S)
        ]

    citations: list[dict[str, Any]] = []
    section = re.search(
        r'<section class="wikikg-ask-citations">(.*?)</section>', html_text, re.S
    )
    if section is not None:
        for block in re.findall(r"<li>(.*?)</li>", section.group(1), re.S):
            if "wikikg-question-source" not in block:
                continue
            span = re.search(r"<blockquote>(.*?)</blockquote>", block, re.S)
            href = re.search(
                r'class="wikikg-question-source"\s+href="([^"]+)"', block
            )
            values = [
                _text(item) for item in re.findall(r"<dd>(.*?)</dd>", block, re.S)
            ]
            snapshot = next(
                (value for value in values if re.fullmatch(r"[0-9a-f]{64}", value)), None
            )
            version = next(
                (int(value) for value in values if value.isdigit() and len(value) < 10),
                None,
            )
            offsets = next(
                (value for value in values if re.fullmatch(r"\d+-\d+", value)), None
            )
            revision = None
            if href is not None:
                revision_match = re.search(r"[?&]oldid=(\d+)", href.group(1))
                if revision_match is not None:
                    revision = int(revision_match.group(1))
            citations.append(
                {
                    "span": _text(span.group(1)) if span is not None else "",
                    "revision_id": revision,
                    "href": html_module.unescape(href.group(1)) if href is not None else None,
                    "snapshot_id": snapshot,
                    "review_version": version,
                    "offsets": offsets,
                }
            )
    return {
        "sentences": sentences[:MAX_SENTENCES],
        "citations": citations[:MAX_CITATIONS],
        "missing": missing,
        "snapshot_ids": sorted(
            {item["snapshot_id"] for item in citations if item["snapshot_id"]}
        ),
    }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def execute(
    client: Any,
    question: dict[str, str],
    attempt: int,
    config: dict[str, Any],
    password: str,
    identities: dict[str, Any] | None = None,
    started_at: str | None = None,
) -> dict[str, Any]:
    """Run one question once. Timing keys are always present.

    Stage boundaries: startup is outside this function, login is the login
    call, query is the CSRF read, post and parse. A failure still reports the
    elapsed time of the stage that failed.
    """
    started_at = started_at or _now()
    started = time.perf_counter()
    login_seconds = query_seconds = 0.0
    status = "error"
    error = None
    answer = {"sentences": [], "citations": [], "missing": [], "snapshot_ids": []}
    citations = 0
    try:
        login_started = time.perf_counter()
        try:
            client.login(config["user"], password)
        finally:
            login_seconds = time.perf_counter() - login_started

        query_started = time.perf_counter()
        try:
            token = client.csrf_token()
            html_text = client.ask(question["id"], token)
            answer = parse_answer(html_text)
            parsed = live.parse_status(html_text)
            status = parsed if parsed is not None else "unparsed"
            citations = len(answer["citations"]) or live.count_citations(html_text)
        finally:
            query_seconds = time.perf_counter() - query_started
    except Exception as caught:  # one failure is recorded, never retried
        error = f"{type(caught).__name__}: {caught}"
    total_seconds = time.perf_counter() - started
    finished_at = _now()
    case_id = case_identifier(question["id"], config)

    return {
        "schema_version": HARNESS_VERSION,
        "case_id": case_id,
        "run_id": attempt_identifier(case_id, attempt, started_at),
        "attempt_id": attempt_identifier(case_id, attempt, started_at),
        "arm": config["arm"],
        "question_id": question["id"],
        "attempt": attempt,
        "started_at": started_at,
        "finished_at": finished_at,
        "configuration": config,
        "identities": identities,
        "expected_status": question.get("expected"),
        "status": status,
        "match": error is None and status == question.get("expected"),
        "citations": citations,
        "answer": answer,
        "error": error,
        "timings_ms": {
            "startup": 0.0,
            "login": round(login_seconds * 1000, 3),
            "query": round(query_seconds * 1000, 3),
            "total": round(total_seconds * 1000, 3),
        },
        "redaction": {
            "password": "not_recorded",
            "csrf_token": "not_recorded",
        },
    }


def load_identities(path: str) -> dict[str, Any] | None:
    if not path:
        return None
    raw = Path(path).read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("identity must be a JSON object")
    for field in ("protocol_sha256", "data_sha256"):
        value = data.get(field)
        if value is not None and (
            not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
        ):
            raise ValueError(f"identity field {field} must be a lowercase hex digest")
    data["identity_file_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def _write_immutable(path: Path, text: str) -> None:
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question-id", required=True)
    parser.add_argument("--attempt", type=int, default=1)
    parser.add_argument("--arm", choices=SUPPORTED_ARMS, default="ask-page")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--user", default="WikiCropAdmin")
    parser.add_argument("--password-file", default=str(DEFAULT_PASSWORD_FILE))
    parser.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    parser.add_argument("--identity", default="")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--output", default="")
    args = parser.parse_args(argv)
    if args.attempt < 1:
        print("error: attempt must be at least 1", file=sys.stderr)
        return 2

    if args.output and Path(args.output).exists():
        print("error: output exists; attempt records are immutable", file=sys.stderr)
        return 3

    catalog_path = Path(args.catalog)
    try:
        questions = live.load_catalog(catalog_path)
    except Exception as caught:
        print(f"error: catalog unusable: {caught}", file=sys.stderr)
        return 2
    question = next((item for item in questions if item["id"] == args.question_id), None)
    if question is None:
        print(f"error: question not in catalog: {args.question_id}", file=sys.stderr)
        return 2

    config = configuration(args.base_url, catalog_path, args.arm, args.user)
    try:
        identities = load_identities(args.identity)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as caught:
        print(f"error: identity unusable: {type(caught).__name__}", file=sys.stderr)
        return 2
    try:
        password = Path(args.password_file).read_text(encoding="utf-8").strip()
        if not password:
            raise ValueError("empty password file")
    except Exception as caught:
        print(f"error: password file unusable: {type(caught).__name__}", file=sys.stderr)
        return 2

    startup_started = time.perf_counter()
    client = live.WikiClient(args.base_url, args.timeout)
    startup_ms = round((time.perf_counter() - startup_started) * 1000, 3)

    record = execute(
        client, question, args.attempt, config, password, identities=identities
    )
    record["timings_ms"]["startup"] = startup_ms
    text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        try:
            _write_immutable(Path(args.output), text)
        except FileExistsError:
            print("error: output exists; attempt records are immutable", file=sys.stderr)
            return 3
    print(text, end="")
    return 0 if record["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
