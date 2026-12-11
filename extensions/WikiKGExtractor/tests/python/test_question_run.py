"""Tests for the bounded, replayable single-question harness."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "question_run.py"
SPEC = importlib.util.spec_from_file_location("question_run_under_test", TOOL)
assert SPEC is not None and SPEC.loader is not None
harness = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = harness
SPEC.loader.exec_module(harness)

CONFIG = {
    "arm": "ask-page",
    "endpoint": "http://127.0.0.1:8080",
    "user": "WikiCropAdmin",
    "catalog_sha256": "a" * 64,
    "catalog_name": "week-11-questions.v1.json",
    "harness_version": harness.HARNESS_VERSION,
}
QUESTION = {"id": "om5451-parents", "expected": "answered"}


class FakeClient:
    def __init__(
        self,
        html: str = "",
        error: Exception | None = None,
        csrf_error: Exception | None = None,
    ) -> None:
        self.html = html
        self.error = error
        self.csrf_error = csrf_error
        self.calls: list[str] = []

    def login(self, _user: str, _password: str) -> None:
        self.calls.append("login")

    def csrf_token(self) -> str:
        self.calls.append("csrf")
        if self.csrf_error is not None:
            raise self.csrf_error
        return "token-abc"

    def ask(self, _question_id: str, _token: str) -> str:
        self.calls.append("ask")
        if self.error is not None:
            raise self.error
        return self.html


def page(status: str, sentences: tuple[str, ...] = (), citations: int = 0) -> str:
    body = f'<div data-wikikg-ask-status="{status}"></div>'
    for sentence in sentences:
        body += f'<p class="wikikg-ask-sentence">{sentence}</p>'
    if citations:
        items = ""
        for index in range(citations):
            span = f"OM5451 được lai tạo từ Jasmine 85, đoạn {index}."
            items += (
                "<li><blockquote>" + span + "</blockquote>"
                '<a class="wikikg-question-source" href="/w/index.php?oldid=1376">source</a>'
                "<details><dl>"
                f"<dt>snapshot</dt><dd>{'b' * 64}</dd>"
                f"<dt>review</dt><dd>{index + 1}</dd>"
                "<dt>offsets</dt><dd>10-20</dd>"
                "</dl></details></li>"
            )
        body += (
            '<section class="wikikg-ask-citations"><ul>' + items + "</ul></section>"
        )
    return body


class QuestionRunTest(unittest.TestCase):
    def test_case_identity_is_stable_and_attempt_identity_is_not(self) -> None:
        first = harness.execute(
            FakeClient(page("answered", ("Một câu trả lời.",), citations=1)),
            QUESTION,
            1,
            CONFIG,
            "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        repeat = harness.execute(
            FakeClient(page("answered", ("Một câu trả lời.",), citations=1)),
            QUESTION,
            1,
            CONFIG,
            "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        later = harness.execute(
            FakeClient(page("answered")),
            QUESTION,
            2,
            CONFIG,
            "secret-password",
            started_at="2026-11-17T09:05:00.000000Z",
        )

        self.assertEqual(first["case_id"], repeat["case_id"])
        self.assertEqual(first["run_id"], repeat["run_id"])
        self.assertEqual(first["case_id"], later["case_id"])
        self.assertNotEqual(first["run_id"], later["run_id"])
        self.assertEqual(first["case_id"], harness.case_identifier("om5451-parents", CONFIG))

    def test_answer_and_evidence_are_sanitized_and_bounded(self) -> None:
        record = harness.execute(
            FakeClient(page("answered", ("<b>OM5451</b> có 2 bố mẹ.",), citations=2)),
            QUESTION,
            1,
            CONFIG,
            "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )

        self.assertEqual(record["status"], "answered")
        self.assertTrue(record["match"])
        self.assertEqual(record["answer"]["sentences"], ["OM5451 có 2 bố mẹ."])
        self.assertEqual(len(record["answer"]["citations"]), 2)
        first = record["answer"]["citations"][0]
        self.assertIn("Jasmine 85", first["span"])
        self.assertEqual(first["revision_id"], 1376)
        self.assertEqual(first["snapshot_id"], "b" * 64)
        self.assertEqual(first["review_version"], 1)
        self.assertEqual(first["offsets"], "10-20")
        self.assertEqual(record["answer"]["snapshot_ids"], ["b" * 64])

    def test_one_call_per_stage_and_timing_keys(self) -> None:
        client = FakeClient(page("answered", citations=1))
        record = harness.execute(
            client, QUESTION, 1, CONFIG, "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        self.assertEqual(client.calls, ["login", "csrf", "ask"])
        for key in ("startup", "login", "query", "total"):
            self.assertIn(key, record["timings_ms"])
            self.assertGreaterEqual(record["timings_ms"][key], 0.0)

    def test_refusal_and_out_of_scope_stay_distinct(self) -> None:
        refused = harness.execute(
            FakeClient(page("refused")),
            {"id": "jasmine85-parents", "expected": "refused"},
            1,
            CONFIG,
            "secret-password",
        )
        outside = harness.execute(
            FakeClient(page("out_of_scope")),
            {"id": "om5451-market-price", "expected": "out_of_scope"},
            1,
            CONFIG,
            "secret-password",
        )
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(outside["status"], "out_of_scope")
        self.assertTrue(refused["match"])
        self.assertTrue(outside["match"])

    def test_failure_during_query_keeps_query_elapsed(self) -> None:
        client = FakeClient(error=RuntimeError("backend down"))
        record = harness.execute(
            client, QUESTION, 2, CONFIG, "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )

        self.assertEqual(record["status"], "error")
        self.assertFalse(record["match"])
        self.assertIn("backend down", record["error"])
        self.assertEqual(record["citations"], 0)
        self.assertEqual(client.calls, ["login", "csrf", "ask"])
        self.assertGreaterEqual(record["timings_ms"]["login"], 0.0)
        self.assertGreaterEqual(record["timings_ms"]["query"], 0.0)
        self.assertGreaterEqual(
            record["timings_ms"]["total"],
            record["timings_ms"]["query"],
        )

    def test_failure_after_login_during_csrf_keeps_query_elapsed(self) -> None:
        client = FakeClient(csrf_error=RuntimeError("token endpoint down"))
        record = harness.execute(
            client, QUESTION, 1, CONFIG, "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        self.assertEqual(record["status"], "error")
        self.assertEqual(client.calls, ["login", "csrf"])
        self.assertIn("token endpoint down", record["error"])
        self.assertGreaterEqual(record["timings_ms"]["query"], 0.0)

    def test_unparsed_status_is_not_an_answer(self) -> None:
        record = harness.execute(
            FakeClient("<html></html>"), QUESTION, 1, CONFIG, "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        self.assertEqual(record["status"], "unparsed")
        self.assertFalse(record["match"])

    def test_password_and_token_are_redacted(self) -> None:
        record = harness.execute(
            FakeClient(page("answered", citations=1)),
            QUESTION,
            1,
            CONFIG,
            "secret-password",
            started_at="2026-11-17T09:00:00.000000Z",
        )
        serialized = json.dumps(record, ensure_ascii=False)
        self.assertNotIn("secret-password", serialized)
        self.assertNotIn("token-abc", serialized)
        self.assertEqual(record["redaction"]["password"], "not_recorded")
        self.assertEqual(record["redaction"]["csrf_token"], "not_recorded")

    def test_identities_are_recorded_with_file_digest(self) -> None:
        identity = {
            "candidate_image": "sha256:" + "c" * 64,
            "release": "engineering-candidate-2026-11-17",
            "protocol_sha256": "d" * 64,
            "data_sha256": "e" * 64,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "identity.json"
            path.write_text(json.dumps(identity), encoding="utf-8")
            loaded = harness.load_identities(str(path))
        self.assertEqual(loaded["release"], identity["release"])
        self.assertEqual(len(loaded["identity_file_sha256"]), 64)

        record = harness.execute(
            FakeClient(page("answered")), QUESTION, 1, CONFIG, "secret-password",
            identities=loaded, started_at="2026-11-17T09:00:00.000000Z",
        )
        self.assertEqual(record["identities"]["protocol_sha256"], "d" * 64)

    def test_existing_output_is_refused_before_any_work(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "attempt.json"
            output.write_text("existing record\n", encoding="utf-8")
            code = harness.main([
                "--question-id", "om5451-parents",
                "--output", str(output),
                "--password-file", str(Path(directory) / "missing-password"),
            ])
            self.assertEqual(code, 3)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing record\n")

    def test_arm_is_restricted(self) -> None:
        with self.assertRaises(SystemExit) as caught:
            harness.main(["--question-id", "om5451-parents", "--arm", "text"])
        self.assertEqual(caught.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
