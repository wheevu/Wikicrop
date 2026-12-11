#!/usr/bin/env python3
"""C-19 lifecycle verification against one real, disposable Neo4j instance.

This exercises the reviewed-projection path that the unit suite covers only with
a fake driver:

  1. baseline record, then a read-only plan that issues no write and calls no
     rollback;
  2. an apply-only preflight proving the retained generation can still be
     restored before any fixture exists;
  3. load generation A, load generation B, rollback to A, then repeat the
     rollback and require a no-op with the epoch unchanged;
  4. six count-preserving corruptions of a ready generation, each applied,
     asserted while the corruption is present, and restored in a finally block;
  5. an epoch race between two competing rollbacks in which both transactions
     must observe the same expected epoch, exactly one must activate, and the
     other must be refused by the stale-epoch guard;
  6. failure-safe teardown that restores the baseline pointer and deletes only
     this run's fictional generations on success, product failure and
     unexpected exception.

It writes only to the instance you name. Canonical graphs are excluded by the
URI scope and the operator runbook; the harness restores a retained baseline
without deleting it.

Usage:
  # offline: validate the fixture documents
  python3 c19_lifecycle.py --self-test

  # read-only: inspect the target, issue no write
  python3 c19_lifecycle.py --uri bolt://graph:7687 --plan

  # execute on a disposable instance
  WIKIKG_NEO4J_PASSWORD=... python3 c19_lifecycle.py \
      --uri bolt://graph:7687 --apply --receipt /tmp/c19-receipt.json

Exit codes:
  0  every step passed, or plan passed
  1  a required assertion failed, or the race was inconclusive
  2  setup, credential, guard, or teardown problem
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import reviewed_projection as rp  # noqa: E402

SCHEMA_VERSION = "wikikg.c19.lifecycle.v2"
PROJECTION_LABELS = (
    rp.LABEL_GENERATION,
    rp.LABEL_CLAIM,
    rp.LABEL_ENTITY,
    rp.LABEL_EVIDENCE,
    rp.LABEL_ACTIVE,
)
LABEL_FILTER = " OR ".join(f"n:{label}" for label in PROJECTION_LABELS)
STALE_MESSAGE = "the active generation changed during rollback"
ACTIVE_STATE_MARKER = (
    "RETURN active.generation AS active_generation, "
    "coalesce(active.epoch, 0) AS active_epoch"
)
ROLLBACK_MARKER = "current_epoch = $expected_epoch"
RACE_ATTEMPTS = 5


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence(index: int, span: str = "good yield") -> dict[str, Any]:
    start = index * 20
    return {
        "evidence_id": sha256_text(f"evidence:{index}"),
        "page_id": 100 + index,
        "revision_id": 200 + index,
        "content_hash": sha256_text(f"content:{index}"),
        "page_title": f"Synthetic page {index}",
        "extraction_method": "rules",
        "extractor_version": "3.0.0",
        "location_type": "source_span",
        "source_offset_start": start,
        "source_offset_end": start + len(span),
        "supporting_span": span,
        "span_hash": sha256_text(span),
    }


def property_claim(index: int, value: str = "100 days") -> dict[str, Any]:
    return {
        "snapshot_id": f"{index:064x}",
        "snapshot_hash": sha256_text(f"snapshot:{index}"),
        "claim_id": sha256_text(f"claim:{index}"),
        "review_version": 1,
        "claim_type": "property",
        "subject": {"type": "Crop", "id": "crop:rice"},
        "predicate": "yield",
        "value": value,
        "qualifiers": {"season": {"name": "winter"}},
        "evidence": [evidence(index)],
    }


def relationship_claim(index: int) -> dict[str, Any]:
    return {
        "snapshot_id": f"{index:064x}",
        "snapshot_hash": sha256_text(f"snapshot:{index}"),
        "claim_id": sha256_text(f"claim:{index}"),
        "review_version": 1,
        "claim_type": "relationship",
        "subject": {"type": "Crop", "id": "crop:rice"},
        "predicate": "affected_by",
        "object": {"type": "Pest", "id": "pest:stem-borer"},
        "qualifiers": {"region": ["north", "central"]},
        "evidence": [evidence(index)],
    }


def document(value: str, watermark: str) -> dict[str, Any]:
    claims = [property_claim(1, value), relationship_claim(2)]
    return {
        "schema_version": "wikikg.reviewed-projection.v1",
        "snapshot_count": len(claims),
        "source_watermark": sha256_text(watermark),
        "claims": claims,
    }


def new_fixtures(candidates: list[str], existing: list[str]) -> list[str]:
    """Fixture IDs this run created, excluding any that already existed."""
    present = set(existing)
    return [generation for generation in candidates if generation not in present]


def activate_fixture(
    load: Any, rollback: Any, document: dict[str, Any], generation: str
) -> dict[str, Any]:
    """Activate a fictional fixture that may already exist from a failed attempt.

    The first attempt creates and activates the fixture. Later attempts must not
    reload it: the product correctly refuses to reactivate a ready-but-inactive
    generation through a load, so those attempts roll back to it instead.
    """
    try:
        result = load(document)
    except Exception as error:
        if "retired generation" not in str(error):
            raise
        result = rollback(generation)
    if result.get("generation") != generation:
        raise RuntimeError("fixture activation returned the wrong generation")
    return result


def expected_epochs(baseline_epoch: int) -> dict[str, int]:
    """Epochs implied by the scripted sequence, derived from the baseline.

    Three loads (A, B, C), one rollback to A and a repeated no-op rollback.
    A graph that already holds a projection starts from its own counter.
    """
    return {
        "load_a": baseline_epoch + 1,
        "load_b": baseline_epoch + 2,
        "rollback_a": baseline_epoch + 3,
        "idempotent": baseline_epoch + 3,
        "load_c": baseline_epoch + 4,
    }


def identity() -> dict[str, Any]:
    """Hashes of the bytes actually executed and the implementation they used."""
    harness_path = Path(__file__).resolve()
    implementation_path = Path(rp.__file__).resolve()
    schema_path = Path(rp.SCHEMA_PATH).resolve()
    return {
        "harness": {"path": str(harness_path), "sha256": file_sha256(harness_path)},
        "implementation": {
            "path": str(implementation_path),
            "sha256": file_sha256(implementation_path),
        },
        "schema": {"path": str(schema_path), "sha256": file_sha256(schema_path)},
    }


def session(driver: Any) -> Any:
    return driver.session(database="neo4j")


def counts(driver: Any) -> int:
    with session(driver) as handle:
        record = handle.run(
            f"MATCH (n) WHERE ({LABEL_FILTER}) RETURN count(n) AS total"
        ).single()
    return int(record["total"])


def pointer(driver: Any) -> tuple[str | None, int]:
    with session(driver) as handle:
        record = handle.run(
            "MATCH (a:WikiKGReviewedProjectionActive {key: $key}) "
            "RETURN a.generation AS generation, a.epoch AS epoch",
            key=rp.ACTIVE_KEY,
        ).single()
    if record is None:
        return None, 0
    return record["generation"], int(record["epoch"])


def baseline_state(driver: Any) -> dict[str, Any]:
    """Record what existed before the harness touched anything.

    A retained generation is expected on a graph that already serves a
    projection. The harness never deletes it; it restores the original pointer
    at the end and re-checks the retained node count.
    """
    active_generation, epoch = pointer(driver)
    with session(driver) as handle:
        record = handle.run(
            f"MATCH (n) WHERE ({LABEL_FILTER}) "
            "AND n:WikiKGReviewedProjectionGeneration "
            "RETURN count(n) AS generation_count"
        ).single()
        generations = [
            row["generation"]
            for row in handle.run(
                "MATCH (g:WikiKGReviewedProjectionGeneration) "
                "RETURN g.generation AS generation ORDER BY g.generation"
            )
        ]
    projection_nodes = counts(driver)
    retained_nodes = 0
    if active_generation is not None:
        with session(driver) as handle:
            retained = handle.run(
                f"MATCH (n) WHERE ({LABEL_FILTER}) AND n.generation = $g "
                "RETURN count(n) AS total",
                g=active_generation,
            ).single()
            retained_nodes = int(retained["total"])
    return {
        "generation_count": int(record["generation_count"]),
        "generations": generations,
        "active_generation": active_generation,
        "epoch": epoch,
        "projection_nodes": projection_nodes,
        "retained_nodes": retained_nodes,
    }


def check_uri(uri: str, allow_container_network: bool) -> None:
    parsed = urlsplit(uri)
    if parsed.scheme not in ("bolt", "neo4j"):
        raise SystemExit(f"setup error: unsupported URI scheme in {uri}")
    host = parsed.hostname or ""
    if not host:
        raise SystemExit("setup error: URI has no host")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        loopback = address.is_loopback
    else:
        loopback = host in ("localhost",)
    if not loopback and not allow_container_network:
        raise SystemExit(
            "setup error: non-loopback host requires --allow-container-network"
        )


class Recorder:
    def __init__(self) -> None:
        self.steps: list[dict[str, Any]] = []

    def add(self, step: str, ok: bool, detail: str, **extra: Any) -> None:
        entry = {"step": step, "ok": ok, "detail": detail, "at": time.time()}
        entry.update(extra)
        self.steps.append(entry)
        print(("PASS " if ok else "FAIL ") + step + ": " + detail)


class ProductFailure(Exception):
    """A product assertion failed; the receipt still needs a verdict."""


class HarnessStop(Exception):
    """A deliberate stop: plan, guard refusal, or setup limit."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def failure(message: str) -> None:
    print(f"FAIL {message}", file=sys.stderr)
    raise ProductFailure(message)


