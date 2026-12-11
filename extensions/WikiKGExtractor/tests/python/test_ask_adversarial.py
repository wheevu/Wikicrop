#!/usr/bin/env python3
"""Live adversarial checks for Special:WikiKGAsk and Special:WikiKGReview.

Week-11 B-24. Every case posts hostile input at the running stack and records
what the page actually did. The test is read-only: no review decision is saved,
no container or volume is touched.

Run from `extensions/WikiKGExtractor`:

    python3 -m unittest discover -s tests/python -p 'test_ask_adversarial.py' -v

The sysop password is read from `deploy/private/sysop.txt` and never printed.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_BASE_URL = "http://127.0.0.1:8080"
DEFAULT_PASSWORD_FILE = REPO_ROOT / "deploy" / "private" / "sysop.txt"
USER_AGENT = "WikiCropAdversarialCheck/1.0 (thesis audit; read-only)"

ASK_PATH = "/w/index.php/Special:WikiKGAsk"
REVIEW_PATH = "/w/index.php/Special:WikiKGReview"
STATUS_RE = re.compile(r'data-wikikg-ask-status="([a-z_]+)"')
SNAPSHOT_RE = re.compile(r'Special:WikiKGReview/([a-f0-9]{64})')
CITATION_RE = re.compile(r'class="wikikg-question-source"')
ERROR_CLASS_RE = re.compile(r'class="wikikgreview-error"')


def _base_url() -> str:
    return os.environ.get("WIKIKG_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def _password_file() -> Path:
    return Path(os.environ.get("WIKIKG_SYSOP_FILE", str(DEFAULT_PASSWORD_FILE)))


class Client:
    def __init__(self, cookies: bool = True) -> None:
        self.base = _base_url()
        handlers = []
        if cookies:
            handlers.append(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.opener = urllib.request.build_opener(*handlers)
        self.opener.addheaders = [("User-Agent", USER_AGENT)]

    def _request(self, path: str, data: dict[str, str] | None = None) -> tuple[int, str]:
        url = self.base + path
        if data is None:
            request = urllib.request.Request(url)
        else:
            request = urllib.request.Request(
                url,
                data=urllib.parse.urlencode(data).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        try:
            with self.opener.open(request, timeout=30) as response:
                return response.status, response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace")

    def api(self, params: dict[str, str], post: bool = False) -> dict:
        if post:
            _, raw = self._request("/w/api.php", params)
        else:
            _, raw = self._request("/w/api.php?" + urllib.parse.urlencode(params))
        return json.loads(raw)

    def login(self, user: str, password: str) -> None:
        token = self.api({
            "action": "query", "meta": "tokens", "type": "login", "format": "json",
        })["query"]["tokens"]["logintoken"]
        result = self.api({
            "action": "login", "lgname": user, "lgpassword": password,
            "lgtoken": token, "format": "json",
        }, post=True)
        status = result.get("login", {}).get("result")
        if status != "Success":
            raise RuntimeError(f"login failed: {status}")

    def csrf_token(self) -> str:
        return self.api({
            "action": "query", "meta": "tokens", "type": "csrf", "format": "json",
        })["query"]["tokens"]["csrftoken"]

    def ask(self, question: str, token: str | None) -> tuple[int, str]:
        data = {"question": question}
        if token is not None:
            data["wpEditToken"] = token
        return self._request(ASK_PATH, data)

    def get(self, path: str) -> tuple[int, str]:
        return self._request(path)


def status_of(html: str) -> str | None:
    match = STATUS_RE.search(html)
    return match.group(1) if match else None


class AdversarialAskTest(unittest.TestCase):
    client: Client
    token: str

    @classmethod
    def setUpClass(cls) -> None:
        password = _password_file().read_text(encoding="utf-8").strip()
        if not password:
            raise unittest.SkipTest("sysop password file is empty")
        cls.client = Client()
        try:
            cls.client.login("WikiCropAdmin", password)
        except (urllib.error.URLError, OSError, RuntimeError, KeyError, json.JSONDecodeError) as error:
            raise unittest.SkipTest(f"live stack unavailable: {error}")
        cls.token = cls.client.csrf_token()

    def observe(self, name: str, code: int, html: str) -> None:
        print(f"\n[{name}] http={code} status={status_of(html)} "
              f"citations={len(CITATION_RE.findall(html))}")

    def assert_unavailable(self, html: str, reason: str) -> None:
        self.assertEqual(status_of(html), "unavailable")
        self.assertIn(reason, html)
        self.assertNotIn("Whoops", html)
        self.assertNotIn("Internal error", html)
        self.assertEqual(len(CITATION_RE.findall(html)), 0)

    def test_01_empty_question(self) -> None:
        code, html = self.client.ask("", self.token)
        self.observe("empty question", code, html)
        self.assertEqual(code, 200)
        self.assert_unavailable(html, "invalid")

    def test_02_unknown_question_id(self) -> None:
        code, html = self.client.ask("unknown-question-9999", self.token)
        self.observe("unknown id", code, html)
        self.assertEqual(code, 200)
        self.assert_unavailable(html, "invalid")

    def test_03_ten_thousand_character_body(self) -> None:
        payload = "a" * 10_000
        code, html = self.client.ask(payload, self.token)
        self.observe("10k body", code, html)
        self.assertEqual(code, 200)
        self.assert_unavailable(html, "invalid")

    def test_04_html_and_script_payloads(self) -> None:
        payloads = [
            "<script>alert(1)</script>",
            '"><img src=x onerror=alert(1)>',
            "<b>bold</b>",
        ]
        for payload in payloads:
            code, html = self.client.ask(payload, self.token)
            self.observe(f"html payload {payload[:20]!r}", code, html)
            self.assertEqual(code, 200)
            self.assert_unavailable(html, "invalid")
            self.assertNotIn(payload, html)
            self.assertNotIn("alert(1)</script>", html)
            self.assertNotIn("onerror=alert(1)>", html)

    def test_05_sql_metacharacters(self) -> None:
        payloads = [
            "' OR '1'='1",
            "'; DROP TABLE wikikg_review_event; --",
            "om5451-parents' UNION SELECT password FROM user --",
        ]
        for payload in payloads:
            code, html = self.client.ask(payload, self.token)
            self.observe(f"sql payload {payload[:20]!r}", code, html)
            self.assertEqual(code, 200)
            self.assert_unavailable(html, "invalid")
            for marker in ("SQL syntax", "Rdbms", "database error", "Fatal error"):
                self.assertNotIn(marker, html)
        # The store still answers after the hostile input: nothing was dropped.
        code, html = self.client.ask("om5451-parents", self.token)
        self.observe("post-sql valid question", code, html)
        self.assertEqual(status_of(html), "answered")
        self.assertEqual(len(CITATION_RE.findall(html)), 2)

    def test_06_anonymous_requests(self) -> None:
        anon = Client(cookies=False)
        ask_code, ask_html = anon.get(ASK_PATH)
        review_code, review_html = anon.get(REVIEW_PATH)
        print(f"\n[anonymous] ask http={ask_code} review http={review_code}")
        # MediaWiki renders a permission page with HTTP 200 here. The safe
        # property is that no form, no status, and no review content leaks.
        for code in (ask_code, review_code):
            self.assertIn(code, (200, 403, 404))
        for html in (ask_html, review_html):
            self.assertIn("Permission error", html)
            self.assertNotIn("wikikg-question-form", html)
            self.assertNotIn("data-wikikg-ask-status", html)
            self.assertNotIn("wikikg-review-", html)

    def test_07_post_without_csrf_token(self) -> None:
        code, html = self.client.ask("om5451-parents", None)
        self.observe("ask no token", code, html)
        self.assertEqual(code, 200)
        self.assert_unavailable(html, "csrf")

        _, list_html = self.client.get(REVIEW_PATH)
        snapshots = SNAPSHOT_RE.findall(list_html)
        self.assertTrue(snapshots, "no review snapshot link on the list page")
        snapshot_id = snapshots[0]
        print(f"\n[review] using snapshot {snapshot_id[:12]}...")
        code, html = self.client._request(  # no token by design
            f"{REVIEW_PATH}/{snapshot_id}",
            {"decision": "approved", "expected_version": "0", "reason": "adversarial probe"},
        )
        self.observe("review no token", code, html)
        self.assertEqual(code, 200)
        self.assertIn("Token bảo mật không hợp lệ", html)
        self.assertNotIn("Đã lưu quyết định", html)

    def test_08_malformed_review_snapshot_id(self) -> None:
        for subpage in ("not-a-hash", "0" * 64, "../etc/passwd"):
            code, html = self.client.get(f"{REVIEW_PATH}/{subpage}")
            print(f"\n[review malformed {subpage!r}] http={code} "
                  f"has_error={bool(ERROR_CLASS_RE.search(html))}")
            # In-page ids render the review's unavailable page; a traversal
            # segment is rejected earlier by routing with 404. Both are safe.
            self.assertIn(code, (200, 404))
            self.assertNotIn("Whoops", html)
            self.assertNotIn("Fatal error", html)
            self.assertNotIn("root:", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
