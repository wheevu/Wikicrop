"""Fixed query planner with read-only Species hierarchy and reviewed graph lookup.

Rejects arbitrary Cypher, evaluates bounded numeric ranges without midpoints,
preserves opposing claims explicitly, balances cross-crop/multi-attribute evidence,
and maps failures to the 17-code taxonomy.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from entity_linker import BROAD_SEARCH_RE, EntityLinker, fold_ascii, normalize_key

REFUSAL_TAXONOMY = (
    "unresolved_identity",
    "relationship_missing",
    "property_missing",
    "scope_unknown",
    "opposing_assertions",
    "scalar_alternatives",
    "numeric_not_satisfied",
    "numeric_uncertain",
    "numeric_unsupported",
    "empty_result",
    "stale_release",
    "partial_manifest",
    "limits",
    "authorization_failed",
    "out_of_scope",
    "dependency_unavailable",
    "rate_limited",
)

REVIEWED_STATUSES = ["reviewed_rice_subset", "reviewed_option_a_v1", "reviewed_full_corpus_v1", "approved"]

SPECIES_SCOPE_CYPHER = """
    MATCH (crop:Crop)-[species_edge:HAS_SPECIES]->(species:Species)
    WHERE all(item IN [crop, species_edge, species] WHERE item.status IN $reviewed)
    OPTIONAL MATCH (taxon:Taxonomy)-[taxon_edge:TAXON_OF]->(crop)
    OPTIONAL MATCH (family:Taxonomy)-[genus_edge:HAS_GENUS]->(taxon)
    WITH DISTINCT crop, species, CASE
        WHEN $terms CONTAINS (' ' + replace(split(species.id, ':')[1], '-', ' ') + ' ') THEN 3
        WHEN $terms CONTAINS (' ' + replace(split(taxon.id, ':')[1], '-', ' ') + ' ')
            AND all(item IN [taxon, taxon_edge] WHERE item.status IN $reviewed) THEN 2
        WHEN $terms CONTAINS (' ' + replace(split(family.id, ':')[1], '-', ' ') + ' ')
            AND all(item IN [family, genus_edge, taxon, taxon_edge] WHERE item.status IN $reviewed) THEN 1
        ELSE 0 END AS specificity
    OPTIONAL MATCH (species)-[variety_edge:HAS_VARIETY]->(variety:Variety)
    WHERE [variety.page_id, variety.revision_id] IN $source_pins AND
        all(item IN [variety_edge, variety] WHERE item.status IN $reviewed)
    WITH crop, species, specificity, variety,
        'variety:' + split(crop.id, ':')[1] + '-' + split(variety.id, ':')[1] AS legacy_id
    WITH crop, species, specificity, legacy_id, CASE
        WHEN size($focus_ids) = 0 OR variety.id IN $focus_ids OR legacy_id IN $focus_ids
        THEN variety ELSE null END AS matched
    WHERE specificity > 0 OR CASE WHEN size($focus_ids) > 0
        THEN matched IS NOT NULL
        ELSE crop.id IN $crop_ids END
    RETURN DISTINCT specificity,
        crop.id AS crop_id, species.id AS species_id,
        matched.id AS variety_id, CASE WHEN matched IS NOT NULL THEN legacy_id END AS legacy_id,
        matched.page_id AS page_id, matched.revision_id AS revision_id
    ORDER BY specificity DESC, crop_id, species_id, variety_id, page_id, revision_id
    LIMIT $limit
"""

NEO4J_REVIEWED_RELATIONS_CYPHER = """
    MATCH (a)-[r]->(b)
    WHERE r.status IN $reviewed
      AND a.status IN $reviewed
      AND b.status IN $reviewed
      AND type(r) IN [
        'HAS_GENUS', 'TAXON_OF', 'HAS_SPECIES', 'HAS_VARIETY',
        'EVOLVED_FROM', 'CLASSIFIED_AS', 'BELONGS_TO',
        'ORIGIN_IN', 'BRED_BY', 'GROWN_IN',
        'RESISTANT_TO', 'SUSCEPTIBLE_TO', 'AFFECTED_BY', 'CROSSBRED_FROM'
      ]
      AND [r.page_id, r.revision_id] IN $auth_pins
    RETURN
      labels(a)[0] AS subj_type, a.id AS subj_id, a.name AS subj_name, a['vietnamese_name'] AS subj_vn,
      type(r) AS pred,
      labels(b)[0] AS obj_type, b.id AS obj_id, b.name AS obj_name, b['vietnamese_name'] AS obj_vn,
      r['level'] AS level, r['role'] AS role, r['season'] AS season,
      r.page_id AS page_id, r.revision_id AS revision_id,
      r['source_page'] AS source_page, r['supporting_span'] AS supporting_span
    LIMIT 10000
"""

NEO4J_REVIEWED_PROPERTIES_CYPHER = """
    MATCH (v:Variety)
    WHERE v.status IN $reviewed
      AND v.has_own_page = true
      AND [v.page_id, v.revision_id] IN $auth_pins
    RETURN
      v.id AS subj_id, v.name AS subj_name,
      v.page_id AS page_id, v.revision_id AS revision_id,
      v['source_page'] AS source_page, v['supporting_span'] AS supporting_span,
      properties(v) AS props
    LIMIT 2500
