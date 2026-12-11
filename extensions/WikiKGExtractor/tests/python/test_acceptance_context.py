"""Tests for the selected acceptance run context."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "acceptance_context.py"
SPEC = importlib.util.spec_from_file_location("acceptance_context_under_test", TOOL)
assert SPEC is not None and SPEC.loader is not None
context_module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = context_module
SPEC.loader.exec_module(context_module)


def alternate_mapping() -> dict:
    mapping = context_module.context_to_mapping(context_module.canonical_context())
    mapping["image"] = "b" * 64
    mapping["asker_md5"] = "c" * 32
    mapping["base_url"] = "http://127.0.0.1:9090"
    mapping["database"] = "wikicrop_candidate"
    mapping["project"] = "wikicrop-candidate"
    mapping["user"] = "CandidateAdmin"
    mapping["password_file"] = "/tmp/candidate-sysop.txt"
    mapping["schema_requires_flags"] = True
    mapping["approved_set_sha256"] = "d" * 64
    mapping["active_generation"] = "e" * 64
    return mapping


class AcceptanceContextTest(unittest.TestCase):
    def test_canonical_context_round_trips(self) -> None:
        canonical = context_module.canonical_context()
        parsed = context_module.context_from_mapping(
            context_module.context_to_mapping(canonical)
        )
        self.assertEqual(canonical, parsed)
        self.assertFalse(parsed.schema_requires_flags)
        self.assertIsNone(parsed.approved_set_sha256)
        self.assertEqual(len(parsed.ask_surface), 6)
        self.assertEqual(parsed.user, "WikiCropAdmin")
        self.assertTrue(parsed.password_file.endswith("deploy/private/sysop.txt"))

    def test_alternate_context_is_accepted(self) -> None:
        parsed = context_module.context_from_mapping(alternate_mapping())
        self.assertEqual(parsed.base_url, "http://127.0.0.1:9090")
        self.assertEqual(parsed.image, "b" * 64)
        self.assertTrue(parsed.schema_requires_flags)
        self.assertEqual(parsed.approved_set_sha256, "d" * 64)
        self.assertEqual(parsed.active_generation, "e" * 64)
        self.assertEqual(parsed.user, "CandidateAdmin")
        self.assertEqual(parsed.password_file, "/tmp/candidate-sysop.txt")

    def test_canonical_credentials_do_not_satisfy_alternate_selection(self) -> None:
        selected = context_module.context_from_mapping(alternate_mapping())
        problems = context_module.credential_mismatches(
            selected, "WikiCropAdmin", str(selected.password_file)
        )
        joined = "\n".join(problems)
        self.assertIn("user:", joined)
        self.assertNotIn("password_file:", joined)
        problems = context_module.credential_mismatches(
            selected, selected.user, str(Path("/tmp") / "canonical-sysop.txt")
        )
        self.assertTrue(any("password_file:" in problem for problem in problems))
        self.assertEqual(
            context_module.credential_mismatches(
                selected, selected.user, selected.password_file
            ),
            [],
        )

    def test_observed_credential_handle_is_compared_when_supplied(self) -> None:
        selected = context_module.context_from_mapping(alternate_mapping())
        observed = {
            "image": selected.image,
            "base_url": selected.base_url,
            "database": selected.database,
            "project": selected.project,
            "user": "WikiCropAdmin",
            "password_file": selected.password_file,
        }
        problems = context_module.binding_mismatches(selected, observed)
        self.assertTrue(any(problem.startswith("user:") for problem in problems))

    def test_canonical_decoy_does_not_satisfy_alternate_selection(self) -> None:
        selected = context_module.context_from_mapping(alternate_mapping())
        observed = {
            "image": context_module.canonical_context().image,
            "base_url": "http://127.0.0.1:8080",
            "database": "wikicrop",
            "project": "wikicrop-week11",
        }
        problems = context_module.binding_mismatches(selected, observed)
        joined = "\n".join(problems)
        self.assertIn("image:", joined)
        self.assertIn("base_url:", joined)
        self.assertIn("database:", joined)
        self.assertIn("project:", joined)

    def test_matching_selection_has_no_mismatches(self) -> None:
        canonical = context_module.canonical_context()
        observed = {
            "image": canonical.image,
            "base_url": canonical.base_url + "/",
            "database": canonical.database,
            "project": canonical.project,
        }
        self.assertEqual(context_module.binding_mismatches(canonical, observed), [])

    def test_missing_observed_binding_is_a_setup_problem(self) -> None:
        canonical = context_module.canonical_context()
        problems = context_module.binding_mismatches(
            canonical,
            {"image": canonical.image, "base_url": canonical.base_url},
        )
        self.assertTrue(any("missing" in problem for problem in problems))
        self.assertTrue(any("database" in problem for problem in problems))
        self.assertTrue(any("project" in problem for problem in problems))

    def test_missing_unknown_and_malformed_fields_are_rejected(self) -> None:
        mapping = context_module.context_to_mapping(context_module.canonical_context())
        broken = dict(mapping)
        del broken["database"]
        with self.assertRaisesRegex(ValueError, "missing: database"):
            context_module.context_from_mapping(broken)

        broken = dict(mapping)
        del broken["user"]
        with self.assertRaisesRegex(ValueError, "missing: user"):
            context_module.context_from_mapping(broken)

        broken = dict(mapping)
        broken["surprise"] = 1
        with self.assertRaisesRegex(ValueError, "unknown fields: surprise"):
            context_module.context_from_mapping(broken)

        broken = dict(mapping)
        broken["image"] = "not-a-digest"
        with self.assertRaisesRegex(ValueError, "image must be a sha256 digest"):
            context_module.context_from_mapping(broken)

        broken = dict(mapping)
        broken["base_url"] = "http://127.0.0.1:8080/w"
        with self.assertRaisesRegex(ValueError, "must not carry a path"):
            context_module.context_from_mapping(broken)

        broken = dict(mapping)
        broken["expected_store_counts"] = [1, 2, 3]
        with self.assertRaisesRegex(ValueError, "four integers"):
            context_module.context_from_mapping(broken)

    def test_context_loads_from_a_file(self) -> None:
        mapping = alternate_mapping()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "context.json"
            path.write_text(json.dumps(mapping), encoding="utf-8")
            parsed = context_module.load_context(path)
        self.assertEqual(parsed.project, "wikicrop-candidate")
        self.assertEqual(parsed.expected_store_counts, (865, 45, 45, 4))

    def test_receipt_inputs_carry_selection_and_observation(self) -> None:
        canonical = context_module.canonical_context()
        observed = {"image": canonical.image, "base_url": canonical.base_url}
        inputs = context_module.receipt_inputs(canonical, observed)
        self.assertEqual(inputs["selection"]["image"], canonical.image)
        self.assertEqual(inputs["selection"]["ask_surface"][0][0], "om5451-parents")
        self.assertEqual(inputs["observed"], observed)


if __name__ == "__main__":
    unittest.main()
