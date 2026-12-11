#!/usr/bin/env python3
"""Multi-crop Knowledge Graph pipeline (Option A: Lúa + Lạc + Mía + Sầu riêng).

Subcommands:
  extract   Validate schema invariance, run kg_worker_2_6_0 strictly on approved
            non-held-out dev pages, produce HITL review packet (PENDING), and
            stage an idempotent Neo4j Cypher import script in workspace storage.
  finalize  Validate that zero PENDING rows remain in the signed HITL CSV and
            emit the reviewed Neo4j Cypher import script.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import importlib.util
import json
import os
import re
import sys
from collections import Counter, defaultdict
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

HELDOUT_PAGE_IDS = frozenset({200, 209, 214, 260, 284, 287, 289, 292, 303, 318})
HELDOUT_TITLES = frozenset({
    "Lúa_OM6976", "Lúa_OM2517", "Lúa_OM6677", "Lúa_OM35", "Lúa_AGPPS103",
    "Lúa_BL9", "Lúa_OM4488", "Lúa_OM48", "Lúa_OM3", "Lúa_OM429",
})

OPTION_A_PARENTS = {708: "Lạc", 81: "Mía", 194: "Sầu riêng"}


def _load_mod(path: Path, alias: str):
    spec = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def load_non_heldout_pages(corpus_dir: Path) -> dict[int, dict[str, Any]]:
    raw_files = sorted(glob.glob(str(corpus_dir / "batch_*" / "raw_data.json")))
    if not raw_files:
        raise FileNotFoundError(f"No batch_*/raw_data.json found under {corpus_dir}")
    pages: dict[int, dict[str, Any]] = {}
    for rf in raw_files:
        data = json.loads(Path(rf).read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("pages", [])
        for p in items:
            pid = int(p["page_id"])
            title = str(p.get("title") or "")
            if pid in HELDOUT_PAGE_IDS or title in HELDOUT_TITLES:
                raise AssertionError(f"Held-out boundary violation in corpus: {pid} {title}")
            pages[pid] = p
    return pages


def select_option_a_pages(
    pages: dict[int, dict[str, Any]], worker: Any
) -> tuple[list[dict[str, Any]], dict[int, str]]:
    """Select the 44 Option A InfoCropPlant pages + 3 InfoPlant1 parent pages."""
    selected: list[dict[str, Any]] = []
    crop_by_pid: dict[int, str] = {}

    for pid, p in sorted(pages.items()):
        if pid in OPTION_A_PARENTS:
            selected.append(p)
            crop_by_pid[pid] = OPTION_A_PARENTS[pid]
            continue
        wt = str(p.get("wikitext") or p.get("text") or "")
        blk = worker.extract_template_block(wt, "InfoCropPlant")
        if not blk:
            continue
        fields = worker.parse_mw_template_with_spans(wt, blk[1], blk[0])
        ten_loai = fields.get("TenLoai", ("", 0, 0))[0].casefold()
        if "arachis hypogaea" in ten_loai:
            selected.append(p)
            crop_by_pid[pid] = "Lạc"
        elif "saccharum" in ten_loai:
            selected.append(p)
            crop_by_pid[pid] = "Mía"
        elif "durio zibethinus" in ten_loai:
            selected.append(p)
            crop_by_pid[pid] = "Sầu riêng"
    return selected, crop_by_pid


def audit_infocropplant_invariance(
    pages: dict[int, dict[str, Any]], worker: Any, option_a_pids: set[int]
) -> dict[str, Any]:
    """Audit shared InfoCropPlant fields across all 412 dev pages + Option A prose coverage."""
    rice_fields: Counter[str] = Counter()
    non_rice_fields: Counter[str] = Counter()
    rice_count = 0
    non_rice_count = 0

    for pid, p in sorted(pages.items()):
        wt = str(p.get("wikitext") or p.get("text") or "")
        blk = worker.extract_template_block(wt, "InfoCropPlant")
        if not blk:
            continue
        fields = worker.parse_mw_template_with_spans(wt, blk[1], blk[0])
        ten_loai = fields.get("TenLoai", ("", 0, 0))[0].casefold()
        title = str(p.get("title") or "")
        is_rice = ("oryza" in ten_loai) or (
            (title.startswith("Lúa_") or title.startswith("Lúa ") or title in ("Nếp_Tú_Lệ", "AGPPS_103_(LT103)"))
            and not title.startswith("Lúa_mì")
            and not title.startswith("Lúa_miến")
        )
        if is_rice:
            rice_count += 1
            for k, (v, _, _) in fields.items():
                if v:
                    rice_fields[k] += 1
        else:
            non_rice_count += 1
            for k, (v, _, _) in fields.items():
                if v:
                    non_rice_fields[k] += 1

    return {
        "dev_pages_audited": len(pages),
        "heldout_pages_excluded": len(HELDOUT_PAGE_IDS),
        "infocropplant_total": rice_count + non_rice_count,
        "infocropplant_rice": rice_count,
        "infocropplant_non_rice": non_rice_count,
        "shared_fields_rice": dict(sorted(rice_fields.items())),
        "shared_fields_non_rice": dict(sorted(non_rice_fields.items())),
        "option_a_selected_pages": len(option_a_pids),
    }


def _auto_flag(claim: dict[str, Any], crop: str) -> str:
    pred = claim["predicate"]
    if claim["subject"]["type"] == "Species" and pred in ("EVOLVED_FROM", "ORIGIN_IN") and crop == "Lạc":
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
    # Add explicit anomaly decision rows first (e.g. [70] Lạc overview, [245] Mía_VN08-270 copy-paste)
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
        crop = crop_by_pid.get(pid, "Unknown")
        subj = claim["subject"]
        target = (
            f"{claim['object']['type']}:{claim['object'].get('label', claim['object']['id'])}"
            if claim.get("object")
            else str(claim.get("value") or "")
        )
        rows.append({
            "review_id": claim["claim_id"][:16],
            "crop": crop,
            "page_id": str(pid),
            "page_title": str(ev["page_title"]),
            "revision_id": str(ev["revision_id"]),
            "record_kind": claim["claim_type"],
            "subject": f"{subj['type']}:{subj.get('label', subj['id'])}",
            "predicate": claim["predicate"],
            "target_or_value": target,
            "qualifiers": json.dumps(claim.get("qualifiers") or {}, ensure_ascii=False),
            "supporting_span": " ".join(str(ev.get("supporting_span") or "").split())[:220],
            "auto_flag": _auto_flag(claim, crop),
            "review_decision": "PENDING",
            "reviewer_note": "",
        })

    flag_rank = {
        "ANOMALY_COPY_PASTE": 0,
        "ANOMALY_SPECIES_OVERVIEW": 1,
        "CHECK_PARENTAGE": 2,
        "CHECK_BREEDER": 3,
        "CHECK_PEST": 4,
        "CLEAN": 5,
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


def assemble_combined_graph(
    *,
    lua_builder: Any,
    corpus_dir: Path,
    worker: Any,
    pages: dict[int, dict[str, Any]],
    option_a_claims: list[dict[str, Any]],
    option_a_status: str,
    reviewer_meta: dict[str, str] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Combine verified Dec 3 Rice baseline with cleaned Option A claims."""
    nodes, rels_list, rice_meta = lua_builder.build_graph(corpus_dir)
    rels: dict[tuple[str, str, str], dict[str, Any]] = {
        (r["src"], r["type"], r["dst"]): r for r in rels_list
    }

    def merge_node(
        label: str,
        nid: str,
        name: str,
        *,
        source_page: str,
        page_id: int,
        revision_id: int,
        supporting_span: str,
        overwrite: bool = False,
        **props: Any,
    ) -> None:
        if nid in nodes:
            # Never overwrite verified Rice baseline metadata, only enrich empty fields if new
            if overwrite and nodes[nid].get("status") != lua_builder.STATUS_VALUE:
                for k, v in props.items():
                    if v is not None:
                        nodes[nid][k] = v
            return
        node_rec: dict[str, Any] = {
            "label": label,
            "id": nid,
            "name": name,
            "source_page": source_page,
            "page_id": page_id,
            "revision_id": revision_id,
            "supporting_span": supporting_span,
            "status": option_a_status,
            **{k: v for k, v in props.items() if v is not None},
        }
        if reviewer_meta:
            node_rec.update(reviewer_meta)
        nodes[nid] = node_rec

    def merge_rel(
        src: str,
        rtype: str,
        dst: str,
        *,
        source_page: str,
        page_id: int,
        revision_id: int,
        supporting_span: str,
        **props: Any,
    ) -> None:
        key = (src, rtype, dst)
        if key in rels:
            return
        rel_rec: dict[str, Any] = {
            "src": src,
            "type": rtype,
            "dst": dst,
            "source_page": source_page,
            "page_id": page_id,
            "revision_id": revision_id,
            "supporting_span": supporting_span,
            "status": option_a_status,
            **{k: v for k, v in props.items() if v is not None},
        }
        if reviewer_meta:
            rel_rec.update(reviewer_meta)
        rels[key] = rel_rec

    # Index claims by subject entity ID
    props_by_subj: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    own_variety_meta: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}

    for c in option_a_claims:
        ev = c["evidence"][0]
        pid = int(ev["page_id"])
        rev = int(ev["revision_id"])
        ptitle = str(ev["page_title"])
        span = " ".join(str(ev.get("supporting_span") or "").split())[:280]
        subj = c["subject"]

        if c["predicate"] == "HAS_VARIETY" and c.get("object"):
            vid = c["object"]["id"]
            own_variety_meta[vid] = (c["object"], ev)

        if c["claim_type"] == "property":
            quals = c.get("qualifiers") or {}
            seasons = quals.get("season")
            q_str = ", ".join(seasons) if isinstance(seasons, list) else str(seasons or "")
            props_by_subj[subj["id"]][c["predicate"]].append((str(c["value"]), q_str))

    # Pass 1: Ensure own-page Varieties, Taxonomy, Crop, Species, Ancestor, Region, Breeder, Pest nodes
    for c in option_a_claims:
        ev = c["evidence"][0]
        pid = int(ev["page_id"])
        rev = int(ev["revision_id"])
        ptitle = str(ev["page_title"])
        span = " ".join(str(ev.get("supporting_span") or "").split())[:280]
        subj = c["subject"]

        # Create/ensure subject node
        extra_subj_props: dict[str, Any] = {}
        if subj["type"] == "Taxonomy":
            lbl_txt = subj["label"]
            if lbl_txt.startswith("Họ "):
                fam_key = lbl_txt[3:].strip()
                extra_subj_props["rank"] = "Họ"
                if fam_key in worker.FAMILY_VIETNAMESE_NAMES:
                    extra_subj_props["vietnamese_name"] = worker.FAMILY_VIETNAMESE_NAMES[fam_key]
            elif lbl_txt.startswith("Chi "):
                extra_subj_props["rank"] = "Chi"
        elif subj["type"] == "Species":
            smeta = worker.SPECIES_METADATA.get(subj["label"].casefold(), {})
            if smeta.get("vietnamese_name"):
                extra_subj_props["vietnamese_name"] = smeta["vietnamese_name"]
        elif subj["type"] == "Variety":
            extra_subj_props["has_own_page"] = subj["id"] in own_variety_meta
            if subj["id"] in own_variety_meta:
                extra_subj_props["wiki_title"] = ptitle.replace("_", " ")
            for prop_pred, items in props_by_subj.get(subj["id"], {}).items():
                combined = lua_builder.combine_qualified_values(items)
                if combined:
                    extra_subj_props[prop_pred] = combined

        merge_node(
            subj["type"], subj["id"], subj.get("label", subj["id"]),
            source_page=ptitle, page_id=pid, revision_id=rev, supporting_span=span,
            overwrite=True, **extra_subj_props,
        )

        if c["claim_type"] == "relationship" and c.get("object"):
            obj = c["object"]
            extra_obj_props: dict[str, Any] = {}
            if obj["type"] == "Taxonomy":
                if obj["label"].startswith("Họ "):
                    extra_obj_props["rank"] = "Họ"
                elif obj["label"].startswith("Chi "):
                    extra_obj_props["rank"] = "Chi"
            elif obj["type"] == "Species":
                smeta = worker.SPECIES_METADATA.get(obj["label"].casefold(), {})
                if smeta.get("vietnamese_name"):
                    extra_obj_props["vietnamese_name"] = smeta["vietnamese_name"]
            elif obj["type"] == "Variety":
                is_own = obj["id"] in own_variety_meta
                extra_obj_props["has_own_page"] = is_own
                if is_own:
                    obj_ev = own_variety_meta[obj["id"]][1]
                    extra_obj_props["wiki_title"] = str(obj_ev["page_title"]).replace("_", " ")
                    for prop_pred, items in props_by_subj.get(obj["id"], {}).items():
                        combined = lua_builder.combine_qualified_values(items)
                        if combined:
                            extra_obj_props[prop_pred] = combined
            merge_node(
                obj["type"], obj["id"], obj.get("label", obj["id"]),
                source_page=ptitle, page_id=pid, revision_id=rev, supporting_span=span,
                overwrite=is_own if obj["type"] == "Variety" else False,
                **extra_obj_props,
            )

            rel_props: dict[str, Any] = {}
            quals = c.get("qualifiers") or {}
            if quals.get("level"):
                rel_props["level"] = str(quals["level"])
            if quals.get("role"):
                rel_props["role"] = str(quals["role"])
            if quals.get("season"):
                seasons = quals["season"]
                rel_props["season"] = ", ".join(seasons) if isinstance(seasons, list) else str(seasons)
            merge_rel(
                subj["id"], c["predicate"], obj["id"],
                source_page=ptitle, page_id=pid, revision_id=rev, supporting_span=span,
                **rel_props,
            )

    node_counts = dict(sorted(Counter(n["label"] for n in nodes.values()).items()))
    rel_counts = dict(sorted(Counter(r["type"] for r in rels.values()).items()))
    meta = {
        "rice_baseline": {
            "total_nodes": rice_meta["expected_total_nodes"],
            "total_rels": rice_meta["expected_total_rels"],
            "node_counts": rice_meta["expected_node_counts"],
            "rel_counts": rice_meta["expected_rel_counts"],
        },
        "combined_total_nodes": len(nodes),
        "combined_total_rels": len(rels),
        "combined_node_counts_by_label": node_counts,
        "combined_rel_counts_by_type": rel_counts,
    }
    return nodes, list(rels.values()), meta


