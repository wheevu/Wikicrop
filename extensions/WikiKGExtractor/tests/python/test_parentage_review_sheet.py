"""Tests for the private parentage review sheet generator."""

import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "parentage_review_sheet", ROOT / "tools" / "parentage_review_sheet.py"
)
sheet_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sheet_module)

OM5451 = (
    "Giống lúa OM5451 là dòng thuần chủng được lai tạo từ 2 giống lúa "
    "Jasmine 85 và OM2490 có đặc tính dẻo vừa, thơm ngọt."
)
OMCS2000 = (
    "OMCS2000 được chọn tạo từ tổ hợp lai OM1723/MRC19399, lai cổ truyền "
    "năm 1996, khảo nghiệm từ 1999 và được công nhận chính thức vào năm 2002."
)


def page(title, text, kind="variety", page_id=1, revision_id=1):
    return {
        "title": title,
        "kind": kind,
        "crop": "Lúa",
        "text": text,
        "wikitext": text,
        "page_id": page_id,
        "revision_id": revision_id,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


class ParentageReviewSheetTest(unittest.TestCase):
    def test_build_sheet_contains_four_blank_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source-package.json"
            source.write_text(
                json.dumps({
                    "pages": [
                        page("Lúa OM5451", OM5451, page_id=63, revision_id=1376),
                        page("Lúa OMCS2000", OMCS2000, page_id=261, revision_id=1389),
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            sheet = sheet_module.build_sheet(source)
        self.assertEqual(sheet["schema_version"], "wikikg.parentage-review.v1")
        self.assertEqual(sheet["review_state"], "pending")
        self.assertEqual(len(sheet["claims"]), 4)
        self.assertEqual(
            {(row["subject"], row["object"]) for row in sheet["claims"]},
            {
                ("OM5451", "Jasmine 85"),
                ("OM5451", "OM2490"),
                ("OMCS2000", "OM1723"),
                ("OMCS2000", "MRC19399"),
            },
        )
        for row in sheet["claims"]:
            self.assertIsNone(row["decision"])
            self.assertIsNone(row["reason"])
            self.assertIsNone(row["reviewer"])
            self.assertIsNone(row["decided_at"])
            self.assertEqual(row["extractor_version"], "2.4.0")
            self.assertTrue(row["supporting_span"])
            self.assertEqual(
                hashlib.sha256(row["supporting_span"].encode("utf-8")).hexdigest(),
                row["span_hash"],
            )

    def test_species_false_positive_adds_no_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source-package.json"
            source.write_text(
                json.dumps({
                    "pages": [
                        page(
                            "Lúa",
                            "indica là kết quả phát triển từ lai giữa japonica và lúa dại.",
                            kind="species",
                            page_id=62,
                            revision_id=1566,
                        )
                    ]
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            sheet = sheet_module.build_sheet(source)
        self.assertEqual(sheet["claims"], [])

    def test_write_sheet_uses_private_permissions(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "private" / "review.json"
            sheet = {
                "schema_version": "wikikg.parentage-review.v1",
                "claims": [],
            }
            written = sheet_module.write_sheet(sheet, output)
            self.assertEqual(written, output.resolve())
            self.assertEqual(os.stat(output).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(output.parent).st_mode & 0o777, 0o700)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), sheet)

    def test_write_sheet_refuses_the_repository(self):
        sheet = {"schema_version": "wikikg.parentage-review.v1", "claims": []}
        target = ROOT / "should-not-be-written.json"
        with self.assertRaises(SystemExit):
            sheet_module.write_sheet(sheet, target)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
