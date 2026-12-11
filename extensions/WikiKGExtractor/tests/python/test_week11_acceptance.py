"""Offline tests for the week-11 acceptance oracle.

The oracle used to accept any payload with five matches out of six, so moving the
refusal to another question kept the acceptance run green. These tests pin the
per-question surface: status, citation count, the tool's exit code, and the
scope note.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

TOOL = Path(
    os.environ.get("WEEK11_ACCEPTANCE_TOOL")
    or Path(__file__).resolve().parents[2] / "tools" / "week11_acceptance.py"
)
SPEC = importlib.util.spec_from_file_location("week11_acceptance", TOOL)
assert SPEC is not None and SPEC.loader is not None
acceptance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(acceptance)

CATALOG = Path(__file__).resolve().parents[2] / "protocol" / "week-11-questions.v1.json"
CATALOG_EXPECTED = {
    question["id"]: question["expected_status"]
    for question in json.loads(CATALOG.read_text(encoding="utf-8"))["questions"]
}

SURFACE = {
    "om5451-parents": ("answered", 2),
    "omcs2000-parents": ("answered", 2),
    "om5451-growth-duration": ("refused", 0),
    "jasmine85-descendant-under-100-days-blast-resistance": ("partial", 1),
    "jasmine85-parents": ("refused", 0),
    "om5451-market-price": ("out_of_scope", 0),
}
ORDER = list(SURFACE)


def payload(surface, catalog=CATALOG_EXPECTED):
    questions = []
    for question_id in ORDER:
        status, citations = surface[question_id]
        questions.append(
            {
                "id": question_id,
                "expected": catalog[question_id],
                "actual": status,
                "citations": citations,
                "match": status == catalog[question_id],
            }
        )
    matched = sum(1 for question in questions if question["match"])
    return {
        "questions": questions,
        "summary": {"matched": matched, "total": 6, "all_match": matched == 6},
    }


def altered(**changes):
    surface = dict(SURFACE)
    surface.update(changes)
    return payload(surface)


class FakeCompleted:
    def __init__(self, stdout, returncode):
        self.stdout = stdout
        self.returncode = returncode
        self.stderr = ""


def run_check_ask(data, exit_code=1):
    acceptance.run = lambda *args, **kwargs: FakeCompleted(json.dumps(data), exit_code)
    results = []
    acceptance.check_ask(results)
    return results


class DeclaredSurfaceTest(unittest.TestCase):
    def test_declared_surface_passes_and_names_the_scope(self):
        results = run_check_ask(payload(SURFACE))
        self.assertEqual([name for name, _, _ in results], ["ask-live", "ask-statuses"])
        self.assertTrue(all(ok for _, ok, _ in results), results)
        self.assertIn("Q3 refused by four-claim scope", results[0][2])

    def test_catalog_expects_q3_answered_so_the_demo_is_an_overlay(self):
        # Guards the premise: if the catalog ever expects Q3 refused, the demo
        # scope note is meaningless and this test should be rewritten.
        self.assertEqual(CATALOG_EXPECTED["om5451-growth-duration"], "answered")
        self.assertEqual(SURFACE["om5451-growth-duration"], ("refused", 0))


class FalsePassRegressionTest(unittest.TestCase):
    def test_swapped_refusal_still_scores_five_of_six(self):
        # The old oracle passed this. The fixture must keep five matches so the
        # test proves the count alone is not the oracle.
        data = altered(
            **{
                "om5451-growth-duration": ("answered", 2),
                "jasmine85-parents": ("answered", 2),
            }
        )
        self.assertEqual(data["summary"]["matched"], 5)
        results = run_check_ask(data)
        self.assertFalse(results[0][1])
        self.assertNotIn("four-claim scope", results[0][2])
        self.assertIn("mismatch=['jasmine85-parents']", results[0][2])
        self.assertFalse(results[1][1])
        self.assertIn("om5451-growth-duration", results[1][2])
        self.assertIn("jasmine85-parents", results[1][2])

    def test_citation_drift_fails(self):
        data = altered(**{"om5451-parents": ("answered", 3)})
        self.assertEqual(data["summary"]["matched"], 5)
        results = run_check_ask(data)
        self.assertFalse(results[1][1])
        self.assertIn("expected answered/2 actual answered/3", results[1][2])

    def test_four_of_six_fails(self):
        data = altered(**{"jasmine85-parents": ("answered", 2)})
        self.assertEqual(data["summary"]["matched"], 4)
        results = run_check_ask(data)
        self.assertFalse(results[0][1])
        self.assertFalse(results[1][1])

    def test_zero_exit_with_the_wrong_surface_fails(self):
        data = altered(
            **{
                "om5451-growth-duration": ("answered", 2),
                "jasmine85-parents": ("answered", 2),
            }
        )
        results = run_check_ask(data, exit_code=0)
        self.assertFalse(results[0][1])
        self.assertFalse(results[1][1])

    def test_missing_question_is_named(self):
        data = payload(SURFACE)
        data["questions"] = [row for row in data["questions"] if row["id"] != "om5451-market-price"]
        results = run_check_ask(data)
        self.assertFalse(results[1][1])
        self.assertIn("om5451-market-price: expected out_of_scope/0 actual missing/-", results[1][2])

    def test_unexpected_question_is_named(self):
        data = payload(SURFACE)
        data["questions"].append(
            {"id": "om2490-parents", "expected": "answered", "actual": "answered", "citations": 2, "match": True}
        )
        results = run_check_ask(data)
        self.assertFalse(results[1][1])
        self.assertIn("unexpected_ids=['om2490-parents']", results[1][2])

    def test_unparsable_output_fails_both_checks(self):
        acceptance.run = lambda *args, **kwargs: FakeCompleted("transport error", 2)
        results = []
        acceptance.check_ask(results)
        self.assertEqual([name for name, _, _ in results], ["ask-live", "ask-statuses"])
        self.assertTrue(all(not ok for _, ok, _ in results), results)

    def test_payload_without_questions_fails(self):
        results = run_check_ask({"summary": {"matched": 5, "total": 6, "all_match": False}})
        self.assertFalse(results[0][1])


class BoundarySummaryTest(unittest.TestCase):
    def run_boundary(self, stdout, returncode):
        acceptance.run = lambda *args, **kwargs: FakeCompleted(stdout, returncode)
        results = []
        acceptance.check_boundary(results)
        return results

    def test_complete_boundary_run_passes(self):
        results = self.run_boundary("PASS a\nSUMMARY 5 of 5 boundary probes pass\n", 0)
        self.assertTrue(results[0][1])

    def test_partial_boundary_run_fails_even_with_zero_exit(self):
        results = self.run_boundary("PASS a\nSUMMARY 4 of 5 boundary probes pass\n", 0)
        self.assertFalse(results[0][1])

    def test_missing_summary_fails(self):
        results = self.run_boundary("PASS a\n", 0)
        self.assertFalse(results[0][1])
        self.assertEqual(results[0][2], "no summary")


class PageVerdictTest(unittest.TestCase):
    GATE = (200, "<title>Permission error - MediaWiki</title>")
    ASK = (200, '<form id="wikikg-ask-question">')
    MAIN = (200, '<h1 id="firstHeading">Main Page</h1>')
    REVIEW = (200, '<div class="wikikgreview-list">')

    def test_special_page_with_gate_and_sysop_marker_passes(self):
        ok, detail = acceptance.page_verdict("Special:WikiKGAsk", self.GATE, self.ASK)
        self.assertTrue(ok, detail)
        self.assertIn("anon=200/gate", detail)
        self.assertIn("authed=200/marker", detail)

    def test_anonymous_content_on_a_special_page_fails(self):
        ok, detail = acceptance.page_verdict("Special:WikiKGAsk", self.ASK, self.ASK)
        self.assertFalse(ok, detail)
        self.assertIn("gate-broken", detail)

    def test_sysop_seeing_the_permission_wall_fails(self):
        ok, detail = acceptance.page_verdict("Special:WikiKGReview", self.GATE, self.GATE)
        self.assertFalse(ok, detail)
        self.assertIn("marker-missing", detail)

    def test_main_page_needs_content_not_a_gate(self):
        ok, _ = acceptance.page_verdict("Main_Page", self.MAIN, self.MAIN)
        self.assertTrue(ok)

    def test_whoops_banner_fails_even_with_the_right_marker(self):
        ok, detail = acceptance.page_verdict(
            "Main_Page", self.MAIN, (200, '<h1 id="firstHeading">Main Page</h1>Whoops')
        )
        self.assertFalse(ok, detail)
        self.assertIn("whoops=True", detail)

    def test_transport_error_fails(self):
        ok, detail = acceptance.page_verdict(
            "Special:WikiKGReviewedGraph", (0, "error: refused"), (200, "<div class=\"wikikg-graph-canvas\">")
        )
        self.assertFalse(ok)
        self.assertIn("anon=0", detail)

    def test_every_declared_page_has_a_marker(self):
        self.assertEqual(set(acceptance.PAGE_MARKERS), set(acceptance.PAGES))


class CliWiringTest(unittest.TestCase):
    """Run main() for real, so the argument plumbing is covered too.

    The oracle tests call check_ask directly and never touch argparse or the
    credential read. That is how a CLI that crashed on its own documented
    command shipped with a green suite. This test runs main() with the network
    and subprocess layers faked and asserts the tool completes 16 checks.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="wikikg-acceptance-")
        self.password_file = Path(self.tmpdir) / "sysop.txt"
        self.password_file.write_text("local-demo-password\n", encoding="utf-8")
        self.output = Path(self.tmpdir) / "acceptance.json"
        self.saved = {}
        self.seen_password = None

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(acceptance, name, value)

    def patch_tool(self):
        for name in ("compose", "run", "api_json", "fetch", "login"):
            self.saved[name] = getattr(acceptance, name)
        acceptance.compose = self.fake_compose
        acceptance.run = self.fake_run
        acceptance.api_json = lambda opener, params, post=False: (
            {"login": {"result": "Success"}} if post else {"query": {"tokens": {"logintoken": "t"}}}
        )
        acceptance.login = self.fake_login
        acceptance.fetch = self.fake_fetch

    def fake_login(self, opener, user, password):
        self.seen_password = password
        opener.authed = True

    def fake_compose(self, args, stdin=None):
        if args[0] == "config":
            return FakeCompleted("", 0)
        if args[0] == "ps":
            return FakeCompleted(
                "db Up 5 minutes (healthy)\ngraph Up 5 minutes (healthy)\nwiki Up 5 minutes\n", 0
            )
        if args[:3] == ["exec", "-T", "db"]:
            return FakeCompleted("865 45 45 4\n", 0)
        if args[:3] == ["exec", "-T", "graph"]:
            return FakeCompleted("claims\n4\n", 0)
        raise AssertionError(f"unexpected compose command: {args}")

    def fake_run(self, cmd, cwd=None):
        joined = " ".join(str(part) for part in cmd)
        if "ask_live_check.py" in joined:
            return FakeCompleted(json.dumps(self.ask_payload()), 1)
        if "ask_boundary_check.py" in joined:
            return FakeCompleted("SUMMARY 5 of 5 boundary probes pass\n", 0)
        if "image" in cmd and "inspect" in cmd:
            return FakeCompleted(acceptance.EXPECTED_IMAGE + "\n", 0)
        if "md5sum" in joined:
            return FakeCompleted("2f264f804ee52a455bbde82be61348bb  /x\n", 0)
        raise AssertionError(f"unexpected command: {joined}")

    def fake_fetch(self, opener, url):
        page = url.rsplit("/", 1)[-1]
        marker = acceptance.PAGE_MARKERS[page]
        if getattr(opener, "authed", False):
            return 200, f'<h1 id="firstHeading">x</h1>{marker}'
        if page in acceptance.SPECIAL_PAGES:
            return 200, "<title>Permission error - MediaWiki</title>"
        return 200, '<h1 id="firstHeading">Main Page</h1>'

    def ask_payload(self):
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))["questions"]
        expected = {question["id"]: question["expected_status"] for question in catalog}
        rows = [
            {
                "id": question_id,
                "expected": expected[question_id],
                "actual": status,
                "citations": citations,
                "match": status == expected[question_id],
            }
            for question_id, status, citations in acceptance.EXPECTED_ASK
        ]
        matched = sum(1 for row in rows if row["match"])
        return {"questions": rows, "summary": {"matched": matched, "total": 6, "all_match": False}}

    def main_args(self, password_file=None):
        return [
            "--password-file",
            str(password_file or self.password_file),
            "--output",
            str(self.output),
        ]

    def test_main_runs_sixteen_checks_and_reads_the_password_file(self):
        self.patch_tool()
        code = acceptance.main(self.main_args())
        self.assertEqual(code, 0)
        receipt = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual((receipt["passed"], receipt["total"]), (16, 16))
        self.assertEqual(self.seen_password, "local-demo-password")
        self.assertEqual(len(receipt["checks"]), 16)

    def test_missing_password_file_is_a_setup_error(self):
        code = acceptance.main(self.main_args(Path(self.tmpdir) / "absent.txt"))
        self.assertEqual(code, 2)
        self.assertFalse(self.output.exists())

    def test_login_failure_fails_all_four_page_checks(self):
        self.patch_tool()
        acceptance.login = lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("login failed: Failed")
        )
        code = acceptance.main(self.main_args())
        self.assertEqual(code, 1)
        receipt = json.loads(self.output.read_text(encoding="utf-8"))
        failed = {check["name"] for check in receipt["checks"] if not check["pass"]}
        self.assertEqual(
            failed,
            {
                "http-Main_Page",
                "http-Special:WikiKGReview",
                "http-Special:WikiKGAsk",
                "http-Special:WikiKGReviewedGraph",
            },
        )
        self.assertTrue(all("auth error" in check["detail"] for check in receipt["checks"] if not check["pass"]))


