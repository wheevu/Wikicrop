"""Fictional regressions for the opt-in successor, including full CLI output."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import jsonschema

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


successor = load("successor", ROOT / "bin/kg_worker_2_3_2.py")
frozen = load("frozen_regression_control", ROOT / "bin/kg_worker.py")


class SuccessorTest(unittest.TestCase):
    def values(self, text, worker=successor.worker):
        return worker.extract_scalar_candidates({"wikitext": text})

    def test_repeated_labels_keep_both_seasons_and_exact_unicode_offsets(self):
        text = "🌾 Năng suất đạt 6 tấn/ha vụ Đông Xuân.\nNăng suất đạt 4 tấn/ha vụ Hè Thu."
        actual = self.values(text)
        self.assertEqual([(r["value"], r["qualifiers"]) for r in actual], [
            ("6 tấn/ha", {"season": "Đông Xuân"}),
            ("4 tấn/ha", {"season": "Hè Thu"})])
        for row in actual:
            self.assertEqual(text[row["source_offset_start"]:row["source_offset_end"]], row["supporting_span"])
        self.assertEqual(len(self.values(text, frozen)), 1)

    def test_dot_and_comma_decimals_and_decimal_ranges(self):
        for number in ["6.5", "6,5", "5.5-6.5", "5,5-6,5"]:
            with self.subTest(number=number):
                rows = self.values(f"Năng suất đạt {number} tấn/ha.")
                self.assertEqual([r["value"] for r in rows], [number + " tấn/ha"])
        self.assertEqual(self.values("Năng suất đạt 6.5 tấn/ha.", frozen), [])

    def test_sentence_endings_do_not_borrow_next_season(self):
        for delimiter in [". ", "! ", "? ", "\n"]:
            rows = self.values("Năng suất đạt 6.5 tấn/ha" + delimiter + "Vụ Hè Thu chưa có số liệu.")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["qualifiers"], {})

    def test_repeated_labels_inside_one_sentence_do_not_duplicate_candidates(self):
        rows = self.values("Năng suất 6 tấn/ha vụ Đông Xuân, năng suất 4 tấn/ha vụ Hè Thu.")
        self.assertEqual([r["value"] for r in rows], ["6 tấn/ha", "4 tấn/ha"])

    def test_existing_scalar_fixture_behavior_is_preserved(self):
        texts = ["Không có dữ liệu định lượng.",
                 "Năng suất đạt từ 6 đến 8 tấn/ha trong vụ Đông Xuân và từ 4 đến 5,5 tấn/ha trong vụ Hè Thu.",
                 "Thời gian sinh trưởng từ 95 đến 105 ngày, tùy thuộc vào vùng và mùa vụ.",
                 "Chiều cao cây từ 90 đến 105 cm."]
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(self.values(text), self.values(text, frozen))

    def test_frozen_worker_and_protocol_are_not_replaced(self):
        protocol = json.loads((ROOT / "protocol/rice-engineering-pilot.v2.json").read_bytes())
        self.assertEqual(hashlib.sha256((ROOT / "bin/kg_worker.py").read_bytes()).hexdigest(),
                         protocol["extractor"]["worker_sha256"])
        self.assertEqual(frozen.EXTRACTOR_VERSION, "2.3.1")
        self.assertEqual(successor.worker.EXTRACTOR_VERSION, "2.3.2")

    def page(self, text):
        return {"title": "Lúa Demo", "crop": "Lúa", "kind": "variety", "text": text,
                "wikitext": text, "page_id": 1, "revision_id": 1,
                "content_hash": hashlib.sha256(text.encode()).hexdigest()}

    def document(self, text):
        page = self.page(text)
        return successor.worker.create_candidate_claims([successor.worker.heuristic_entity(page)],
            [page], extraction_method="rules", extractor_version="2.3.2")

    def test_whole_integers_are_not_suffixes(self):
        self.assertEqual([r["value"] for r in self.values("Năng suất 1000 kg/ha.")], ["1000 kg/ha"])
        for token in ["-6.5", "1/2"]:
            self.assertEqual(self.values(f"Năng suất {token} kg/ha."), [])

    def test_scientific_notation_never_becomes_an_exponent_suffix(self):
        for token in ["1e 3", "6.5e 2", "6.5 e 2", "6.5e2", "1E + 3", "1e - 3"]:
            with self.subTest(token=token), self.assertRaisesRegex(
                    successor.ScalarRefusal, "unsupported_numeric_token"):
                self.values(f"Năng suất {token} kg/ha.")

    def test_scope_refusals_are_consistent_without_accents(self):
        for text in ["Nang suat khong dat 6 kg/ha.", "Nang suat duoi 6 kg/ha.",
                     "Nang suat co the dat 8 kg/ha.", "Nang suat it nhat 6 kg/ha.",
                     "Nang suat chua dat 6 kg/ha.", "Nang suat 6 kg/ha neu cham soc tot.",
                     "Thoi gian sinh truong trung binh 95-105 ngay.",
                     "Nang suat 6 kg/ha trong dieu kien cham soc tot.",
                     "Nang suat CO\tTHE  dat 8 kg/ha.",
                     "Nang suat co\u0301 the\u0309 dat 8 kg/ha."]:
            with self.subTest(text=text), self.assertRaisesRegex(
                    successor.ScalarRefusal, "unsupported_scalar_scope"):
                self.values(text)

    def test_scope_matching_does_not_normalize_source_evidence(self):
        text = "🌾 Nang suat 6,5 kg/ha vu Dong Xuan."
        rows = self.values(text)
        self.assertEqual([r["value"] for r in rows], ["6,5 kg/ha"])
        self.assertNotEqual(successor.scope_for_matching(text), text)
        self.assertEqual(rows[0]["supporting_span"],
                         text[rows[0]["source_offset_start"]:rows[0]["source_offset_end"]])

    def test_per_hectare_wording_is_not_an_upper_bound(self):
        for text in ["Năng suất 6 tấn trên héc ta.", "Nang suat 6 tan tren hec ta."]:
            with self.subTest(text=text):
                self.assertEqual([r["value"] for r in self.values(text)], ["6 tấn/ha"])

    def test_ambiguous_grouping_is_refused(self):
        for token in ["1.000", "1,000", "1 000", "1.000-2.000"]:
            with self.subTest(token=token), self.assertRaisesRegex(successor.ScalarRefusal, "ambiguous_numeric_separator"):
                self.values(f"Năng suất {token} kg/ha.")

    def test_spaced_fractions_and_signs_are_refused(self):
        for token in ["1 / 2", "1/ 2", "1 /2", "- 6", "+ 6",
                      "-\t6", "-\u00a06", "− 6", "1 ⁄ 2"]:
            with self.subTest(token=token), self.assertRaisesRegex(
                    successor.ScalarRefusal, "unsupported_numeric_token"):
                self.values(f"Năng suất {token} kg/ha.")

    def test_valid_ranges_are_not_mistaken_for_spaced_signs(self):
        for token, expected in [("6 - 8", "6-8 kg/ha"),
                                ("từ 6 đến 8", "6-8 kg/ha"),
                                ("6.5 - 8.5", "6.5-8.5 kg/ha")]:
            with self.subTest(token=token):
                self.assertEqual([r["value"] for r in self.values(f"Năng suất {token} kg/ha.")],
                                 [expected])

    def test_cli_refuses_unsupported_tokens_and_scope_without_output(self):
        cases = [(f"Năng suất {token} kg/ha.", "unsupported_numeric_token")
                 for token in ["1 / 2", "- 6", "1e 3", "6.5 e 2"]]
        cases.append(("Nang suat khong dat 6 kg/ha.", "unsupported_scalar_scope"))
        for text, code in cases:
            with self.subTest(text=text), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                source = base / "raw_data.json"
                source.write_text(json.dumps({"schema_version": "1.0",
                    "pages": [self.page(text)]}))
                output = base / "output"
                result = subprocess.run([sys.executable, "-B", str(ROOT / "bin/kg_worker_2_3_2.py"),
                    "--input", str(source), "--output-dir", str(output), "--no-ai"],
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(json.loads(result.stderr),
                                 {"status": "refused", "code": code})
                self.assertFalse((output / "candidate_claims.json").exists())

    def test_unsupported_meaning_is_refused(self):
        for text in ["Năng suất không đạt 6 tấn/ha.", "Năng suất dưới 6 tấn/ha.",
                     "Năng suất có thể đạt 8 tấn/ha khi chăm sóc tốt.",
                     "Thời gian sinh trưởng trung bình 95-105 ngày.",
                     "Năng suất 8 tấn/ha trong điều kiện chăm sóc tốt."]:
            with self.subTest(text=text), self.assertRaisesRegex(successor.ScalarRefusal, "unsupported_scalar_scope"):
                self.values(text)

    def test_twenty_evidence_entries_survive_and_twenty_one_refuses(self):
        text = "Năng suất 6 tấn/ha vụ Đông Xuân.\n"
        doc = self.document(text * 20)
        claim = next(c for c in doc["claims"] if c["predicate"] == "yield_amount")
        self.assertEqual(len(claim["evidence"]), 20)
        with self.assertRaisesRegex(successor.ScalarRefusal, "claim_evidence_limit"):
            self.document(text * 21)

    def test_total_evidence_boundary_includes_membership(self):
        text = "".join(f"Thời gian sinh trưởng {i} ngày.\n" for i in range(1, 50))
        self.assertEqual(sum(len(c["evidence"]) for c in self.document(text)["claims"]), 50)
        with self.assertRaisesRegex(successor.ScalarRefusal, "total_evidence_limit"):
            self.document(text + "Thời gian sinh trưởng 50 ngày.\n")

    def test_long_context_refuses_instead_of_silently_clipping(self):
        with self.assertRaisesRegex(successor.ScalarRefusal, "scalar_context_limit"):
            self.values("x" * 510 + " Năng suất 6.5 tấn/ha.")

    def test_cli_refusal_has_no_candidate_artifact_or_source_leak(self):
        text = "Năng suất có thể đạt 8 tấn/ha khi chăm sóc tốt."
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "raw_data.json"
            source.write_text(json.dumps({"schema_version": "1.0", "pages": [self.page(text)]}))
            output = base / "output"
            result = subprocess.run([sys.executable, "-B", str(ROOT / "bin/kg_worker_2_3_2.py"),
                "--input", str(source), "--output-dir", str(output), "--no-ai"],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr), {"status": "refused", "code": "unsupported_scalar_scope"})
            self.assertNotIn(text, result.stdout + result.stderr)
            self.assertFalse((output / "candidate_claims.json").exists())

    def test_full_cli_retains_both_observations_with_pending_versioned_evidence(self):
        text = "Năng suất đạt 6.5 tấn/ha vụ Đông Xuân.\nNăng suất đạt 4 tấn/ha vụ Hè Thu."
        payload = {"schema_version": "1.0", "pages": [{"title": "Lúa Demo", "crop": "Lúa",
                   "kind": "variety", "text": text, "wikitext": text,
                   "url": "http://localhost/w/index.php?title=Lua_Demo", "page_id": 1,
                   "revision_id": 1, "content_hash": hashlib.sha256(text.encode()).hexdigest()}]}
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / "raw_data.json"
            source.write_text(json.dumps(payload, ensure_ascii=False))
            outputs = []
            for script in ["kg_worker.py", "kg_worker_2_3_2.py"]:
                output = base / script
                result = subprocess.run([sys.executable, "-B", str(ROOT / "bin" / script),
                    "--input", str(source), "--output-dir", str(output), "--no-ai"],
                    capture_output=True, text=True, timeout=30, env={**os.environ, "GEMINI_API_KEY": ""})
                self.assertEqual(result.returncode, 0, result.stderr)
                outputs.append(json.loads((output / "candidate_claims.json").read_bytes()))
            before, after = outputs
            jsonschema.validate(after, json.loads((ROOT / "schema/candidate-claims.v1.schema.json").read_bytes()))
            yields = [c for c in after["claims"] if c["predicate"] == "yield_amount"]
            self.assertEqual([c["value"] for c in yields], ["6.5 tấn/ha", "4 tấn/ha"])
            self.assertNotEqual(before, after)
            self.assertEqual(after["metadata"]["extractor_version"], "2.3.2")
            for claim in yields:
                self.assertEqual(claim["review"]["status"], "pending")
                for evidence in claim["evidence"]:
                    self.assertEqual(evidence["extractor_version"], "2.3.2")
                    span = text[evidence["source_offset_start"]:evidence["source_offset_end"]]
                    self.assertEqual(span, evidence["supporting_span"])
                    self.assertEqual(hashlib.sha256(span.encode()).hexdigest(), evidence["span_hash"])


if __name__ == "__main__":
    unittest.main()