def verify_combined_invariants(
    nodes: dict[str, dict[str, Any]],
    rels: list[dict[str, Any]],
    meta: dict[str, Any],
) -> dict[str, Any]:
    heldout_hits = sum(
        1 for n in nodes.values() if int(n.get("page_id") or -1) in HELDOUT_PAGE_IDS
    ) + sum(
        1 for r in rels if int(r.get("page_id") or -1) in HELDOUT_PAGE_IDS
    )
    crop_sau_trunc = sum(1 for nid in nodes if nid == "crop:sau")
    crop_dau_coll = sum(1 for nid in nodes if nid == "crop:dau")
    wheat_leaks = sum(
        1 for n in nodes.values()
        if any(k in str(n.get("name", "")).casefold() for k in ("lúa mì", "lúa miến"))
    )
    truncated_sp = sum(
        1 for n in nodes.values()
        if n["label"] in ("Species", "Ancestor")
        and (len(n["name"]) <= 8 or "loài lúa dại o" in n["name"].casefold())
    )
    spacing_or_law_parents = sum(
        1 for r in rels
        if r["type"] == "CROSSBRED_FROM"
        and any(
            k in str(nodes[r["dst"]]["name"]).casefold()
            for k in ("bộ nn", "ptnt", "amp", "cm", "mét", "túi phấn", "khảo nghiệm", "trần tấn phương", "hợp tác")
        )
    )
    durian_pests = sum(
        1 for r in rels
        if r["type"] in ("RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY")
        and r["src"].startswith("variety:sau-rieng-")
    )
    peanut_pests = sum(
        1 for r in rels
        if r["type"] in ("RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY")
        and r["src"].startswith("variety:lac-")
    )
    sugarcane_pests = sum(
        1 for r in rels
        if r["type"] in ("RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY")
        and r["src"].startswith("variety:mia-")
    )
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

    vn08_present = any(int(n.get("page_id") or -1) == 245 for n in nodes.values())
    lac_overview_as_variety = "variety:lac" in nodes or "variety:lac-lac" in nodes

    assert heldout_hits == 0
    assert crop_sau_trunc == 0
    assert crop_dau_coll == 0
    assert wheat_leaks == 0
    assert truncated_sp == 0
    assert spacing_or_law_parents == 0
    assert durian_pests > 0
    assert missing_prov_nodes == 0
    assert missing_prov_rels == 0
    assert not vn08_present
    assert not lac_overview_as_variety

    return {
        "status": "PASS",
        "heldout_pages_count": heldout_hits,
        "crop_sau_truncations": crop_sau_trunc,
        "crop_dau_collisions": crop_dau_coll,
        "wheat_or_sorghum_leaks": wheat_leaks,
        "truncated_species_or_ancestors": truncated_sp,
        "spacing_or_decision_crossbred_leaks": spacing_or_law_parents,
        "durian_pests_extracted": durian_pests,
        "peanut_pests_extracted": peanut_pests,
        "sugarcane_pests_extracted": sugarcane_pests,
        "missing_provenance_nodes": missing_prov_nodes,
        "missing_provenance_rels": missing_prov_rels,
        "vn08_270_excluded_pending_hitl": not vn08_present,
        "lac_overview_disambiguated_to_species": not lac_overview_as_variety,
        "own_page_varieties_by_crop": {
            "Lúa": sum(1 for nid, n in nodes.items() if n["label"] == "Variety" and n.get("has_own_page") and not nid.startswith(("variety:lac-", "variety:mia-", "variety:sau-rieng-"))),
            "Lạc": sum(1 for nid, n in nodes.items() if n["label"] == "Variety" and n.get("has_own_page") and nid.startswith("variety:lac-")),
            "Mía": sum(1 for nid, n in nodes.items() if n["label"] == "Variety" and n.get("has_own_page") and nid.startswith("variety:mia-")),
            "Sầu riêng": sum(1 for nid, n in nodes.items() if n["label"] == "Variety" and n.get("has_own_page") and nid.startswith("variety:sau-rieng-")),
        },
        **meta,
    }


