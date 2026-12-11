"""Tests for unified extractor kg_worker_2_5_0 and sealed held-out exclusion."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

import jsonschema

EXTENSION_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_V2 = json.loads(
    (EXTENSION_ROOT / "schema" / "candidate-claims.v2.schema.json").read_text(encoding="utf-8")
)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


worker_250 = _load(EXTENSION_ROOT / "bin" / "kg_worker_2_5_0.py", "kg_worker_2_5_0")
pipeline = _load(EXTENSION_ROOT / "tools" / "full_corpus_pipeline.py", "full_corpus_pipeline")


def _page(pid: int, title: str, wikitext: str, kind: str = "variety", crop: str = "Lúa") -> dict:
    return {
        "page_id": pid,
        "revision_id": pid * 10,
        "title": title,
        "kind": kind,
        "crop": crop,
        "wikitext": wikitext,
        "text": wikitext,
        "content_hash": hashlib.sha256(wikitext.encode("utf-8")).hexdigest(),
    }


class KgWorker250Test(unittest.TestCase):
    def test_canonical_ids_fold_vietnamese_ascii_consistently(self) -> None:
        self.assertEqual(worker_250.canonical_entity_id("Crop", "Lúa"), "crop:lua")
        self.assertEqual(
            worker_250.canonical_entity_id("Variety", "OM5451", crop_label="Lúa"),
            "variety:lua-om5451",
        )
        self.assertEqual(
            worker_250.canonical_entity_id("Region", "Đồng bằng sông Cửu Long"),
            "region:dong-bang-song-cuu-long",
        )
        self.assertEqual(
            worker_250.canonical_entity_id("Pest", "Bệnh đạo ôn"),
            "pest:benh-dao-on",
        )

    def test_extracts_ontology_v1_claims_with_g2_provenance_and_validates_schema(self) -> None:
        wikitext = (
            "{{InfoCropPlant|TenGiong=Giống Lúa OM5451|LoaiGiong=Lúa thơm|XuatXu=Việt Nam}}\n"
            "Giống lúa OM5451 là dòng thuần chủng được lai tạo từ Jasmine 85 và OM2490.\n"
            "OM5451 cho cơm dẻo vừa, thơm ngọt, chất lượng gạo xuất khẩu cao.\n"
            "Giống có khả năng chịu mặn 3-4‰ và chịu hạn khá tốt trong vụ Đông Xuân.\n"
            "Dòng lúa này được trồng phổ biến ở Đồng bằng sông Cửu Long.\n"
            "Chiều cao cây 100-115 cm, thời gian sinh trưởng 95-100 ngày, năng suất 6-8 tấn/ha.\n"
            "Cần chú ý phòng trừ bệnh đạo ôn và rầy nâu giai đoạn đẻ nhánh.\n"
            "Giống được chọn lọc từ dòng bản địa kháng bệnh.\n"
        )
        page = _page(63, "Lúa_OM5451", wikitext)
        doc = worker_250.create_candidate_claims([], [page], schema_version="2.0")
        jsonschema.Draft202012Validator(SCHEMA_V2).validate(doc)

        self.assertEqual(doc["schema_version"], "2.0")
        self.assertEqual(doc["ontology_version"], "1.0")
        preds = {c["predicate"] for c in doc["claims"]}
        self.assertIn("CROSSBRED_FROM", preds)
        self.assertIn("GROWN_IN", preds)
        self.assertIn("REQUIRES_TREATMENT", preds)
        self.assertIn("EVOLVED_FROM", preds)
        self.assertIn("BELONGS_TO", preds)
        self.assertIn("grain_quality", preds)
        self.assertIn("salt_tolerance", preds)
        self.assertIn("drought_tolerance", preds)

        for claim in doc["claims"]:
            self.assertIn("extraction_method", claim)
            self.assertEqual(claim["extractor_version"], "2.5.0")
            for ev in claim["evidence"]:
                if ev["location_type"] == "source_span":
                    start, end = ev["source_offset_start"], ev["source_offset_end"]
                    self.assertEqual(wikitext[start:end], ev["supporting_span"])
                    self.assertEqual(
                        hashlib.sha256(ev["supporting_span"].encode("utf-8")).hexdigest(),
                        ev["span_hash"],
                    )

    def test_heldout_pages_are_blocked_by_corpus_pipeline(self) -> None:
        with self.assertRaises(AssertionError):
            pipeline.assert_no_heldout([
                {"page_id": 200, "title": "Lúa_OM6976"},
            ])
        with self.assertRaises(AssertionError):
            pipeline.assert_no_heldout([
                {"page_id": 999, "title": "Lúa_OM429"},
            ])

    def test_treatment_cue_matches_bien_phap_phong(self) -> None:
        wikitext = "Cần áp dụng biện pháp phòng bệnh đạo ôn sớm khi lúa đẻ nhánh."
        page = _page(64, "Lúa_ST25", wikitext)
        doc = worker_250.create_candidate_claims([], [page], schema_version="2.0")
        preds = {c["predicate"] for c in doc["claims"]}
        self.assertIn("REQUIRES_TREATMENT", preds)


if __name__ == "__main__":
    unittest.main()