class PackagePinTest(unittest.TestCase):
    """The package pins itself in MANIFEST.sha256; the tool must read those pins.

    Regression for E-14/E-15: hardcoded pins failed the package after a reissue.
    These tests fail if the tool stops trusting the anchored record, or if a
    changed receipt or moved pin still passes.
    """

    def build_package(self, root):
        (root / "screenshots").mkdir(parents=True)
        files = []
        names = ["package.txt"] + [f"screenshots/0{i}-view.png" for i in range(1, 9)]
        for name in names:
            path = root / name
            path.write_bytes(b"content:" + name.encode())
            files.append(
                {
                    "path": name,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "bytes": path.stat().st_size,
                }
            )
        manifest = {"file_count": len(files), "files": files}
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        receipt = root / "receipt.json"
        receipt.write_text('{"schema_version": "test"}', encoding="utf-8")
        self.write_pins(root, manifest, receipt)
        return manifest, receipt

    def write_pins(self, root, manifest, receipt):
        manifest_sha = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
        receipt_sha = hashlib.sha256(receipt.read_bytes()).hexdigest()
        (root / "MANIFEST.sha256").write_text(
            "# pins\n"
            "file: manifest.json\n"
            f"sha256: {manifest_sha}\n"
            "file: receipt.json\n"
            f"sha256: {receipt_sha}\n",
            encoding="utf-8",
        )
        return manifest_sha, receipt_sha

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="wikikg-package-")
        self.root = Path(self.tmpdir)

    def test_anchored_package_passes(self):
        self.build_package(self.root)
        results = acceptance.package_verdict(self.root)
        self.assertTrue(all(ok for _, ok, _ in results), results)
        self.assertEqual([name for name, _, _ in results], ["package-manifest", "package-receipt"])

    def test_changed_receipt_fails(self):
        _, receipt = self.build_package(self.root)
        receipt.write_text('{"schema_version": "changed"}', encoding="utf-8")
        results = dict((name, ok) for name, ok, _ in acceptance.package_verdict(self.root))
        self.assertFalse(results["package-receipt"])
        self.assertTrue(results["package-manifest"])

    def test_moved_pin_fails(self):
        self.build_package(self.root)
        pins = self.root / "MANIFEST.sha256"
        pins.write_text(pins.read_text().replace("file: receipt.json\nsha256: ", "file: receipt.json\nsha256: 0"), encoding="utf-8")
        results = dict((name, ok) for name, ok, _ in acceptance.package_verdict(self.root))
        self.assertFalse(results["package-receipt"])
        self.assertTrue(results["package-manifest"])  # the manifest pin did not move

    def test_changed_listed_file_fails(self):
        self.build_package(self.root)
        (self.root / "package.txt").write_bytes(b"tampered")
        results = dict((name, ok) for name, ok, _ in acceptance.package_verdict(self.root))
        self.assertFalse(results["package-manifest"])

    def test_missing_record_fails(self):
        self.build_package(self.root)
        (self.root / "MANIFEST.sha256").unlink()
        results = dict((name, ok) for name, ok, _ in acceptance.package_verdict(self.root))
        self.assertFalse(results["package-manifest"])
        self.assertFalse(results["package-receipt"])


if __name__ == "__main__":
    unittest.main()