def _write(driver: Any, query: str, **params: Any) -> None:
    with session(driver) as handle:
        handle.run(query, **params).consume()


class _ObservedResult:
    def __init__(self, result: Any, on_single: Any) -> None:
        self._result = result
        self._on_single = on_single

    def single(self, *args: Any, **kwargs: Any) -> Any:
        record = self._result.single(*args, **kwargs)
        self._on_single(record)
        return record

    def consume(self) -> Any:
        return self._result.consume()

    def __iter__(self) -> Any:
        return iter(self._result)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._result, name)


class _ObservedTransaction:
    """Record the expected epoch each competing transaction actually used."""

    def __init__(self, transaction: Any, observation: dict[str, Any]) -> None:
        self._transaction = transaction
        self._observation = observation

    def run(self, query: str, **parameters: Any) -> Any:
        normalized = " ".join(query.split())
        if ROLLBACK_MARKER in normalized:
            def record_switch(record: Any) -> None:
                self._observation["switched"] = record is not None
                self._observation["switched_generation"] = (
                    None if record is None else record.get("active_generation")
                )
                self._observation["switched_epoch"] = (
                    None if record is None else record.get("active_epoch")
                )

            return _ObservedResult(
                self._transaction.run(query, **parameters), record_switch
            )
        if ACTIVE_STATE_MARKER in normalized:
            def record_active(record: Any) -> None:
                self._observation["expected_generation"] = (
                    None if record is None else record.get("active_generation")
                )
                self._observation["expected_epoch"] = (
                    None if record is None else int(record.get("active_epoch") or 0)
                )

            return _ObservedResult(
                self._transaction.run(query, **parameters), record_active
            )
        return self._transaction.run(query, **parameters)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._transaction, name)


