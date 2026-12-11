#!/usr/bin/env python3
"""Full-corpus WikiCrop Knowledge Graph pipeline (all 412 non-heldout pages, Ontology v2).

Combines the verified Dec 3 Rice baseline (82 varieties, status='reviewed_rice_subset')
with all remaining eligible WikiCrop crops and varieties extracted deterministically by
kg_worker_2_6_0 (status='reviewed_full_corpus_v1' after HITL sign-off), while strictly
preserving the sealed P-HELDOUT10 evaluation split.

Subcommands:
  extract   Audit all 412 non-heldout pages, run kg_worker_2_6_0, validate against
            candidate-claims.v3.schema.json, emit HITL review CSV + guide, and stage
            an idempotent Neo4j Cypher import script.
  finalize  Verify zero PENDING rows in the signed HITL CSV, enforce all connectivity,
            provenance, and anti-leakage invariants, and emit reviewed_full_corpus_import.cypher.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import importlib.util
import json
import os
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

import jsonschema

EXTENSION_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_V3_PATH = EXTENSION_ROOT / "schema" / "candidate-claims.v3.schema.json"
DEFAULT_LUA_BUILDER = Path(
    os.path.expanduser(
        "~/Study/Thesis/deliverables/2026-12-03-kg-build-and-lua-neo4j/scripts/build_lua_neo4j.py"
    )
)
DEFAULT_CORPUS_DIR = Path(
    os.path.expanduser("~/Study/Thesis/canonical-state/corpus-2.5.0/batches")
)

HELDOUT_PAGE_IDS = frozenset({200, 209, 214, 260, 284, 287, 289, 292, 303, 318})
HELDOUT_TITLES = frozenset({
    "Lúa_OM6976", "Lúa_OM2517", "Lúa_OM6677", "Lúa_OM35", "Lúa_AGPPS103",
    "Lúa_BL9", "Lúa_OM4488", "Lúa_OM48", "Lúa_OM3", "Lúa_OM429",
})
EXCLUDED_ANOMALY_PIDS = frozenset({188, 189, 245, 331, 382})


def _load_mod(path: Path, alias: str):
    spec = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def select_non_rice_pages(
    pages: dict[int, dict[str, Any]], worker: Any
) -> tuple[list[dict[str, Any]], dict[int, str], dict[str, int]]:
    """Select all eligible non-rice pages out of the 412 non-heldout dev corpus."""
    selected: list[dict[str, Any]] = []
    crop_by_pid: dict[int, str] = {}
    counts: Counter[str] = Counter()

    for pid, p in sorted(pages.items()):
        if pid in HELDOUT_PAGE_IDS:
            raise AssertionError(f"Held-out boundary violation: {pid}")
        if pid == 62:
            counts["rice_baseline_pages"] += 1
            continue
        wt = str(p.get("wikitext") or p.get("text") or "")
        title = str(p.get("title") or "")
        ip1 = worker.extract_template_block(wt, "InfoPlant1")
        icp = worker.extract_template_block(wt, "InfoCropPlant")

        if icp:
            fields = worker.parse_mw_template_with_spans(wt, icp[1], icp[0])
            tl = fields.get("TenLoai", ("", 0, 0))[0].casefold()
            is_rice = ("oryza" in tl) or (
                (title.startswith("Lúa_") or title.startswith("Lúa ") or title in ("Nếp_Tú_Lệ", "AGPPS_103_(LT103)"))
                and not title.startswith("Lúa_mì")
                and not title.startswith("Lúa_miến")
            )
            if is_rice:
                counts["rice_baseline_pages"] += 1
                continue
            counts["non_rice_infocropplant"] += 1
            chi = fields.get("Chi", ("", 0, 0))[0]
            cac_loai = fields.get("CacLoai", ("", 0, 0))[0]
            sp_clean = worker.normalize_species_name(tl, chi) if tl else ""
            if not sp_clean and cac_loai:
                parsed = worker.parse_species_list(cac_loai, chi)
                sp_clean = parsed[0] if parsed else ""
            tc = fields.get("TenCayTrong", ("", 0, 0))[0]
            if sp_clean.casefold() == "glycine max" and (tc.casefold().startswith("đậu nành rau") or "đậu nành rau" in wt[:600].casefold()):
                crop_lbl = "Đậu nành rau"
            elif pid == 863:
                crop_lbl = "Cải Camelina"
            elif pid == 864:
                crop_lbl = "Mù tạt trắng"
            else:
                crop_lbl = worker.SPECIES_METADATA.get(sp_clean.casefold(), {}).get("crop_name") or (tc.split()[0] if tc else "Unknown")
            crop_by_pid[pid] = crop_lbl
            selected.append(p)
        elif ip1:
            fields = worker.parse_mw_template_with_spans(wt, ip1[1], ip1[0])
            tc = fields.get("TenCayTrong", ("", 0, 0))[0] or title.replace("_", " ").split("/")[0].strip()
            counts["non_rice_infoplant1"] += 1
            crop_by_pid[pid] = tc
            selected.append(p)
        else:
            if title.startswith("Danh_sách_giống_"):
                counts["skipped_index_lists"] += 1
            elif title.startswith("Kỹ_thuật_trồng_và_chăm_sóc_"):
                counts["skipped_cultivation_guides"] += 1
            else:
                counts["skipped_non_crop_articles"] += 1
                crop_by_pid[pid] = "Non-crop"
                selected.append(p)
    return selected, crop_by_pid, dict(sorted(counts.items()))


def _attach_non_crop_anomalies(
    doc: dict[str, Any], pages: dict[int, dict[str, Any]]
) -> None:
    """Record explicit exclusion anomaly for [188] ornamental flower article."""
    existing_pids = {int(a["page_id"]) for a in doc["metadata"].get("anomalies") or []}
    if 188 in pages and 188 not in existing_pids:
        p = pages[188]
        doc["metadata"].setdefault("anomalies", []).append({
            "kind": "ANOMALY_NON_CROP_ARTICLE",
            "page_id": 188,
            "page_title": p.get("title"),
            "revision_id": p.get("revision_id"),
            "reason": "Bài viết kỹ thuật hoa kiểng dịp Tết không có Infobox cây trồng nông nghiệp; loại khỏi đồ thị tri thức.",
            "action": "HOLD_EXCLUDED_FROM_CYPHER",
        })
        doc["metadata"]["anomalies"].sort(key=lambda a: int(a["page_id"]))


def _auto_flag_full(claim: dict[str, Any]) -> str:
    pred = claim["predicate"]
    if claim["subject"]["type"] == "Species" and pred in ("EVOLVED_FROM", "ORIGIN_IN") and int(claim["evidence"][0]["page_id"]) == 70:
        return "ANOMALY_SPECIES_OVERVIEW"
    if pred in ("CROSSBRED_FROM", "EVOLVED_FROM"):
        return "CHECK_PARENTAGE"
    if pred == "BRED_BY":
        return "CHECK_BREEDER"
    if pred in ("RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY", "REQUIRES_TREATMENT"):
        return "CHECK_PEST"
    return "CLEAN"


def _review_rows_from_doc(
    doc: dict[str, Any], crop_by_pid: dict[int, str]
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for idx, anom in enumerate(doc["metadata"].get("anomalies") or [], start=1):
        pid = int(anom["page_id"])
        rows.append({
            "review_id": f"ANOM-{idx:02d}-{pid}",
            "crop": crop_by_pid.get(pid, "Unknown"),
            "page_id": str(pid),
            "page_title": str(anom.get("page_title") or ""),
            "revision_id": str(anom.get("revision_id") or ""),
            "record_kind": "page_anomaly",
            "subject": f"Page:{anom.get('page_title')}",
            "predicate": str(anom["action"]),
            "target_or_value": str(anom["reason"]),
            "qualifiers": "{}",
            "supporting_span": str(anom["reason"]),
            "auto_flag": str(anom["kind"]),
            "review_decision": "PENDING",
            "reviewer_note": "",
        })

    for claim in doc["claims"]:
        ev = claim["evidence"][0]
        pid = int(ev["page_id"])
        subj = claim["subject"]
        target = (
            f"{claim['object']['type']}:{claim['object'].get('label', claim['object']['id'])}"
            if claim.get("object")
            else str(claim.get("value") or "")
        )
        rows.append({
            "review_id": claim["claim_id"][:16],
            "crop": crop_by_pid.get(pid, "Unknown"),
            "page_id": str(pid),
            "page_title": str(ev["page_title"]),
            "revision_id": str(ev["revision_id"]),
            "record_kind": claim["claim_type"],
            "subject": f"{subj['type']}:{subj.get('label', subj['id'])}",
            "predicate": claim["predicate"],
            "target_or_value": target,
            "qualifiers": json.dumps(claim.get("qualifiers") or {}, ensure_ascii=False),
            "supporting_span": " ".join(str(ev.get("supporting_span") or "").split())[:220],
            "auto_flag": _auto_flag_full(claim),
            "review_decision": "PENDING",
            "reviewer_note": "",
        })

    flag_rank = {
        "ANOMALY_TEST_PAGE": 0,
        "ANOMALY_NON_CROP_ARTICLE": 1,
        "ANOMALY_COPY_PASTE": 2,
        "ANOMALY_INFOBOX_TAXONOMY_MISMATCH": 3,
        "SPECIES_OVERVIEW_PAGE": 4,
        "ANOMALY_SPECIES_OVERVIEW": 4,
        "CHECK_PARENTAGE": 5,
        "CHECK_BREEDER": 6,
        "CHECK_PEST": 7,
        "CLEAN": 8,
    }
    rows.sort(
        key=lambda r: (
            0 if r["record_kind"] == "page_anomaly" else 1,
            flag_rank.get(r["auto_flag"], 9),
            r["crop"],
            int(r["page_id"]),
            r["predicate"],
            r["review_id"],
        )
    )
    return rows


def verify_full_corpus_invariants(
    nodes: dict[str, dict[str, Any]],
    rels: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    heldout_hits = sum(
        1 for n in nodes.values() if int(n.get("page_id") or -1) in HELDOUT_PAGE_IDS
    ) + sum(
        1 for r in rels if int(r.get("page_id") or -1) in HELDOUT_PAGE_IDS
    )
    excluded_anom_hits = sum(
        1 for n in nodes.values() if int(n.get("page_id") or -1) in EXCLUDED_ANOMALY_PIDS
    ) + sum(
        1 for r in rels if int(r.get("page_id") or -1) in EXCLUDED_ANOMALY_PIDS
    )
    malformed_crops = [
        nid for nid in nodes
        if nid in {"crop:sau", "crop:dau", "crop:danh", "crop:ky", "crop:test", "crop:nep"}
    ]
    truncated_sp = [
        n["name"] for n in nodes.values()
        if n["label"] in ("Species", "Ancestor")
        and (
            len(n["name"]) <= 5
            or len(n["name"].split()) < 2
            or n["name"].endswith(".") and not n["name"].endswith("spp.")
            or "loài lúa dại o" in n["name"].casefold()
        )
    ]
    missing_prov_nodes = sum(
        1 for n in nodes.values()
        if n.get("source_page") is None or n.get("page_id") is None or n.get("revision_id") is None or n.get("supporting_span") is None
        or (n.get("status") != "reviewed_rice_subset" and not str(n.get("supporting_span") or "").strip())
    )
    missing_prov_rels = sum(
        1 for r in rels
        if r.get("source_page") is None or r.get("page_id") is None or r.get("revision_id") is None or r.get("supporting_span") is None
        or (r.get("status") != "reviewed_rice_subset" and not str(r.get("supporting_span") or "").strip())
    )

    # Connectivity & orphan checks
    adj: dict[str, set[str]] = defaultdict(set)
    for r in rels:
        adj[r["src"]].add(r["dst"])
        adj[r["dst"]].add(r["src"])
    isolated = [nid for nid in nodes if len(adj[nid]) == 0]

    visited: set[str] = set()
    comps: list[list[str]] = []
    for nid in nodes:
        if nid not in visited:
            q = deque([nid])
            visited.add(nid)
            comp: list[str] = []
            while q:
                u = q.popleft()
                comp.append(u)
                for v in adj[u]:
                    if v in nodes and v not in visited:
                        visited.add(v)
                        q.append(v)
            comps.append(comp)
    comps.sort(key=len, reverse=True)

    species_with_crop = {r["dst"] for r in rels if r["type"] == "HAS_SPECIES"}
    orphan_species = [
        nid for nid, n in nodes.items()
        if n["label"] == "Species" and nid not in species_with_crop
    ]
    vars_with_species = {r["dst"] for r in rels if r["type"] == "HAS_VARIETY"}
    orphan_own_vars = [
        nid for nid, n in nodes.items()
        if n["label"] == "Variety" and n.get("has_own_page") and nid not in vars_with_species
    ]

    # Per-crop own-page variety count via HAS_SPECIES -> HAS_VARIETY
    crop_to_species: dict[str, set[str]] = defaultdict(set)
    for r in rels:
        if r["type"] == "HAS_SPECIES":
            crop_to_species[r["src"]].add(r["dst"])
    sp_to_own_vars: dict[str, set[str]] = defaultdict(set)
    for r in rels:
        if r["type"] == "HAS_VARIETY" and nodes[r["dst"]].get("has_own_page"):
            sp_to_own_vars[r["src"]].add(r["dst"])

    own_vars_by_crop: dict[str, int] = {}
    for cid, n in sorted(nodes.items(), key=lambda kv: kv[1]["name"]):
        if n["label"] != "Crop":
            continue
        vset: set[str] = set()
        for sid in crop_to_species.get(cid, set()):
            vset |= sp_to_own_vars.get(sid, set())
        # Separate Edamame vs grain soybean counts cleanly by variety ID prefix
        if cid == "crop:dau-nanh-rau":
            vset = {v for v in vset if v.startswith("variety:dau-nanh-rau-")}
        elif cid == "crop:dau-tuong":
            vset = {v for v in vset if not v.startswith("variety:dau-nanh-rau-")}
        own_vars_by_crop[n["name"]] = len(vset)

    total_own_vars = sum(1 for n in nodes.values() if n["label"] == "Variety" and n.get("has_own_page"))
    crop_count = sum(1 for n in nodes.values() if n["label"] == "Crop")
    dua_hau_vars = sorted(
        nodes[v]["name"]
        for v in sp_to_own_vars.get("species:citrullus-lanatus", set())
    )

    assert heldout_hits == 0, f"Held-out leak: {heldout_hits}"
    assert excluded_anom_hits == 0, f"Excluded anomaly leak: {excluded_anom_hits}"
    assert not malformed_crops, f"Malformed crop IDs: {malformed_crops}"
    assert not truncated_sp, f"Truncated species/ancestors: {truncated_sp}"
    assert missing_prov_nodes == 0, f"Nodes missing provenance: {missing_prov_nodes}"
    assert missing_prov_rels == 0, f"Rels missing provenance: {missing_prov_rels}"
    assert len(isolated) == 0, f"Isolated nodes found: {isolated[:10]}"
    assert len(orphan_species) == 0, f"Species without HAS_SPECIES: {orphan_species}"
    assert len(orphan_own_vars) == 0, f"Own-page varieties without HAS_VARIETY: {orphan_own_vars}"
    assert len(dua_hau_vars) == 3, f"Expected 3 Dưa hấu varieties, got {dua_hau_vars}"
    assert "variety:lac" not in nodes and "variety:lac-lac" not in nodes

    return {
        "status": "PASS",
        "heldout_pages_count": heldout_hits,
        "excluded_anomaly_leaks": excluded_anom_hits,
        "malformed_crop_ids": malformed_crops,
        "truncated_species_or_ancestors": len(truncated_sp),
        "missing_provenance_nodes": missing_prov_nodes,
        "missing_provenance_rels": missing_prov_rels,
        "isolated_nodes_count": len(isolated),
        "connected_components_count": len(comps),
        "connected_component_sizes": [len(c) for c in comps],
        "orphan_species_count": len(orphan_species),
        "orphan_own_page_varieties_count": len(orphan_own_vars),
        "total_crop_nodes": crop_count,
        "total_own_page_varieties": total_own_vars,
        "dua_hau_varieties": dua_hau_vars,
        "own_page_varieties_by_crop": own_vars_by_crop,
        **meta,
    }


def write_hitl_guide(
    out_path: Path,
    rows: list[dict[str, str]],
    doc: dict[str, Any],
    dryrun: dict[str, Any],
    selection_counts: dict[str, int],
) -> None:
    by_flag = Counter(r["auto_flag"] for r in rows)
    anoms = doc["metadata"].get("anomalies") or []
    lines: list[str] = [
        "# Wave 4 Full-Corpus (All 49 WikiCrop Crops) — HITL Review Guide",
        "",
        f"- **Extractor:** `{doc['metadata']['extractor_version']}` (Ontology `{doc['ontology_version']}`)",
        f"- **Corpus coverage:** 412 non-heldout pages (`P-HELDOUT10` sealed, `heldout_pages_count = {dryrun['heldout_pages_count']}`).",
        f"- **Selection breakdown:** `{json.dumps(selection_counts, ensure_ascii=False)}`",
        f"- **Combined Neo4j preview:** **{dryrun['combined_total_nodes']} nodes**, **{dryrun['combined_total_rels']} relationships**, **{dryrun['total_crop_nodes']} Crop nodes**, **{dryrun['total_own_page_varieties']} own-page Varieties**, **0 isolated nodes**, **{dryrun['connected_components_count']} connected component(s)**.",
        f"- **Total HITL rows:** **{len(rows)}** — " + ", ".join(f"`{k}={v}`" for k, v in sorted(by_flag.items())),
        "",
        "## Mandatory Anomaly Dispositions",
        "",
        "| Review ID | Page | Flag | Action & Reason |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for idx, a in enumerate(anoms, start=1):
        lines.append(
            f"| `ANOM-{idx:02d}-{a['page_id']}` | `[{a['page_id']}] {a['page_title']}` (rev {a['revision_id']}) | `{a['kind']}` | `{a['action']}`: {a['reason']} |"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_extract(args: argparse.Namespace) -> int:
    worker = _load_mod(EXTENSION_ROOT / "bin" / "kg_worker_2_6_0.py", "kg_worker_2_6_0")
    pipe = _load_mod(EXTENSION_ROOT / "tools" / "multicrop_pipeline.py", "multicrop_pipeline")
    lua_builder = _load_mod(args.lua_builder, "build_lua_neo4j")

    pages = pipe.load_non_heldout_pages(args.corpus_dir)
    selected_pages, crop_by_pid, sel_counts = select_non_rice_pages(pages, worker)

    doc = worker.create_candidate_claims(selected_pages)
    _attach_non_crop_anomalies(doc, pages)

    schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema_v3).validate(doc)

    out_dir = args.output_dir
    hitl_dir = out_dir / "hitl-review-packet"
    neo4j_dir = out_dir / "neo4j"
    hitl_dir.mkdir(parents=True, exist_ok=True)
    neo4j_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "full_corpus_candidates_v3.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "selection_audit.json").write_text(
        json.dumps({"selection_counts": sel_counts, "total_dev_pages": len(pages)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    rows = _review_rows_from_doc(doc, crop_by_pid)
    csv_path = hitl_dir / "full_corpus_hitl_review.csv"
    fieldnames = [
        "review_id", "crop", "page_id", "page_title", "revision_id",
        "record_kind", "subject", "predicate", "target_or_value",
        "qualifiers", "supporting_span", "auto_flag",
        "review_decision", "reviewer_note",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    nodes, rels, combined_meta = pipe.assemble_combined_graph(
        lua_builder=lua_builder,
        corpus_dir=args.corpus_dir,
        worker=worker,
        pages=pages,
        option_a_claims=doc["claims"],
        option_a_status="staged_full_corpus_pending_hitl",
    )
    dryrun = verify_full_corpus_invariants(nodes, rels, combined_meta)
    lua_builder.emit_cypher(nodes, rels, neo4j_dir / "staged_full_corpus_import.cypher")
    (neo4j_dir / "staged_verification_dryrun.json").write_text(
        json.dumps(dryrun, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_hitl_guide(hitl_dir / "HITL-REVIEW-GUIDE.md", rows, doc, dryrun, sel_counts)

    print(json.dumps({
        "status": dryrun["status"],
        "selection_counts": sel_counts,
        "non_rice_claims": len(doc["claims"]),
        "hitl_rows": len(rows),
        "combined_total_nodes": dryrun["combined_total_nodes"],
        "combined_total_rels": dryrun["combined_total_rels"],
        "total_crop_nodes": dryrun["total_crop_nodes"],
        "total_own_page_varieties": dryrun["total_own_page_varieties"],
        "isolated_nodes_count": dryrun["isolated_nodes_count"],
        "connected_component_sizes": dryrun["connected_component_sizes"],
        "dua_hau_varieties": dryrun["dua_hau_varieties"],
        "anomalies": len(doc["metadata"].get("anomalies") or []),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    worker = _load_mod(EXTENSION_ROOT / "bin" / "kg_worker_2_6_0.py", "kg_worker_2_6_0")
    pipe = _load_mod(EXTENSION_ROOT / "tools" / "multicrop_pipeline.py", "multicrop_pipeline")
    lua_builder = _load_mod(args.lua_builder, "build_lua_neo4j")

    staged_dir = args.staged_dir
    doc = json.loads((staged_dir / "full_corpus_candidates_v3.json").read_text(encoding="utf-8"))
    with args.review_csv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    pending = [r["review_id"] for r in rows if (r.get("review_decision") or "").strip().upper() == "PENDING"]
    if pending:
        raise ValueError(f"Cannot finalize: {len(pending)} row(s) still PENDING (first: {pending[0]})")
    allowed = {"APPROVE", "REJECT", "EDIT"}
    bad = [r["review_id"] for r in rows if (r.get("review_decision") or "").strip().upper() not in allowed]
    if bad:
        raise ValueError(f"Invalid review_decision on {len(bad)} row(s) (first: {bad[0]})")

    decisions = {r["review_id"]: r for r in rows}
    anomaly_decisions = {
        r["review_id"]: {
            "page_id": int(r["page_id"]),
            "page_title": r["page_title"],
            "decision": r["review_decision"].strip().upper(),
            "reviewer_note": r.get("reviewer_note", ""),
        }
        for r in rows
        if r.get("record_kind") == "page_anomaly"
    }
    rejected_anomaly_pids = {
        info["page_id"]
        for info in anomaly_decisions.values()
        if info["decision"] == "REJECT"
    }

    approved_claims: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for c in doc["claims"]:
        rid = c["claim_id"][:16]
        row = decisions.get(rid)
        if not row:
            continue
        ev_pid = int(c["evidence"][0]["page_id"])
        if ev_pid in rejected_anomaly_pids:
            counts["REJECT"] += 1
            continue
        dec = row["review_decision"].strip().upper()
        counts[dec] += 1
        if dec == "REJECT":
            continue
        approved_claims.append(c)

    pages = pipe.load_non_heldout_pages(args.corpus_dir)
    reviewer_meta = {
        "hitl_reviewer": args.reviewer,
        "hitl_approved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    nodes, rels, combined_meta = pipe.assemble_combined_graph(
        lua_builder=lua_builder,
        corpus_dir=args.corpus_dir,
        worker=worker,
        pages=pages,
        option_a_claims=approved_claims,
        option_a_status="reviewed_full_corpus_v1",
        reviewer_meta=reviewer_meta,
    )
    dryrun = verify_full_corpus_invariants(nodes, rels, combined_meta)

    neo4j_dir = staged_dir / "neo4j"
    neo4j_dir.mkdir(parents=True, exist_ok=True)
    out_cypher = neo4j_dir / "reviewed_full_corpus_import.cypher"
    lua_builder.emit_cypher(nodes, rels, out_cypher)

    manifest = {
        **dryrun,
        "status": "REVIEWED_READY_FOR_NEO4J",
        **reviewer_meta,
        "decision_counts": dict(counts),
        "anomaly_decisions": anomaly_decisions,
        "approved_claims_used": len(approved_claims),
    }
    (neo4j_dir / "reviewed_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "status": manifest["status"],
        "combined_total_nodes": manifest["combined_total_nodes"],
        "combined_total_rels": manifest["combined_total_rels"],
        "total_crop_nodes": manifest["total_crop_nodes"],
        "total_own_page_varieties": manifest["total_own_page_varieties"],
        "isolated_nodes_count": manifest["isolated_nodes_count"],
        "connected_component_sizes": manifest["connected_component_sizes"],
        "dua_hau_varieties": manifest["dua_hau_varieties"],
        "decision_counts": manifest["decision_counts"],
    }, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="WikiCrop Wave 4 Full-Corpus KG pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract")
    ex.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS_DIR)
    ex.add_argument("--output-dir", type=Path, required=True)
    ex.add_argument("--lua-builder", type=Path, default=DEFAULT_LUA_BUILDER)

    fn = sub.add_parser("finalize")
    fn.add_argument("--review-csv", type=Path, required=True)
    fn.add_argument("--staged-dir", type=Path, required=True)
    fn.add_argument("--reviewer", required=True)
    fn.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS_DIR)
    fn.add_argument("--lua-builder", type=Path, default=DEFAULT_LUA_BUILDER)
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "extract":
        return cmd_extract(args)
    return cmd_finalize(args)


if __name__ == "__main__":
    raise SystemExit(main())
