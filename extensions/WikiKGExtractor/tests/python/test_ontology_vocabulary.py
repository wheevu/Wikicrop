"""Vocabulary freeze tests for ontology v0.9 (week-11 gate R1).

Run from the extension directory:

    python3 -B -m unittest discover -s tests/python -p 'test_ontology_vocabulary.py'
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

import jsonschema

EXT = Path(__file__).resolve().parents[2]
REPO = EXT.parents[1]
FREEZE = EXT / "schema" / "ontology-v0.9.json"
DOC = REPO / "docs" / "knowledge-graph-ontology-v0.9.md"
QUERY_SCHEMA = EXT / "schema" / "reviewed-query.v3.schema.json"
CATALOG = EXT / "protocol" / "week-11-questions.v1.json"
WORKER = EXT / "bin" / "kg_worker_2_4_0.py"

CLASS_HEADING = "2. Entity classes v0.9"
RELATIONSHIP_HEADING = "3. Relationship predicates v0.9"
PROPERTY_HEADING = "4. Property predicates v0.9"
ALIAS_HEADING = "5. Query-only aliases"
DEFERRED_HEADING = "6. Deferred vocabulary"


def first_table_tokens(markdown: str) -> dict[str, list[str]]:
    """Return the first table's backticked first cell, keyed by level-2 heading."""
    tables: dict[str, list[str]] = {}
    heading = None
    in_table = False
    done = False
    for line in markdown.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            tables[heading] = []
            in_table = False
            done = False
            continue
        if heading is None or done:
            continue
        if line.startswith("|"):
            cell = line.strip().strip("|").split("|")[0].strip()
            match = re.fullmatch(r"`([^`]+)`", cell)
            if match:
                tables[heading].append(match.group(1))
            in_table = True
        elif in_table:
            done = True
    return tables


