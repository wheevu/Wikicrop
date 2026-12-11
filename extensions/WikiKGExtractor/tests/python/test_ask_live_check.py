"""Offline tests for the live Ask acceptance tool."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "ask_live_check.py"
SPEC = importlib.util.spec_from_file_location("ask_live_check", TOOL)
assert SPEC is not None and SPEC.loader is not None
ask_live_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ask_live_check)


def result_html(status: str, citations: int = 0) -> str:
    anchors = "".join(
        '<a class="wikikg-question-source" href="#">source</a>' for _ in range(citations)
    )
    return (
        f'<section class="wikikg-question-result" data-wikikg-ask-status="{status}">'
        f"{anchors}</section>"
    )


class ParseTest(unittest.TestCase):
    def test_parse_status_reads_the_result_attribute(self):
        self.assertEqual(ask_live_check.parse_status(result_html("answered")), "answered")

    def test_parse_status_returns_none_without_a_result_block(self):
        self.assertIsNone(ask_live_check.parse_status("<p>no result</p>"))

    def test_parse_status_uses_the_first_result(self):
        html = result_html("partial") + result_html("answered")
        self.assertEqual(ask_live_check.parse_status(html), "partial")

    def test_count_citations_counts_only_source_anchors(self):
        self.assertEqual(ask_live_check.count_citations(result_html("answered", 2)), 2)
        self.assertEqual(ask_live_check.count_citations(result_html("refused")), 0)


class BuildResultsTest(unittest.TestCase):
    def test_compare_and_count_per_question(self):
        catalog = [
            {"id": "q1", "expected": "answered"},
            {"id": "q2", "expected": "refused"},
            {"id": "q3", "expected": "out_of_scope"},
        ]
        pages = {
            "q1": result_html("answered", 2),
            "q2": result_html("answered", 1),
        }
        results = ask_live_check.build_results(catalog, pages)
        self.assertEqual([r["match"] for r in results], [True, False, False])
        self.assertEqual([r["citations"] for r in results], [2, 1, 0])
        self.assertIsNone(results[2]["actual"])


class CatalogTest(unittest.TestCase):
    def write(self, payload):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        with handle:
            json.dump(payload, handle)
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)

    def test_valid_catalog_returns_id_and_expected(self):
        path = self.write({
            "schema_version": ask_live_check.EXPECTED_CATALOG_VERSION,
            "questions": [
                {"id": "om5451-parents", "expected_status": "answered"},
                {"id": "om5451-market-price", "expected_status": "out_of_scope"},
            ],
        })
        self.assertEqual(ask_live_check.load_catalog(path), [
            {"id": "om5451-parents", "expected": "answered"},
            {"id": "om5451-market-price", "expected": "out_of_scope"},
        ])

    def test_wrong_schema_version_is_refused(self):
        path = self.write({"schema_version": "other", "questions": [
            {"id": "q1", "expected_status": "answered"},
        ]})
        with self.assertRaises(ValueError):
            ask_live_check.load_catalog(path)

    def test_unknown_expected_status_is_refused(self):
        path = self.write({
            "schema_version": ask_live_check.EXPECTED_CATALOG_VERSION,
            "questions": [{"id": "q1", "expected_status": "probably"}],
        })
        with self.assertRaises(ValueError):
            ask_live_check.load_catalog(path)

    def test_empty_question_list_is_refused(self):
        path = self.write({
            "schema_version": ask_live_check.EXPECTED_CATALOG_VERSION,
            "questions": [],
        })
        with self.assertRaises(ValueError):
            ask_live_check.load_catalog(path)


if __name__ == "__main__":
    unittest.main()
