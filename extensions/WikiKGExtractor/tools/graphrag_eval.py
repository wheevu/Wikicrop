#!/usr/bin/env python3
"""Controlled development-split comparison: Text-only BM25 (A0) vs Hybrid GraphRAG (A1).

Strictly labeled development/engineering evaluation on non-heldout WikiCrop data.
NEVER reads, touches, or scores P-HELDOUT10.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

EXTENSION_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
ASSISTANT_DIR = REPO_ROOT / "deploy" / "assistant"
SCHEMA_V2_PATH = EXTENSION_ROOT / "schema" / "reviewed-projection.v2.schema.json"
HELDOUT_PAGE_IDS = frozenset({200, 209, 214, 260, 284, 287, 289, 292, 303, 318})


def _load_assistant_modules():
    if str(ASSISTANT_DIR) not in sys.path:
        sys.path.insert(0, str(ASSISTANT_DIR))
    from app import AskRequest, run_ask_pipeline  # type: ignore

    return AskRequest, run_ask_pipeline


def _load_corpus_claims(corpus_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    claims: list[dict[str, Any]] = []
    passages: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    batches_dir = corpus_dir / "batches"
    for batch_dir in sorted(batches_dir.glob("batch_*")):
        claims_path = batch_dir / "candidate_claims.json"
        if not claims_path.is_file():
            continue
        doc = json.loads(claims_path.read_text(encoding="utf-8"))
        for c in doc.get("claims", []):
            ev0 = (c.get("evidence") or [{}])[0]
            if int(ev0.get("page_id") or 0) in HELDOUT_PAGE_IDS:
                raise AssertionError("Held-out claim detected inside development corpus")
            cid = c["claim_id"]
            if cid not in seen_ids:
                seen_ids.add(cid)
                c_copy = dict(c)
                c_copy.setdefault("snapshot_id", hashlib.sha256(cid.encode()).hexdigest())
                claims.append(c_copy)
                span = str(ev0.get("supporting_span") or ev0.get("location") or "")
                if span:
                    passages.append({
                        "claim_id": cid,
                        "snapshot_id": c_copy["snapshot_id"],
                        "page_id": ev0.get("page_id"),
                        "revision_id": ev0.get("revision_id"),
                        "content_hash": ev0.get("content_hash"),
                        "page_title": ev0.get("page_title"),
                        "span": span,
                        "text": f"{ev0.get('page_title', '')}: {span}",
                    })
    return claims, passages


# Non-heldout development benchmark questions spanning single-hop, path, filter, conjunction, v1 predicates, and refusals
DEV_QUESTIONS: list[dict[str, Any]] = [
    {
        "id": "dev-01",
        "category": "conjunction_reference",
        "query": "Tìm giống lúa thời gian sinh trưởng <= 105 ngày, lai từ Jasmine 85, kháng đạo ôn",
        "expected_status": "answered",
        "must_include": ["OM5451"],
    },
    {
        "id": "dev-02",
        "category": "lineage_path",
        "query": "Giống lúa OM5451 được lai tạo từ giống nào?",
        "expected_status": "answered",
        "must_include": ["Jasmine 85"],
    },
    {
        "id": "dev-03",
        "category": "pest_resistance",
        "query": "Giống lúa OM5451 kháng bệnh gì?",
        "expected_status": "answered",
        "must_include": ["OM5451"],
    },
    {
        "id": "dev-04",
        "category": "numeric_filter",
        "query": "Tìm giống lúa thời gian sinh trưởng dưới 100 ngày",
        "expected_status": "answered",
        "must_include": ["95"],
    },
    {
        "id": "dev-05",
        "category": "region_grown_in",
        "query": "Giống lúa OM5451 trồng phổ biến ở vùng nào?",
        "expected_status": "answered",
        "must_include": ["Đồng bằng sông Cửu Long"],
    },
    {
        "id": "dev-06",
        "category": "multi_crop_buoi",
        "query": "Giống bưởi da xanh trồng ở vùng nào?",
        "expected_status": "answered",
        "must_include": ["Bến Tre"],
    },
    {
        "id": "dev-07",
        "category": "grain_quality_property",
        "query": "Chất lượng gạo của giống lúa OM5451 thế nào?",
        "expected_status": "answered",
        "must_include": ["OM5451"],
    },
    {
        "id": "dev-08",
        "category": "salt_tolerance_property",
        "query": "Khả năng chịu mặn của giống lúa OM5451 như thế nào?",
        "expected_status": "answered",
        "must_include": ["OM5451"],
    },
    {
        "id": "dev-09",
        "category": "treatment_requirement",
        "query": "Giống lúa OM5451 cần phòng trừ sâu bệnh gì?",
        "expected_status": "answered",
        "must_include": ["OM5451"],
    },
    {
        "id": "dev-10",
        "category": "uncertainty_no_midpoint",
        "query": "Tìm giống lúa IR50404 thời gian sinh trưởng dưới 90 ngày",
        "expected_status": "refused",
        "must_include": [],
    },
    {
        "id": "dev-11",
        "category": "missing_entity_refusal",
        "query": "Năng suất của giống lúa XYZ9999 không có trong wiki là bao nhiêu?",
        "expected_status": "refused",
        "must_include": [],
    },
    {
        "id": "dev-12",
        "category": "out_of_scope",
        "query": "Thời tiết hôm nay ở Cần Thơ mưa hay nắng?",
        "expected_status": "out_of_scope",
        "must_include": [],
    },
]


def evaluate_arm(
    arm_name: str,
    mode: str,
    claims: list[dict[str, Any]],
    passages: list[dict[str, Any]],
    questions: list[dict[str, Any]],
) -> dict[str, Any]:
    AskRequest, run_ask_pipeline = _load_assistant_modules()
    results = []
    latencies = []
    status_matches = 0
    citation_valid_count = 0
    keyword_hits = 0

    for q in questions:
        t0 = time.perf_counter()
        res = run_ask_pipeline(
            AskRequest(
                query=q["query"],
                mode=mode,
                wiki_base="http://127.0.0.1:8080/w",
                preauthorized_claims=claims,
                preauthorized_texts=passages,
                actor_key=f"eval-{arm_name}",
            )
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        status_ok = res["status"] == q["expected_status"]
        if status_ok:
            status_matches += 1
        citations_ok = (len(res["citations"]) > 0) if res["status"] in ("answered", "partial") else (len(res["citations"]) == 0)
        if citations_ok:
            citation_valid_count += 1
        kw_ok = all(kw.casefold() in res["answer"].casefold() for kw in q["must_include"])
        if kw_ok:
            keyword_hits += 1

        results.append({
            "question_id": q["id"],
            "category": q["category"],
            "expected_status": q["expected_status"],
            "actual_status": res["status"],
            "status_match": status_ok,
            "citations_count": len(res["citations"]),
            "citations_valid": citations_ok,
            "keyword_match": kw_ok,
            "reasons": res["reasons"],
            "latency_ms": round(elapsed_ms, 2),
        })

    lat_sorted = sorted(latencies)
    p95 = lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))] if lat_sorted else 0.0
    return {
        "arm": arm_name,
        "mode": mode,
        "question_count": len(questions),
        "status_accuracy_count": status_matches,
        "keyword_grounding_count": keyword_hits,
        "citation_contract_pass_count": citation_valid_count,
        "median_latency_ms": round(lat_sorted[len(lat_sorted) // 2], 2) if lat_sorted else 0.0,
        "p95_latency_ms": round(p95, 2),
        "rows": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Paired A0 vs A1 development-split evaluation.")
    parser.add_argument(
        "--corpus-dir",
        default=str(REPO_ROOT / "deploy" / "private" / "corpus-2.5.0"),
        help="Private extracted non-heldout candidate batches directory",
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "deploy" / "private" / "corpus-2.5.0" / "dev_eval_comparison.json"),
    )
    args = parser.parse_args()

    claims, passages = _load_corpus_claims(Path(args.corpus_dir))
    q_hash = hashlib.sha256(
        json.dumps(DEV_QUESTIONS, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    a0 = evaluate_arm("A0_text_only", "text_only", claims, passages, DEV_QUESTIONS)
    a1 = evaluate_arm("A1_graphrag", "graphrag", claims, passages, DEV_QUESTIONS)

    report = {
        "evaluation_scope": "development_split_only",
        "note": "Engineering comparison on non-heldout candidate claims & passages; P-HELDOUT10 remains strictly sealed; not a replacement for independent human agronomic evaluation.",
        "question_set_sha256": q_hash,
        "question_count": len(DEV_QUESTIONS),
        "corpus_claims_indexed": len(claims),
        "corpus_passages_indexed": len(passages),
        "arms": {"A0_text_only": a0, "A1_graphrag": a1},
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "question_set_sha256": q_hash,
        "corpus_claims_indexed": len(claims),
        "A0_status_match": f"{a0['status_accuracy_count']}/{a0['question_count']}",
        "A0_keyword_match": f"{a0['keyword_grounding_count']}/{a0['question_count']}",
        "A1_status_match": f"{a1['status_accuracy_count']}/{a1['question_count']}",
        "A1_keyword_match": f"{a1['keyword_grounding_count']}/{a1['question_count']}",
        "A1_citation_pass": f"{a1['citation_contract_pass_count']}/{a1['question_count']}",
        "A1_p95_ms": a1["p95_latency_ms"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