"""

NEO4J_SCALAR_PROPS = (
    "growth_duration",
    "yield_amount",
    "yield_note",
    "plant_height",
    "grain_quality",
    "salt_tolerance",
    "drought_tolerance",
    "oil_content",
    "protein_content",
    "pod_weight_100",
    "seed_weight_100",
    "kernel_ratio",
    "sugar_content",
    "fruit_weight",
    "flesh_quality",
    "first_fruiting_year",
    "harvest_duration",
    "release_year",
    "variety_kind",
)

MALFORMED_LEGACY_IDS = frozenset({
    "crop:sau",
    "crop:nep",
    "crop:loai-lua-dai-o",
    "crop:chua-xac-dinh-can-bo-sung-nguon",
    "crop:cay-cong-nghiep-ngan-ngay",
    "crop:chon-loc-tu-dot-bien-tu-nhien",
    "crop:giong-dia-phuong-landrace",
    "crop:nhap-noi",
    "variety:lac-amp",
})

SPECIES_ROW_LIMIT = 2500

RACE_RESIST_RE = re.compile(r"kháng[^.;\n]{0,70}?\b(chủng\s+[0-9A-Za-z]+)", re.IGNORECASE)


class SpeciesScopeLimit(ValueError):
    """The hierarchy exceeded the maximum number of candidate rows."""


@dataclass(frozen=True)
class SpeciesScope:
    crop_ids: set[str]
    variety_ids: set[str]
    memberships: set[tuple[str, str]]
    named_taxonomy: bool


def _neo4j_claim_id(parts: tuple[str, ...]) -> str:
    raw = "|".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _extract_race_qualifier(predicate: str, span: str) -> str | None:
    if predicate != "RESISTANT_TO" or not span:
        return None
    m = RACE_RESIST_RE.search(span)
    if m:
        return f"kháng {m.group(1)}"
    return None


def load_neo4j_reviewed_claims(
    session: Any,
    authorized_revisions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Read reviewed Taxonomy, Species, Breeder, Ancestor, Subgroup, and Variety facts from Neo4j.

    Every fact MUST carry a (page_id, revision_id) present in MediaWiki's reader-authorized
    live revision list and status in REVIEWED_STATUSES.
    """
    if not authorized_revisions:
        return []
    title_by_pin: dict[tuple[int, int], str] = {}
    auth_pins: list[list[int]] = []
    for row in authorized_revisions:
        pid = int(row.get("page_id") or 0)
        rid = int(row.get("revision_id") or 0)
        ptitle = str(row.get("page_title") or "")
        if pid > 0 and rid > 0:
            pin = (pid, rid)
            if pin not in title_by_pin:
                title_by_pin[pin] = ptitle
                auth_pins.append([pid, rid])
    if not auth_pins:
        return []

    out: list[dict[str, Any]] = []
    with session.begin_transaction(timeout=3) as tx:
        rel_rows = list(tx.run(
            NEO4J_REVIEWED_RELATIONS_CYPHER,
            reviewed=REVIEWED_STATUSES,
            auth_pins=auth_pins,
        ))
        prop_rows = list(tx.run(
            NEO4J_REVIEWED_PROPERTIES_CYPHER,
            reviewed=REVIEWED_STATUSES,
            auth_pins=auth_pins,
        ))

    for row in rel_rows:
        pid = int(row["page_id"] or 0)
        rid = int(row["revision_id"] or 0)
        ptitle = title_by_pin.get((pid, rid)) or str(row["source_page"] or "")
        if not pid or not rid or not ptitle:
            continue
        span = str(row["supporting_span"] or "").strip() or ptitle
        pred = str(row["pred"])
        qualifiers: dict[str, Any] = {}
        if row["level"]:
            qualifiers["level"] = str(row["level"]).strip()
        if row["role"]:
            qualifiers["role"] = str(row["role"]).strip()
        if row["season"]:
            qualifiers["season"] = str(row["season"]).strip()
        race_q = _extract_race_qualifier(pred, span)
        if race_q:
            qualifiers["race"] = race_q

        subj_aliases = [str(row["subj_vn"])] if row["subj_vn"] else []
        obj_aliases = [str(row["obj_vn"])] if row["obj_vn"] else []
        cid = _neo4j_claim_id(("rel", str(row["subj_id"]), pred, str(row["obj_id"]), str(pid), str(rid), str(qualifiers)))
        out.append({
            "claim_id": cid,
            "snapshot_id": f"neo4j:{cid[:32]}",
            "claim_type": "relationship",
            "subject": {
                "type": str(row["subj_type"]),
                "id": str(row["subj_id"]),
                "label": str(row["subj_name"] or row["subj_id"]),
                **({"aliases": subj_aliases} if subj_aliases else {}),
            },
            "predicate": pred,
            "object": {
                "type": str(row["obj_type"]),
                "id": str(row["obj_id"]),
                "label": str(row["obj_name"] or row["obj_id"]),
                **({"aliases": obj_aliases} if obj_aliases else {}),
            },
            "qualifiers": qualifiers,
            "evidence": [{
                "page_id": pid,
                "revision_id": rid,
                "page_title": ptitle,
                "supporting_span": span,
            }],
            "_source": "neo4j_reviewed",
        })

    for row in prop_rows:
        subj_id = str(row["subj_id"])
        subj_name = str(row["subj_name"] or subj_id)
        base_pid = int(row["page_id"] or 0)
        base_rid = int(row["revision_id"] or 0)
        base_span = str(row["supporting_span"] or "").strip()
        props = dict(row["props"] or {})

        for prop_key in NEO4J_SCALAR_PROPS:
            raw_val = props.get(prop_key)
            if raw_val is None or str(raw_val).strip() == "":
                continue
            val_str = str(raw_val).strip()
            # Respect per-property cross-page provenance when present (e.g. ST21 grain_quality from page 62)
            p_pid = int(props.get(f"{prop_key}_page_id") or base_pid)
            p_rid = int(props.get(f"{prop_key}_revision_id") or base_rid)
            if (p_pid, p_rid) not in title_by_pin:
                continue
            p_title = title_by_pin[(p_pid, p_rid)]
            p_span = str(props.get(f"{prop_key}_supporting_span") or base_span or p_title).strip()
            cid = _neo4j_claim_id(("prop", subj_id, prop_key, val_str, str(p_pid), str(p_rid)))
            out.append({
                "claim_id": cid,
                "snapshot_id": f"neo4j:{cid[:32]}",
                "claim_type": "property",
                "subject": {
                    "type": "Variety",
                    "id": subj_id,
                    "label": subj_name,
                },
                "predicate": prop_key,
                "value": val_str,
                "qualifiers": {},
                "evidence": [{
                    "page_id": p_pid,
                    "revision_id": p_rid,
                    "page_title": p_title,
                    "supporting_span": p_span,
                }],
                "_source": "neo4j_reviewed",
            })
    return out