def load_query_tool():
    sys.path.insert(0, str(EXT / "tools"))
    spec = importlib.util.spec_from_file_location(
        "reviewed_query_under_test", EXT / "tools" / "reviewed_query.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OntologyFreeze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.freeze = json.loads(FREEZE.read_text())
        cls.doc = DOC.read_text()
        cls.tables = first_table_tokens(cls.doc)
        cls.schema = json.loads(QUERY_SCHEMA.read_text())
        cls.catalog = json.loads(CATALOG.read_text())
        cls.query = load_query_tool()

    # 1. The record itself is a versioned freeze, not a floating list.
    def test_freeze_record_identity(self):
        self.assertEqual(self.freeze["schema_version"], "wikikg.ontology-freeze.v1")
        self.assertEqual(self.freeze["ontology_version"], "0.9")
        self.assertEqual(self.freeze["frozen_for"].split(",")[0], "week-11 defense scope")
        self.assertIsNone(self.freeze["supervisor_acknowledgement"])
        self.assertEqual(self.freeze["document"], "docs/knowledge-graph-ontology-v0.9.md")

    # 2. The document and the machine-readable record agree.
    def test_document_matches_record(self):
        classes = {item["predicate"] if "predicate" in item else item for item in self.freeze["entity_classes"]}
        self.assertEqual(set(self.tables[CLASS_HEADING]), classes)
        self.assertEqual(
            set(self.tables[RELATIONSHIP_HEADING]),
            {item["predicate"] for item in self.freeze["relationships"]},
        )
        self.assertEqual(
            set(self.tables[PROPERTY_HEADING]),
            {item["predicate"] for item in self.freeze["properties"]},
        )
        alias_keys = set(self.freeze["query_only_aliases"]["relationships"])
        alias_keys |= set(self.freeze["query_only_aliases"]["properties"])
        self.assertEqual(set(self.tables[ALIAS_HEADING]), alias_keys)

    def test_document_lists_every_deferred_term(self):
        deferred = self.freeze["deferred"]
        table_terms = set(deferred["entity_classes"])
        table_terms |= set(deferred["relationships"])
        table_terms |= set(deferred["properties"])
        self.assertEqual(set(self.tables[DEFERRED_HEADING]), table_terms)
        for term in table_terms | set(deferred["supervisor_predicates"]):
            self.assertIn(term, self.doc)

    # 3. The query contract enums are exactly the freeze.
    def test_query_schema_enums_match_freeze(self):
        classes = set(self.freeze["entity_classes"])
        self.assertEqual(set(self.schema["$defs"]["entity"]["properties"]["type"]["enum"]), classes)
        self.assertEqual(set(self.schema["$defs"]["target"]["properties"]["type"]["enum"]), classes)

        relationships = {item["predicate"] for item in self.freeze["relationships"]}
        aliases = set(self.freeze["query_only_aliases"]["relationships"])
        path = set(self.schema["$defs"]["request"]["properties"]["path"]["items"]["enum"])
        branch = set(self.schema["$defs"]["branch"]["properties"]["path"]["items"]["enum"])
        self.assertEqual(path, relationships | aliases)
        self.assertEqual(branch, relationships | aliases)

        filterable = set(self.freeze["filterable_properties"])
        property_aliases = set(self.freeze["query_only_aliases"]["properties"])
        filter_enum = set(self.schema["$defs"]["filter"]["properties"]["predicate"]["enum"])
        self.assertEqual(filter_enum, filterable | property_aliases)

    # 4. The query engine uses the same alias and dimension maps.
    def test_query_engine_matches_freeze(self):
        expected_aliases = dict(self.freeze["query_only_aliases"]["properties"])
        expected_aliases.update({name: name for name in self.freeze["filterable_properties"]})
        self.assertEqual(self.query.CANONICAL_PREDICATES, expected_aliases)
        self.assertEqual(
            set(self.query.CANONICAL_DIMENSIONS), set(self.freeze["filterable_properties"])
        )

    def test_relationship_transitions_match_freeze(self):
        for item in self.freeze["relationships"]:
            source = {"type": item["subject"]}
            target = {"type": item["object"]}
            self.assertTrue(
                self.query._relation_transition(item["predicate"], source, target),
                item["predicate"],
            )
        for alias in self.freeze["query_only_aliases"]["relationships"]:
            self.assertTrue(
                self.query._relation_transition(alias, {"type": "Variety"}, {"type": "Variety"}),
                alias,
            )
        self.assertFalse(
            self.query._relation_transition("AFFECTED_BY", {"type": "Variety"}, {"type": "Pest"})
        )
        self.assertFalse(
            self.query._relation_transition("CROSSBRED_FROM", {"type": "Pest"}, {"type": "Variety"})
        )

    # 5. A legacy parent alias needs resolved identity; the canonical edge does not.
    def test_parent_aliases_require_resolved_identity(self):
        def claim(predicate, qualifiers):
            return {
                "subject": {"type": "Variety", "id": "OM5451"},
                "object": {"type": "Variety", "id": "Jasmine 85"},
                "predicate": predicate,
                "qualifiers": qualifiers,
                "evidence": [],
            }

        for alias in self.freeze["query_only_aliases"]["relationships"]:
            self.assertFalse(self.query._relationship_identity_eligible(claim(alias, {})))
            self.assertTrue(
                self.query._relationship_identity_eligible(claim(alias, {"resolved": True}))
            )
        self.assertTrue(
            self.query._relationship_identity_eligible(claim("CROSSBRED_FROM", {}))
        )

    # 6. The extraction worker emits the frozen parent predicate and no deferred term.
    def test_worker_uses_frozen_vocabulary(self):
        source = WORKER.read_text()
        self.assertIn('"CROSSBRED_FROM"', source)
        deferred = self.freeze["deferred"]
        for term in deferred["entity_classes"] + deferred["relationships"] + deferred["properties"]:
            self.assertNotIn(f'"{term}"', source, term)

    # 7. The six fixed questions stay inside the vocabulary.
    def test_question_catalog_uses_frozen_vocabulary(self):
        allowed = {item["predicate"] for item in self.freeze["relationships"]}
        allowed |= {item["predicate"] for item in self.freeze["properties"]}
        questions = self.catalog["questions"]
        self.assertEqual(len(questions), 6)
        self.assertEqual(len({item["id"] for item in questions}), len(questions))
        for question in questions:
            self.assertTrue(set(question["required_predicates"]) <= allowed, question["id"])
            self.assertIn(
                question["expected_status"],
                {"answered", "partial", "refused", "out_of_scope"},
            )


    # 8. Undefined vocabulary is rejected by the request validator.
    def test_undefined_predicate_and_property_are_rejected(self):
        valid_path = {
            "intent": "path",
            "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}],
            "path": ["CROSSBRED_FROM"],
        }
        self.query._validate_request(valid_path, self.schema)

        undefined_path = {
            "intent": "path",
            "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}],
            "path": ["GROWN_IN"],
        }
        with self.assertRaises((self.query.QueryError, jsonschema.ValidationError)):
            self.query._validate_request(undefined_path, self.schema)

        valid_filter = {
            "intent": "lookup",
            "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}],
            "filters": [{"predicate": "growth_duration", "op": "<=", "value": "100"}],
        }
        self.query._validate_request(valid_filter, self.schema)

        undefined_filter = {
            "intent": "lookup",
            "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}],
            "filters": [{"predicate": "grain_quality", "op": "<=", "value": "100"}],
        }
        with self.assertRaises((self.query.QueryError, jsonschema.ValidationError)):
            self.query._validate_request(undefined_filter, self.schema)


if __name__ == "__main__":
    unittest.main()
