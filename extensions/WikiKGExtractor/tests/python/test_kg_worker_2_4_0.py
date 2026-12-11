"""Regression tests for the opt-in deterministic parentage successor."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


extended = load("extended_parentage", ROOT / "bin/kg_worker_2_4_0.py")
frozen = load("frozen_parentage_control", ROOT / "bin/kg_worker.py")

OM5451 = (
    "Giống lúa OM5451 là dòng thuần chủng được lai tạo từ 2 giống lúa "
    "Jasmine 85 và OM2490 có đặc tính dẻo vừa, thơm ngọt."
)
OMCS2000 = (
    "OMCS2000 được chọn tạo từ tổ hợp lai OM1723/MRC19399, lai cổ truyền "
    "năm 1996, khảo nghiệm từ 1999 và được công nhận chính thức vào năm 2002."
)
SPECIES_HISTORY = (
    "indica là kết quả phát triển từ lai giữa japonica và lúa dại khi các "
    "giống lúa ban đầu phát triển đến Đông Nam và Nam châu Á."
)


def page(title, text, kind="variety", crop="Lúa", page_id=1, revision_id=1):
    return {
        "title": title,
        "kind": kind,
        "crop": crop,
        "text": text,
        "wikitext": text,
        "page_id": page_id,
        "revision_id": revision_id,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def document(module, page_obj):
    worker = getattr(module, "worker", module)
    entity = worker.heuristic_entity(page_obj)
    return module.create_candidate_claims(
        [entity],
        [page_obj],
        extraction_method="rules",
        extractor_version=module.EXTRACTOR_VERSION,
    )


def parent_claims(doc):
    return [claim for claim in doc["claims"] if claim["predicate"] == "CROSSBRED_FROM"]


class ParentageSuccessorTest(unittest.TestCase):
    def test_om5451_emits_two_exact_parent_claims(self):
        text = OM5451
        doc = document(extended, page("Lúa OM5451", text, page_id=63, revision_id=1376))
        claims = parent_claims(doc)
        self.assertEqual(len(claims), 2)
        self.assertEqual({claim["object"]["id"] for claim in claims}, {"Jasmine 85", "OM2490"})
        for claim in claims:
            self.assertEqual(claim["subject"], {"type": "Variety", "id": "OM5451"})
            self.assertEqual(claim["claim_type"], "relationship")
            self.assertEqual(claim["review"], {"status": "pending"})
            self.assertTrue(claim["traceability_complete"])
            evidence = claim["evidence"][0]
            self.assertEqual(evidence["extractor_version"], "2.4.0")
            self.assertEqual(evidence["source_offset_start"], 0)
            self.assertEqual(evidence["source_offset_end"], len(text))
            self.assertEqual(evidence["supporting_span"], text)
            self.assertEqual(
                hashlib.sha256(evidence["supporting_span"].encode("utf-8")).hexdigest(),
                evidence["span_hash"],
            )

    def test_omcs2000_emits_two_parent_claims(self):
        doc = document(extended, page("Lúa OMCS2000", OMCS2000, page_id=261, revision_id=1389))
        claims = parent_claims(doc)
        self.assertEqual(len(claims), 2)
        self.assertEqual({claim["object"]["id"] for claim in claims}, {"OM1723", "MRC19399"})
        self.assertEqual({claim["subject"]["id"] for claim in claims}, {"OMCS2000"})

    def test_species_history_does_not_create_parentage(self):
        doc = document(extended, page("Lúa", SPECIES_HISTORY, kind="species", page_id=62, revision_id=1566))
        self.assertEqual(parent_claims(doc), [])

    def test_general_crossbreeding_without_parents_is_ignored(self):
        text = "Giống lúa mới lai tạo phục vụ cho việc thâm canh tăng vụ hiện nay."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(parent_claims(doc), [])

    def test_another_variety_sentence_is_not_attributed(self):
        text = "Giống lúa OMCS2000 được lai tạo từ 2 giống lúa Jasmine 85 và OM2490."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(parent_claims(doc), [])

    def test_frozen_worker_has_no_crossbred_from_relationship(self):
        doc = document(frozen, page("Lúa OM5451", OM5451))
        self.assertEqual(parent_claims(doc), [])

    def test_crossbred_from_property_remains_for_display(self):
        doc = document(extended, page("Lúa OM5451", OM5451))
        properties = [
            claim for claim in doc["claims"]
            if claim["predicate"] == "crossbred_from" and claim["claim_type"] == "property"
        ]
        self.assertEqual(len(properties), 1)
        self.assertIn("Jasmine 85", properties[0]["value"])
        self.assertIn("OM2490", properties[0]["value"])

    def test_duplicate_sentence_does_not_duplicate_claims(self):
        text = OM5451 + "\n" + OM5451
        doc = document(extended, page("Lúa OM5451", text))
        claims = parent_claims(doc)
        self.assertEqual(len(claims), 2)
        for claim in claims:
            self.assertEqual(len(claim["evidence"]), 2)
            self.assertEqual(
                {item["source_offset_start"] for item in claim["evidence"]},
                {0, len(OM5451) + 1},
            )

    def test_claim_ids_are_stable(self):
        first = document(extended, page("Lúa OM5451", OM5451))
        second = document(extended, page("Lúa OM5451", OM5451))
        self.assertEqual(
            sorted(claim["claim_id"] for claim in parent_claims(first)),
            sorted(claim["claim_id"] for claim in parent_claims(second)),
        )

    def test_offsets_survive_a_non_bmp_prefix(self):
        text = "🌾\n" + OM5451
        doc = document(extended, page("Lúa OM5451", text))
        for claim in parent_claims(doc):
            evidence = claim["evidence"][0]
            self.assertEqual(text[evidence["source_offset_start"]:evidence["source_offset_end"]],
                             evidence["supporting_span"])
            self.assertEqual(evidence["supporting_span"], OM5451)
            self.assertEqual(evidence["source_offset_start"], 2)


    def test_lai_giua_cue_emits_parents(self):
        text = "OM5451 là kết quả lai giữa Jasmine 85 và OM2490."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(
            {claim["object"]["id"] for claim in parent_claims(doc)},
            {"Jasmine 85", "OM2490"},
        )

    def test_to_hop_lai_cue_emits_parents(self):
        text = "OM5451 được tạo ra từ tổ hợp lai Jasmine 85/OM2490."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(
            {claim["object"]["id"] for claim in parent_claims(doc)},
            {"Jasmine 85", "OM2490"},
        )

    def test_comma_separated_parents_are_preserved(self):
        text = "OM5451 được lai tạo từ Jasmine 85, OM2490 và IR64."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(
            {claim["object"]["id"] for claim in parent_claims(doc)},
            {"Jasmine 85", "OM2490", "IR64"},
        )

    def test_location_tail_is_not_a_parent(self):
        text = "OM5451 được lai tạo từ Jasmine 85 và OM2490 tại Viện Lúa ĐBSCL."
        doc = document(extended, page("Lúa OM5451", text))
        objects = {claim["object"]["id"] for claim in parent_claims(doc)}
        self.assertEqual(objects, {"Jasmine 85", "OM2490"})
        self.assertNotIn("Viện Lúa ĐBSCL", objects)

    def test_comma_tail_prose_is_not_a_parent(self):
        for tail in (
            ", năng suất 6-8 tấn/ha.",
            ", công nhận năm 2019.",
        ):
            text = "OM5451 được lai tạo từ Jasmine 85 và OM2490" + tail
            doc = document(extended, page("Lúa OM5451", text))
            self.assertEqual(
                {claim["object"]["id"] for claim in parent_claims(doc)},
                {"Jasmine 85", "OM2490"},
                tail,
            )

    def test_unresolved_generic_parent_is_not_promoted(self):
        text = "OM5451 được lai tạo từ Jasmine 85 và một giống lúa bản địa."
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(
            {claim["object"]["id"] for claim in parent_claims(doc)},
            {"Jasmine 85"},
        )

    def test_contrast_sentence_is_not_attributed(self):
        text = (
            "OM5451 là giống ngắn ngày, còn OMCS2000 được lai tạo từ "
            "Jasmine 85 và OM2490."
        )
        doc = document(extended, page("Lúa OM5451", text))
        self.assertEqual(parent_claims(doc), [])

    def test_cli_override_is_installed(self):
        self.assertIs(extended.worker.create_candidate_claims, extended.create_candidate_claims)
        self.assertEqual(extended.worker.EXTRACTOR_VERSION, "2.4.0")
        page_obj = page("Lúa OM5451", OM5451)
        entity = extended.worker.heuristic_entity(page_obj)
        doc = extended.worker.create_candidate_claims(
            [entity], [page_obj], extraction_method="rules", extractor_version="2.3.1"
        )
        self.assertEqual(len(parent_claims(doc)), 2)

    def test_cli_emits_crossbred_from(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.json"
            output = root / "out"
            source.write_text(
                json.dumps({
                    "schema_version": "1.0",
                    "version": 1,
                    "pages": [
                        page("Lúa OM5451", OM5451, page_id=63, revision_id=1376),
                        page("Lúa OMCS2000", OMCS2000, page_id=261, revision_id=1389),
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "bin" / "kg_worker_2_4_0.py"),
                    "--input", str(source),
                    "--output-dir", str(output),
                    "--no-ai",
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            document = json.loads((output / "candidate_claims.json").read_text(encoding="utf-8"))
            self.assertEqual(document["metadata"]["extractor_version"], "2.4.0")
            self.assertEqual(
                len([claim for claim in document["claims"]
                     if claim["predicate"] == "CROSSBRED_FROM"]),
                4,
            )


if __name__ == "__main__":
    unittest.main()