class _ObservedSession:
    def __init__(self, session: Any, observations: list[dict[str, Any]]) -> None:
        self._session = session
        self._observations = observations

    def execute_write(self, function: Any, *args: Any, **kwargs: Any) -> Any:
        observation: dict[str, Any] = {}

        # The product calls execute_write(_rollback, generation), so the driver
        # invokes the callback as callback(tx, generation). Forwarding the
        # positional arguments is required; dropping them broke the real race.
        def wrapped(
            transaction: Any, *inner_args: Any, **inner_kwargs: Any
        ) -> Any:
            return function(
                _ObservedTransaction(transaction, observation),
                *inner_args,
                **inner_kwargs,
            )

        try:
            return self._session.execute_write(wrapped, *args, **kwargs)
        finally:
            self._observations.append(observation)

    def __enter__(self) -> "_ObservedSession":
        self._session.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        return self._session.__exit__(*exc)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._session, name)


class _ObservedDriver:
    def __init__(self, driver: Any) -> None:
        self._driver = driver
        self.observations: list[dict[str, Any]] = []

    def session(self, **kwargs: Any) -> _ObservedSession:
        return _ObservedSession(self._driver.session(**kwargs), self.observations)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._driver, name)


def rollback_observed(
    driver: Any, generation: str
) -> tuple[dict[str, Any] | None, dict[str, Any], str | None]:
    """Run one rollback and report the expected epoch its transaction used."""
    proxy = _ObservedDriver(driver)
    result = None
    error_text = None
    try:
        result = rp.rollback_projection(proxy, generation=generation)
    except rp.ProjectionError as error:
        error_text = str(error)
    except Exception as error:
        error_text = f"{type(error).__name__}: {error}"
    observation = proxy.observations[-1] if proxy.observations else {}
    return result, observation, error_text


def classify_race(
    outcomes: list[dict[str, Any]],
    start_pointer: str | None,
    start_epoch: int,
    final_pointer: str | None,
    final_epoch: int,
) -> dict[str, Any]:
    """Grade a genuine stale-epoch conflict, not merely two threads.

    Required shape: both transactions observed the same expected epoch; exactly
    one activation happened; exactly one competitor was refused by the epoch
    guard; no no-op and no unexpected error; the pointer and epoch reflect the
    single winner. No-op-only, no-op-plus-transition, two transitions, unequal
    expected epochs and any unexpected error are rejected.
    """
    transitions = [
        item for item in outcomes
        if item.get("ok") and item.get("result", {}).get("restored") is True
    ]
    noops = [
        item for item in outcomes
        if item.get("ok") and item.get("result", {}).get("restored") is False
    ]
    errors = [item for item in outcomes if not item.get("ok")]
    stale = [item for item in errors if STALE_MESSAGE in (item.get("error") or "")]
    unexpected = [item for item in errors if item not in stale]
    expected = [item.get("expected_epoch") for item in outcomes]
    overlapping = (
        len(outcomes) == 2
        and expected[0] is not None
        and expected[0] == expected[1]
        and expected[0] == start_epoch
    )
    one_transition = len(transitions) == 1
    one_stale = len(stale) == 1
    winner = transitions[0] if one_transition else None
    pointer_ok = (
        winner is not None
        and final_pointer == winner["result"]["generation"]
        and start_pointer != final_pointer
    )
    epoch_ok = winner is not None and final_epoch == start_epoch + 1
    ok = (
        one_transition
        and one_stale
        and not noops
        and not unexpected
        and overlapping
        and pointer_ok
        and epoch_ok
    )
    if ok:
        status = "conflict"
    elif not transitions and not stale:
        status = "no-attempt-succeeded"
    elif len(transitions) == 2:
        status = "serial-two-transitions"
    elif transitions and noops and not stale:
        status = "no-op-plus-transition"
    elif not overlapping:
        status = "expected-epochs-not-observed"
    else:
        status = "inconsistent"
    return {
        "ok": ok,
        "status": status,
        "transitions": len(transitions),
        "noops": len(noops),
        "stale_refusals": len(stale),
        "unexpected": len(unexpected),
        "overlapping_epochs": overlapping,
        "expected_epochs": expected,
        "pointer_ok": pointer_ok,
        "epoch_ok": epoch_ok,
    }