def write_hitl_guide(
    out_path: Path,
    rows: list[dict[str, str]],
    doc: dict[str, Any],
    dryrun: dict[str, Any],
) -> None:
    by_crop = Counter(r["crop"] for r in rows if r["record_kind"] != "page_anomaly")
    by_flag = Counter(r["auto_flag"] for r in rows)
    anoms = doc["metadata"].get("anomalies") or []

    lines: list[str] = [
        "# Wave 1 Option A — Compact HITL Review Guide",
        "",
        f"- **Extractor:** `{doc['metadata']['extractor_version']}` (Ontology `{doc['ontology_version']}`)",
        f"- **Scope:** 44 Option A `InfoCropPlant` pages + 3 `InfoPlant1` parent pages (`Lạc`, `Mía`, `Sầu riêng`), paired with Dec 3 verified `Lúa` baseline (`171` nodes, `447` rels).",
        f"- **Sealed split check:** `heldout_pages_count = {dryrun['heldout_pages_count']}` (`P-HELDOUT10` untouched).",
        f"- **Total HITL rows in `option_a_hitl_review.csv`:** **{len(rows)}** (all `PENDING`)",
        f"  - By crop claims: `Lạc = {by_crop['Lạc']}`, `Mía = {by_crop['Mía']}`, `Sầu riêng = {by_crop['Sầu riêng']}`",
        f"  - By triage priority: " + ", ".join(f"`{k} = {v}`" for k, v in sorted(by_flag.items())),
        "",
        "## 1. Two Mandatory Anomaly Decisions (Decide First)",
        "",
        "| Review ID | Page | Flag | Issue & Proposed Handling |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for idx, a in enumerate(anoms, start=1):
        lines.append(
            f"| `ANOM-{idx:02d}-{a['page_id']}` | `[{a['page_id']}] {a['page_title']}` (rev {a['revision_id']}) | `{a['kind']}` | {a['reason']} |"
        )

    lines.extend([
        "",
        "## 2. High-Risk Edge Spot Check (Parentage, Breeders, Pests)",
        "",
        "### 2.1 Parentage (`CROSSBRED_FROM` / `EVOLVED_FROM`)",
        "",
        "| Page | Subject | Predicate | Target | Supporting Span |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ])
    for r in rows:
        if r["auto_flag"] in ("CHECK_PARENTAGE", "ANOMALY_SPECIES_OVERVIEW") and r["predicate"] in ("CROSSBRED_FROM", "EVOLVED_FROM"):
            lines.append(f"| `[{r['page_id']}] {r['page_title']}` | {r['subject']} | `{r['predicate']}` | {r['target_or_value']} | {r['supporting_span'][:120]} |")

    lines.extend([
        "",
        "### 2.2 Breeders (`BRED_BY`)",
        "",
        "| Page | Variety | Breeder | Qualifiers |",
        "| :--- | :--- | :--- | :--- |",
    ])
    for r in rows:
        if r["auto_flag"] == "CHECK_BREEDER":
            lines.append(f"| `[{r['page_id']}] {r['page_title']}` | {r['subject']} | {r['target_or_value']} | `{r['qualifiers']}` |")

    lines.extend([
        "",
        "### 2.3 Pests (`RESISTANT_TO` / `SUSCEPTIBLE_TO` / `AFFECTED_BY`)",
        "",
        "| Crop | Page | Variety | Predicate | Pest | Qualifiers |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for r in rows:
        if r["auto_flag"] == "CHECK_PEST":
            lines.append(f"| {r['crop']} | `[{r['page_id']}] {r['page_title']}` | {r['subject']} | `{r['predicate']}` | {r['target_or_value']} | `{r['qualifiers']}` |")

    lines.extend([
        "",
        "## 3. How to Sign Off (Human Gate)",
        "",
        "1. Open `option_a_hitl_review.csv`.",
        "2. Set `review_decision` on every row to `APPROVE`, `REJECT`, or `EDIT` (with updated `target_or_value` and a short `reviewer_note` when rejecting or editing). Leave zero `PENDING` rows.",
        "3. Save the CSV and run finalize:",
        "```sh",
        "python3 -B ~/.local/share/opencode/worktree/88b80c/wikicrop-engineering-20261017/extensions/WikiKGExtractor/tools/multicrop_pipeline.py finalize \\",
        "  --review-csv /Users/nguyenhuyvu/Study/Thesis/wave1-multicrop/hitl-review-packet/option_a_hitl_review.csv \\",
        "  --staged-dir /Users/nguyenhuyvu/Study/Thesis/wave1-multicrop \\",
        "  --reviewer \"Nguyễn Huy Vũ\"",
        "```",
    ])
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_extract(args: argparse.Namespace) -> int:
    if args.scope != "option-a":
        raise ValueError(f"Unsupported scope {args.scope!r}; only 'option-a' is locked.")
    worker = _load_mod(EXTENSION_ROOT / "bin" / "kg_worker_2_6_0.py", "kg_worker_2_6_0")
    lua_builder = _load_mod(args.lua_builder, "build_lua_neo4j")

    pages = load_non_heldout_pages(args.corpus_dir)
    selected_pages, crop_by_pid = select_option_a_pages(pages, worker)
    option_a_pids = {int(p["page_id"]) for p in selected_pages}

    schema_audit = audit_infocropplant_invariance(pages, worker, option_a_pids)
    doc = worker.create_candidate_claims(selected_pages)

    schema_v3 = json.loads(SCHEMA_V3_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema_v3).validate(doc)

    # Compute Option A property trait counts for schema_audit_option_a.json
    prop_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for c in doc["claims"]:
        if c["claim_type"] == "property":
            pid = int(c["evidence"][0]["page_id"])
            crop = crop_by_pid.get(pid, "Unknown")
            prop_counts[crop][c["predicate"]] += 1
    schema_audit["option_a_property_counts_by_crop"] = {
        k: dict(sorted(v.items())) for k, v in sorted(prop_counts.items())
    }

    out_dir = args.output_dir
    hitl_dir = out_dir / "hitl-review-packet"
    neo4j_dir = out_dir / "neo4j"
    hitl_dir.mkdir(parents=True, exist_ok=True)
    neo4j_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "schema_audit_option_a.json").write_text(
        json.dumps(schema_audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "option_a_candidates_v3.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    rows = _review_rows_from_doc(doc, crop_by_pid)
    csv_path = hitl_dir / "option_a_hitl_review.csv"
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

    nodes, rels, combined_meta = assemble_combined_graph(
        lua_builder=lua_builder,
        corpus_dir=args.corpus_dir,
        worker=worker,
        pages=pages,
        option_a_claims=doc["claims"],
        option_a_status="staged_pending_hitl",
    )
    dryrun = verify_combined_invariants(nodes, rels, combined_meta)

    cypher_path = neo4j_dir / "staged_option_a_multicrop_import.cypher"
    lua_builder.emit_cypher(nodes, rels, cypher_path)
    (neo4j_dir / "staged_verification_dryrun.json").write_text(
        json.dumps(dryrun, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    write_hitl_guide(hitl_dir / "HITL-REVIEW-GUIDE.md", rows, doc, dryrun)

    readme_text = f"""# Wave 1 Neo4j Cypher Staging (Option A)

- **Staged Cypher (pending HITL):** `staged_option_a_multicrop_import.cypher`
  - Combines Dec 3 verified `Lúa` baseline (`171` nodes, `447` rels, `status: 'reviewed_rice_subset'`) with cleaned Option A candidates (`Lạc`, `Mía`, `Sầu riêng`, `status: 'staged_pending_hitl'`).
  - `[245] Mía_VN08-270` is excluded pending owner decision; `[70] Lạc` is mapped to `Species: Arachis hypogaea`.
  - Combined totals: **{dryrun['combined_total_nodes']} nodes**, **{dryrun['combined_total_rels']} relationships**.

## Loading Into Persistent Neo4j (After HITL Sign-Off)

1. Once Josh completes `hitl-review-packet/option_a_hitl_review.csv`, run `multicrop_pipeline.py finalize` to produce `reviewed_option_a_multicrop_import.cypher` (`status: 'reviewed_option_a_v1'`).
2. Load `reviewed_option_a_multicrop_import.cypher` into `wikicrop-full`'s persistent Neo4j container (`wikicrop-full-graph-1` using volume `wikicrop-full_graph`):
   ```sh
   docker compose -p wikicrop-full -f deploy/compose.yml -f deploy/compose.full.yml exec -T graph \\
     cypher-shell -u neo4j -p "$NEO4J_PASSWORD" --file - < /Users/nguyenhuyvu/Study/Thesis/wave1-multicrop/neo4j/reviewed_option_a_multicrop_import.cypher
   ```
"""
    (neo4j_dir / "README.md").write_text(readme_text, encoding="utf-8")

    summary = {
        "status": dryrun["status"],
        "heldout_pages_count": dryrun["heldout_pages_count"],
        "option_a_pages": len(selected_pages),
        "option_a_claims": len(doc["claims"]),
        "hitl_review_rows": len(rows),
        "combined_total_nodes": dryrun["combined_total_nodes"],
        "combined_total_rels": dryrun["combined_total_rels"],
        "own_page_varieties_by_crop": dryrun["own_page_varieties_by_crop"],
        "crop_sau_truncations": dryrun["crop_sau_truncations"],
        "spacing_or_decision_crossbred_leaks": dryrun["spacing_or_decision_crossbred_leaks"],
        "durian_pests_extracted": dryrun["durian_pests_extracted"],
        "missing_provenance_nodes": dryrun["missing_provenance_nodes"],
        "missing_provenance_rels": dryrun["missing_provenance_rels"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    review_csv = args.review_csv
    staged_dir = args.staged_dir
    worker = _load_mod(EXTENSION_ROOT / "bin" / "kg_worker_2_6_0.py", "kg_worker_2_6_0")
    lua_builder = _load_mod(args.lua_builder, "build_lua_neo4j")

    doc = json.loads((staged_dir / "option_a_candidates_v3.json").read_text(encoding="utf-8"))
    with review_csv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    pending = [r["review_id"] for r in rows if (r.get("review_decision") or "").strip().upper() == "PENDING"]
    if pending:
        raise ValueError(f"Cannot finalize: {len(pending)} row(s) are still PENDING (first: {pending[0]})")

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
    counts = Counter()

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
        c_copy = json.loads(json.dumps(c))
        if dec == "EDIT":
            new_val = (row.get("target_or_value") or "").strip()
            crop_lbl = row.get("crop") or None
            if c_copy["claim_type"] == "property" and new_val:
                c_copy["value"] = new_val
            elif c_copy["claim_type"] == "relationship" and new_val:
                if ":" in new_val:
                    t_type, t_lbl = new_val.split(":", 1)
                    t_type = t_type.strip()
                    t_lbl = t_lbl.strip()
                    c_copy["object"] = {
                        "type": t_type,
                        "id": worker.canonical_entity_id(
                            t_type, t_lbl, crop_label=crop_lbl if t_type == "Variety" else None
                        ),
                        "label": t_lbl,
                    }
                else:
                    otype = c_copy["object"]["type"]
                    c_copy["object"]["label"] = new_val
                    c_copy["object"]["id"] = worker.canonical_entity_id(
                        otype, new_val, crop_label=crop_lbl if otype == "Variety" else None
                    )
        approved_claims.append(c_copy)

    pages = load_non_heldout_pages(args.corpus_dir)
    reviewer_meta = {
        "hitl_reviewer": args.reviewer,
        "hitl_approved_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    nodes, rels, combined_meta = assemble_combined_graph(
        lua_builder=lua_builder,
        corpus_dir=args.corpus_dir,
        worker=worker,
        pages=pages,
        option_a_claims=approved_claims,
        option_a_status="reviewed_option_a_v1",
        reviewer_meta=reviewer_meta,
    )
    dryrun = verify_combined_invariants(nodes, rels, combined_meta)

    neo4j_dir = staged_dir / "neo4j"
    neo4j_dir.mkdir(parents=True, exist_ok=True)
    out_cypher = neo4j_dir / "reviewed_option_a_multicrop_import.cypher"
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
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="WikiCrop Wave 1 multi-crop KG pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("extract")
    ex.add_argument("--corpus-dir", type=Path, required=True)
    ex.add_argument("--output-dir", type=Path, required=True)
    ex.add_argument("--scope", default="option-a")
    ex.add_argument("--lua-builder", type=Path, default=DEFAULT_LUA_BUILDER)

    fn = sub.add_parser("finalize")
    fn.add_argument("--review-csv", type=Path, required=True)
    fn.add_argument("--staged-dir", type=Path, required=True)
    fn.add_argument("--reviewer", required=True)
    fn.add_argument(
        "--corpus-dir",
        type=Path,
        default=Path(os.path.expanduser("~/Study/Thesis/canonical-state/corpus-2.5.0/batches")),
    )
    fn.add_argument("--lua-builder", type=Path, default=DEFAULT_LUA_BUILDER)
    return p


def main() -> int:
    args = build_parser().parse_args()
    if args.cmd == "extract":
        return cmd_extract(args)
    return cmd_finalize(args)


if __name__ == "__main__":
    raise SystemExit(main())
