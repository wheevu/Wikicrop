"""Offline tests for the week-11 mini-study tool and its receipt."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "mini_study.py"
SPEC = importlib.util.spec_from_file_location("mini_study", TOOL)
assert SPEC is not None and SPEC.loader is not None
mini_study = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mini_study)

PROTOCOL = Path(__file__).resolve().parents[2] / "protocol" / "week-11-mini-study.v1.json"
EXPECTED_HASH = "6d102e8b24b65ab18d61e246f841d1a063662c25103f38b943a30f5f7ffa6bef"
RECEIPT_ENV = "WIKIKG_MINI_STUDY_RECEIPT"
RECEIPT = Path(os.environ[RECEIPT_ENV]) if os.environ.get(RECEIPT_ENV) else None

EVIDENCE = {
    "page_title": "P",
    "revision_id": 1,
    "supporting_span": "OM5451 from Jasmine 85",
    "source_offset_start": 0,
    "source_offset_end": 22,
}
PAGE = {"title": "P", "revision_id": 1, "text": "OM5451 from Jasmine 85."}
CLAIM = {
    "snapshot_id": "a" * 64,
    "claim_id": "b" * 64,
    "subject": {"id": "OM5451"},
    "predicate": "CROSSBRED_FROM",
    "object": {"id": "Jasmine 85"},
    "evidence": [EVIDENCE],
}


class ProtocolTest(unittest.TestCase):
    def test_ten_unique_questions(self):
        protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
        ids = [question["id"] for question in protocol["questions"]]
        self.assertEqual(len(ids), 10)
        self.assertEqual(len(set(ids)), 10)

    def test_question_hash_is_recomputable(self):
        protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
        self.assertEqual(mini_study.sha256(mini_study.canonical(protocol["questions"])), EXPECTED_HASH)


class CitationTest(unittest.TestCase):
    def test_valid_citation_is_accepted(self):
        citation = {
            "page_title": "P", "revision_id": 1, "span": "OM5451",
            "offset_start": 0, "offset_end": 6,
        }
        self.assertEqual(mini_study.validate_citations([citation], {"P": PAGE}), (1, 0))

    def test_bad_offset_is_rejected(self):
        citation = {
            "page_title": "P", "revision_id": 1, "span": "OM5451",
            "offset_start": 1, "offset_end": 7,
        }
        self.assertEqual(mini_study.validate_citations([citation], {"P": PAGE}), (0, 1))

    def test_missing_page_is_rejected(self):
        citation = {
            "page_title": "Q", "revision_id": 1, "span": "x",
            "offset_start": 0, "offset_end": 1,
        }
        self.assertEqual(mini_study.validate_citations([citation], {"P": PAGE}), (0, 1))


class ArmTest(unittest.TestCase):
    def test_graph_parentage_uses_reviewed_claims(self):
        question = {
            "id": "q", "kind": "parentage", "subject": "OM5451",
            "predicate": "CROSSBRED_FROM",
        }
        answer = mini_study.graph_answer(question, [CLAIM])
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(len(answer["citations"]), 1)
        self.assertEqual(mini_study.validate_citations(answer["citations"], {"P": PAGE}), (1, 0))

    def test_graph_missing_claim_refuses(self):
        question = {
            "id": "q", "kind": "parentage", "subject": "Jasmine 85",
            "predicate": "CROSSBRED_FROM",
        }
        answer = mini_study.graph_answer(question, [CLAIM])
        self.assertEqual(answer["status"], "refused")
        self.assertEqual(answer["citations"], [])

    def test_text_claim_check_finds_the_passage(self):
        question = {
            "id": "q", "kind": "claim_check", "subject": "OM5451",
            "predicate": "CROSSBRED_FROM", "object": "Jasmine 85", "page": "P",
        }
        answer = mini_study.text_answer(question, {"P": PAGE})
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(mini_study.validate_citations(answer["citations"], {"P": PAGE}), (1, 0))


class CorrectnessTest(unittest.TestCase):
    def test_property_value_ignores_separator_and_whitespace(self):
        question = {
            "id": "q", "kind": "property", "reference_status": "answered",
            "reference_value": "95-105 ngày",
        }
        answer = {
            "status": "answered",
            "messages": [{
                "key": "wikikgask-sentence-property",
                "params": ["OM5451", "growth_duration", "95 – 105 ngày"],
            }],
        }
        self.assertTrue(mini_study.is_correct(question, answer))

    def test_property_value_rejects_a_different_range(self):
        question = {
            "id": "q", "kind": "property", "reference_status": "answered",
            "reference_value": "95-105 ngày",
        }
        answer = {
            "status": "answered",
            "messages": [{
                "key": "wikikgask-sentence-property",
                "params": ["OM5451", "growth_duration", "90-105 ngày"],
            }],
        }
        self.assertFalse(mini_study.is_correct(question, answer))


@unittest.skipUnless(RECEIPT is not None and RECEIPT.is_file(), "generated receipt not supplied")
class ReceiptTest(unittest.TestCase):
    def test_receipt_shape_and_hash(self):
        receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
        self.assertEqual(receipt["schema_version"], "wikikg.week11-mini-study.receipt.v1")
        self.assertEqual(receipt["question_count"], 10)
        self.assertEqual(
            receipt["question_set_sha256"],
            mini_study.sha256(mini_study.canonical(receipt["questions"])),
        )
        self.assertIn("arms", receipt)
        self.assertIn("counts", receipt)
        for question in receipt["arms"]["graph"]["questions"]:
            self.assertEqual(question["citations_invalid"], 0)
        for question in receipt["arms"]["text"]["questions"]:
            self.assertEqual(question["citations_invalid"], 0)


if __name__ == "__main__":
    unittest.main()