def check_corruption(driver: Any, case: dict[str, Any], rollback: Any) -> dict[str, Any]:
    """Apply one corruption, assert rejection while it is present, then restore.

    The rollback runs before the finally block, so an accepted corruption or a
    wrong error message can never be hidden by an already-restored node.
    """
    before_pointer, before_epoch = pointer(driver)
    try:
        case["apply"]()
        accepted = False
        error_text = None
        try:
            rollback()
            accepted = True
        except rp.ProjectionError as error:
            error_text = str(error)
        except Exception as error:  # unexpected type is a failure, not a pass
            error_text = f"{type(error).__name__}: {error}"
        after_pointer, after_epoch = pointer(driver)
        refused = not accepted and error_text is not None
        unchanged = (after_pointer, after_epoch) == (before_pointer, before_epoch)
        matched = refused and case["fragment"] in (error_text or "")
        ok = refused and unchanged and matched
        if accepted:
            detail = "rollback accepted a corrupted generation"
        else:
            detail = f"refused with '{error_text}'; pointer {after_pointer} epoch {after_epoch}"
            if not matched:
                detail += " (unexpected message)"
            if not unchanged:
                detail += " (pointer or epoch changed)"
        return {
            "ok": ok,
            "detail": detail,
            "error": error_text,
            "accepted": accepted,
            "before": [before_pointer, before_epoch],
            "after": [after_pointer, after_epoch],
        }
    finally:
        case["restore"]()


def self_test() -> int:
    for value, watermark in (
        ("100 days", "fixture A"),
        ("180 days", "fixture B"),
        ("240 days", "fixture C"),
    ):
        doc = document(value, watermark)
        rp.validate_manifest_document(doc)
        print(
            "PLAN generation="
            + rp.generation_id(doc)
            + " claims="
            + str(len(doc["claims"]))
            + " value="
            + value
        )
    print("RESULT SELF-TEST PASS")
    return 0


def overall_verdict(
    execution: str, steps_ok: bool, teardown_ok: bool, code: int
) -> str:
    """One receipt verdict that cannot hide a failed recorded step."""
    if execution == "plan":
        return "plan" if code == 0 else "error"
    if execution == "guard-refused":
        return "guard-refused"
    if execution == "fail" or (execution == "pass" and not steps_ok):
        return "fail"
    if execution == "pass" and not teardown_ok:
        return "teardown-failed"
    if execution == "pass" and code == 0:
        return "pass"
    return "error"


def teardown(
    driver: Any, created: list[str], baseline: dict[str, Any], recorder: Recorder
) -> dict[str, Any]:
    """Restore the baseline pointer and delete only this run's generations.

    Runs for success, product failure and unexpected exception. The epoch may
    legitimately advance when the baseline pointer is restored; that movement is
    recorded honestly and never forced back to the baseline value.
    """
    result: dict[str, Any] = {"attempted": True, "ok": True}
    baseline_generation = baseline["active_generation"]
    try:
        before_pointer, before_epoch = pointer(driver)
    except Exception as error:
        result["ok"] = False
        result["pointer_error"] = f"{type(error).__name__}: {error}"
        before_pointer, before_epoch = None, 0
    result["pointer_before"] = [before_pointer, before_epoch]
    result["epoch_before"] = before_epoch

    if baseline_generation is not None:
        if before_pointer == baseline_generation:
            result["restore"] = "already-baseline"
        else:
            try:
                rolled = rp.rollback_projection(driver, generation=baseline_generation)
                result["restore"] = "rolled-back"
                result["restore_result"] = rolled
            except Exception as error:
                result["restore"] = "failed"
                result["restore_error"] = f"{type(error).__name__}: {error}"
                result["ok"] = False
    else:
        if before_pointer is None:
            result["restore"] = "no-pointer-expected"
        elif before_pointer in created:
            try:
                _write(
                    driver,
                    "MATCH (a:WikiKGReviewedProjectionActive {key: $key}) DETACH DELETE a",
                    key=rp.ACTIVE_KEY,
                )
                result["restore"] = "pointer-removed"
            except Exception as error:
                result["restore"] = "failed"
                result["restore_error"] = f"{type(error).__name__}: {error}"
                result["ok"] = False
        else:
            result["restore"] = "foreign-pointer-preserved"

    try:
        pointer_now, _ = pointer(driver)
    except Exception:
        pointer_now = before_pointer
    deletable = [generation for generation in created if generation != pointer_now]
    blocked = [generation for generation in created if generation == pointer_now]
    result["deleted"] = []
    result["retained_fixture_generations"] = blocked
    if blocked:
        result["ok"] = False
        result["blocked_reason"] = "active pointer still references a fixture generation"
    if deletable:
        try:
            cleanup(driver, deletable, delete_active=False)
            result["deleted"] = deletable
        except Exception as error:
            result["cleanup_error"] = f"{type(error).__name__}: {error}"
            result["ok"] = False

    try:
        remaining = counts(driver)
        final_pointer, final_epoch = pointer(driver)
        retained_after = 0
        if baseline_generation is not None:
            with session(driver) as handle:
                row = handle.run(
                    f"MATCH (n) WHERE ({LABEL_FILTER}) AND n.generation = $g "
                    "RETURN count(n) AS total",
                    g=baseline_generation,
                ).single()
                retained_after = int(row["total"])
    except Exception as error:
        result["ok"] = False
        result["verify_error"] = f"{type(error).__name__}: {error}"
        remaining, final_pointer, final_epoch, retained_after = None, None, 0, 0

    result["pointer_after"] = [final_pointer, final_epoch]
    result["epoch_after"] = final_epoch
    result["epoch_moved"] = final_epoch != before_epoch
    result["projection_nodes"] = remaining
    result["retained_nodes"] = retained_after
    result["expected_projection_nodes"] = baseline["projection_nodes"]
    result["expected_retained_nodes"] = baseline["retained_nodes"]
    result["pointer_ok"] = final_pointer == baseline_generation
    result["nodes_ok"] = remaining == baseline["projection_nodes"]
    result["retained_ok"] = retained_after == baseline["retained_nodes"]
    result["ok"] = (
        bool(result["ok"])
        and result["pointer_ok"]
        and result["nodes_ok"]
        and result["retained_ok"]
    )
    recorder.add(
        "teardown",
        result["ok"],
        f"restore {result['restore']} pointer {final_pointer} epoch {final_epoch} "
        f"nodes {remaining} retained {retained_after} deleted {len(result['deleted'])}",
    )
    return result


