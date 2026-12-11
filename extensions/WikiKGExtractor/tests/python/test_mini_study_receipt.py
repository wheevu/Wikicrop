"""Receipt-contract checks for the deterministic week-11 mini-study tool.

The tool needs reviewed, source, and endpoint fixtures to run end to end, so
these checks import its pure helpers and build a receipt-shaped fixture from
the checked-in protocol instead of shelling out to ``main``.
"""

import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = ROOT / "protocol/week-11-mini-study.v1.json"
CATALOG_PATH = ROOT / "protocol/week-11-questions.v1.json"
TOOL_PATH = ROOT / "tools/mini_study.py"

PROTOCOL_SCHEMA = "wikikg.week11-mini-study.v1"
RECEIPT_SCHEMA = "wikikg.week11-mini-study.receipt.v1"
QUESTION_SET_SHA256 = (
    "6d102e8b24b65ab18d61e246f841d1a063662c25103f38b943a30f5f7ffa6bef"
)
QUESTION_IDS = [
    "om5451-parents",
    "omcs2000-parents",
    "om5451-growth-duration",
    "jasmine85-descendant-under-100-days-blast-resistance",
    "jasmine85-parents",
    "om5451-market-price",
    "om5451-parent-jasmine85",
    "om5451-parent-om2490",
    "omcs2000-parent-mrc19399",
    "omcs2000-parent-om1723",
]
ARM_NAMES = ("graph", "text")
STATUS_KEYS = {"answered", "partial", "refused", "out_of_scope", "unavailable"}
RECEIPT_KEYS = {
    "schema_version",
    "generated_at",
    "question_count",
    "question_set_sha256",
    "release",
    "release_watermark",
    "endpoint",
    "arms",
    "counts",
    "limitations",
}
FORBIDDEN_KEYS = {"label", "text", "question", "prompt"}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_json(path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def nested_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from nested_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from nested_keys(item)


def arm_entry(question):
    """The receipt stores ids and statuses, never question wording."""
    return {"id": question["id"], "status": question["reference_status"]}


def endpoint_entry(catalog_question, actual):
    expected = catalog_question["expected_status"]
    return {
        "id": catalog_question["id"],
        "expected": expected,
        "actual": actual,
        "citations": 0,
        "match": expected == actual,
    }


def build_receipt(tool, protocol, catalog):
    questions = protocol["questions"]
    actual = {question["id"]: question["reference_status"] for question in questions}
    arms = {
        name: {"questions": [arm_entry(question) for question in questions]}
        for name in ARM_NAMES
    }
    endpoint_questions = [
        endpoint_entry(question, actual[question["id"]])
        for question in catalog["questions"]
    ]
    return {
        "schema_version": RECEIPT_SCHEMA,
        "generated_at": "2026-11-16T00:00:00Z",
        "question_count": len(questions),
        "question_set_sha256": tool.sha256(tool.canonical(questions)),
        "release": protocol["release"],
        "release_watermark": protocol["release"]["watermark"],
        "endpoint": {
            "summary": {
                "matched": sum(1 for item in endpoint_questions if item["match"]),
                "total": len(endpoint_questions),
                "all_match": all(item["match"] for item in endpoint_questions),
            },
            "questions": endpoint_questions,
            "note": "Fixture endpoint; statuses replay the protocol reference statuses.",
        },
        "arms": arms,
        "counts": {name: tool.counts(arm) for name, arm in arms.items()},
        "limitations": [
            "Four-page demo corpus, four approved parentage claims, 45 snapshots.",
            "The text arm is fixed sentence retrieval, not a learned retriever.",
            "Raw counts only; no statistical significance is claimed.",
        ],
    }


class MiniStudyProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = load_json(PROTOCOL_PATH)
        cls.questions = cls.protocol["questions"]

    def test_protocol_loads_ten_unique_ids_in_order(self):
        self.assertEqual(self.protocol["schema_version"], PROTOCOL_SCHEMA)
        self.assertEqual(len(self.questions), 10)
        self.assertEqual([question["id"] for question in self.questions], QUESTION_IDS)
        self.assertEqual(len(set(QUESTION_IDS)), 10)

    def test_question_set_hash_matches_receipt_contract(self):
        independent = json.dumps(
            self.questions, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        self.assertEqual(
            hashlib.sha256(independent.encode("utf-8")).hexdigest(),
            QUESTION_SET_SHA256,
        )
        tool = load_module("mini_study_hash", TOOL_PATH)
        self.assertEqual(
            tool.sha256(tool.canonical(self.questions)), QUESTION_SET_SHA256
        )


class MiniStudyReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = load_module("mini_study_receipt", TOOL_PATH)
        cls.protocol = load_json(PROTOCOL_PATH)
        cls.catalog = load_json(CATALOG_PATH)
        cls.questions = cls.protocol["questions"]
        cls.receipt = build_receipt(cls.tool, cls.protocol, cls.catalog)

    def test_receipt_has_required_top_level_keys(self):
        self.assertTrue(RECEIPT_KEYS <= set(self.receipt))
        self.assertEqual(self.receipt["schema_version"], RECEIPT_SCHEMA)
        self.assertIsInstance(self.receipt["limitations"], list)
        self.assertTrue(self.receipt["limitations"])

    def test_question_count_and_hash_match_protocol(self):
        self.assertEqual(self.receipt["question_count"], len(self.questions))
        self.assertEqual(self.receipt["question_count"], 10)
        self.assertEqual(self.receipt["question_set_sha256"], QUESTION_SET_SHA256)

    def test_endpoint_has_six_catalog_questions(self):
        endpoint = self.receipt["endpoint"]["questions"]
        catalog_ids = [question["id"] for question in self.catalog["questions"]]
        self.assertEqual(len(catalog_ids), 6)
        self.assertEqual(len(endpoint), 6)
        self.assertEqual([item["id"] for item in endpoint], catalog_ids)
        self.assertEqual(len({item["id"] for item in endpoint}), 6)
        self.assertTrue(set(catalog_ids) <= set(QUESTION_IDS))
        self.assertEqual(self.receipt["endpoint"]["summary"]["total"], 6)

    def test_both_arms_cover_every_question_id_exactly_once(self):
        for name in ARM_NAMES:
            ids = [answer["id"] for answer in self.receipt["arms"][name]["questions"]]
            self.assertEqual(len(ids), 10, name)
            self.assertEqual(len(set(ids)), 10, name)
            self.assertEqual(ids, QUESTION_IDS, name)

    def test_counts_sum_to_question_count_per_arm(self):
        for name in ARM_NAMES:
            tally = self.receipt["counts"][name]
            self.assertEqual(set(tally), STATUS_KEYS, name)
            self.assertEqual(sum(tally.values()), 10, name)
            self.assertEqual(sum(tally.values()), len(self.questions), name)

    def test_receipt_stores_ids_and_statuses_only(self):
        for name in ARM_NAMES:
            for answer in self.receipt["arms"][name]["questions"]:
                self.assertEqual(set(answer), {"id", "status"}, name)
                self.assertIn(answer["status"], STATUS_KEYS)
                self.assertFalse(FORBIDDEN_KEYS & set(nested_keys(answer)))
        for entry in self.receipt["endpoint"]["questions"]:
            self.assertFalse(FORBIDDEN_KEYS & set(nested_keys(entry)))
        stored = self.tool.canonical(self.receipt)
        for question in self.questions:
            self.assertNotIn(question["label"], stored)


if __name__ == "__main__":
    unittest.main()
