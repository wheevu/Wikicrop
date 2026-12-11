"""Vocabulary and schema regression tests for Ontology v1 and v2 contracts."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

import jsonschema

EXTENSION_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = EXTENSION_ROOT / "schema"
DOCS_DIR = EXTENSION_ROOT.parents[1] / "docs"


class OntologyV1SchemaTest(unittest.TestCase):
    def test_ontology_v1_defines_full_entity_classes_predicates_and_properties(self) -> None:
        ontology = json.loads((SCHEMA_DIR / "ontology-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(ontology["schema_version"], "wikikg.ontology.v1")
        self.assertEqual(ontology["ontology_version"], "1.0")
        self.assertEqual(ontology["entity_classes"], ["Crop", "Variety", "Pest", "Region"])

        relationships = [r["predicate"] for r in ontology["relationships"]]
        self.assertEqual(
            relationships,
            [
                "HAS_VARIETY",
                "CROSSBRED_FROM",
                "EVOLVED_FROM",
                "BELONGS_TO",
                "RESISTANT_TO",
                "SUSCEPTIBLE_TO",
                "AFFECTED_BY",
                "GROWN_IN",
                "REQUIRES_TREATMENT",
            ],
        )

        properties = [p["predicate"] for p in ontology["properties"]]
        self.assertEqual(
            properties,
            [
                "growth_duration",
                "plant_height",
                "yield_amount",
                "crossbred_from",
                "grain_quality",
                "salt_tolerance",
                "drought_tolerance",
            ],
        )

        doc = (DOCS_DIR / "knowledge-graph-ontology-v1.md").read_text(encoding="utf-8")
        for term in ["Region", "GROWN_IN", "REQUIRES_TREATMENT", "EVOLVED_FROM", "BELONGS_TO", "grain_quality", "salt_tolerance", "drought_tolerance"]:
            self.assertIn(term, doc)

    def test_candidate_claims_v2_schema_accepts_region_and_requires_claim_provenance(self) -> None:
        schema = json.loads((SCHEMA_DIR / "candidate-claims.v2.schema.json").read_text(encoding="utf-8"))
        h = "a" * 64
        valid_doc = {
            "schema_version": "2.0",
            "ontology_version": "1.0",
            "metadata": {
                "extractor_version": "2.5.0",
                "extraction_method": "rules",
                "review_state": "pending",
                "ontology_version": "1.0",
                "source_pages": [
                    {"title": "Lúa OM5451", "page_id": 10, "revision_id": 20, "content_hash": h}
                ],
            },
            "summary": {
                "claim_count": 2,
                "traceability_complete_count": 2,
                "claims_by_predicate": {"GROWN_IN": 1, "salt_tolerance": 1},
            },
            "claims": [
                {
                    "claim_id": h,
                    "claim_type": "relationship",
                    "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
                    "predicate": "GROWN_IN",
                    "object": {"type": "Region", "id": "region:dong-bang-song-cuu-long", "label": "Đồng bằng sông Cửu Long"},
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "qualifiers": {"season": ["Đông Xuân"]},
                    "evidence": [
                        {
                            "evidence_id": h,
                            "page_id": 10,
                            "revision_id": 20,
                            "content_hash": h,
                            "page_title": "Lúa OM5451",
                            "extraction_method": "rules",
                            "extractor_version": "2.5.0",
                            "location_type": "source_span",
                            "source_offset_start": 0,
                            "source_offset_end": 42,
                            "supporting_span": "trồng phổ biến ở Đồng bằng sông Cửu Long",
                            "span_hash": h,
                        }
                    ],
                    "traceability_complete": True,
                    "review": {"status": "pending"},
                },
                {
                    "claim_id": "b" * 64,
                    "claim_type": "property",
                    "subject": {"type": "Variety", "id": "variety:lua-om5451"},
                    "predicate": "salt_tolerance",
                    "value": "Chịu mặn 3-4‰",
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "qualifiers": {},
                    "evidence": [
                        {
                            "evidence_id": "b" * 64,
                            "page_id": 10,
                            "revision_id": 20,
                            "content_hash": h,
                            "page_title": "Lúa OM5451",
                            "extraction_method": "rules",
                            "extractor_version": "2.5.0",
                            "location_type": "source_span",
                            "source_offset_start": 45,
                            "source_offset_end": 58,
                            "supporting_span": "Chịu mặn 3-4‰",
                            "span_hash": h,
                        }
                    ],
                    "traceability_complete": True,
                    "review": {"status": "pending"},
                },
            ],
        }
        jsonschema.validate(instance=valid_doc, schema=schema)

        missing_g2 = json.loads(json.dumps(valid_doc))
        del missing_g2["claims"][0]["extraction_method"]
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(instance=missing_g2, schema=schema)

        unknown_pred = json.loads(json.dumps(valid_doc))
        unknown_pred["claims"][0]["predicate"] = "MADE_UP_PREDICATE"
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(instance=unknown_pred, schema=schema)

    def test_reviewed_projection_v2_and_query_v4_schemas_validate(self) -> None:
        proj_schema = json.loads((SCHEMA_DIR / "reviewed-projection.v2.schema.json").read_text(encoding="utf-8"))
        h = "c" * 64
        projection = {
            "schema_version": "wikikg.reviewed-projection.v2",
            "ontology_version": "1.0",
            "release_id": h,
            "entity_watermark": 1,
            "snapshot_count": 1,
            "source_watermark": h,
            "claims": [
                {
                    "snapshot_id": h,
                    "snapshot_hash": h,
                    "claim_id": h,
                    "review_version": 1,
                    "claim_type": "relationship",
                    "subject": {"type": "Variety", "id": "variety:lua-om5451", "label": "OM5451"},
                    "predicate": "REQUIRES_TREATMENT",
                    "object": {"type": "Pest", "id": "pest:ray-nau", "label": "Rầy nâu"},
                    "extraction_method": "rules",
                    "extractor_version": "2.5.0",
                    "qualifiers": {"treatment": "phun thuốc đặc trị"},
                    "evidence": [
                        {
                            "evidence_id": h,
                            "page_id": 10,
                            "revision_id": 20,
                            "content_hash": h,
                            "page_title": "Lúa OM5451",
                            "extraction_method": "rules",
                            "extractor_version": "2.5.0",
                            "location_type": "source_span",
                            "source_offset_start": 0,
                            "source_offset_end": 18,
                            "supporting_span": "phòng trừ rầy nâu",
                            "span_hash": h,
                        }
                    ],
                }
            ],
        }
        jsonschema.validate(instance=projection, schema=proj_schema)

        query_schema = json.loads((SCHEMA_DIR / "reviewed-query.v4.schema.json").read_text(encoding="utf-8"))
        jsonschema.validate(
            instance={
                "generation": "gen-1",
                "semantic_version": "wikikg.reviewed-query.v4",
                "scope_policy_version": "v1",
                "release_id": h,
                "status": "ok",
                "complete": True,
                "results": [],
            },
            schema=query_schema,
        )


if __name__ == "__main__":
    unittest.main()
