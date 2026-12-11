#!/usr/bin/env python3
"""Batch non-heldout corpus extractor over WikiCrop's 27 Oct 2026 SQL dump.

Enforces a hard sealed boundary rejecting P-HELDOUT10 page IDs and titles
before decoding wikitext, splits non-heldout pages into crop-grouped batches
under MediaWiki's ClaimDocument size bounds, runs kg_worker_2_5_0, validates
every output against candidate-claims.v2.schema.json, and writes a consolidated
human-review sheet plus anonymized structural coverage metrics.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import jsonschema

EXTENSION_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_V2_PATH = EXTENSION_ROOT / "schema" / "candidate-claims.v2.schema.json"

# Sealed P-HELDOUT10 blocklist — NEVER inspect, extract, or include in batch artifacts.
HELDOUT_PAGE_IDS = frozenset({200, 209, 214, 260, 284, 287, 289, 292, 303, 318})
HELDOUT_TITLES = frozenset({
    "Lúa_OM6976",
    "Lúa_OM2517",
    "Lúa_OM6677",
    "Lúa_OM35",
    "Lúa_AGPPS103",
    "Lúa_BL9",
    "Lúa_OM4488",
    "Lúa_OM48",
    "Lúa_OM3",
    "Lúa_OM429",
})


def _load_worker_2_5_0():
    spec = importlib.util.spec_from_file_location(
        "kg_worker_2_5_0", EXTENSION_ROOT / "bin" / "kg_worker_2_5_0.py"
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _unhex(val: Any) -> Any:
    if isinstance(val, str) and val.startswith("0x"):
        return bytes.fromhex(val[2:]).decode("utf-8", errors="replace")
    return val


def _parse_tuples(stmt_list: list[str]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for line in stmt_list:
        i = line.find("VALUES\n")
        if i < 0:
            i = line.find("VALUES ")
        if i < 0:
            continue
        s = line[i + 6 :].strip()
        idx, n = 0, len(s)
        while idx < n:
            if s[idx] == "(":
                idx += 1
                vals: list[Any] = []
                while idx < n:
                    while idx < n and s[idx] in " \t\n\r":
                        idx += 1
                    if s[idx] == "'":
                        idx += 1
                        buf = []
                        while idx < n:
                            ch = s[idx]
                            if ch == "\\":
                                idx += 1
                                if idx < n:
                                    esc = s[idx]
                                    buf.append({"n": "\n", "r": "\r", "t": "\t", "0": "\0"}.get(esc, esc))
                                    idx += 1
                            elif ch == "'":
                                idx += 1
                                break
                            else:
                                buf.append(ch)
                                idx += 1
                        vals.append("".join(buf))
                    else:
                        start = idx
                        while idx < n and s[idx] not in ",)":
                            idx += 1
                        tok = s[start:idx].strip()
                        if tok == "NULL":
                            vals.append(None)
                        elif tok.isdigit() or (tok.startswith("-") and tok[1:].isdigit()):
                            vals.append(int(tok))
                        else:
                            vals.append(tok)
                    while idx < n and s[idx] in " \t\n\r":
                        idx += 1
                    if idx < n and s[idx] == ",":
                        idx += 1
                    elif idx < n and s[idx] == ")":
                        idx += 1
                        break
                rows.append(vals)
            else:
                idx += 1
    return rows


def load_non_heldout_pages_from_sql(sql_path: Path) -> list[dict[str, Any]]:
    tables: dict[str, list[str]] = {k: [] for k in ("page", "slots", "content", "text")}
    cur: str | None = None
    buf: list[str] = []
    with sql_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            matched = False
            for k in tables:
                if line.startswith(f"INSERT INTO `{k}` "):
                    cur = k
                    matched = True
                    break
            if not matched and line.startswith("INSERT INTO "):
                cur = None
            if cur:
                buf.append(line)
                if line.rstrip().endswith(";"):
                    tables[cur].append("".join(buf))
                    buf.clear()
                    cur = None

    raw_pages = _parse_tuples(tables["page"])
    contents = {r[0]: _unhex(r[4]) for r in _parse_tuples(tables["content"])}
    texts = {r[0]: _unhex(r[1]) for r in _parse_tuples(tables["text"])}
    rev_to_text: dict[int, str] = {}
    for srow in _parse_tuples(tables["slots"]):
        if srow[1] == 1:
            addr = contents.get(srow[2], "")
            if isinstance(addr, str) and addr.startswith("tt:"):
                rev_to_text[int(srow[0])] = str(texts.get(int(addr[3:]), ""))

    pages: list[dict[str, Any]] = []
    for row in raw_pages:
        pid, ns, raw_title, is_redir, _, _, _, _, latest = row[:9]
        if ns != 0 or is_redir != 0:
            continue
        title = str(_unhex(raw_title))
        if int(pid) in HELDOUT_PAGE_IDS or title in HELDOUT_TITLES:
            continue
        if title in ("Main_Page", "Trang_Chính"):
            continue
        wikitext = rev_to_text.get(int(latest), "")
        if not wikitext:
            continue
        kind = "species" if "{{InfoPlant1" in wikitext and "{{InfoCropPlant" not in wikitext else "variety"
        crop_guess = title.split("_", 1)[0].replace("_", " ")
        pages.append({
            "page_id": int(pid),
            "revision_id": int(latest),
            "title": title,
            "kind": kind,
            "crop": crop_guess,
            "wikitext": wikitext,
            "text": wikitext,
            "content_hash": hashlib.sha256(wikitext.encode("utf-8")).hexdigest(),
        })
    pages.sort(key=lambda p: p["page_id"])
    return pages


def assert_no_heldout(pages: list[dict[str, Any]]) -> None:
    for page in pages:
        if int(page["page_id"]) in HELDOUT_PAGE_IDS or str(page["title"]) in HELDOUT_TITLES:
            raise AssertionError(f"Held-out boundary violation: {page['page_id']} {page['title']}")


def chunk_pages(pages: list[dict[str, Any]], max_pages_per_batch: int = 25) -> list[list[dict[str, Any]]]:
    batches: list[list[dict[str, Any]]] = []
    for start in range(0, len(pages), max_pages_per_batch):
        batches.append(pages[start : start + max_pages_per_batch])
    return batches


def run_corpus_extraction(
    sql_path: Path,
    output_dir: Path,
    *,
    limit_pages: int | None = None,
    use_ai: bool = False,
) -> dict[str, Any]:
    worker = _load_worker_2_5_0()
    pages = load_non_heldout_pages_from_sql(sql_path)
    if limit_pages is not None and limit_pages > 0:
        pages = pages[:limit_pages]
    assert_no_heldout(pages)

    schema_v2 = json.loads(SCHEMA_V2_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema_v2)

    output_dir.mkdir(parents=True, exist_ok=True)
    batches_dir = output_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    predicate_totals: dict[str, int] = {}
    entity_totals: dict[str, set[str]] = {"Crop": set(), "Variety": set(), "Pest": set(), "Region": set()}
    review_rows: list[dict[str, Any]] = []
    total_claims = 0
    traceable_claims = 0
    batch_summaries = []

    for idx, batch_pages in enumerate(chunk_pages(pages, max_pages_per_batch=20), start=1):
        entities = [worker.base_worker.heuristic_entity(p) for p in batch_pages]
        claims_doc = worker.create_candidate_claims(
            entities,
            batch_pages,
            extraction_method="rules",
            schema_version="2.0",
            use_ai=use_ai,
        )
        validator.validate(claims_doc)

        batch_dir = batches_dir / f"batch_{idx:03d}"
        batch_dir.mkdir(parents=True, exist_ok=True)
        raw_doc = {
            "schema_version": "1.0",
            "page_count": len(batch_pages),
            "pages": batch_pages,
        }
        (batch_dir / "raw_data.json").write_text(
            json.dumps(raw_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (batch_dir / "candidate_claims.json").write_text(
            json.dumps(claims_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        claims = claims_doc["claims"]
        total_claims += len(claims)
        traceable_claims += sum(1 for c in claims if c.get("traceability_complete"))
        for c in claims:
            pred = c["predicate"]
            predicate_totals[pred] = predicate_totals.get(pred, 0) + 1
            s = c["subject"]
            entity_totals.setdefault(s["type"], set()).add(s["id"])
            if c.get("object"):
                o = c["object"]
                entity_totals.setdefault(o["type"], set()).add(o["id"])
            ev = c["evidence"][0]
            review_rows.append({
                "batch": f"batch_{idx:03d}",
                "claim_id": c["claim_id"][:16],
                "page_id": ev["page_id"],
                "page_title": ev["page_title"],
                "revision_id": ev["revision_id"],
                "subject": f"{s['type']}:{s.get('label', s['id'])}",
                "predicate": pred,
                "target": f"{c['object']['type']}:{c['object'].get('label', c['object']['id'])}"
                if c.get("object")
                else c["value"],
                "qualifiers": json.dumps(c["qualifiers"], ensure_ascii=False),
                "quote": (ev.get("supporting_span") or ev.get("location") or "")[:180].replace("\n", " "),
                "review_decision": "PENDING",
                "reviewer_reason": "",
            })

        batch_summaries.append({
            "batch": f"batch_{idx:03d}",
            "pages": len(batch_pages),
            "claims": len(claims),
            "predicates": claims_doc["summary"]["claims_by_predicate"],
        })

    csv_path = output_dir / "full_corpus_review_sheet.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        fieldnames = [
            "batch", "claim_id", "page_id", "page_title", "revision_id",
            "subject", "predicate", "target", "qualifiers", "quote",
            "review_decision", "reviewer_reason",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(review_rows)

    summary = {
        "extractor_version": worker.EXTRACTOR_VERSION,
        "schema_version": "2.0",
        "ontology_version": "1.0",
        "heldout_excluded_ids": sorted(HELDOUT_PAGE_IDS),
        "non_heldout_pages_processed": len(pages),
        "batch_count": len(batch_summaries),
        "total_candidate_claims": total_claims,
        "traceability_complete_count": traceable_claims,
        "unique_entities": {k: len(v) for k, v in entity_totals.items()},
        "claims_by_predicate": dict(sorted(predicate_totals.items())),
        "batches": batch_summaries,
    }
    (output_dir / "corpus_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract all non-heldout WikiCrop pages safely.")
    parser.add_argument("--sql", required=True, help="Path to mediawiki_20261027.sql")
    parser.add_argument("--output-dir", required=True, help="Private directory for batch outputs")
    parser.add_argument("--limit-pages", type=int, default=0, help="Optional cap for testing")
    args = parser.parse_args()

    summary = run_corpus_extraction(
        Path(args.sql),
        Path(args.output_dir),
        limit_pages=args.limit_pages or None,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