def merge_release_and_neo4j_claims(
    release_claims: list[dict[str, Any]],
    neo4j_claims: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge reader-authorized MediaWiki release claims with reviewed Neo4j graph claims.

    - Canonicalizes legacy MediaWiki variety IDs onto reviewed Neo4j variety IDs by exact (page_id, revision_id).
    - Preserves fine-grained per-season MediaWiki release claims and their exact spans.
    - Enriches MediaWiki relationship claims with Neo4j level/role/season/race qualifiers.
    - Appends all Neo4j reviewed Taxonomy/Species/Breeder/Ancestor/Subgroup/Variety facts absent from release.
    """
    if not neo4j_claims:
        return list(release_claims)

    # Map (page_id, revision_id) -> canonical Variety subject ref from Neo4j reviewed own-page varieties
    pin_to_variety: dict[tuple[int, int], dict[str, Any]] = {}
    neo4j_rel_qualifiers: dict[tuple[str, str, str], dict[str, Any]] = {}
    for nc in neo4j_claims:
        ev = (nc.get("evidence") or [{}])[0]
        pin = (int(ev.get("page_id") or 0), int(ev.get("revision_id") or 0))
        sub = nc.get("subject") or {}
        if sub.get("type") == "Variety" and pin[0] > 0 and pin[1] > 0:
            if nc.get("claim_type") == "property" or nc.get("predicate") != "HAS_VARIETY":
                pin_to_variety.setdefault(pin, {"type": "Variety", "id": sub["id"], "label": sub["label"]})
        if nc.get("claim_type") == "relationship" and nc.get("object"):
            obj_key = normalize_key(str(nc["object"].get("label") or nc["object"].get("id") or ""))
            rkey = (str(sub.get("id") or ""), str(nc.get("predicate") or ""), obj_key)
            if nc.get("qualifiers"):
                neo4j_rel_qualifiers[rkey] = dict(nc["qualifiers"])

    merged: list[dict[str, Any]] = []
    seen_prop_keys: set[tuple[str, str]] = set()
    seen_rel_keys: set[tuple[str, str, str]] = set()

    for rc in release_claims:
        sub = dict(rc.get("subject") or {})
        obj = dict(rc["object"]) if isinstance(rc.get("object"), dict) else None
        pred = str(rc.get("predicate") or "")
        ev_list = rc.get("evidence") or []
        ev0 = ev_list[0] if ev_list else {}
        pin = (int(ev0.get("page_id") or 0), int(ev0.get("revision_id") or 0))
        span = str(ev0.get("supporting_span") or "")

        # Drop malformed pre-Wave-1 crop/variety artifacts once reviewed Neo4j graph is present
        if sub.get("id") in MALFORMED_LEGACY_IDS or (obj and obj.get("id") in MALFORMED_LEGACY_IDS):
            continue
        # Drop legacy GROWN_IN claims parsed from Infobox |XuatXu= (represented accurately as ORIGIN_IN in Neo4j)
        if pred == "GROWN_IN" and "|xuatxu=" in fold_ascii(span.casefold()):
            continue

        # Canonicalize MediaWiki variety subject ID onto Neo4j reviewed variety ID by exact pin match
        if sub.get("type") == "Variety" and pin in pin_to_variety:
            canon = pin_to_variety[pin]
            # Verify the label is compatible (avoid remapping a parent variety referenced on another page)
            s_norm = normalize_key(str(sub.get("label") or ""))
            c_norm = normalize_key(str(canon["label"]))
            if s_norm == c_norm or c_norm in s_norm or s_norm in c_norm:
                sub = dict(canon)
        if pred == "HAS_VARIETY" and obj and obj.get("type") == "Variety" and pin in pin_to_variety:
            obj = dict(pin_to_variety[pin])

        quals = dict(rc.get("qualifiers") or {})
        if rc.get("claim_type") == "relationship" and obj:
            obj_key = normalize_key(str(obj.get("label") or obj.get("id") or ""))
            rkey = (str(sub.get("id") or ""), pred, obj_key)
            if rkey in neo4j_rel_qualifiers:
                for qk, qv in neo4j_rel_qualifiers[rkey].items():
                    quals.setdefault(qk, qv)
            race_q = _extract_race_qualifier(pred, span)
            if race_q:
                quals.setdefault("race", race_q)
            seen_rel_keys.add(rkey)
        elif rc.get("claim_type") == "property":
            seen_prop_keys.add((str(sub.get("id") or ""), pred))

        new_rc = {**rc, "subject": sub, "qualifiers": quals}
        if obj is not None:
            new_rc["object"] = obj
        merged.append(new_rc)

    for nc in neo4j_claims:
        sub = nc.get("subject") or {}
        pred = str(nc.get("predicate") or "")
        if nc.get("claim_type") == "relationship" and nc.get("object"):
            obj_key = normalize_key(str(nc["object"].get("label") or nc["object"].get("id") or ""))
            rkey = (str(sub.get("id") or ""), pred, obj_key)
            if rkey in seen_rel_keys:
                continue
            seen_rel_keys.add(rkey)
            merged.append(nc)
        elif nc.get("claim_type") == "property":
            pkey = (str(sub.get("id") or ""), pred)
            if pkey in seen_prop_keys:
                continue
            seen_prop_keys.add(pkey)
            merged.append(nc)

    return merged


def species_scope(
    session: Any,
    query: str,
    plan: dict[str, Any],
    claims: list[dict[str, Any]],
    authorized_revisions: list[dict[str, Any]] | None = None,
) -> SpeciesScope | None:
    """Use the hierarchy as an index over reader-authorized, revision-pinned facts."""
    pins: dict[str, set[tuple[int, int]]] = {}
    for claim in claims:
        entity = claim["object"] if claim["predicate"] == "HAS_VARIETY" else claim["subject"]
        if entity["type"] == "Variety":
            pins.setdefault(entity["id"], set()).update(
                (int(item["page_id"]), int(item["revision_id"])) for item in claim.get("evidence", [])
            )
    subjects = plan.get("subjects") or []
    crop_ids = {entity["entity_id"] for entity in subjects if entity["entity_type"] == "Crop"}
    if plan.get("crop_context"):
        crop_ids.add(plan["crop_context"])
    for cid in plan.get("crop_contexts") or []:
        crop_ids.add(cid)
    focus_ids = {entity["entity_id"] for entity in subjects if entity["entity_type"] == "Variety"}
    terms = " " + re.sub(r"[^a-z0-9]+", " ", normalize_key(query)).strip() + " "
    source_pins = [list(pin) for pin in sorted({pin for values in pins.values() for pin in values})]
    with session.begin_transaction(timeout=3) as tx:
        rows = list(tx.run(
            SPECIES_SCOPE_CYPHER,
            terms=terms,
            crop_ids=sorted(crop_ids),
            focus_ids=sorted(focus_ids),
            source_pins=source_pins,
            reviewed=REVIEWED_STATUSES,
            limit=SPECIES_ROW_LIMIT + 1,
        ))
    if len(rows) > SPECIES_ROW_LIMIT:
        raise SpeciesScopeLimit("Species scope exceeded the row limit")

    specificity = max((row["specificity"] for row in rows), default=0)
    selected_crops: set[str] = set()
    selected_varieties: set[str] = set()
    memberships: set[tuple[str, str]] = set()
    for row in rows:
        if row["specificity"] != specificity:
            continue
        pin = (row["page_id"], row["revision_id"])
        for variety_id in (row["variety_id"], row["legacy_id"]):
            if pin in pins.get(variety_id, ()):
                selected_crops.add(row["crop_id"])
                selected_varieties.add(variety_id)
                memberships.add((row["crop_id"], variety_id))
                memberships.add((row["species_id"], variety_id))
    if focus_ids and not specificity and not focus_ids <= selected_varieties:
        return None
    if specificity or selected_varieties:
        return SpeciesScope(selected_crops, selected_varieties, memberships, specificity > 0)
    return None


AGRO_KEYWORDS = (
    "lúa", "lua", "lúa mì", "lua mi", "lúa miến", "lua mien", "lạc", "lac", "đậu phộng", "dau phong",
    "mía", "mia", "sầu riêng", "sau rieng", "dưa hấu", "dua hau", "ngô", "ngo", "bắp", "bap",
    "đậu tương", "dau tuong", "đậu nành", "dau nanh", "đậu xanh", "dau xanh", "đậu đen", "dau den",
    "khoai lang", "khoai tây", "khoai tay", "bưởi", "buoi", "xoài", "xoai", "chuối", "chuoi",
    "dừa", "dua", "dứa", "khóm", "khom", "điều", "dieu", "mận", "man", "mít", "mit", "cam",
    "ổi", "oi", "chôm chôm", "chom chom", "mè", "vừng", "cỏ voi", "đại mạch", "bạc hà", "hướng dương",
    "măng cụt", "gấc", "kiều mạch", "thầu dầu", "bông vải", "đay", "cải dầu", "mù tạt",
    "giống", "giong", "loài", "loai", "họ", "ho", "chi", "cây", "cay", "kháng", "khang",
    "nhiễm", "nhiem", "bệnh", "benh", "sâu", "sau", "rầy", "ray", "đạo ôn", "dao on",
    "lai tạo", "lai tao", "lai từ", "tổ tiên", "to tien", "hoang dã", "hoang da",
    "nguồn gốc", "nguon goc", "xuất xứ", "xuat xu", "thời gian sinh trưởng", "sinh trưởng",
    "năng suất", "chiều cao", "vùng trồng", "trồng ở", "phòng trừ", "phòng trị", "canh tác",
    "mặn", "hạn", "chất lượng gạo", "trữ đường", "chữ đường", "hàm lượng dầu", "protein",
    "trọng lượng", "khối lượng", "đồ thị", "do thi", "tổng quan", "tong quan",
    "danh sách", "danh sach", "so sánh", "so sanh", "trang này", "trang nay",
    "variety", "rice", "crop", "pest", "yield", "duration", "resistant", "grown",
    "poaceae", "fabaceae", "malvaceae", "cucurbitaceae", "rutaceae", "anacardiaceae", "musaceae",
    "oryza", "arachis", "saccharum", "durio", "citrullus", "glycine", "zea", "mangifera",
    "musa", "citrus", "solanum", "ipomoea", "vigna", "psidium", "sorghum", "triticum",
)

CATALOG_QUERY_RE = re.compile(
    r"\b(?:co\s+nhung\s+giong\s+nao|nhung\s+giong\s+nao|danh\s+sach\s+(?:cac\s+)?giong"
    r"|tat\s+ca\s+(?:cac\s+)?giong|co\s+nhung\s+(?:loai\s+)?cay\s+nao|tong\s+quan"
    r"|do\s+thi\s+co\s+gi|du\s+lieu\s+hien\s+co|co\s+du\s+lieu\s+gi|liet\s+ke"
    r"|nhung\s+benh\s+nao|nhung\s+vung\s+nao|gom\s+nhung\s+gi)\b"
)

COMPARE_QUERY_RE = re.compile(
    r"\b(?:so\s+sanh|khac\s+nhau|khac\s+gi|doi\s+chieu|khac\s+[^.!?\n]{1,30}\s+ra\s+sao)\b"
)

PREDICATE_SORT_ORDER = {
    "HAS_GENUS": 1,
    "TAXON_OF": 2,
    "HAS_SPECIES": 3,
    "EVOLVED_FROM": 4,
    "ORIGIN_IN": 5,
    "BRED_BY": 6,
    "growth_duration": 7,
    "yield_amount": 8,
    "sugar_content": 9,
    "oil_content": 10,
    "protein_content": 11,
    "pod_weight_100": 12,
    "seed_weight_100": 13,
    "kernel_ratio": 14,
    "fruit_weight": 15,
    "flesh_quality": 16,
    "grain_quality": 17,
    "plant_height": 18,
    "salt_tolerance": 19,
    "drought_tolerance": 20,
    "first_fruiting_year": 21,
    "harvest_duration": 22,
    "release_year": 23,
    "crossbred_from": 24,
    "CROSSBRED_FROM": 25,
    "BELONGS_TO": 26,
    "CLASSIFIED_AS": 27,
    "RESISTANT_TO": 28,
    "SUSCEPTIBLE_TO": 29,
    "AFFECTED_BY": 30,
    "GROWN_IN": 31,
    "REQUIRES_TREATMENT": 32,
    "HAS_VARIETY": 33,
    "variety_kind": 40,
}

OUT_OF_SCOPE_PATTERNS = (
    re.compile(
        r"\b("
        r"th[ờo]i\s+ti[ếe]t\s+h[ôo]m\s+nay"
        r"|d[ựụ]\s+b[áa]o\s+th[ờo]i\s+ti[ếe]t"
        r"|b[óo]ng\s+[đd][áa]"
        r"|gi[áa]\s+v[àa]ng"
        r"|ch[ứứ]ng\s+kho[áa]n"
        r"|m[ấa]y\s+gi[ờo]"
        r"|n[ấa]u\s+c[ơo]m"
        r"|l[ậa]p\s+tr[ìi]nh"
        r"|gi[áa]\s+[^.!?\n]{1,50}\s+h[ôo]m\s+nay"
        r"|bao\s+nhi[êe]u\s+(?:ti[ềe]n\s+)?m[ộo]t\s+(?:k[ýy]|kg|t[ạa]|t[ấa]n)"
        r"|gi[áa]\s+(?:th[ịi]\s+tr[ườu][ờo]ng|b[áa]n\s+l[ẻe]|thu\s+mua)"
        r")\b",
        re.IGNORECASE,
    ),
)

NUMERIC_RANGE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:[-–—đến]+\s*(\d+(?:[.,]\d+)?))?")


def parse_numeric_range(value_text: str) -> tuple[float, float] | None:
    cleaned = value_text.strip()
    m = NUMERIC_RANGE_RE.search(cleaned)
    if not m:
        return None
    low = float(m.group(1).replace(",", "."))
    high = float(m.group(2).replace(",", ".")) if m.group(2) else low
    if high < low:
        low, high = high, low
    return low, high


def evaluate_numeric_filter(value_text: str, op: str, threshold: float) -> str:
    """Return 'satisfied', 'not_satisfied', 'uncertain', or 'unsupported' without midpointing."""
    rng = parse_numeric_range(value_text)
    if rng is None:
        return "unsupported"
    low, high = rng
    if op == "<":
        if high < threshold:
            return "satisfied"
        if low >= threshold:
            return "not_satisfied"
        return "uncertain"
    if op == "<=":
        if high <= threshold:
            return "satisfied"
        if low > threshold:
            return "not_satisfied"
        return "uncertain"
    if op == ">":
        if low > threshold:
            return "satisfied"
        if high <= threshold:
            return "not_satisfied"
        return "uncertain"
    if op == ">=":
        if low >= threshold:
            return "satisfied"
        if high < threshold:
            return "not_satisfied"
        return "uncertain"
    if op == "=":
        if low == high == threshold:
            return "satisfied"
        if low <= threshold <= high:
            return "uncertain"
        return "not_satisfied"
    return "unsupported"


def _detect_seasons(q_fold: str) -> list[str]:
    found: list[str] = []
    if "dong xuan" in q_fold:
        found.append("Đông Xuân")
    elif re.search(r"\b(?:vu\s+xuan|ba\s+vu\s+xuan|xuan)\b", q_fold):
        found.append("Vụ Xuân")
    if "he thu" in q_fold:
        found.append("Hè Thu")
    if "thu dong" in q_fold:
        found.append("Thu Đông")
    if "vu mua" in q_fold:
        found.append("Vụ Mùa")
    if "vu dong" in q_fold and "thu dong" not in q_fold and "dong xuan" not in q_fold:
        found.append("Vụ Đông")
    return found


def _matches_season(claim: dict[str, Any], requested_season: str | None) -> str:
    if requested_season is None:
        return "match"
    seasons = (claim.get("qualifiers") or {}).get("season")
    req_fold = fold_ascii(requested_season.casefold())
    req_core = re.sub(r"^vu\s+", "", req_fold).strip()
    if not seasons:
        val_fold = fold_ascii(str(claim.get("value") or "").casefold())
        if val_fold and (req_fold in val_fold or (req_core and re.search(rf"(?<![a-z0-9]){re.escape(req_core)}(?![a-z0-9])", val_fold))):
            return "match"
        return "scope_unknown"
    if isinstance(seasons, str):
        seasons = [seasons]
    for s in seasons:
        s_fold = fold_ascii(str(s).casefold())
        if req_fold in s_fold or (req_core and req_core in s_fold):
            return "match"
    return "mismatch"


def _matches_any_season(claim: dict[str, Any], requested_seasons: list[str]) -> str:
    if not requested_seasons:
        return "match"
    statuses = [_matches_season(claim, rs) for rs in requested_seasons]
    if "match" in statuses:
        return "match"
    if all(st == "scope_unknown" for st in statuses):
        return "scope_unknown"
    return "mismatch"


def _crop_bucket_for_claim(claim: dict[str, Any]) -> str:
    sub = claim.get("subject") or {}
    sid = str(sub.get("id") or "")
    stype = str(sub.get("type") or "")
    if stype == "Crop":
        return sid
    if stype == "Variety":
        ev = (claim.get("evidence") or [{}])[0]
        pt = normalize_key(str(ev.get("page_title") or ""))
        for prefix, bucket in (
            ("variety:sau-rieng-", "crop:sau-rieng"),
            ("variety:dua-hau-", "crop:dua-hau"),
            ("variety:dau-nanh-rau-", "crop:dau-nanh-rau"),
            ("variety:dau-tuong-", "crop:dau-tuong"),
            ("variety:dau-xanh-", "crop:dau-xanh"),
            ("variety:dau-den-", "crop:dau-den"),
            ("variety:khoai-lang-", "crop:khoai-lang"),
            ("variety:khoai-tay-", "crop:khoai-tay"),
            ("variety:chom-chom-", "crop:chom-chom"),
            ("variety:lua-mien-", "crop:lua-mien"),
            ("variety:lua-mi-", "crop:lua-mi"),
            ("variety:dai-mach-", "crop:dai-mach"),
            ("variety:lac-", "crop:lac"),
            ("variety:mia-", "crop:mia"),
            ("variety:lua-", "crop:lua"),
            ("variety:ngo-", "crop:ngo"),
            ("variety:xoai-", "crop:xoai"),
            ("variety:chuoi-", "crop:chuoi"),
            ("variety:buoi-", "crop:buoi"),
            ("variety:mit-", "crop:mit"),
            ("variety:cam-", "crop:cam"),
            ("variety:oi-", "crop:oi"),
            ("variety:dieu-", "crop:dieu"),
            ("variety:dua-", "crop:dua"),
        ):
            if sid.startswith(prefix):
                return bucket
        if pt.startswith("sau rieng"):
            return "crop:sau-rieng"
        if pt.startswith("dua hau"):
            return "crop:dua-hau"
        if pt.startswith("lac "):
            return "crop:lac"
        if pt.startswith("mia "):
            return "crop:mia"
        if pt.startswith("lua "):
            return "crop:lua"
        if sid.startswith("variety:") and "-" in sid:
            return "crop:" + sid.split(":", 1)[1].split("-", 1)[0]
        return "crop:lua"
    return stype.lower() or "other"


def select_balanced_claims(
    claims: list[dict[str, Any]],
    plan: dict[str, Any],
    max_claims: int = 24,
) -> list[dict[str, Any]]:
    """Rank claims by query relevance and pick round-robin across crops/subjects/predicates.

    Prevents a single verbose crop or attribute list from starving other crops or requested
    predicates under the bounded rendering cap.
    """
    if not claims:
        return []
    wanted_preds = list(plan.get("predicates") or [])
    pred_rank = {p: idx for idx, p in enumerate(wanted_preds)}
    subj_ids = {e["entity_id"] for e in (plan.get("subjects") or [])}
    tgt_ids = {e["entity_id"] for e in (plan.get("targets") or [])}

    # Deduplicate semantically identical claims, preferring ones with richer qualifiers/spans
    best_by_sem: dict[tuple[str, ...], dict[str, Any]] = {}
    for c in claims:
        sub_id = str(c.get("subject", {}).get("id") or "")
        pred = str(c.get("predicate") or "")
        obj_or_val = (
            str(c["object"].get("id") or c["object"].get("label") or "")
            if c.get("claim_type") == "relationship" and c.get("object")
            else str(c.get("value") or "")
        )
        quals = c.get("qualifiers") or {}
        q_key = tuple(sorted((str(k), str(v)) for k, v in quals.items()))
        sem_key = (sub_id, pred, normalize_key(obj_or_val), str(q_key))
        prev = best_by_sem.get(sem_key)
        if prev is None:
            best_by_sem[sem_key] = c
        else:
            # Prefer non-empty qualifiers and longer supporting span
            prev_score = (len(prev.get("qualifiers") or {}), len(str(((prev.get("evidence") or [{}])[0]).get("supporting_span") or "")))
            cur_score = (len(quals), len(str(((c.get("evidence") or [{}])[0]).get("supporting_span") or "")))
            if cur_score > prev_score:
                best_by_sem[sem_key] = c

    deduped = list(best_by_sem.values())

    def _sort_key(c: dict[str, Any]) -> tuple[Any, ...]:
        pred = str(c.get("predicate") or "")
        sub_id = str(c.get("subject", {}).get("id") or "")
        obj_id = str((c.get("object") or {}).get("id") or "")
        in_wanted = 0 if pred in pred_rank else 1
        p_idx = pred_rank.get(pred, 100 + PREDICATE_SORT_ORDER.get(pred, 50))
        hit_subj = 0 if sub_id in subj_ids else 1
        hit_tgt = 0 if obj_id in tgt_ids else 1
        has_qual = 0 if (c.get("qualifiers") or {}) else 1
        sub_lbl = str(c.get("subject", {}).get("label") or sub_id)
        return (in_wanted, hit_tgt, hit_subj, p_idx, has_qual, sub_lbl, pred)

    deduped.sort(key=_sort_key)

    # Determine balancing axis:
    # - Cross-crop queries -> balance across crop buckets first (then subject/predicate inside each bucket)
    # - Multi-predicate or multi-subject queries -> balance across (subject_id, predicate) buckets
    crop_buckets = {_crop_bucket_for_claim(c) for c in deduped}
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    if len(crop_buckets) >= 2 and not any(e["entity_type"] == "Variety" for e in (plan.get("subjects") or [])):
        for c in deduped:
            buckets[(_crop_bucket_for_claim(c), str(c.get("predicate") or ""))].append(c)
    else:
        for c in deduped:
            buckets[(str(c.get("subject", {}).get("id") or ""), str(c.get("predicate") or ""))].append(c)

    if len(buckets) <= 1:
        return deduped[:max_claims]

    # Order buckets by their best-ranked claim
    ordered_keys = sorted(buckets.keys(), key=lambda k: _sort_key(buckets[k][0]))
    selected: list[dict[str, Any]] = []
    idx = 0
    while len(selected) < max_claims:
        progressed = False
        for bk in ordered_keys:
            items = buckets[bk]
            if idx < len(items):
                selected.append(items[idx])
                progressed = True
                if len(selected) >= max_claims:
                    break
        if not progressed:
            break
        idx += 1
    return selected


def plan_query(
    query: str,
    linker: EntityLinker,
    page_context: dict[str, Any] | None = None,
    *,
    known_hierarchy: bool = False,
) -> dict[str, Any]:
    q_trim = " ".join(query.strip().split())
    if not q_trim:
        return {"in_scope": False, "reason": "out_of_scope"}
    for pat in OUT_OF_SCOPE_PATTERNS:
        if pat.search(q_trim):
            return {"in_scope": False, "reason": "out_of_scope"}
    if len(q_trim) > 600:
        return {"in_scope": False, "reason": "limits"}

    link_res = linker.link(q_trim, page_context=page_context)
    q_fold = fold_ascii(q_trim.casefold())
    if not known_hierarchy and not link_res["entities"] and not link_res["ambiguities"]:
        if not any(fold_ascii(kw.casefold()) in q_fold for kw in AGRO_KEYWORDS):
            return {"in_scope": False, "reason": "out_of_scope"}

    wanted_predicates: list[str] = []
    numeric_filters: list[dict[str, Any]] = []
    target_entities: list[dict[str, Any]] = []
    subject_entities: list[dict[str, Any]] = []

    for ent in link_res["entities"]:
        ent_name_fold = fold_ascii(ent["canonical_label"].casefold())
        parent_cue = False
        if ent["entity_type"] == "Variety":
            short_ent = re.sub(r"^(?:giong\s+lua|giong|lua)\s+", "", ent_name_fold).strip()
            for cand_name in (ent_name_fold, short_ent):
                if cand_name and re.search(rf"(?:lai\s+(?:tao\s+)?tu|lai\s+giua|chon\s+loc\s+tu|dot\s+bien\s+tu)\s+[^.!?\n]*{re.escape(cand_name)}", q_fold):
                    parent_cue = True
                    break
        if ent["entity_type"] in ("Pest", "Region", "Breeder", "Ancestor", "Subgroup") or parent_cue:
            target_entities.append(ent)
        else:
            subject_entities.append(ent)

    def _has_kw(words: tuple[str, ...]) -> bool:
        return any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", q_fold) for w in words)

    # Scalar & agronomic trait predicates
    if _has_kw(("nang suat", "san luong", "tan/ha", "ta/ha", "yield")):
        wanted_predicates.append("yield_amount")
    if _has_kw(("sinh truong", "ngay", "maturity", "duration")):
        wanted_predicates.append("growth_duration")
    if _has_kw(("chieu cao", "cm", "height")):
        wanted_predicates.append("plant_height")
    if _has_kw(("chat luong", "chat luong gao", "pham chat", "deo", "thom", "gao", "grain")):
        wanted_predicates.append("grain_quality")
    if _has_kw(("chiu man", "nhiem man", "man", "salt")):
        wanted_predicates.append("salt_tolerance")
    if _has_kw(("chiu han", "han", "drought")):
        wanted_predicates.append("drought_tolerance")
    if _has_kw(("ham luong dau", "chat beo", "dau", "oil")):
        wanted_predicates.append("oil_content")
    if _has_kw(("protein", "ham luong protein", "dam")):
        wanted_predicates.append("protein_content")
    if _has_kw(("100 qua", "khoi luong 100 qua", "trong luong 100 qua", "pod weight")):
        wanted_predicates.append("pod_weight_100")
    if _has_kw(("100 hat", "khoi luong 100 hat", "trong luong 100 hat", "seed weight")):
        wanted_predicates.append("seed_weight_100")
    if _has_kw(("ti le nhan", "ty le nhan", "kernel")):
        wanted_predicates.append("kernel_ratio")
    if _has_kw(("tru duong", "chu duong", "ccs", "do brix", "brix", "sugar")):
        wanted_predicates.append("sugar_content")
    if _has_kw(("trong luong moi trai", "trong luong trai", "khoi luong trai", "trong luong qua", "fruit weight")):
        wanted_predicates.append("fruit_weight")
    if _has_kw(("com vang", "chat luong com", "vi ngot", "flesh")):
        wanted_predicates.append("flesh_quality")
    if _has_kw(("nam cho trai", "bat dau cho trai", "first fruiting")):
        wanted_predicates.append("first_fruiting_year")
    if _has_kw(("thu hoach", "harvest")):
        wanted_predicates.append("harvest_duration")
    if _has_kw(("nam cong bo", "nam phong thich", "release year")):
        wanted_predicates.append("release_year")

    # Relationship predicates
    has_breeder_cue = _has_kw((
        "do ai", "don vi nao", "tac gia", "ai lai tao", "ai chon tao",
        "bat nguon tu ai", "cong bo", "vien", "trung tam", "breeder",
    )) or any(e["entity_type"] == "Breeder" for e in target_entities)
    if has_breeder_cue:
        wanted_predicates.append("BRED_BY")

    has_crossbred_cue = _has_kw(("to hop lai", "to hop", "bo me", "lai tu", "lai giua", "crossbred", "parent"))
    if has_crossbred_cue or (_has_kw(("lai tao",)) and not has_breeder_cue):
        wanted_predicates.extend(["CROSSBRED_FROM", "crossbred_from"])

    if _has_kw(("xuat xu", "quoc gia", "origin")) or (_has_kw(("o dau", "tai tinh nao", "tinh nao")) and not _has_kw(("vung trong", "trong o", "thich hop trong"))):
        wanted_predicates.append("ORIGIN_IN")
        if _has_kw(("tai tinh nao", "tinh nao")):
            wanted_predicates.append("GROWN_IN")

    if _has_kw(("to tien", "hoang da", "hoang dai", "tien hoa", "dot bien", "chon loc", "evolved")):
        wanted_predicates.append("EVOLVED_FROM")

    has_pest_target = any(e["entity_type"] == "Pest" for e in target_entities)
    broad_pest_cue = _has_kw((
        "phan ung", "khac nhau", "xuat hien", "ghi nhan", "lien ket",
        "vai tro", "diem nao", "chung benh", "sau benh", "dich hai", "tac dong", "gay hai", "affected",
    ))
    if _has_kw(("khang", "chong chiu", "resistant")):
        wanted_predicates.append("RESISTANT_TO")
    if _has_kw(("nhiem", "de bi", "susceptible")):
        wanted_predicates.append("SUSCEPTIBLE_TO")
    if broad_pest_cue and (has_pest_target or _has_kw(("benh", "sau", "dich hai", "sau benh"))):
        wanted_predicates.extend(["RESISTANT_TO", "SUSCEPTIBLE_TO", "AFFECTED_BY"])
    elif _has_kw(("sau benh", "benh", "sau", "gay hai", "affected")) and "RESISTANT_TO" not in wanted_predicates:
        wanted_predicates.extend(["AFFECTED_BY", "RESISTANT_TO", "SUSCEPTIBLE_TO"])

    if _has_kw(("vung trong", "vung", "trong o", "thich hop trong", "pho bien", "thich nghi", "canh tac", "grown")):
        wanted_predicates.append("GROWN_IN")
    if _has_kw(("phong tru", "phong tri", "phun thuoc", "dieu tri", "treatment")):
        wanted_predicates.append("REQUIRES_TREATMENT")
    if _has_kw(("thuoc nhom", "nhom giong", "belongs")):
        wanted_predicates.append("BELONGS_TO")
    if _has_kw(("ho thuc vat", "thuoc ho", "cac chi", "chi nao", "phan loai")) or any(e["entity_type"] == "Taxonomy" for e in subject_entities):
        wanted_predicates.extend(["HAS_GENUS", "TAXON_OF"])
    if _has_kw(("thuoc loai nao", "tang loai", "loai nao", "gom nhung loai", "co nhung loai nao", "danh sach loai")):
        wanted_predicates.append("HAS_SPECIES")
    if _has_kw(("gom nhung giong", "cac giong", "danh sach giong", "nhung giong nao", "varieties")):
        if not has_breeder_cue and not has_pest_target and not any(e["entity_type"] == "Region" for e in target_entities):
            wanted_predicates.append("HAS_VARIETY")

    def _infer_numeric_predicate(unit: str) -> str:
        if "tan" in unit:
            return "yield_amount"
        if "cm" in unit:
            return "plant_height"
        if "ngay" in unit:
            return "growth_duration"
        if "yield_amount" in wanted_predicates:
            return "yield_amount"
        if "plant_height" in wanted_predicates:
            return "plant_height"
        return "growth_duration"

    # Numeric filter extraction: match multi-char <= / >= before < / >
    m_lt = re.search(r"(?P<op><=|duoi|nho\s+hon|ngan\s+hon|khong\s+qua|toi\s+da|<)\s*(\d+(?:[.,]\d+)?)\s*(ngay|cm|tan)?", q_fold)
    if m_lt:
        op_raw = m_lt.group("op")
        op = "<=" if op_raw in ("<=", "khong qua", "toi da") or "khong qua" in op_raw or "toi da" in op_raw else "<"
        val = float(m_lt.group(2).replace(",", "."))
        unit = m_lt.group(3) or ""
        pred = _infer_numeric_predicate(unit)
        numeric_filters.append({"predicate": pred, "op": op, "value": val})
        if pred not in wanted_predicates:
            wanted_predicates.append(pred)
    m_gt = re.search(r"(?P<op>>=|tren|lon\s+hon|cao\s+hon|it\s+nhat|toi\s+thieu|>)\s*(\d+(?:[.,]\d+)?)\s*(ngay|cm|tan)?", q_fold)
    if m_gt:
        op_raw = m_gt.group("op")
        op = ">=" if op_raw in (">=", "it nhat", "toi thieu") or "it nhat" in op_raw or "toi thieu" in op_raw else ">"
        val = float(m_gt.group(2).replace(",", "."))
        unit = m_gt.group(3) or ""
        pred = _infer_numeric_predicate(unit)
        numeric_filters.append({"predicate": pred, "op": op, "value": val})
        if pred not in wanted_predicates:
            wanted_predicates.append(pred)

    dedup_preds = list(dict.fromkeys(wanted_predicates))
    variety_subs = [e for e in subject_entities if e["entity_type"] == "Variety"]
    taxonomy_subs = [e for e in subject_entities if e["entity_type"] == "Taxonomy"]
    species_subs = [e for e in subject_entities if e["entity_type"] == "Species"]
    explicit_compare = bool(COMPARE_QUERY_RE.search(q_fold))
    is_compare = explicit_compare or len(variety_subs) >= 2
    is_catalog = (
        bool(CATALOG_QUERY_RE.search(q_fold))
        and not variety_subs
        and not taxonomy_subs
        and not (species_subs and any(p in ("EVOLVED_FROM", "ORIGIN_IN", "CLASSIFIED_AS") for p in dedup_preds))
        and not numeric_filters
        and not target_entities
        and not is_compare
    )
    seasons = _detect_seasons(q_fold)

    intent = "lookup"
    if taxonomy_subs or (species_subs and "EVOLVED_FROM" in dedup_preds):
        intent = "hierarchy"
    elif is_compare:
        intent = "compare"
    elif is_catalog:
        intent = "catalog"
    elif len(dedup_preds) > 1 or (numeric_filters and len(target_entities) >= 1):
        intent = "conjunction"
    elif numeric_filters:
        intent = "filter"
    elif any(p in ("CROSSBRED_FROM", "EVOLVED_FROM") for p in dedup_preds):
        intent = "path"

    return {
        "in_scope": True,
        "intent": intent,
        "is_catalog": is_catalog,
        "is_compare": is_compare,
        "explicit_compare": explicit_compare,
        "is_broad_search": bool(BROAD_SEARCH_RE.search(q_fold)),
        "subjects": subject_entities,
        "targets": target_entities,
        "crop_context": link_res["crop_context"],
        "crop_contexts": link_res.get("crop_contexts", []),
        "ambiguities": link_res["ambiguities"],
        "predicates": dedup_preds,
        "numeric_filters": numeric_filters,
        "season": seasons[0] if len(seasons) == 1 else None,
        "seasons": seasons,
    }


def _collect_hierarchy_claims(
    plan: dict[str, Any],
    all_claims: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Traverse reviewed Taxonomy/Crop/Species/Ancestor edges cleanly."""
    subjects = plan.get("subjects") or []
    predicates = set(plan.get("predicates") or [])
    tax_ids = {e["entity_id"] for e in subjects if e["entity_type"] == "Taxonomy"}
    sp_ids = {e["entity_id"] for e in subjects if e["entity_type"] == "Species"}
    var_ids = {e["entity_id"] for e in subjects if e["entity_type"] == "Variety"}
    collected: list[dict[str, Any]] = []

    # 1. Family/Genus Taxonomy lookup: Family -[HAS_GENUS]-> Genus -[TAXON_OF]-> Crop
    if tax_ids:
        genera: set[str] = set(tax_ids)
        for c in all_claims:
            if c.get("predicate") == "HAS_GENUS" and c.get("subject", {}).get("id") in tax_ids:
                collected.append(c)
                if c.get("object", {}).get("id"):
                    genera.add(c["object"]["id"])
        for c in all_claims:
            if c.get("predicate") == "TAXON_OF" and c.get("subject", {}).get("id") in genera:
                collected.append(c)
        if "HAS_SPECIES" in predicates:
            crops = {c["object"]["id"] for c in collected if c.get("predicate") == "TAXON_OF" and c.get("object")}
            for c in all_claims:
                if c.get("predicate") == "HAS_SPECIES" and c.get("subject", {}).get("id") in crops:
                    collected.append(c)
        return collected

    # 2. Species-level ancestor/origin/subgroup lookup (e.g., Oryza sativa & Oryza glaberrima wild ancestors)
    if sp_ids and not var_ids and predicates & {"EVOLVED_FROM", "ORIGIN_IN", "CLASSIFIED_AS"}:
        want = predicates & {"EVOLVED_FROM", "ORIGIN_IN", "CLASSIFIED_AS"}
        for c in all_claims:
            if c.get("subject", {}).get("id") in sp_ids and c.get("predicate") in want:
                collected.append(c)
        return collected

    # 3. Upward traversal from Variety -> Species -> Ancestor when user asks for species/wild ancestors of a variety
    if var_ids and (predicates & {"HAS_SPECIES", "EVOLVED_FROM"}):
        parent_species: set[str] = set()
        for c in all_claims:
            if c.get("predicate") == "HAS_VARIETY" and c.get("object", {}).get("id") in var_ids:
                if c.get("subject", {}).get("type") == "Species":
                    collected.append(c)
                    parent_species.add(c["subject"]["id"])
        if parent_species and "EVOLVED_FROM" in predicates:
            for c in all_claims:
                if c.get("subject", {}).get("id") in parent_species and c.get("predicate") == "EVOLVED_FROM":
                    collected.append(c)
        return collected

    return collected


def retrieve_graph_evidence(
    plan: dict[str, Any],
    claims: list[dict[str, Any]],
    scope: SpeciesScope | None = None,
) -> dict[str, Any]:
    """Execute bounded deterministic retrieval over authorized projection and reviewed Neo4j claims."""
    if plan.get("ambiguities"):
        return {
            "status": "refused",
            "reasons": ["unresolved_identity"],
            "claims": [],
            "diagnostics": {"ambiguities": plan["ambiguities"]},
        }

    subjects = plan.get("subjects") or []
    targets = plan.get("targets") or []
    crop_ctx = plan.get("crop_context")
    crop_ctxs = list(plan.get("crop_contexts") or ([] if not crop_ctx else [crop_ctx]))
    predicates = list(plan.get("predicates") or [])
    numeric_filters = list(plan.get("numeric_filters") or [])
    seasons = list(plan.get("seasons") or ([] if not plan.get("season") else [plan["season"]]))

    # Handle explicit Taxonomy / Species-ancestor / Variety->Species->Ancestor hierarchy queries first
    # before variety-only scope filtering drops Taxonomy/Species claims.
    hierarchy_claims = _collect_hierarchy_claims(plan, claims)
    tax_subs = [e for e in subjects if e["entity_type"] == "Taxonomy"]
    sp_subs = [e for e in subjects if e["entity_type"] == "Species"]
    var_subs_early = [e for e in subjects if e["entity_type"] == "Variety"]
    if hierarchy_claims and (tax_subs or (sp_subs and not var_subs_early) or (var_subs_early and ("HAS_SPECIES" in predicates or "EVOLVED_FROM" in predicates))):
        selected = select_balanced_claims(hierarchy_claims, plan)
        return {
            "status": "answered",
            "reasons": [],
            "claims": selected,
            "diagnostics": {"hierarchy": True},
        }

    if scope is not None:
        claims = [
            claim for claim in claims
            if (
                (claim["subject"]["id"], claim["object"]["id"]) in scope.memberships
                if claim["predicate"] == "HAS_VARIETY"
                else claim["subject"]["id"] in scope.variety_ids
                or (not scope.named_taxonomy and claim["subject"]["id"] in scope.crop_ids)
            )
        ]
        if not claims:
            return {"status": "refused", "reasons": ["empty_result"], "claims": [], "diagnostics": {}}

    if plan.get("is_catalog") and claims:
        scoped_claims = claims
        if crop_ctxs and scope is None:
            crop_slugs = {cid.split(":", 1)[1] for cid in crop_ctxs}
            crop_filtered = [
                c for c in claims
                if c.get("subject", {}).get("id") in crop_ctxs
                or any(str(c.get("subject", {}).get("id") or "").startswith(f"variety:{slug}-") for slug in crop_slugs)
            ]
            if crop_filtered:
                scoped_claims = crop_filtered
        if predicates:
            cat_claims = [c for c in scoped_claims if c.get("predicate") in predicates]
        else:
            cat_claims = [c for c in scoped_claims if c.get("predicate") == "HAS_VARIETY"] or list(scoped_claims)
        cat_claims = select_balanced_claims(cat_claims, plan, max_claims=24)
        if cat_claims:
            return {
                "status": "answered",
                "reasons": [],
                "claims": cat_claims,
                "diagnostics": {"catalog": True},
            }

    if not subjects and not targets and not crop_ctxs and not numeric_filters and scope is None:
        return {
            "status": "refused",
            "reasons": ["unresolved_identity"],
            "claims": [],
            "diagnostics": {"missing": "entity"},
        }

    # Explicit comparison when user asks to compare without naming specific varieties -> compare available varieties
    if plan.get("is_compare") and not any(e["entity_type"] == "Variety" for e in subjects) and not targets:
        variety_claims = [c for c in claims if c.get("subject", {}).get("type") == "Variety"]
        if crop_ctxs and scope is None:
            crop_slugs = {cid.split(":", 1)[1] for cid in crop_ctxs}
            scoped = [
                c for c in variety_claims
                if any(str(c.get("subject", {}).get("id") or "").startswith(f"variety:{slug}-") for slug in crop_slugs)
            ]
            if scoped:
                variety_claims = scoped
        if predicates:
            filtered_cmp = [c for c in variety_claims if c.get("predicate") in predicates]
            if filtered_cmp:
                variety_claims = filtered_cmp
        if variety_claims:
            variety_claims = select_balanced_claims(variety_claims, plan, max_claims=24)
            cmp_labels = list(dict.fromkeys(
                str(c["subject"].get("label") or c["subject"]["id"]) for c in variety_claims
            ))
            return {
                "status": "answered",
                "reasons": [],
                "claims": variety_claims,
                "diagnostics": {"comparison_subjects": cmp_labels},
            }

    subject_ids = {e["entity_id"] for e in subjects}
    target_ids = {e["entity_id"] for e in targets}

    candidate_subjects: set[str] = set()
    variety_subjects = [e["entity_id"] for e in subjects if e["entity_type"] == "Variety"]
    if variety_subjects:
        candidate_subjects.update(variety_subjects)
    elif scope is not None:
        candidate_subjects.update(scope.variety_ids)
        if not scope.named_taxonomy:
            for cid in crop_ctxs:
                if cid in scope.crop_ids:
                    candidate_subjects.add(cid)
    elif crop_ctxs:
        # Build variety membership for ALL requested crops
        species_by_crop: dict[str, set[str]] = defaultdict(set)
        for c in claims:
            if c.get("predicate") == "HAS_SPECIES" and c.get("subject", {}).get("id") in crop_ctxs:
                if c.get("object", {}).get("id"):
                    species_by_crop[c["subject"]["id"]].add(c["object"]["id"])
        all_target_species = {sp for sps in species_by_crop.values() for sp in sps}
        for cid in crop_ctxs:
            candidate_subjects.add(cid)
        for c in claims:
            if c.get("predicate") == "HAS_VARIETY":
                sid = c.get("subject", {}).get("id")
                obj_id = c.get("object", {}).get("id")
                if obj_id and (sid in crop_ctxs or sid in all_target_species):
                    candidate_subjects.add(obj_id)
        crop_slugs = {cid.split(":", 1)[1] for cid in crop_ctxs}
        for c in claims:
            sid = c.get("subject", {}).get("id")
            if sid and c.get("subject", {}).get("type") == "Variety":
                if any(sid.startswith(f"variety:{slug}-") for slug in crop_slugs):
                    candidate_subjects.add(sid)

    if scope is not None and plan.get("is_compare") and not set(variety_subjects) <= scope.variety_ids:
        return {"status": "refused", "reasons": ["empty_result"], "claims": [], "diagnostics": {}}

    if not candidate_subjects and subject_ids:
        candidate_subjects.update(subject_ids)
    if not candidate_subjects and target_ids:
        for c in claims:
            if c.get("object", {}).get("id") in target_ids:
                candidate_subjects.add(c["subject"]["id"])
    if not candidate_subjects and numeric_filters:
        for c in claims:
            if c.get("subject", {}).get("type") == "Variety" and c.get("subject", {}).get("id"):
                candidate_subjects.add(c["subject"]["id"])

    selected_claims: list[dict[str, Any]] = []
    reasons: list[str] = []
    missing_branches: list[str] = []

    if variety_subjects or (len(subjects) == 1 and subjects[0]["entity_type"] == "Crop" and not numeric_filters and not target_ids):
        sub_claims = [c for c in claims if c.get("subject", {}).get("id") in candidate_subjects]
        if predicates:
            filtered = [c for c in sub_claims if c.get("predicate") in predicates]
        else:
            filtered = sub_claims

        # Apply numeric filters when checking a named variety against a threshold
        if numeric_filters and filtered:
            num_matched: list[dict[str, Any]] = []
            num_fail_reasons: list[str] = []
            for nf in numeric_filters:
                p_claims = [c for c in filtered if c.get("predicate") == nf["predicate"]]
                if not p_claims:
                    num_fail_reasons.append("property_missing")
                    continue
                for c in p_claims:
                    verdict = evaluate_numeric_filter(str(c.get("value") or ""), nf["op"], nf["value"])
                    if verdict == "satisfied":
                        num_matched.append(c)
                    elif verdict == "uncertain":
                        num_fail_reasons.append("numeric_uncertain")
                    elif verdict == "not_satisfied":
                        num_fail_reasons.append("numeric_not_satisfied")
                    else:
                        num_fail_reasons.append("numeric_unsupported")
            if num_matched:
                filtered = num_matched
            else:
                filtered = []
                reasons.extend(num_fail_reasons or ["numeric_not_satisfied"])

        # Check season scope (multi-season aware: never drop other requested seasons or untagged baseline values!)
        if seasons and filtered:
            exact_season = []
            untagged_season = []
            scope_unknown_seen = False
            for c in filtered:
                mstat = _matches_any_season(c, seasons)
                if mstat == "match":
                    exact_season.append(c)
                elif mstat == "scope_unknown":
                    scope_unknown_seen = True
                    untagged_season.append(c)
            if exact_season:
                filtered = exact_season + (untagged_season if len(seasons) >= 2 else [])
            elif len(seasons) == 1 and scope_unknown_seen:
                reasons.append("scope_unknown")
                filtered = []

        # Check target entity match (e.g. pest name or region name) while preserving requested scalar properties
        if target_ids and filtered:
            # Build stem-grouped target matcher for Pest/Region aliases
            target_stems: set[str] = set()
            for tid in target_ids:
                target_stems.add(re.sub(r"^(?:pest|region|variety|crop|breeder):(?:benh-|sau-|tinh-|giong-lua-|giong-)?", "", tid))
            target_matched = []
            scalar_kept = []
            for c in filtered:
                if c.get("claim_type") == "property" and c.get("predicate") in predicates:
                    scalar_kept.append(c)
                elif c.get("claim_type") == "relationship" and c.get("object"):
                    oid = str(c["object"].get("id") or "")
                    ostem = re.sub(r"^(?:pest|region|variety|crop|breeder):(?:benh-|sau-|tinh-|giong-lua-|giong-)?", "", oid)
                    if oid in target_ids or ostem in target_stems:
                        target_matched.append(c)
            if target_matched or scalar_kept:
                filtered = target_matched + scalar_kept
            else:
                filtered = []

        # Check opposing assertions (e.g. RESISTANT_TO and SUSCEPTIBLE_TO on same Variety+Pest)
        by_pest: dict[tuple[str, str], set[str]] = {}
        for c in filtered:
            if c.get("predicate") in ("RESISTANT_TO", "SUSCEPTIBLE_TO") and c.get("object"):
                key = (c["subject"]["id"], c["object"]["id"])
                by_pest.setdefault(key, set()).add(c["predicate"])
        for pols in by_pest.values():
            if len(pols) > 1:
                reasons.append("opposing_assertions")

        # Check scalar alternatives on same property without distinguishing qualifier
        prop_vals: dict[tuple[str, str], list[str]] = {}
        for c in filtered:
            if c.get("claim_type") == "property":
                k = (c["subject"]["id"], c["predicate"])
                prop_vals.setdefault(k, []).append(str(c.get("value") or ""))
        for vals in prop_vals.values():
            if len(set(vals)) > 1:
                reasons.append("scalar_alternatives")

        if not filtered:
            if not reasons:
                if any(p.isupper() for p in predicates):
                    reasons.append("relationship_missing")
                elif predicates:
                    reasons.append("property_missing")
                else:
                    reasons.append("empty_result")
            diag: dict[str, Any] = {"missing_branches": predicates}
            if subjects:
                diag["checked_subjects"] = [e["canonical_label"] for e in subjects[:3]]
            if targets:
                diag["checked_targets"] = [e["canonical_label"] for e in targets[:3]]
            return {
                "status": "refused",
                "reasons": list(dict.fromkeys(reasons)),
                "claims": [],
                "diagnostics": diag,
            }

        selected_claims = select_balanced_claims(filtered, plan, max_claims=24)
        ans_diag: dict[str, Any] = {}
        if plan.get("is_compare") or len(variety_subjects) >= 2:
            ans_diag["comparison_subjects"] = [
                e["canonical_label"] for e in subjects if e["entity_type"] == "Variety"
            ]
        if plan.get("explicit_compare") and len(variety_subjects) >= 2:
            properties = [predicate for predicate in predicates if not predicate.isupper()]
            available = {(claim["subject"]["id"], claim["predicate"]) for claim in filtered}
            missing = []
            for entity in subjects:
                if entity["entity_type"] != "Variety":
                    continue
                absent = [predicate for predicate in properties if (entity["entity_id"], predicate) not in available]
                if absent:
                    missing.append({"subject": entity["canonical_label"], "predicates": absent})
            if missing:
                ans_diag["comparison_missing"] = missing
                return {
                    "status": "partial",
                    "reasons": list(dict.fromkeys([*reasons, "property_missing"])),
                    "claims": selected_claims,
                    "diagnostics": ans_diag,
                }
        if missing_branches:
            ans_diag["missing_branches"] = missing_branches
            return {
                "status": "partial",
                "reasons": list(dict.fromkeys(reasons)),
                "claims": selected_claims,
                "diagnostics": ans_diag,
            }
        return {
            "status": "answered",
            "reasons": list(dict.fromkeys(reasons)),
            "claims": selected_claims,
            "diagnostics": ans_diag,
        }

    # Filter / conjunction / reverse-target search over varieties
    matched_entities: list[str] = []
    entity_evidence: dict[str, list[dict[str, Any]]] = {}
    uncertain_reasons: list[str] = []

    for eid in sorted(candidate_subjects):
        e_claims = [c for c in claims if c.get("subject", {}).get("id") == eid]
        if not e_claims:
            continue
        ok = True
        evidence_for_eid: list[dict[str, Any]] = []

        for nf in numeric_filters:
            p_claims = [c for c in e_claims if c.get("predicate") == nf["predicate"]]
            if not p_claims:
                ok = False
                break
            outcomes = [evaluate_numeric_filter(str(c.get("value") or ""), nf["op"], nf["value"]) for c in p_claims]
            if "satisfied" in outcomes:
                for c, o in zip(p_claims, outcomes):
                    if o == "satisfied":
                        evidence_for_eid.append(c)
            elif "uncertain" in outcomes:
                ok = False
                uncertain_reasons.append("numeric_uncertain")
                break
            elif "not_satisfied" in outcomes:
                ok = False
                uncertain_reasons.append("numeric_not_satisfied")
                break
            else:
                ok = False
                uncertain_reasons.append("numeric_unsupported")
                break

        if not ok:
            continue

        if target_ids:
            # Group alternative alias IDs sharing canonical stem (e.g. pest:dao-on vs pest:benh-dao-on)
            target_groups: dict[str, set[str]] = {}
            for tid in target_ids:
                stem = re.sub(r"^(?:pest|region|variety|crop|breeder|ancestor|subgroup):(?:benh-|sau-|tinh-|giong-lua-|giong-)?", "", tid)
                target_groups.setdefault(stem, set()).add(tid)
            missing_t = False
            for group_stems_key, group_ids in target_groups.items():
                t_claims = [
                    c for c in e_claims
                    if c.get("object")
                    and (
                        c["object"].get("id") in group_ids
                        or re.sub(
                            r"^(?:pest|region|variety|crop|breeder|ancestor|subgroup):(?:benh-|sau-|tinh-|giong-lua-|giong-)?",
                            "",
                            str(c["object"].get("id") or ""),
                        ) == group_stems_key
                    )
                    and (not predicates or c.get("predicate") in predicates)
                ]
                if not t_claims:
                    missing_t = True
                    break
                evidence_for_eid.extend(t_claims)
            if missing_t:
                ok = False

        if ok and not numeric_filters and not target_ids and predicates:
            p_claims = [c for c in e_claims if c.get("predicate") in predicates]
            if p_claims:
                evidence_for_eid.extend(p_claims)
            else:
                ok = False

        if ok and evidence_for_eid:
            matched_entities.append(eid)
            entity_evidence[eid] = evidence_for_eid

    for eid in matched_entities:
        selected_claims.extend(entity_evidence[eid])

    if not selected_claims:
        if uncertain_reasons:
            reasons.extend(uncertain_reasons)
        elif predicates:
            reasons.append("relationship_missing" if any(p.isupper() for p in predicates) else "property_missing")
        else:
            reasons.append("empty_result")
        return {
            "status": "refused",
            "reasons": list(dict.fromkeys(reasons)),
            "claims": [],
            "diagnostics": {"missing_branches": predicates},
        }

    balanced = select_balanced_claims(selected_claims, plan, max_claims=24)
    return {
        "status": "answered",
        "reasons": [],
        "claims": balanced,
        "diagnostics": {"matched_entities": matched_entities},
    }