def run(args: argparse.Namespace, driver: Any = None) -> int:
    if driver is None:
        password = ""
        if args.password_file:
            password = Path(args.password_file).read_text(encoding="utf-8").strip()
        else:
            password = os.environ.get(rp.PASSWORD_ENV, "")
        if not password:
            print(
                f"setup error: set {rp.PASSWORD_ENV} or pass --password-file",
                file=sys.stderr,
            )
            if args.receipt:
                Path(args.receipt).write_text(
                    json.dumps(
                        {
                            "schema_version": SCHEMA_VERSION,
                            "overall": "setup-error",
                            "error": "missing Neo4j credential handle",
                        },
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            return 2
        driver = rp.create_neo4j_driver(args.uri, args.username, password)

    recorder = Recorder()
    receipt: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "uri": args.uri,
        "scope": "container-network" if args.allow_container_network else "loopback",
        "steps": recorder.steps,
    }
    created: list[str] = []
    touched = False
    baseline: dict[str, Any] | None = None
    execution = "not-run"
    code = 2

    try:
        driver.verify_connectivity()
        receipt["identity"] = identity()
        baseline = baseline_state(driver)
        receipt["baseline"] = baseline
        recorder.add(
            "baseline",
            True,
            f"generations {baseline['generation_count']} nodes "
            f"{baseline['projection_nodes']} pointer "
            f"{baseline['active_generation']} epoch {baseline['epoch']}",
        )

        # Plan is read-only: it inspects and stops before any write transaction.
        if args.plan:
            generation, epoch = pointer(driver)
            recorder.add("plan", True, f"pointer {generation} epoch {epoch}")
            execution = "plan"
            code = 0
            raise HarnessStop(0, "plan")

        # Apply only: prove the retained generation can still be restored before
        # any fixture exists, so a failed experiment cannot strand the pointer.
        if baseline["active_generation"] is not None:
            try:
                rp.rollback_projection(
                    driver, generation=baseline["active_generation"]
                )
            except rp.ProjectionError as error:
                recorder.add(
                    "retained-restorable",
                    False,
                    f"retained generation cannot be re-verified: {error}",
                )
                execution = "guard-refused"
                code = 2
                raise HarnessStop(2, "retained generation cannot be re-verified")
            recorder.add(
                "retained-restorable",
                True,
                f"retained {baseline['active_generation']} still verifies",
            )

        epochs = expected_epochs(baseline["epoch"])
        receipt["expected_epochs"] = epochs

        doc_a = document("100 days", "fixture A")
        doc_b = document("180 days", "fixture B")
        doc_c = document("240 days", "fixture C")
        gen_a = rp.generation_id(doc_a)
        gen_b = rp.generation_id(doc_b)
        gen_c = rp.generation_id(doc_c)
        if len({gen_a, gen_b, gen_c}) != 3:
            raise RuntimeError("fixture generations are not distinct")
        created = new_fixtures([gen_a, gen_b, gen_c], baseline["generations"])
        touched = True

        active = rp.load_projection(doc_a, driver)
        recorder.add("load-A", active["generation"] == gen_a, f"generation {gen_a}")
        gen_pointer, epoch = pointer(driver)
        recorder.add(
            "pointer-A",
            gen_pointer == gen_a and epoch == epochs["load_a"],
            f"pointer {gen_pointer} epoch {epoch} expected {epochs['load_a']}",
        )

        loaded_b = rp.load_projection(doc_b, driver)
        recorder.add("load-B", loaded_b["generation"] == gen_b, f"generation {gen_b}")
        gen_pointer, epoch = pointer(driver)
        recorder.add(
            "pointer-B",
            gen_pointer == gen_b and epoch == epochs["load_b"],
            f"pointer {gen_pointer} epoch {epoch} expected {epochs['load_b']}",
        )

        rolled = rp.rollback_projection(driver, generation=gen_a)
        gen_pointer, epoch = pointer(driver)
        recorder.add(
            "rollback-A",
            rolled.get("restored") is True
            and rolled.get("semantics") == "activate_verified_ready_generation"
            and rolled.get("history_retained") is False
            and gen_pointer == gen_a
            and epoch == epochs["rollback_a"],
            f"pointer {gen_pointer} epoch {epoch} expected {epochs['rollback_a']} "
            f"previous {rolled.get('previous_generation')}",
        )

        again = rp.rollback_projection(driver, generation=gen_a)
        gen_pointer, epoch = pointer(driver)
        recorder.add(
            "rollback-A-idempotent",
            again.get("restored") is False
            and gen_pointer == gen_a
            and epoch == epochs["idempotent"],
            f"restored {again.get('restored')} pointer {gen_pointer} epoch {epoch} "
            f"expected {epochs['idempotent']}",
        )

        receipt["corruptions"] = []
        for case in corruption_steps(driver, gen_b):
            outcome = check_corruption(
                driver, case,
                lambda target=gen_b: rp.rollback_projection(driver, generation=target),
            )
            receipt["corruptions"].append(
                {"name": case["name"], "fragment": case["fragment"], **outcome}
            )
            recorder.add(f"corruption:{case['name']}", outcome["ok"], outcome["detail"])
            if not outcome["ok"]:
                failure(f"corruption case {case['name']} did not behave as required")

        race_attempts: list[dict[str, Any]] = []
        race_verdict: dict[str, Any] | None = None
        for attempt in range(1, RACE_ATTEMPTS + 1):
            # Return to fixture C so both competitors have a real target and a
            # stale-epoch refusal is possible; activating C again is itself
            # honest epoch movement after a failed attempt. The first attempt
            # creates C; later attempts roll back to the ready generation,
            # because the product refuses to reactivate it through a load.
            reset = activate_fixture(
                lambda document: rp.load_projection(document, driver),
                lambda generation: rp.rollback_projection(driver, generation=generation),
                doc_c,
                gen_c,
            )
            start_pointer, start_epoch = pointer(driver)
            barrier = threading.Barrier(2)
            outcomes: list[dict[str, Any]] = []

            def compete(target: str) -> None:
                try:
                    barrier.wait(timeout=15)
                except threading.BrokenBarrierError:
                    outcomes.append({
                        "target": target,
                        "ok": False,
                        "expected_epoch": None,
                        "error": "barrier timeout",
                    })
                    return
                result, observation, error_text = rollback_observed(driver, target)
                entry: dict[str, Any] = {
                    "target": target,
                    "expected_epoch": observation.get("expected_epoch"),
                    "observation": observation,
                }
                if result is not None and error_text is None:
                    entry.update(ok=True, result=result)
                else:
                    entry.update(ok=False, error=error_text)
                outcomes.append(entry)

            threads = [
                threading.Thread(target=compete, args=(gen_a,)),
                threading.Thread(target=compete, args=(gen_b,)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            final_pointer, final_epoch = pointer(driver)
            verdict = classify_race(
                outcomes, start_pointer, start_epoch, final_pointer, final_epoch
            )
            race_attempts.append({
                "attempt": attempt,
                "start_pointer": start_pointer,
                "start_epoch": start_epoch,
                "outcomes": outcomes,
                "final_pointer": final_pointer,
                "final_epoch": final_epoch,
                "verdict": verdict,
            })
            race_verdict = verdict
            if verdict["ok"]:
                break

        receipt["race"] = {"attempts": race_attempts, "verdict": race_verdict}
        if race_verdict is None:
            race_ok = False
            race_detail = "no race attempt completed"
        else:
            race_ok = race_verdict["ok"]
            race_detail = (
                f"status {race_verdict['status']} "
                f"transitions {race_verdict['transitions']} "
                f"stale {race_verdict['stale_refusals']} "
                f"noops {race_verdict['noops']} "
                f"expected_epochs {race_verdict['expected_epochs']} "
                f"pointer_ok {race_verdict['pointer_ok']} "
                f"epoch_ok {race_verdict['epoch_ok']}"
            )
        recorder.add("epoch-race", race_ok, race_detail)
        if not race_ok:
            failure(
                "epoch race was not demonstrated as a stale-epoch conflict "
                f"within {RACE_ATTEMPTS} attempts"
            )

        receipt["generations"] = {"A": gen_a, "B": gen_b, "C": gen_c}
        execution = "pass"
        code = 0
    except HarnessStop as stop:
        code = stop.code
        if execution == "not-run":
            execution = "stopped"
    except ProductFailure as error:
        execution = "fail"
        code = 1
        receipt["failure"] = str(error)
    except Exception as error:
        execution = "error"
        code = 2
        receipt["error"] = f"{type(error).__name__}: {error}"
        traceback.print_exc()
    finally:
        receipt["execution"] = execution
        if baseline is not None and (created or touched):
            try:
                teardown_result = teardown(driver, created, baseline, recorder)
            except Exception as error:
                teardown_result = {
                    "attempted": True,
                    "ok": False,
                    "error": f"{type(error).__name__}: {error}",
                }
                recorder.add("teardown", False, teardown_result["error"])
            receipt["teardown"] = teardown_result
            if not teardown_result.get("ok") and code == 0:
                code = 2
        else:
            receipt["teardown"] = {
                "attempted": False,
                "reason": "no fixture generations created",
            }
        steps_ok = all(step["ok"] for step in recorder.steps)
        if execution == "pass" and not steps_ok and code == 0:
            code = 1
        receipt["overall"] = overall_verdict(
            execution,
            steps_ok,
            receipt["teardown"].get("ok", True),
            code,
        )
        receipt["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        try:
            driver.close()
            receipt["driver_closed"] = True
        except Exception as error:
            receipt["driver_closed"] = False
            receipt["driver_close_error"] = f"{type(error).__name__}: {error}"
        if args.receipt:
            Path(args.receipt).write_text(
                json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            print(f"receipt={args.receipt}")

    return code


def corruption_steps(driver: Any, generation: str) -> list[dict[str, Any]]:
    """Describe each count-preserving corruption as an apply/restore pair.

    Nothing is written here. The caller applies one case, runs the rollback
    assertion while the corruption is present, and restores it in a finally
    block. Nodes are never added or removed; only payloads, links and the
    generation metadata change. The object-link case selects a claim that
    actually has a WIKIKG_REVIEWED_OBJECT link, so it cannot target a property
    claim that has none.
    """
    steps: list[dict[str, Any]] = []
    with session(driver) as handle:
        payload_claim = handle.run(
            "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g}) "
            "RETURN c.snapshot_id AS snapshot_id, c.claim_json AS claim_json, "
            "c.value AS value, c.snapshot_hash AS snapshot_hash "
            "ORDER BY c.snapshot_id LIMIT 1",
            g=generation,
        ).single()
        if payload_claim is None:
            raise RuntimeError("fixture generation has no claim for corruption cases")
        payload_snapshot = payload_claim["snapshot_id"]
        claim_json = payload_claim["claim_json"]
        value = payload_claim["value"]
        snapshot_hash = payload_claim["snapshot_hash"]

        object_claim = handle.run(
            "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g})"
            "-[:WIKIKG_REVIEWED_OBJECT]->() "
            "RETURN c.snapshot_id AS snapshot_id, c.claim_type AS claim_type "
            "ORDER BY c.snapshot_id LIMIT 1",
            g=generation,
        ).single()
        if object_claim is None:
            raise RuntimeError(
                "fixture needs a claim with an object link for the object-link case"
            )
        if object_claim["claim_type"] != "relationship":
            raise RuntimeError(
                "object link is held by a non-relationship claim: "
                + str(object_claim["claim_type"])
            )
        object_snapshot = object_claim["snapshot_id"]

        mutated = json.loads(claim_json)
        mutated["value"] = "999 tonnes/ha"
        mutated_json = rp.canonical_json(mutated)

        def apply_claim() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}) "
                "SET c.value = $v, c.claim_json = $j",
                g=generation, s=payload_snapshot, v="999 tonnes/ha", j=mutated_json,
            )

        def restore_claim() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}) "
                "SET c.value = $v, c.claim_json = $j",
                g=generation, s=payload_snapshot, v=value, j=claim_json,
            )

        steps.append({
            "name": "claim-payload", "fragment": "content digest",
            "apply": apply_claim, "restore": restore_claim,
        })

        original = handle.run(
            "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s})"
            "-[:WIKIKG_REVIEWED_OBJECT]->(e) RETURN e.entity_id AS id LIMIT 1",
            g=generation, s=object_snapshot,
        ).single()
        other = handle.run(
            "MATCH (e:WikiKGReviewedProjectionEntity {generation: $g}) "
            "WHERE e.entity_id <> $id RETURN e.entity_id AS id LIMIT 1",
            g=generation, id=original["id"],
        ).single()
        if other is None:
            raise RuntimeError("fixture needs a second entity for the object-link case")
        original_entity = original["id"]
        other_entity = other["id"]

        def apply_object() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s})"
                "-[r:WIKIKG_REVIEWED_OBJECT]->() DELETE r",
                g=generation, s=object_snapshot,
            )
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}), "
                "(e:WikiKGReviewedProjectionEntity {generation: $g, entity_id: $other}) "
                "CREATE (c)-[:WIKIKG_REVIEWED_OBJECT]->(e)",
                g=generation, s=object_snapshot, other=other_entity,
            )

        def restore_object() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s})"
                "-[r:WIKIKG_REVIEWED_OBJECT]->() DELETE r",
                g=generation, s=object_snapshot,
            )
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}), "
                "(e:WikiKGReviewedProjectionEntity {generation: $g, entity_id: $original}) "
                "CREATE (c)-[:WIKIKG_REVIEWED_OBJECT]->(e)",
                g=generation, s=object_snapshot, original=original_entity,
            )

        steps.append({
            "name": "object-link", "fragment": "object link",
            "apply": apply_object, "restore": restore_object,
        })

        evidence_row = handle.run(
            "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s})"
            "-[:WIKIKG_REVIEWED_EVIDENCE]->(e) "
            "RETURN e.snapshot_id AS snapshot_id, e.evidence_id AS evidence_id LIMIT 1",
            g=generation, s=payload_snapshot,
        ).single()
        if evidence_row is None:
            raise RuntimeError("fixture claim has no evidence link")
        evidence_snapshot = evidence_row["snapshot_id"]
        evidence_id = evidence_row["evidence_id"]

        def apply_evidence_link() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s})"
                "-[r:WIKIKG_REVIEWED_EVIDENCE]->"
                "(e:WikiKGReviewedProjectionEvidence {generation: $g, evidence_id: $eid}) "
                "DELETE r",
                g=generation, s=payload_snapshot, eid=evidence_id,
            )

        def restore_evidence_link() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}), "
                "(e:WikiKGReviewedProjectionEvidence {generation: $g, snapshot_id: $es, evidence_id: $eid}) "
                "MERGE (c)-[:WIKIKG_REVIEWED_EVIDENCE]->(e)",
                g=generation, s=payload_snapshot,
                es=evidence_snapshot, eid=evidence_id,
            )

        steps.append({
            "name": "evidence-link", "fragment": "evidence links",
            "apply": apply_evidence_link, "restore": restore_evidence_link,
        })

        def apply_snapshot_hash() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}) "
                "SET c.snapshot_hash = $h",
                g=generation, s=payload_snapshot, h="f" * 64,
            )

        def restore_snapshot_hash() -> None:
            _write(
                driver,
                "MATCH (c:WikiKGReviewedProjectionClaim {generation: $g, snapshot_id: $s}) "
                "SET c.snapshot_hash = $h",
                g=generation, s=payload_snapshot, h=snapshot_hash,
            )

        steps.append({
            "name": "snapshot-hash", "fragment": "snapshot_hash is inconsistent",
            "apply": apply_snapshot_hash, "restore": restore_snapshot_hash,
        })

        watermark = handle.run(
            "MATCH (g:WikiKGReviewedProjectionGeneration {generation: $g}) "
            "RETURN g.source_watermark AS watermark",
            g=generation,
        ).single()["watermark"]

        def apply_watermark() -> None:
            _write(
                driver,
                "MATCH (g:WikiKGReviewedProjectionGeneration {generation: $g}) "
                "SET g.source_watermark = $w",
                g=generation, w="e" * 64,
            )

        def restore_watermark() -> None:
            _write(
                driver,
                "MATCH (g:WikiKGReviewedProjectionGeneration {generation: $g}) "
                "SET g.source_watermark = $w",
                g=generation, w=watermark,
            )

        steps.append({
            "name": "watermark", "fragment": "content digest",
            "apply": apply_watermark, "restore": restore_watermark,
        })

        stored = handle.run(
            "MATCH (e:WikiKGReviewedProjectionEvidence {generation: $g}) "
            "RETURN e.snapshot_id AS snapshot_id, e.evidence_id AS evidence_id, "
            "e.evidence_json AS evidence_json LIMIT 1",
            g=generation,
        ).single()
        if stored is None:
            raise RuntimeError("fixture generation has no evidence row")
        stored_json = stored["evidence_json"]
        original_evidence = json.loads(stored_json)
        altered = dict(original_evidence)
        altered["supporting_span"] = "altered span"
        altered["source_offset_end"] = altered["source_offset_start"] + len("altered span")
        altered["span_hash"] = sha256_text("altered span")
        altered_json = rp.canonical_json(altered)

        def apply_evidence_payload() -> None:
            _write(
                driver,
                "MATCH (e:WikiKGReviewedProjectionEvidence {generation: $g, snapshot_id: $s, evidence_id: $id}) "
                "SET e.supporting_span = $span, e.span_hash = $span_hash, "
                "e.source_offset_end = $offset_end, e.evidence_json = $payload_json",
                g=generation, s=stored["snapshot_id"], id=stored["evidence_id"],
                span="altered span", span_hash=altered["span_hash"],
                offset_end=altered["source_offset_end"], payload_json=altered_json,
            )

        def restore_evidence_payload() -> None:
            _write(
                driver,
                "MATCH (e:WikiKGReviewedProjectionEvidence {generation: $g, snapshot_id: $s, evidence_id: $id}) "
                "SET e.supporting_span = $span, e.span_hash = $span_hash, "
                "e.source_offset_end = $offset_end, e.evidence_json = $payload_json",
                g=generation, s=stored["snapshot_id"], id=stored["evidence_id"],
                span=original_evidence["supporting_span"],
                span_hash=original_evidence["span_hash"],
                offset_end=original_evidence["source_offset_end"],
                payload_json=stored_json,
            )

        steps.append({
            "name": "evidence-payload", "fragment": "content digest",
            "apply": apply_evidence_payload, "restore": restore_evidence_payload,
        })

    return steps


def cleanup(driver: Any, generations: list[str], delete_active: bool) -> None:
    with session(driver) as handle:
        handle.run(
            "MATCH (n) WHERE n.generation IN $generations DETACH DELETE n",
            generations=generations,
        ).consume()
        if delete_active:
            handle.run(
                "MATCH (a:WikiKGReviewedProjectionActive {key: $key}) DETACH DELETE a",
                key=rp.ACTIVE_KEY,
            ).consume()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default="", metavar="bolt://host:7687")
    parser.add_argument("--username", default="neo4j")
    parser.add_argument("--password-file", default="")
    parser.add_argument("--receipt", default="")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--allow-container-network",
        action="store_true",
        help="permit a non-loopback container host name; printed in the receipt",
    )
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()
    if not args.uri:
        print("setup error: --uri is required unless --self-test is used", file=sys.stderr)
        return 2
    if not args.plan and not args.apply:
        print("setup error: pass --plan, --apply, or --self-test", file=sys.stderr)
        return 2
    try:
        check_uri(args.uri, args.allow_container_network)
    except SystemExit as error:
        print(error, file=sys.stderr)
        return 2
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
