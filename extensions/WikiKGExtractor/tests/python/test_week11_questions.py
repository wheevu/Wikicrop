"""Catalog checks for the week-11 six-question assistant demo."""

import hashlib
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "protocol/week-11-questions.v1.json"

SCHEMA_VERSION = "wikikg.week11-questions.v1"
QUESTION_KEYS = {
    "id",
    "label",
    "kind",
    "expected_status",
    "expected_objects",
    "required_predicates",
    "notes",
}
ALLOWED_KINDS = {"parentage", "property", "cross_reference", "missing", "out_of_scope"}
ALLOWED_STATUSES = {"answered", "partial", "refused", "out_of_scope"}
REQUIRED_IDS = {
    "om5451-parents",
    "omcs2000-parents",
    "om5451-growth-duration",
    "jasmine85-descendant-under-100-days-blast-resistance",
    "jasmine85-parents",
    "om5451-market-price",
}

OM5451_SENTENCE = (
    "Giống lúa OM5451 được lai tạo từ 2 giống lúa Jasmine 85 và OM2490."
)
OMCS2000_SENTENCE = "OMCS2000 được chọn tạo từ tổ hợp lai OM1723/MRC19399."


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_catalog():
    with CATALOG_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def page(title, text, page_id):
    return {
        "title": title,
        "kind": "variety",
        "crop": "Lúa",
        "text": text,
        "wikitext": text,
        "page_id": page_id,
        "revision_id": 1,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def by_id(catalog):
    return {question["id"]: question for question in catalog["questions"]}


class Week11CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()
        cls.questions = cls.catalog["questions"]
        cls.by_id = by_id(cls.catalog)

    def test_schema_version_and_question_count(self):
        self.assertEqual(self.catalog["schema_version"], SCHEMA_VERSION)
        self.assertEqual(len(self.questions), 6)

    def test_every_question_has_the_required_shape(self):
        for question in self.questions:
            self.assertEqual(set(question), QUESTION_KEYS)
            self.assertIsInstance(question["id"], str)
            self.assertTrue(question["id"].strip())
            self.assertTrue(question["label"].strip())
            self.assertIsInstance(question["expected_objects"], list)
            self.assertIsInstance(question["required_predicates"], list)
            self.assertTrue(question["notes"].strip())

    def test_ids_are_unique_and_known(self):
        ids = [question["id"] for question in self.questions]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), REQUIRED_IDS)

    def test_kinds_and_statuses_are_allowed(self):
        for question in self.questions:
            self.assertIn(question["kind"], ALLOWED_KINDS)
            self.assertIn(question["expected_status"], ALLOWED_STATUSES)

    def test_confident_answers_are_reserved_for_supported_questions(self):
        self.assertEqual(self.by_id["om5451-parents"]["expected_status"], "answered")
        self.assertEqual(self.by_id["omcs2000-parents"]["expected_status"], "answered")
        self.assertEqual(self.by_id["om5451-growth-duration"]["expected_status"], "answered")
        self.assertEqual(
            self.by_id["om5451-growth-duration"]["expected_objects"], ["95-105 ngày"]
        )

        cross_reference = self.by_id["jasmine85-descendant-under-100-days-blast-resistance"]
        self.assertEqual(cross_reference["kind"], "cross_reference")
        self.assertIn(cross_reference["expected_status"], {"partial", "refused"})
        self.assertEqual(cross_reference["expected_objects"], [])
        self.assertIn("reviewed release", cross_reference["notes"])
        self.assertIn("numeric_uncertain", cross_reference["notes"])

        missing = self.by_id["jasmine85-parents"]
        self.assertEqual(missing["kind"], "missing")
        self.assertEqual(missing["expected_status"], "refused")
        self.assertEqual(missing["expected_objects"], [])
        self.assertIn("chưa đủ bằng chứng", missing["notes"])

        outside = self.by_id["om5451-market-price"]
        self.assertEqual(outside["kind"], "out_of_scope")
        self.assertEqual(outside["expected_status"], "out_of_scope")
        self.assertEqual(outside["expected_objects"], [])


class Week11ParentageFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = load_module("week11_parentage", ROOT / "bin/kg_worker_2_4_0.py")
        cls.catalog = load_catalog()
        cls.by_id = by_id(cls.catalog)
        pages = [
            page("Lúa OM5451", OM5451_SENTENCE, 1),
            page("Lúa OMCS2000", OMCS2000_SENTENCE, 2),
        ]
        entities = [cls.worker.worker.heuristic_entity(item) for item in pages]
        cls.document = cls.worker.create_candidate_claims(
            entities,
            pages,
            extraction_method="rules",
            extractor_version=cls.worker.EXTRACTOR_VERSION,
        )

    def parents(self, subject):
        return {
            claim["object"]["id"]
            for claim in self.document["claims"]
            if claim["predicate"] == "CROSSBRED_FROM"
            and claim["subject"]["id"] == subject
        }

    def test_fixture_emits_exactly_two_edges_per_variety(self):
        edges = [
            claim
            for claim in self.document["claims"]
            if claim["predicate"] == "CROSSBRED_FROM"
        ]
        self.assertEqual(len(edges), 4)

    def test_om5451_parents_match_catalog(self):
        expected = set(self.by_id["om5451-parents"]["expected_objects"])
        self.assertEqual(self.parents("OM5451"), expected)
        self.assertEqual(expected, {"Jasmine 85", "OM2490"})

    def test_omcs2000_parents_match_catalog(self):
        expected = set(self.by_id["omcs2000-parents"]["expected_objects"])
        self.assertEqual(self.parents("OMCS2000"), expected)
        self.assertEqual(expected, {"OM1723", "MRC19399"})

    def test_parentage_questions_require_crossbred_from(self):
        for question_id in ("om5451-parents", "omcs2000-parents"):
            self.assertEqual(
                self.by_id[question_id]["required_predicates"], ["CROSSBRED_FROM"]
            )


if __name__ == "__main__":
    unittest.main()
