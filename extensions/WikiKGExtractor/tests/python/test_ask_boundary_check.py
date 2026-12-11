"""Offline tests for boundary probe 5 of the Ask page check.

The old probe asserted that a string which appears in no claim was absent from
the answer, so it could never fail. These tests pin the refusal, the leak check,
and the non-vacuity control that makes the absence meaningful.
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "ask_boundary_check.py"
SPEC = importlib.util.spec_from_file_location("ask_boundary_check", TOOL)
assert SPEC is not None and SPEC.loader is not None
boundary = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(boundary)

REFUSAL = (
    '<section class="wikikg-question-result" data-wikikg-ask-status="refused">'
    "<p>No approved claim records OM5451 with growth_duration.</p></section>"
)
ARTICLE = "Thời gian sinh trưởng 95 – 105 ngày, tùy vùng và mùa vụ."


class PendingProbeTest(unittest.TestCase):
    def test_refusal_with_control_value_passes(self):
        ok, detail = boundary.evaluate_pending_probe("refused", REFUSAL, ARTICLE)
        self.assertTrue(ok, detail)
        self.assertIn("control_value=95 – 105 ngày", detail)
        self.assertIn("leaked=[]", detail)

    def test_answered_status_fails(self):
        ok, detail = boundary.evaluate_pending_probe("answered", REFUSAL, ARTICLE)
        self.assertFalse(ok, detail)
        self.assertIn("status=answered", detail)

    def test_missing_status_fails(self):
        ok, detail = boundary.evaluate_pending_probe(None, REFUSAL, ARTICLE)
        self.assertFalse(ok, detail)
        self.assertIn("status=none", detail)

    def test_store_form_leak_fails(self):
        page = REFUSAL.replace("No approved", "Pending: 95-105 ngày. No approved")
        ok, detail = boundary.evaluate_pending_probe("refused", page, ARTICLE)
        self.assertFalse(ok, detail)
        self.assertIn("95-105 ngày", detail)

    def test_article_form_leak_fails(self):
        page = REFUSAL.replace("No approved", "Article says 95 – 105 ngày. No approved")
        ok, detail = boundary.evaluate_pending_probe("refused", page, ARTICLE)
        self.assertFalse(ok, detail)
        self.assertIn("leaked=['95 – 105 ngày']", detail)

    def test_absent_control_value_fails_so_the_probe_cannot_pass_vacuously(self):
        # This is the regression: with no control text, the old probe passed
        # because the needle appeared nowhere in the first place.
        ok, detail = boundary.evaluate_pending_probe("refused", REFUSAL, "")
        self.assertFalse(ok, detail)
        self.assertIn("control_value=absent", detail)

    def test_control_matches_the_store_form_too(self):
        ok, detail = boundary.evaluate_pending_probe(
            "refused", REFUSAL, "Claim row: growth_duration 95-105 ngày"
        )
        self.assertTrue(ok, detail)
        self.assertIn("control_value=95-105 ngày", detail)


if __name__ == "__main__":
    unittest.main()
