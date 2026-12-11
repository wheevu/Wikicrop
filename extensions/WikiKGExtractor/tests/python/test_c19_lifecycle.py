"""Regression controls for the C-19 lifecycle harness oracle.

Each group pins one defect class that an earlier revision had, or one contract
the closeout requires:

1. baseline-derived epochs, including the third fixture used to create a real
   stale-epoch conflict;
2. corruption steps built on the real two-claim fixture shape: the object-link
   case must select the claim that actually holds a WIKIKG_REVIEWED_OBJECT
   link, every case must be applied before the assertion and restored after it;
3. race accounting that accepts only one activation plus one stale-epoch
   refusal with matching in-transaction expected epochs, and rejects no-op-only,
   no-op-plus-transition, serial two-transition and unobserved-overlap shapes;
4. read-only `--plan` on both an absent and a non-zero active baseline, with
   load and rollback trapped;
5. failure-safe teardown for product failure and unexpected exception, plus
   pointer restoration, fixture-only deletion and retention of a fixture that
   the pointer still references.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

TOOL = Path(__file__).resolve().parents[2] / "tools" / "c19_lifecycle.py"
SPEC = importlib.util.spec_from_file_location("c19_lifecycle_under_test", TOOL)
assert SPEC is not None and SPEC.loader is not None
harness = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = harness
SPEC.loader.exec_module(harness)


def fake_result(rows=None):
    class Result:
        def __init__(self) -> None:
            self.rows = rows or []

        def single(self, strict: bool = False):
            if strict and len(self.rows) != 1:
                raise AssertionError("expected exactly one row")
            return self.rows[0] if self.rows else None

        def consume(self) -> None:
            return None

        def __iter__(self):
            return iter(self.rows)

    return Result()


class ExpectedEpochsTest(unittest.TestCase):
    def test_epochs_follow_the_recorded_baseline(self) -> None:
        self.assertEqual(
            harness.expected_epochs(7),
            {
                "load_a": 8,
                "load_b": 9,
                "rollback_a": 10,
                "idempotent": 10,
                "load_c": 11,
            },
        )
        self.assertEqual(
            harness.expected_epochs(0),
            {
                "load_a": 1,
                "load_b": 2,
                "rollback_a": 3,
                "idempotent": 3,
                "load_c": 4,
            },
        )


class FixtureGraph:
    """Two-claim fixture: one property claim and one relationship claim."""

    def __init__(self, with_object: bool = True) -> None:
        self.generation = "f" * 64
        self.property_snapshot = f"{1:064x}"
        self.relationship_snapshot = f"{2:064x}"
        self.generations = {self.generation}
        self.active = {"generation": "r" * 64, "epoch": 5}
        prop = harness.property_claim(1, "100 days")
        rel = harness.relationship_claim(2)
        self.claims = {
            self.property_snapshot: {
                "snapshot_id": self.property_snapshot,
                "claim_type": "property",
                "claim_json": harness.rp.canonical_json(prop),
                "value": "100 days",
                "snapshot_hash": prop["snapshot_hash"],
                "object": None,
                "evidence_link": True,
            },
            self.relationship_snapshot: {
                "snapshot_id": self.relationship_snapshot,
                "claim_type": "relationship",
                "claim_json": harness.rp.canonical_json(rel),
                "value": None,
                "snapshot_hash": rel["snapshot_hash"],
                "object": "pest:stem-borer" if with_object else None,
                "evidence_link": True,
            },
        }
        self.entities = ["crop:rice", "pest:stem-borer"]
        self.evidence = {
            (self.property_snapshot, "ev1"): {
                "snapshot_id": self.property_snapshot,
                "evidence_id": "ev1",
                "evidence_json": harness.rp.canonical_json(harness.evidence(1)),
            },
            (self.relationship_snapshot, "ev2"): {
                "snapshot_id": self.relationship_snapshot,
                "evidence_id": "ev2",
                "evidence_json": harness.rp.canonical_json(harness.evidence(2)),
            },
        }
        self.watermark = harness.sha256_text("fixture B")
        self.queries: list[str] = []

    def snapshot(self):
        return copy.deepcopy(
            {
                "claims": self.claims,
                "entities": self.entities,
                "evidence": self.evidence,
                "watermark": self.watermark,
                "active": self.active,
            }
        )

    def shape(self) -> tuple:
        return (
            len(self.claims),
            len(self.entities),
            len(self.evidence),
            sum(1 for claim in self.claims.values() if claim["object"]),
            sum(1 for claim in self.claims.values() if claim["evidence_link"]),
        )


class FixtureSession:
    def __init__(self, graph: FixtureGraph) -> None:
        self.graph = graph

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, query: str, **params):
        q = " ".join(query.split())
        graph = self.graph
        graph.queries.append(q)

        if "a.generation AS generation, a.epoch AS epoch" in q:
            active = graph.active
            return fake_result(
                [] if active is None else [dict(active)]
            )
        if "c.claim_json AS claim_json" in q:
            claim = sorted(graph.claims.values(), key=lambda c: c["snapshot_id"])[0]
            return fake_result(
                [{
                    "snapshot_id": claim["snapshot_id"],
                    "claim_json": claim["claim_json"],
                    "value": claim["value"],
                    "snapshot_hash": claim["snapshot_hash"],
                }]
            )
        if "c.claim_type AS claim_type" in q:
            rows = [
                {
                    "snapshot_id": claim["snapshot_id"],
                    "claim_type": claim["claim_type"],
                }
                for claim in sorted(graph.claims.values(), key=lambda c: c["snapshot_id"])
                if claim["object"] is not None
            ]
            return fake_result(rows[:1])
        if "WHERE e.entity_id <> $id" in q:
            others = [entity for entity in graph.entities if entity != params["id"]]
            return fake_result([{"id": entity} for entity in others[:1]])
        if "RETURN e.entity_id AS id LIMIT 1" in q:
            claim = graph.claims[params["s"]]
            return fake_result([{"id": claim["object"]}])
        if "e.evidence_id AS evidence_id LIMIT 1" in q:
            claim = graph.claims[params["s"]]
            return fake_result(
                [{"snapshot_id": params["s"], "evidence_id": "ev1"}]
                if claim["evidence_link"]
                else []
            )
        if "g.source_watermark AS watermark" in q:
            return fake_result([{"watermark": graph.watermark}])
        if "e.evidence_json AS evidence_json LIMIT 1" in q:
            key = sorted(graph.evidence)[0]
            return fake_result([dict(graph.evidence[key])])

        if "SET c.value = $v" in q:
            claim = graph.claims[params["s"]]
            claim["value"] = params["v"]
            claim["claim_json"] = params["j"]
            return fake_result()
        if "WIKIKG_REVIEWED_OBJECT" in q and "DELETE r" in q:
            graph.claims[params["s"]]["object"] = None
            return fake_result()
        if "CREATE (c)-[:WIKIKG_REVIEWED_OBJECT]" in q:
            graph.claims[params["s"]]["object"] = params.get("other") or params.get("original")
            return fake_result()
        if "WIKIKG_REVIEWED_EVIDENCE]->" in q and "DELETE r" in q:
            graph.claims[params["s"]]["evidence_link"] = False
            return fake_result()
        if "MERGE (c)-[:WIKIKG_REVIEWED_EVIDENCE]" in q:
            graph.claims[params["s"]]["evidence_link"] = True
            return fake_result()
        if "SET c.snapshot_hash" in q:
            graph.claims[params["s"]]["snapshot_hash"] = params["h"]
            return fake_result()
        if "SET g.source_watermark" in q:
            graph.watermark = params["w"]
            return fake_result()
        if "SET e.supporting_span" in q:
            key = sorted(graph.evidence)[0]
            row = graph.evidence[key]
            payload = json.loads(row["evidence_json"])
            payload["supporting_span"] = params["span"]
            payload["span_hash"] = params["span_hash"]
            payload["source_offset_end"] = params["offset_end"]
            row["evidence_json"] = params["payload_json"]
            return fake_result()
        raise AssertionError("unhandled fixture query: " + q)


class FixtureDriver:
    def __init__(self, graph: FixtureGraph) -> None:
        self.graph = graph
        self.closed = False

    def session(self, database=None, **kwargs):
        return FixtureSession(self.graph)

    def verify_connectivity(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class CorruptionFixtureTest(unittest.TestCase):
    def test_six_cases_run_apply_assert_and_restore_on_two_claim_fixture(self) -> None:
        graph = FixtureGraph()
        driver = FixtureDriver(graph)
        steps = harness.corruption_steps(driver, graph.generation)
        self.assertEqual(
            [step["name"] for step in steps],
            [
                "claim-payload",
                "object-link",
                "evidence-link",
                "snapshot-hash",
                "watermark",
                "evidence-payload",
            ],
        )
        pristine = graph.snapshot()
        shape = graph.shape()

        for step in steps:
            def rollback(case=step):
                if graph.snapshot() != pristine:
                    raise harness.rp.ProjectionError(
                        "corruption detected: " + case["fragment"]
                    )
                raise AssertionError("corruption was missing at assertion time")

            with mock.patch.object(
                harness, "pointer", side_effect=[("R", 5), ("R", 5)]
            ):
                outcome = harness.check_corruption(driver, step, rollback)

            self.assertTrue(outcome["ok"], f"{step['name']}: {outcome['detail']}")
            self.assertEqual(
                graph.snapshot(), pristine, f"{step['name']} did not restore"
            )
            self.assertEqual(graph.shape(), shape, f"{step['name']} changed counts")

    def test_object_link_selects_the_relationship_claim(self) -> None:
        graph = FixtureGraph()
        self.assertLess(graph.property_snapshot, graph.relationship_snapshot)
        steps = harness.corruption_steps(FixtureDriver(graph), graph.generation)
        object_step = next(step for step in steps if step["name"] == "object-link")

        object_step["apply"]()
        self.assertEqual(
            graph.claims[graph.relationship_snapshot]["object"], "crop:rice"
        )
        self.assertIsNone(graph.claims[graph.property_snapshot]["object"])

        object_step["restore"]()
        self.assertEqual(
            graph.claims[graph.relationship_snapshot]["object"], "pest:stem-borer"
        )

    def test_fixture_without_object_link_is_rejected_clearly(self) -> None:
        graph = FixtureGraph(with_object=False)
        with self.assertRaisesRegex(RuntimeError, "object link"):
            harness.corruption_steps(FixtureDriver(graph), graph.generation)


class CorruptionControlTest(unittest.TestCase):
    def case(self) -> dict:
        return {
            "name": "claim-payload",
            "fragment": "content digest",
            "apply": mock.Mock(),
            "restore": mock.Mock(),
        }

    def test_rejection_is_asserted_while_corruption_is_present(self) -> None:
        case = self.case()
        calls: list[str] = []
        case["apply"].side_effect = lambda: calls.append("apply")
        case["restore"].side_effect = lambda: calls.append("restore")

        def rollback() -> None:
            calls.append("rollback")
            raise harness.rp.ProjectionError(
                "generation content digest does not match its stored digest"
            )

        with mock.patch.object(harness, "pointer", side_effect=[("A", 4), ("A", 4)]):
            outcome = harness.check_corruption(None, case, rollback)

        self.assertTrue(outcome["ok"], outcome["detail"])
        self.assertEqual(calls, ["apply", "rollback", "restore"])
        self.assertEqual(outcome["before"], outcome["after"])

    def test_accepted_corruption_fails_but_still_restores(self) -> None:
        case = self.case()
        with mock.patch.object(harness, "pointer", side_effect=[("A", 4), ("A", 4)]):
            outcome = harness.check_corruption(None, case, lambda: None)

        self.assertFalse(outcome["ok"])
        self.assertTrue(outcome["accepted"])
        case["restore"].assert_called_once()

    def test_unexpected_exception_fails_and_still_restores(self) -> None:
        case = self.case()

        def rollback() -> None:
            raise RuntimeError("driver lost")

        with mock.patch.object(harness, "pointer", side_effect=[("A", 4), ("A", 4)]):
            outcome = harness.check_corruption(None, case, rollback)

        self.assertFalse(outcome["ok"])
        self.assertIn("driver lost", outcome["error"])
        case["restore"].assert_called_once()

    def test_pointer_change_during_refusal_fails(self) -> None:
        case = self.case()

        def rollback() -> None:
            raise harness.rp.ProjectionError("generation content digest mismatch")

        with mock.patch.object(harness, "pointer", side_effect=[("A", 4), ("B", 5)]):
            outcome = harness.check_corruption(None, case, rollback)

        self.assertFalse(outcome["ok"])
        case["restore"].assert_called_once()

    def test_apply_failure_still_restores(self) -> None:
        case = self.case()

        def apply() -> None:
            raise RuntimeError("partial write")

        case["apply"].side_effect = apply
        with mock.patch.object(harness, "pointer", side_effect=[("A", 4)]):
            with self.assertRaises(RuntimeError):
                harness.check_corruption(None, case, lambda: None)
        case["restore"].assert_called_once()


class RaceControlTest(unittest.TestCase):
    def transition(self, generation: str, epoch: int, expected: int) -> dict:
        return {
            "ok": True,
            "expected_epoch": expected,
            "result": {
                "generation": generation,
                "restored": True,
                "active_epoch": epoch,
            },
        }

    def noop(self, generation: str, epoch: int, expected: int) -> dict:
        return {
            "ok": True,
            "expected_epoch": expected,
            "result": {
                "generation": generation,
                "restored": False,
                "active_epoch": epoch,
            },
        }

    def stale(self, expected: int) -> dict:
        return {
            "ok": False,
            "expected_epoch": expected,
            "error": harness.STALE_MESSAGE,
        }

    def test_one_activation_and_one_stale_refusal_is_a_conflict(self) -> None:
        outcomes = [self.transition("A", 11, 10), self.stale(10)]
        verdict = harness.classify_race(outcomes, "C", 10, "A", 11)
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["status"], "conflict")
        self.assertEqual(verdict["transitions"], 1)
        self.assertEqual(verdict["stale_refusals"], 1)

    def test_noop_only_is_not_a_race(self) -> None:
        outcomes = [self.noop("C", 10, 10), self.noop("C", 10, 10)]
        verdict = harness.classify_race(outcomes, "C", 10, "C", 10)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["status"], "no-attempt-succeeded")

    def test_noop_plus_transition_is_rejected(self) -> None:
        outcomes = [self.noop("C", 10, 10), self.transition("A", 11, 10)]
        verdict = harness.classify_race(outcomes, "C", 10, "A", 11)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["status"], "no-op-plus-transition")

    def test_serial_two_transitions_are_rejected(self) -> None:
        outcomes = [self.transition("A", 11, 10), self.transition("B", 12, 11)]
        verdict = harness.classify_race(outcomes, "C", 10, "B", 12)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["status"], "serial-two-transitions")

    def test_unequal_expected_epochs_do_not_prove_overlap(self) -> None:
        outcomes = [self.transition("A", 11, 10), self.stale(11)]
        verdict = harness.classify_race(outcomes, "C", 10, "A", 11)
        self.assertFalse(verdict["ok"])
        self.assertFalse(verdict["overlapping_epochs"])
        self.assertEqual(verdict["status"], "expected-epochs-not-observed")

    def test_unexpected_error_invalidates_the_race(self) -> None:
        outcomes = [
            self.transition("A", 11, 10),
            {"ok": False, "expected_epoch": 10, "error": "boltdb unavailable"},
        ]
        verdict = harness.classify_race(outcomes, "C", 10, "A", 11)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["unexpected"], 1)

    def test_winner_pointer_mismatch_is_rejected(self) -> None:
        outcomes = [self.transition("A", 11, 10), self.stale(10)]
        verdict = harness.classify_race(outcomes, "C", 10, "B", 11)
        self.assertFalse(verdict["ok"])
        self.assertFalse(verdict["pointer_ok"])


class ActivateFixtureTest(unittest.TestCase):
    """Race retries must roll back to an existing fixture, not reload it."""

    def test_first_attempt_creates_through_load(self) -> None:
        calls = []
        result = harness.activate_fixture(
            lambda document: calls.append("load") or {"generation": "C"},
            lambda generation: calls.append("rollback") or {"generation": generation},
            {"doc": 1}, "C")
        self.assertEqual({"generation": "C"}, result)
        self.assertEqual(["load"], calls)

    def test_retry_rolls_back_when_load_refuses_a_ready_generation(self) -> None:
        calls = []

        def load(document):
            calls.append("load")
            raise Exception("retired generation cannot be reactivated by loading an old export")

        def rollback(generation):
            calls.append("rollback")
            return {"generation": generation, "restored": True}

        result = harness.activate_fixture(load, rollback, {}, "C")
        self.assertEqual({"generation": "C", "restored": True}, result)
        self.assertEqual(["load", "rollback"], calls)

    def test_unrelated_load_error_still_propagates(self) -> None:
        def load(document):
            raise Exception("generation content digest does not match its stored digest")

        with self.assertRaisesRegex(Exception, "content digest"):
            harness.activate_fixture(load, lambda generation: {"generation": generation}, {}, "C")

    def test_wrong_generation_is_refused(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "wrong generation"):
            harness.activate_fixture(lambda document: {"generation": "B"},
                                     lambda generation: {"generation": generation}, {}, "C")


class ObservationWriteTest(unittest.TestCase):
    """Pin the exact call shape the product uses for a competing rollback."""

    class Session:
        """Mimic the Neo4j driver: execute_write(fn, *args) -> fn(tx, *args)."""

        def __init__(self) -> None:
            self.calls: list[tuple] = []

        def execute_write(self, function, *args, **kwargs):
            self.calls.append((args, kwargs))
            return function(object(), *args, **kwargs)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

    class Driver:
        def __init__(self) -> None:
            self.created: list["ObservationWriteTest.Session"] = []

        def session(self, **kwargs):
            session = ObservationWriteTest.Session()
            self.created.append(session)
            return session

    def test_execute_write_forwards_positional_arguments(self) -> None:
        driver = self.Driver()
        proxy = harness._ObservedDriver(driver)

        def product(transaction, generation):
            return {"generation": generation}

        result = proxy.session().execute_write(product, "GEN-A")

        self.assertEqual({"generation": "GEN-A"}, result)
        self.assertEqual((("GEN-A",), {}), driver.created[0].calls[0])

    def test_rollback_observed_uses_the_product_call_shape(self) -> None:
        driver = self.Driver()

        def stand_in(driver_arg, *, generation):
            # Same shape as reviewed_projection.rollback_projection.
            with driver_arg.session() as session:
                return session.execute_write(lambda tx, gen: {"generation": gen}, generation)

        original = harness.rp.rollback_projection
        harness.rp.rollback_projection = stand_in
        try:
            result, observation, error = harness.rollback_observed(driver, "GEN-B")
        finally:
            harness.rp.rollback_projection = original

        self.assertIsNone(error)
        self.assertEqual({"generation": "GEN-B"}, result)
        self.assertEqual((("GEN-B",), {}), driver.created[0].calls[0])
        self.assertIsInstance(observation, dict)

    def test_single_parameter_wrapper_cannot_accept_the_product_call_shape(self) -> None:
        driver = self.Driver()

        def old_style_wrapper(transaction):
            return transaction

        # The driver passes the product's positional argument to the callback.
        # A one-parameter wrapper therefore fails, which was the real defect.
        with self.assertRaises(TypeError):
            driver.session().execute_write(old_style_wrapper, "GEN-A")


class ObservationTest(unittest.TestCase):
    class Transaction:
        def run(self, query: str, **params):
            q = " ".join(query.split())
            # The rollback query also contains the active-state MATCH and
            # returns active.generation, so it must be classified first.
            if "current_epoch = $expected_epoch" in q:
                return fake_result([{"active_generation": "A", "active_epoch": 8}])
            if "RETURN active.generation AS active_generation" in q:
                return fake_result([{"active_generation": "R", "active_epoch": 7}])
            return fake_result()

    def test_expected_epoch_and_switch_are_observed_inside_the_transaction(self) -> None:
        observation: dict = {}
        transaction = harness._ObservedTransaction(self.Transaction(), observation)
        transaction.run(
            harness.rp.ACTIVE_STATE_QUERY, active_key="k"
        ).single()
        transaction.run(
            harness.rp.ROLLBACK_QUERY,
            generation="A", active_key="k", expected_epoch=7,
        ).single()

        self.assertEqual(observation["expected_epoch"], 7)
        self.assertEqual(observation["expected_generation"], "R")
        self.assertIs(observation["switched"], True)
        self.assertEqual(observation["switched_epoch"], 8)

    def test_failed_switch_is_recorded_as_no_row(self) -> None:
        class Stale(ObservationTest.Transaction):
            def run(self, query: str, **params):
                if "current_epoch = $expected_epoch" in " ".join(query.split()):
                    return fake_result([])
                return super().run(query, **params)

        observation: dict = {}
        transaction = harness._ObservedTransaction(Stale(), observation)
        transaction.run(
            harness.rp.ROLLBACK_QUERY,
            generation="A", active_key="k", expected_epoch=7,
        ).single()
        self.assertIs(observation["switched"], False)


class PlanSession:
    def __init__(self, driver: "PlanDriver") -> None:
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, query: str, **params):
        q = " ".join(query.split())
        self.driver.queries.append(q)
        active = self.driver.active
        if "a.generation AS generation, a.epoch AS epoch" in q:
            return fake_result([] if active is None else [dict(active)])
        if "count(n) AS generation_count" in q:
            return fake_result([{"generation_count": 0 if active is None else 1}])
        if "ORDER BY g.generation" in q:
            return fake_result([] if active is None else [{"generation": active["generation"]}])
        if "count(n) AS total" in q:
            if "g" in params:
                return fake_result([
                    {"total": 7 if active and params["g"] == active["generation"] else 0}
                ])
            return fake_result([{"total": 0 if active is None else 7}])
        raise AssertionError("unhandled plan query: " + q)


class PlanDriver:
    def __init__(self, active=None) -> None:
        self.active = copy.deepcopy(active)
        self.queries: list[str] = []
        self.closed = False

    def session(self, database=None, **kwargs):
        return PlanSession(self)

    def verify_connectivity(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


def run_args(receipt: str = "") -> argparse.Namespace:
    return argparse.Namespace(
        plan=True,
        apply=False,
        self_test=False,
        uri="bolt://localhost:7687",
        username="neo4j",
        password_file="",
        receipt=receipt,
        allow_container_network=False,
    )


def apply_args(receipt: str = "") -> argparse.Namespace:
    args = run_args(receipt)
    args.plan = False
    args.apply = True
    return args


def assert_no_writes(test: unittest.TestCase, queries: list[str]) -> None:
    writes = [
        query for query in queries
        if any(token in query.upper() for token in ("MERGE", "CREATE", "DELETE", "SET "))
    ]
    test.assertEqual(writes, [], "plan issued a write query")


class PlanReadOnlyTest(unittest.TestCase):
    def test_plan_is_read_only_with_an_absent_baseline(self) -> None:
        driver = PlanDriver(active=None)
        with mock.patch.object(
            harness.rp, "load_projection",
            side_effect=AssertionError("plan must not load a generation"),
        ), mock.patch.object(
            harness.rp, "rollback_projection",
            side_effect=AssertionError("plan must not roll back"),
        ), mock.patch.object(harness, "teardown") as teardown:
            code = harness.run(run_args(), driver=driver)

        self.assertEqual(code, 0)
        self.assertTrue(driver.closed)
        teardown.assert_not_called()
        assert_no_writes(self, driver.queries)

    def test_plan_is_read_only_with_an_active_baseline(self) -> None:
        active = {"generation": "retained", "epoch": 5}
        driver = PlanDriver(active=active)
        with mock.patch.object(
            harness.rp, "load_projection",
            side_effect=AssertionError("plan must not load a generation"),
        ), mock.patch.object(
            harness.rp, "rollback_projection",
            side_effect=AssertionError("plan must not roll back"),
        ), mock.patch.object(harness, "teardown") as teardown:
            code = harness.run(run_args(), driver=driver)

        self.assertEqual(code, 0)
        teardown.assert_not_called()
        assert_no_writes(self, driver.queries)
        self.assertEqual(driver.active, active, "plan changed the active pointer")

    def test_plan_with_injected_driver_skips_credentials(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            code = harness.run(run_args(), driver=PlanDriver(active=None))
        self.assertEqual(code, 0)


class TeardownSession:
    def __init__(self, driver: "TeardownDriver") -> None:
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def run(self, query: str, **params):
        q = " ".join(query.split())
        driver = self.driver
        driver.queries.append(q)
        if "a.generation AS generation, a.epoch AS epoch" in q:
            return fake_result([] if driver.active is None else [dict(driver.active)])
        if "DETACH DELETE a" in q:
            driver.active = None
            return fake_result()
        if "DETACH DELETE n" in q:
            if driver.fail_delete:
                raise RuntimeError("delete refused")
            driver.deleted.extend(params["generations"])
            return fake_result()
        if "count(n) AS generation_count" in q:
            return fake_result([{"generation_count": len(driver.generations)}])
        if "ORDER BY g.generation" in q:
            return fake_result([{"generation": g} for g in sorted(driver.generations)])
        if "count(n) AS total" in q:
            if "g" in params:
                value = driver.retained_nodes if params["g"] == driver.retained else 0
                return fake_result([{"total": value}])
            return fake_result([{"total": driver.total_nodes}])
        raise AssertionError("unhandled teardown query: " + q)


class TeardownDriver:
    def __init__(
        self,
        active,
        *,
        retained: str = "r" * 64,
        total_nodes: int = 7,
        retained_nodes: int = 7,
        fail_delete: bool = False,
    ) -> None:
        self.active = copy.deepcopy(active)
        self.retained = retained
        self.total_nodes = total_nodes
        self.retained_nodes = retained_nodes
        self.fail_delete = fail_delete
        self.generations = [retained]
        self.deleted: list[str] = []
        self.queries: list[str] = []
        self.closed = False

    def session(self, database=None, **kwargs):
        return TeardownSession(self)

    def verify_connectivity(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class TeardownTest(unittest.TestCase):
    def baseline(self, generation):
        return {
            "generation_count": 1 if generation else 0,
            "generations": [generation] if generation else [],
            "active_generation": generation,
            "epoch": 5,
            "projection_nodes": 7,
            "retained_nodes": 7 if generation else 0,
        }

    def test_restores_baseline_and_deletes_only_fixtures(self) -> None:
        retained = "r" * 64
        driver = TeardownDriver({"generation": "A", "epoch": 9})
        recorder = harness.Recorder()

        def rollback(target, *, generation):
            target.active = {"generation": generation, "epoch": 10}
            return {
                "generation": generation,
                "restored": True,
                "active": True,
                "active_epoch": 10,
            }

        with mock.patch.object(harness.rp, "rollback_projection", side_effect=rollback):
            result = harness.teardown(
                driver, ["A", "B", "C"], self.baseline(retained), recorder
            )

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["restore"], "rolled-back")
        self.assertEqual(result["deleted"], ["A", "B", "C"])
        self.assertEqual(result["pointer_after"], [retained, 10])
        self.assertTrue(result["epoch_moved"], "restore epoch movement must be recorded")
        self.assertEqual(recorder.steps[-1]["step"], "teardown")

    def test_failed_restore_keeps_the_referenced_fixture(self) -> None:
        retained = "r" * 64
        driver = TeardownDriver({"generation": "A", "epoch": 9})
        recorder = harness.Recorder()

        def rollback(target, *, generation):
            raise harness.rp.ProjectionError("generation not found")

        with mock.patch.object(harness.rp, "rollback_projection", side_effect=rollback):
            result = harness.teardown(
                driver, ["A", "B", "C"], self.baseline(retained), recorder
            )

        self.assertFalse(result["ok"])
        self.assertEqual(result["restore"], "failed")
        self.assertEqual(result["deleted"], ["B", "C"])
        self.assertEqual(result["retained_fixture_generations"], ["A"])
        self.assertIn("still references", result["blocked_reason"])

    def test_absent_baseline_removes_the_fixture_pointer(self) -> None:
        driver = TeardownDriver({"generation": "A", "epoch": 3})
        recorder = harness.Recorder()
        result = harness.teardown(driver, ["A", "B", "C"], self.baseline(None), recorder)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["restore"], "pointer-removed")
        self.assertEqual(result["deleted"], ["A", "B", "C"])
        self.assertEqual(result["pointer_after"], [None, 0])

    def test_empty_created_list_still_restores_the_pointer(self) -> None:
        retained = "r" * 64
        driver = TeardownDriver({"generation": "A", "epoch": 9})
        recorder = harness.Recorder()

        def rollback(target, *, generation):
            target.active = {"generation": generation, "epoch": 10}
            return {"generation": generation, "restored": True, "active_epoch": 10}

        with mock.patch.object(harness.rp, "rollback_projection", side_effect=rollback):
            result = harness.teardown(driver, [], self.baseline(retained), recorder)

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["deleted"], [])
        self.assertEqual(result["pointer_after"], [retained, 10])

    def test_delete_failure_is_recorded_without_losing_the_verdict(self) -> None:
        retained = "r" * 64
        driver = TeardownDriver({"generation": "A", "epoch": 9}, fail_delete=True)
        recorder = harness.Recorder()

        def rollback(target, *, generation):
            target.active = {"generation": generation, "epoch": 10}
            return {"generation": generation, "restored": True, "active_epoch": 10}

        with mock.patch.object(harness.rp, "rollback_projection", side_effect=rollback):
            result = harness.teardown(
                driver, ["A", "B", "C"], self.baseline(retained), recorder
            )

        self.assertFalse(result["ok"])
        self.assertIn("delete refused", result["cleanup_error"])
        self.assertEqual(result["pointer_after"], [retained, 10])


class FixtureSelectionTest(unittest.TestCase):
    def test_only_new_generations_are_deletable(self) -> None:
        self.assertEqual(
            harness.new_fixtures(["A", "B", "C"], ["R", "A"]),
            ["B", "C"],
        )
        self.assertEqual(harness.new_fixtures(["A", "B", "C"], ["R"]), ["A", "B", "C"])


class OverallVerdictTest(unittest.TestCase):
    def test_failed_step_is_never_a_pass(self) -> None:
        self.assertEqual(
            harness.overall_verdict("pass", False, True, 1), "fail"
        )

    def test_pass_requires_every_step_and_clean_teardown(self) -> None:
        self.assertEqual(
            harness.overall_verdict("pass", True, True, 0), "pass"
        )
        self.assertEqual(
            harness.overall_verdict("pass", True, False, 2), "teardown-failed"
        )

    def test_plan_and_guard_keep_their_own_verdicts(self) -> None:
        self.assertEqual(harness.overall_verdict("plan", True, True, 0), "plan")
        self.assertEqual(
            harness.overall_verdict("guard-refused", True, True, 2),
            "guard-refused",
        )
        self.assertEqual(harness.overall_verdict("error", False, True, 2), "error")


class RunTeardownWiringTest(unittest.TestCase):
    def baseline(self) -> dict:
        return {
            "generation_count": 0,
            "generations": [],
            "active_generation": None,
            "epoch": 0,
            "projection_nodes": 0,
            "retained_nodes": 0,
        }

    def driver(self) -> PlanDriver:
        return PlanDriver(active=None)

    def test_product_failure_still_runs_teardown(self) -> None:
        driver = self.driver()
        with mock.patch.object(
            harness, "baseline_state", return_value=self.baseline()
        ), mock.patch.object(
            harness, "teardown", return_value={"attempted": True, "ok": True}
        ) as teardown, mock.patch.object(
            harness.rp, "load_projection",
            side_effect=[
                {"generation": "A"},
                {"generation": "B"},
                {"generation": "C"},
            ],
        ), mock.patch.object(
            harness.rp, "rollback_projection",
            side_effect=[
                {"generation": "A", "restored": True, "active_epoch": 3},
                {"generation": "A", "restored": False, "active_epoch": 3},
            ],
        ), mock.patch.object(
            harness, "corruption_steps",
            side_effect=harness.ProductFailure("synthetic corruption failure"),
        ):
            code = harness.run(apply_args(), driver=driver)

        self.assertEqual(code, 1)
        teardown.assert_called_once()

    def test_unexpected_exception_still_runs_teardown(self) -> None:
        driver = self.driver()
        with mock.patch.object(
            harness, "baseline_state", return_value=self.baseline()
        ), mock.patch.object(
            harness, "teardown", return_value={"attempted": True, "ok": True}
        ) as teardown, mock.patch.object(
            harness.rp, "load_projection", side_effect=RuntimeError("driver lost")
        ):
            code = harness.run(apply_args(), driver=driver)

        self.assertEqual(code, 2)
        teardown.assert_called_once()


if __name__ == "__main__":
    unittest.main()
