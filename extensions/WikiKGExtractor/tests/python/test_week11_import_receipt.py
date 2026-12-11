"""Artifact-integrity test for the week-11 import preparation receipt.

The receipt and its artifacts live outside the repository, so this test is
opt-in. Point `WIKIKG_WEEK11_RECEIPT` at the receipt file to run it:

    WIKIKG_WEEK11_RECEIPT=~/Study/Thesis/generated/week11-import-2026-11-16/receipt.json \
        python3 -B -m unittest tests.python.test_week11_import_receipt -v

Without the variable the test skips, which keeps the repository suite hermetic.
"""
from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path


class ImportReceiptIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = os.environ.get("WIKIKG_WEEK11_RECEIPT", "").strip()
        if not raw:
            raise unittest.SkipTest("WIKIKG_WEEK11_RECEIPT is not set")
        cls.receipt_path = Path(raw).expanduser().resolve()
        cls.receipt = json.loads(cls.receipt_path.read_text(encoding="utf-8"))
        cls.directory = cls.receipt_path.parent

    def test_receipt_shape_and_provenance(self):
        receipt = self.receipt
        self.assertEqual(receipt["schema_version"], "wikikg.week11-import-preparation.v1")
        self.assertEqual(receipt["created_by"], "Agent C")
        package = Path(receipt["input"]["source_package"])
        self.assertTrue(package.is_file(), package)
        self.assertEqual(
            hashlib.sha256(package.read_bytes()).hexdigest(),
            receipt["input"]["source_package_sha256"],
        )

    def test_artifact_hashes_and_counts(self):
        receipt = self.receipt
        for name, meta in receipt["artifacts"].items():
            path = self.directory / name
            self.assertTrue(path.is_file(), name)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), meta["sha256"], name)

        claims = json.loads((self.directory / "candidate_claims.json").read_text(encoding="utf-8"))
        self.assertEqual(len(claims["claims"]), receipt["checks"]["claim_count"])
        self.assertEqual(
            sum(1 for claim in claims["claims"] if claim["predicate"] == "CROSSBRED_FROM"),
            receipt["checks"]["crossbred_from_count"],
        )
        self.assertEqual(claims["metadata"]["extractor_version"], "2.4.0")

        raw = json.loads((self.directory / "raw-data.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["page_count"], 4)
        self.assertEqual(len(raw["pages"]), 4)
        metadata = {
            (page["title"], page["page_id"], page["revision_id"], page["content_hash"])
            for page in claims["metadata"]["source_pages"]
        }
        pages = {
            (page["title"], page["page_id"], page["revision_id"], page["content_hash"])
            for page in raw["pages"]
        }
        self.assertLessEqual(metadata, pages)

    def test_no_decision_is_recorded(self):
        receipt = self.receipt
        self.assertEqual(len(receipt["blocked"]["not_run"]), 4)
        self.assertNotIn("decisions", receipt)
        claims = json.loads((self.directory / "candidate_claims.json").read_text(encoding="utf-8"))
        for claim in claims["claims"]:
            self.assertEqual(claim["review"]["status"], "pending", claim["claim_id"])
            for field in ("decision", "reason", "reviewer", "decided_at"):
                self.assertNotIn(field, claim, claim["claim_id"])

    def test_demo_scope_tests_are_present_and_wired(self):
        root = Path(__file__).resolve().parents[2]
        demo = root / "tests/phpunit/unit/OfflineDevelopmentScopeDemoTest.php"
        stub = root / "tests/phpunit/unit/fixtures/OfflineDevelopmentScopeTitleStub.php"
        integration = root / "tests/phpunit/integration/OfflineDevelopmentScopeIntegrationTest.php"
        removed = root / "tests/phpunit/unit/OfflineDevelopmentScopeDemoUnitTest.php"

        demo_text = demo.read_text(encoding="utf-8")
        self.assertIn("testDemoManifestIsAcceptedWithItsOwnHash", demo_text)
        self.assertIn("testDefaultPinStillRejectsADemoManifest", demo_text)
        self.assertIn("OfflineDevelopmentScopeTitleStub.php", demo_text)
        self.assertIn("class Title", stub.read_text(encoding="utf-8"))
        self.assertIn(
            "testAllowsOnlyManifestSourceAndSelectedDevelopmentIdentities",
            integration.read_text(encoding="utf-8"),
        )
        self.assertFalse(removed.exists(), "MediaWikiUnitTestCase cannot host the demo scope test")


if __name__ == "__main__":
    unittest.main()
