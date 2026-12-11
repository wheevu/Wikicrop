#!/usr/bin/env python3
"""Live acceptance check for the week-11 six-question Ask page.

Read-only: logs in through api.php, loads Special:WikiKGAsk, posts each catalog
question, and compares the rendered status with the catalog's expected_status.

Exit codes:
  0  all six questions match the catalog
  1  at least one status differs
  2  setup, authentication, or transport error

The sysop password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "protocol" / "week-11-questions.v1.json"
DEFAULT_PASSWORD_FILE = REPO_ROOT / "deploy" / "private" / "sysop.txt"
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
USER_AGENT = "WikiCropAskLiveCheck/1.0 (thesis audit; read-only)"
STATUS_RE = re.compile(r'data-wikikg-ask-status="([a-z_]+)"')
CITATION_RE = re.compile(r'class="wikikg-question-source"')
ALLOWED_STATUSES = {"answered", "partial", "refused", "out_of_scope", "stale", "unavailable"}
EXPECTED_CATALOG_VERSION = "wikikg.week11-questions.v1"


def load_catalog(path: Path) -> list[dict[str, str]]:
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if catalog.get("schema_version") != EXPECTED_CATALOG_VERSION:
        raise ValueError("catalog schema version is not the week-11 contract")
    questions = catalog.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("catalog has no questions")
    parsed = []
    for question in questions:
        question_id = question.get("id")
        expected = question.get("expected_status")
        if not isinstance(question_id, str) or expected not in ALLOWED_STATUSES:
            raise ValueError(f"catalog question is invalid: {question_id!r}")
        parsed.append({"id": question_id, "expected": expected})
    return parsed


def parse_status(html: str) -> str | None:
    match = STATUS_RE.search(html)
    return match.group(1) if match else None


def count_citations(html: str) -> int:
    return len(CITATION_RE.findall(html))


class WikiClient:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.opener.addheaders = [("User-Agent", USER_AGENT)]

    def _open(self, path: str, data: dict[str, str] | None = None) -> str:
        url = self.base + path
        if data is None:
            request = urllib.request.Request(url)
        else:
            request = urllib.request.Request(
                url,
                data=urllib.parse.urlencode(data).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        with self.opener.open(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8", "replace")

    def _api(self, params: dict[str, str], post: bool = False) -> dict:
        if post:
            raw = self._open("/w/api.php", params)
        else:
            raw = self._open("/w/api.php?" + urllib.parse.urlencode(params))
        return json.loads(raw)

    def login(self, user: str, password: str) -> None:
        token = self._api({
            "action": "query", "meta": "tokens", "type": "login", "format": "json",
        })["query"]["tokens"]["logintoken"]
        result = self._api({
            "action": "login", "lgname": user, "lgpassword": password,
            "lgtoken": token, "format": "json",
        }, post=True)
        status = result.get("login", {}).get("result")
        if status != "Success":
            raise RuntimeError(f"login failed: {status}")

    def csrf_token(self) -> str:
        return self._api({
            "action": "query", "meta": "tokens", "type": "csrf", "format": "json",
        })["query"]["tokens"]["csrftoken"]

    def ask(self, question_id: str, token: str) -> str:
        return self._open("/w/index.php/Special:WikiKGAsk", {
            "question": question_id, "wpEditToken": token,
        })


def build_results(catalog: list[dict[str, str]], pages: dict[str, str]) -> list[dict[str, object]]:
    results = []
    for question in catalog:
        html = pages.get(question["id"], "")
        actual = parse_status(html)
        results.append({
            "id": question["id"],
            "expected": question["expected"],
            "actual": actual,
            "citations": count_citations(html),
            "match": actual == question["expected"],
        })
    return results


def run(args: argparse.Namespace) -> int:
    try:
        catalog = load_catalog(Path(args.catalog))
        password = Path(args.password_file).read_text(encoding="utf-8").strip()
        if not password:
            raise ValueError("password file is empty")
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"setup error: {error}", file=sys.stderr)
        return 2

    client = WikiClient(args.base_url, args.timeout)
    try:
        client.login(args.user, password)
        token = client.csrf_token()
        pages = {question["id"]: client.ask(question["id"], token) for question in catalog}
        results = build_results(catalog, pages)
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, RuntimeError, KeyError, json.JSONDecodeError) as error:
        print(f"transport error: {error}", file=sys.stderr)
        return 2

    matched = sum(1 for result in results if result["match"])
    summary = {"matched": matched, "total": len(results), "all_match": matched == len(results)}
    if args.json:
        print(json.dumps({
            "base_url": args.base_url, "user": args.user,
            "questions": results, "summary": summary,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"{'question':<52} {'expected':<12} {'actual':<12} {'cites':>5}  result")
        print("-" * 98)
        for result in results:
            print(
                f"{result['id']:<52} {result['expected']:<12} "
                f"{str(result['actual']):<12} {result['citations']:>5}  "
                f"{'ok' if result['match'] else 'MISMATCH'}"
            )
        print("-" * 98)
        print(f"{matched}/{len(results)} match the catalog")
    return 0 if summary["all_match"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--user", default="WikiCropAdmin")
    parser.add_argument("--password-file", default=str(DEFAULT_PASSWORD_FILE))
    parser.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    return run(parser.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
