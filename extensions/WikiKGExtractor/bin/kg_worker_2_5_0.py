#!/usr/bin/env python3
"""Unified Ontology v1 knowledge graph extraction worker (2.5.0).

Integrates frozen v2.3.1 base extraction, 2.3.2 decimal-safe scalar handling,
2.4.0 explicit CROSSBRED_FROM parentage extraction, Ontology v1 classes and
predicates (Region, GROWN_IN, REQUIRES_TREATMENT, EVOLVED_FROM, BELONGS_TO,
grain_quality, salt_tolerance, drought_tolerance), claim-level provenance (G2),
canonical ASCII-folded IDs, and optional strict-grounded Gemini augmentation.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

EXTRACTOR_VERSION = "2.5.0"
SCHEMA_VERSION = "2.0"
ONTOLOGY_VERSION = "1.0"

_HERE = Path(__file__).resolve().parent


def _load_sibling(name: str, alias: str):
    spec = importlib.util.spec_from_file_location(alias, _HERE / name)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


base_worker = _load_sibling("kg_worker.py", "_wikikg_worker_2_5_0_base")
worker_2_3_2 = _load_sibling("kg_worker_2_3_2.py", "_wikikg_worker_2_5_0_scalar")
worker_2_4_0 = _load_sibling("kg_worker_2_4_0.py", "_wikikg_worker_2_5_0_parent")

ONTOLOGY_RELATIONSHIPS = {
    "HAS_VARIETY",
    "CROSSBRED_FROM",
    "EVOLVED_FROM",
    "BELONGS_TO",
    "RESISTANT_TO",
    "SUSCEPTIBLE_TO",
    "AFFECTED_BY",
    "GROWN_IN",
    "REQUIRES_TREATMENT",
}
ONTOLOGY_PROPERTIES = {
    "growth_duration",
    "plant_height",
    "yield_amount",
    "crossbred_from",
    "grain_quality",
    "salt_tolerance",
    "drought_tolerance",
}
ONTOLOGY_ENTITY_CLASSES = {"Crop", "Variety", "Pest", "Region"}

REGION_LEXICON = (
    "Đồng bằng sông Cửu Long",
    "Đồng bằng sông Hồng",
    "Đông Nam Bộ",
    "Tây Nguyên",
    "Trung du và miền núi phía Bắc",
    "Duyên hải Nam Trung Bộ",
    "Bắc Trung Bộ",
    "Tây Bắc",
    "Đông Bắc",
    "Việt Nam",
    "An Giang",
    "Bạc Liêu",
    "Bến Tre",
    "Bình Dương",
    "Bình Định",
    "Bình Phước",
    "Bình Thuận",
    "Cà Mau",
    "Cần Thơ",
    "Đắk Lắk",
    "Đắk Nông",
    "Đồng Nai",
    "Đồng Tháp",
    "Gia Lai",
    "Hà Nội",
    "Hải Dương",
    "Hậu Giang",
    "Hưng Yên",
    "Khánh Hòa",
    "Kiên Giang",
    "Kon Tum",
    "Lâm Đồng",
    "Long An",
    "Nam Định",
    "Nghệ An",
    "Ninh Bình",
    "Ninh Thuận",
    "Phú Thọ",
    "Phú Yên",
    "Quảng Nam",
    "Quảng Ngãi",
    "Sóc Trăng",
    "Tây Ninh",
    "Thái Bình",
    "Thanh Hóa",
    "Thừa Thiên Huế",
    "Tiền Giang",
    "Trà Vinh",
    "Vĩnh Long",
    "Vĩnh Phúc",
)

PEST_LEXICON = (
    "bệnh đạo ôn",
    "đạo ôn",
    "rầy nâu",
    "rầy lưng trắng",
    "bệnh cháy bìa lá",
    "cháy bìa lá",
    "bệnh bạc lá",
    "bạc lá",
    "sâu đục thân",
    "sâu cuốn lá",
    "bệnh khô vằn",
    "khô vằn",
    "vàng lùn",
    "lùn xoắn lá",
    "bệnh lem lép hạt",
    "lem lép hạt",
    "bệnh thán thư",
    "bệnh xì mủ",
    "nứt thân xì mủ",
    "ruồi đục quả",
    "rệp sáp",
    "nấm hồng",
    "nhện đỏ",
    "bọ trĩ",
    "sâu vẽ bùa",
    "bệnh phấn trắng",
    "bệnh sương mai",
    "bệnh thối rễ",
    "thối nhũn",
    "bệnh héo xanh",
    "bệnh vàng lá",
    "sâu xanh",
    "bọ xít",
    "ốc bươu vàng",
    "tuyến trùng",
)

REGION_CUE_RE = re.compile(
    r"(?:"
    r"\|XuatXu\s*=|"
    r"tr[ồo]ng\s+(?:ph[ổo]\s+bi[ếe]n|r[ộo]ng\s+r[ãa]i|ch[ủu]\s+y[ếe]u|nhi[ềe]u|th[íi]ch\s+h[ợo]p)"
    r"|ph[âa]n\s+b[ốo](?:\s+[đd][ầa]u\s+ti[êe]n)?"
    r"|ch[ủu]\s+l[ự]c\s+(?:c[ủu]a|t[ạa]i)"
    r"|[đd][ặa]c\s+s[ảa]n\s+(?:c[ủu]a|v[ùu]ng|t[ỉi]nh)"
    r"|ngu[ồo]n\s+g[ốo]c\s+(?:t[ừu]|t[ạa]i|[ởo])"
    r")",
    re.IGNORECASE,
)

TREATMENT_CUE_RE = re.compile(
    r"(?P<cue>"
    r"ph[òo]ng\s+tr[ừu]"
    r"|phun\s+thu[ốo]c"
    r"|x[ửu]\s+l[ýy]"
    r"|ki[ểe]m\s+so[áa]t"
    r"|tr[ừu]\s+b[ệe]nh"
    r"|b[ịi][ệe]n\s+ph[áa]p\s+ph[òo]ng"
    r"|s[ửu]\s+d[ụu]ng\s+thu[ốo]c"
    r")\b[^.\n]{0,160}",
    re.IGNORECASE,
)

EVOLVED_CUE_RE = re.compile(
    r"\b(?:"
    r"[đd][ộo]t\s+bi[ếe]n\s+t[ừu]"
    r"|ch[ọo]n\s+l[ọo]c\s+t[ừu]"
    r"|tuy[ểe]n\s+ch[ọo]n\s+t[ừu]"
    r"|thu[ầa]n\s+h[óo]a\s+t[ừu]"
    r")\s+(?P<ancestor>[^,.;()\n]{2,80})",
    re.IGNORECASE,
)

GRAIN_QUALITY_RE = re.compile(
    r"(?:ch[ấa]t\s+l[ượu][ợo]ng\s+g[ạa]o[^.\n]{0,120}"
    r"|(?:c[ơo]m|h[ạa]t\s+g[ạa]o|g[ạa]o)\s+[^.\n]{0,90}?(?:d[ẻe]o|th[ơo]m|trong|[íi]t\s+b[ạa]c\s+b[ụu]ng|m[ềe]m)[^.\n]{0,60})",
    re.IGNORECASE,
)

SALT_TOLERANCE_RE = re.compile(
    r"(?:ch[ịi]u\s+m[ặa]n[^.\n]{0,100}|ch[ốo]ng\s+ch[ịi]u\s+(?:ph[èe]n\s+)?m[ặa]n[^.\n]{0,100}|[đd][ộo]\s+m[ặa]n\s*\d+[^.\n]{0,40})",
    re.IGNORECASE,
)

DROUGHT_TOLERANCE_RE = re.compile(
    r"(?:ch[ịi]u\s+h[ạa]n[^.\n]{0,100}|ch[ốo]ng\s+ch[ịi]u\s+h[ạa]n[^.\n]{0,100})",
    re.IGNORECASE,
)

SEASON_WORDS = ("Đông Xuân", "Hè Thu", "Thu Đông", "Vụ Mùa")


def fold_vietnamese_ascii(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def slugify(text: str) -> str:
    folded = fold_vietnamese_ascii(text.strip().casefold())
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    return slug


def canonical_entity_id(
    entity_type: str, label: str, crop_label: str | None = None
) -> str:
    if entity_type not in ONTOLOGY_ENTITY_CLASSES:
        raise ValueError(f"Unsupported entity class: {entity_type}")
    prefix = entity_type.lower()
    raw = str(label or "").strip()
    if raw.startswith(f"{prefix}:"):
        return raw
    slug = slugify(raw)
    if not slug:
        slug = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    if entity_type == "Variety" and crop_label and crop_label.strip():
        crop_slug = slugify(crop_label)
        if crop_slug and slug != crop_slug and not slug.startswith(f"{crop_slug}-"):
            return f"{prefix}:{crop_slug}-{slug}"
    return f"{prefix}:{slug}"


def _canonical_ref(
    ref: dict[str, Any], crop_label: str | None = None
) -> dict[str, str]:
    etype = str(ref["type"])
    raw_id = str(ref["id"]).strip()
    label = str(ref.get("label") or raw_id).strip()
    if ":" in raw_id and raw_id.split(":", 1)[0] == etype.lower():
        cid = raw_id
    else:
        cid = canonical_entity_id(etype, label, crop_label=crop_label)
    return {"type": etype, "id": cid, "label": label}


def _compute_claim_id(semantic: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(semantic, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _detect_seasons(text: str) -> list[str]:
    low = text.casefold()
    found = [s for s in SEASON_WORDS if s.casefold() in low]
    return found


def _page_raw_text(page: dict[str, Any]) -> str:
    wikitext = page.get("wikitext")
    if isinstance(wikitext, str) and wikitext:
        return wikitext
    return str(page.get("text") or "")


def _build_evidence(
    page: dict[str, Any],
    span: str,
    start: int,
    end: int,
    extraction_method: str,
) -> dict[str, Any]:
    return base_worker.source_span_evidence(
        page,
        span,
        start,
        end,
        extraction_method=extraction_method,
        extractor_version=EXTRACTOR_VERSION,
    )


def _make_claim(
    *,
    claim_type: str,
    subject: dict[str, str],
    predicate: str,
    qualifiers: dict[str, Any],
    evidence_list: list[dict[str, Any]],
    extraction_method: str,
    obj: dict[str, str] | None = None,
    value: str | None = None,
) -> dict[str, Any]:
    semantic: dict[str, Any] = {
        "claim_type": claim_type,
        "subject": subject,
        "predicate": predicate,
        "qualifiers": qualifiers,
    }
    if claim_type == "relationship":
        semantic["object"] = obj
    else:
        semantic["value"] = value
    claim_id = _compute_claim_id(semantic)
    return {
        "claim_id": claim_id,
        **semantic,
        "extraction_method": extraction_method,
        "extractor_version": EXTRACTOR_VERSION,
        "evidence": evidence_list,
        "traceability_complete": all(
            e.get("location_type") in ("source_span", "page_title")
            for e in evidence_list
        ),
        "review": {"status": "pending"},
    }


def _parse_infobox_field(raw_text: str, field_name: str) -> tuple[str, int, int] | None:
    pattern = re.compile(
        rf"(\|\s*{re.escape(field_name)}\s*=\s*([^\|\}}\n]+))",
        re.IGNORECASE,
    )
    match = pattern.search(raw_text)
    if not match:
        return None
    full_span = match.group(1)
    value = match.group(2).strip()
    if not value:
        return None
    return value, match.start(1), match.end(1)


def _canonicalize_title_label(raw_label: str) -> str:
    label = raw_label.replace("_", " ").strip()
    label = re.sub(r"^Giống\s+lúa\s+", "", label, flags=re.IGNORECASE).strip()
    label = re.sub(r"^Giống\s+", "", label, flags=re.IGNORECASE).strip()
    return label or raw_label.replace("_", " ").strip()


def _resolve_page_subject(
    page: dict[str, Any], entity: dict[str, Any] | None
) -> tuple[str | None, dict[str, str]]:
    title = str(page.get("title") or page.get("page_title") or "").strip()
    kind = str(page.get("kind") or ("variety" if entity and entity.get("kind") == "variety" else "species")).lower()
    crop_name = str(
        (entity or {}).get("crop")
        or page.get("crop")
        or (title.split("_", 1)[0] if "_" in title and kind == "variety" else title)
    ).replace("_", " ").strip()

    if kind == "species":
        label = str((entity or {}).get("entity") or title).replace("_", " ").strip()
        return label, {
            "type": "Crop",
            "id": canonical_entity_id("Crop", label),
            "label": label,
        }

    raw_var = str((entity or {}).get("entity") or title).replace("_", " ").strip()
    if crop_name and hasattr(base_worker, "short_variety_name"):
        short = base_worker.short_variety_name(raw_var, crop_name)
    else:
        short = _canonicalize_title_label(raw_var)
    return crop_name or None, {
        "type": "Variety",
        "id": canonical_entity_id("Variety", short, crop_label=crop_name),
        "label": short,
    }


def _extract_v1_claims_for_page(
    page: dict[str, Any], entity: dict[str, Any] | None
) -> list[dict[str, Any]]:
    raw_text = _page_raw_text(page)
    if not raw_text:
        return []
    crop_name, subject = _resolve_page_subject(page, entity)
    claims: list[dict[str, Any]] = []

    # 1. Decimal-safe sentence iteration (reuses 2.3.2 slicer)
    for start, end in worker_2_3_2.sentence_slices(raw_text):
        sentence = raw_text[start:end]
        if not sentence.strip() or len(sentence) > 650:
            continue
        seasons = _detect_seasons(sentence)
        base_qualifiers = {"season": seasons} if seasons else {}

        # GROWN_IN (Region entities) when explicit regional cue present
        if REGION_CUE_RE.search(sentence):
            for region_name in REGION_LEXICON:
                m_reg = re.search(rf"\b{re.escape(region_name)}\b", sentence, re.IGNORECASE)
                if m_reg:
                    # Prefer explicit sentence slice for trace
                    claims.append(
                        _make_claim(
                            claim_type="relationship",
                            subject=subject,
                            predicate="GROWN_IN",
                            qualifiers=dict(base_qualifiers),
                            evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                            extraction_method="rules",
                            obj={
                                "type": "Region",
                                "id": canonical_entity_id("Region", region_name),
                                "label": region_name,
                            },
                        )
                    )

        # REQUIRES_TREATMENT (targeting Pest with treatment qualifier)
        m_treat = TREATMENT_CUE_RE.search(sentence)
        if m_treat:
            treatment_phrase = " ".join(m_treat.group(0).split())[:140]
            for pest_name in PEST_LEXICON:
                if re.search(rf"\b{re.escape(pest_name)}\b", sentence, re.IGNORECASE):
                    pest_label = pest_name[:1].upper() + pest_name[1:]
                    quals = dict(base_qualifiers)
                    quals["treatment"] = treatment_phrase
                    claims.append(
                        _make_claim(
                            claim_type="relationship",
                            subject=subject,
                            predicate="REQUIRES_TREATMENT",
                            qualifiers=quals,
                            evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                            extraction_method="rules",
                            obj={
                                "type": "Pest",
                                "id": canonical_entity_id("Pest", pest_label),
                                "label": pest_label,
                            },
                        )
                    )

        # EVOLVED_FROM (selection/mutation lineage)
        m_evo = EVOLVED_CUE_RE.search(sentence)
        if m_evo:
            ancestor = _canonicalize_title_label(m_evo.group("ancestor"))
            if 2 <= len(ancestor) <= 60 and not re.search(r"\b(viện|trung tâm|bộ|tỉnh)\b", ancestor, re.IGNORECASE):
                anc_type = "Crop" if subject["type"] == "Crop" else "Variety"
                claims.append(
                    _make_claim(
                        claim_type="relationship",
                        subject=subject,
                        predicate="EVOLVED_FROM",
                        qualifiers={},
                        evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                        extraction_method="rules",
                        obj={
                            "type": anc_type,
                            "id": canonical_entity_id(anc_type, ancestor, crop_label=crop_name if anc_type == "Variety" else None),
                            "label": ancestor,
                        },
                    )
                )

        # Categorical properties: grain_quality, salt_tolerance, drought_tolerance
        if subject["type"] == "Variety":
            m_gq = GRAIN_QUALITY_RE.search(sentence)
            if m_gq:
                val = " ".join(m_gq.group(0).split())[:120]
                claims.append(
                    _make_claim(
                        claim_type="property",
                        subject=subject,
                        predicate="grain_quality",
                        qualifiers=dict(base_qualifiers),
                        evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                        extraction_method="rules",
                        value=val,
                    )
                )
            m_st = SALT_TOLERANCE_RE.search(sentence)
            if m_st:
                val = " ".join(m_st.group(0).split())[:120]
                claims.append(
                    _make_claim(
                        claim_type="property",
                        subject=subject,
                        predicate="salt_tolerance",
                        qualifiers=dict(base_qualifiers),
                        evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                        extraction_method="rules",
                        value=val,
                    )
                )
            m_dt = DROUGHT_TOLERANCE_RE.search(sentence)
            if m_dt:
                val = " ".join(m_dt.group(0).split())[:120]
                claims.append(
                    _make_claim(
                        claim_type="property",
                        subject=subject,
                        predicate="drought_tolerance",
                        qualifiers=dict(base_qualifiers),
                        evidence_list=[_build_evidence(page, sentence, start, end, "rules")],
                        extraction_method="rules",
                        value=val,
                    )
                )

    # Infobox |XuatXu=... -> GROWN_IN (strict exact coordinate slice)
    xuat_xu = _parse_infobox_field(raw_text, "XuatXu")
    if xuat_xu:
        xu_val, s_off, e_off = xuat_xu
        span = raw_text[s_off:e_off]
        for part in re.split(r"[,;/]+", xu_val):
            candidate_region = part.strip()
            for region_name in REGION_LEXICON:
                if region_name.casefold() in candidate_region.casefold():
                    claims.append(
                        _make_claim(
                            claim_type="relationship",
                            subject=subject,
                            predicate="GROWN_IN",
                            qualifiers={},
                            evidence_list=[_build_evidence(page, span, s_off, e_off, "rules")],
                            extraction_method="rules",
                            obj={
                                "type": "Region",
                                "id": canonical_entity_id("Region", region_name),
                                "label": region_name,
                            },
                        )
                    )

    # Infobox |LoaiGiong=... -> BELONGS_TO when naming a distinct substantive subgroup
    loai_giong = _parse_infobox_field(raw_text, "LoaiGiong")
    if loai_giong and subject["type"] == "Variety":
        lg_val, s_off, e_off = loai_giong
        span = raw_text[s_off:e_off]
        lg_slug = slugify(lg_val)
        if (
            crop_name
            and lg_slug
            and len(lg_slug) >= 4
            and lg_slug != slugify(crop_name)
            and lg_slug not in {"giong", "lai-tao", "tu-thu", "tu-nhien", "cay-an-qua", "cay-cong-nghiep", "cay-luong-thuc"}
        ):
            claims.append(
                _make_claim(
                    claim_type="relationship",
                    subject=subject,
                    predicate="BELONGS_TO",
                    qualifiers={},
                    evidence_list=[_build_evidence(page, span, s_off, e_off, "rules")],
                    extraction_method="rules",
                    obj={
                        "type": "Crop",
                        "id": canonical_entity_id("Crop", lg_val),
                        "label": lg_val,
                    },
                )
            )

    return claims


def _extract_ai_claims_for_pages(
    pages: list[dict[str, Any]],
    api_key: str,
    model: str = "gemini-2.5-flash",
) -> list[dict[str, Any]]:
    """Optional AI augmentation strictly re-grounded against exact source spans."""
    if not api_key:
        return []
    try:
        from google import genai  # type: ignore
    except ImportError:
        return []

    client = genai.Client(api_key=api_key)
    out: list[dict[str, Any]] = []
    allowed_preds = ONTOLOGY_RELATIONSHIPS | ONTOLOGY_PROPERTIES
    for page in pages:
        raw_text = _page_raw_text(page)
        if not raw_text:
            continue
        crop_name, subject = _resolve_page_subject(page, None)
        excerpt = raw_text[:6000]
        prompt = (
            "Extract strictly verbatim Vietnamese agricultural claims as a JSON array. "
            "Allowed relationship predicates: HAS_VARIETY, CROSSBRED_FROM, EVOLVED_FROM, "
            "BELONGS_TO, RESISTANT_TO, SUSCEPTIBLE_TO, AFFECTED_BY, GROWN_IN, REQUIRES_TREATMENT. "
            "Allowed property predicates: growth_duration, plant_height, yield_amount, "
            "grain_quality, salt_tolerance, drought_tolerance. "
            "Each item MUST have: claim_type ('relationship'|'property'), predicate, "
            "object ({type,label}) OR value (str), supporting_span (EXACT substring from text), "
            "qualifiers ({}). Omit anything not verbatim in the text.\n\n"
            f"PAGE TITLE: {page.get('title')}\nSUBJECT: {json.dumps(subject, ensure_ascii=False)}\n"
            f"TEXT:\n{excerpt}"
        )
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config={"temperature": 0.0, "response_mime_type": "application/json"},
            )
            parsed = json.loads(resp.text or "[]")
        except Exception:
            continue
        if not isinstance(parsed, list):
            continue
        for item in parsed[:20]:
            if not isinstance(item, dict):
                continue
            pred = item.get("predicate")
            ctype = item.get("claim_type")
            span = item.get("supporting_span")
            if pred not in allowed_preds or not isinstance(span, str) or len(span) < 6:
                continue
            pos = raw_text.find(span)
            if pos < 0:
                continue
            ev = _build_evidence(page, span, pos, pos + len(span), "ai")
            quals = item.get("qualifiers") if isinstance(item.get("qualifiers"), dict) else {}
            if ctype == "relationship" and pred in ONTOLOGY_RELATIONSHIPS:
                obj_raw = item.get("object")
                if not isinstance(obj_raw, dict):
                    continue
                otype = obj_raw.get("type")
                olabel = str(obj_raw.get("label") or "").strip()
                if otype in ONTOLOGY_ENTITY_CLASSES and olabel:
                    out.append(
                        _make_claim(
                            claim_type="relationship",
                            subject=subject,
                            predicate=pred,
                            qualifiers=quals,
                            evidence_list=[ev],
                            extraction_method="ai",
                            obj={
                                "type": otype,
                                "id": canonical_entity_id(
                                    otype,
                                    olabel,
                                    crop_label=crop_name if otype == "Variety" else None,
                                ),
                                "label": olabel,
                            },
                        )
                    )
            elif ctype == "property" and pred in ONTOLOGY_PROPERTIES:
                val = str(item.get("value") or "").strip()
                if val:
                    out.append(
                        _make_claim(
                            claim_type="property",
                            subject=subject,
                            predicate=pred,
                            qualifiers=quals,
                            evidence_list=[ev],
                            extraction_method="ai",
                            value=val,
                        )
                    )
    return out


def _upgrade_claim_to_v2(
    claim: dict[str, Any],
    crop_by_page_title: dict[str, str],
    default_method: str = "rules",
) -> dict[str, Any]:
    page_title = ""
    if claim.get("evidence"):
        page_title = str(claim["evidence"][0].get("page_title") or "")
    crop_label = crop_by_page_title.get(page_title)

    subj = _canonical_ref(claim["subject"], crop_label=crop_label)
    qualifiers = claim.get("qualifiers") or {}
    semantic: dict[str, Any] = {
        "claim_type": claim["claim_type"],
        "subject": subj,
        "predicate": claim["predicate"],
        "qualifiers": qualifiers,
    }
    if claim["claim_type"] == "relationship":
        obj_crop = subj.get("label") if subj["type"] == "Crop" and claim["predicate"] == "HAS_VARIETY" else crop_label
        semantic["object"] = _canonical_ref(claim["object"], crop_label=obj_crop)
    else:
        semantic["value"] = claim["value"]

    claim_id = _compute_claim_id(semantic)
    evidence_list = []
    for ev in claim["evidence"]:
        ev_copy = dict(ev)
        ev_copy["extractor_version"] = EXTRACTOR_VERSION
        evidence_list.append(ev_copy)
    method = str(
        claim.get("extraction_method")
        or (evidence_list[0].get("extraction_method") if evidence_list else default_method)
    )
    return {
        "claim_id": claim_id,
        **semantic,
        "extraction_method": method,
        "extractor_version": EXTRACTOR_VERSION,
        "evidence": evidence_list,
        "traceability_complete": bool(claim.get("traceability_complete")),
        "review": {"status": "pending"},
    }


def create_candidate_claims(
    entities: list[dict[str, Any]],
    pages: list[dict[str, Any]],
    *,
    extraction_method: str = "rules",
    extractor_version: str = EXTRACTOR_VERSION,
    schema_version: str = SCHEMA_VERSION,
    use_ai: bool = False,
    api_key: str = "",
    model: str = "gemini-2.5-flash",
) -> dict[str, Any]:
    if schema_version not in ("1.0", "2.0"):
        raise ValueError(f"Unsupported schema_version: {schema_version}")

    crop_by_page_title: dict[str, str] = {}
    entity_by_title: dict[str, dict[str, Any]] = {}
    for entity in entities:
        if isinstance(entity, dict):
            title_key = worker_2_4_0._normal(str(entity.get("page_title") or entity.get("entity") or ""))
            if title_key:
                entity_by_title[title_key] = entity
            if entity.get("page_title") and entity.get("crop"):
                crop_by_page_title[str(entity["page_title"])] = str(entity["crop"])
    for page in pages:
        if isinstance(page, dict) and page.get("title") and page.get("crop"):
            crop_by_page_title[str(page["title"])] = str(page["crop"])

    # Run frozen 2.3.1 + 2.4.0 parentage baseline
    doc_v1 = worker_2_4_0.create_candidate_claims(
        entities,
        pages,
        extraction_method="rules",
        extractor_version="2.4.0",
    )

    claims_v2 = [
        _upgrade_claim_to_v2(c, crop_by_page_title, default_method="rules")
        for c in doc_v1.get("claims", [])
        if c.get("predicate") in (ONTOLOGY_RELATIONSHIPS | ONTOLOGY_PROPERTIES)
    ]

    # Add Ontology v1 rules
    v1_added: list[dict[str, Any]] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        key = worker_2_4_0._normal(str(page.get("title") or page.get("page_title") or ""))
        entity = entity_by_title.get(key)
        v1_added.extend(_extract_v1_claims_for_page(page, entity))

    ai_added: list[dict[str, Any]] = []
    effective_method = extraction_method
    if use_ai and api_key:
        ai_added = _extract_ai_claims_for_pages(pages, api_key=api_key, model=model)
        if ai_added and effective_method == "rules":
            effective_method = "hybrid"

    merged_by_id: dict[str, dict[str, Any]] = {}
    for claim in claims_v2 + v1_added + ai_added:
        cid = claim["claim_id"]
        existing = merged_by_id.get(cid)
        if existing is None:
            merged_by_id[cid] = claim
            continue
        seen_ev = {item["evidence_id"] for item in existing["evidence"]}
        for ev in claim["evidence"]:
            if ev["evidence_id"] not in seen_ev:
                existing["evidence"].append(ev)
                seen_ev.add(ev["evidence_id"])
        if existing["extraction_method"] != claim["extraction_method"]:
            existing["extraction_method"] = "hybrid"

    ordered = sorted(merged_by_id.values(), key=lambda c: c["claim_id"])
    by_predicate: dict[str, int] = {}
    for claim in ordered:
        pred = str(claim["predicate"])
        by_predicate[pred] = by_predicate.get(pred, 0) + 1

    metadata = dict(doc_v1.get("metadata") or {})
    metadata["extractor_version"] = EXTRACTOR_VERSION
    metadata["extraction_method"] = effective_method
    metadata["review_state"] = "pending"
    if schema_version == "2.0":
        metadata["ontology_version"] = ONTOLOGY_VERSION

    summary = dict(doc_v1.get("summary") or {})
    summary["claim_count"] = len(ordered)
    summary["traceability_complete_count"] = sum(
        1 for c in ordered if c.get("traceability_complete")
    )
    summary["claims_by_predicate"] = by_predicate

    out: dict[str, Any] = {
        "schema_version": schema_version,
        "metadata": metadata,
        "summary": summary,
        "claims": ordered,
    }
    if schema_version == "2.0":
        out["ontology_version"] = ONTOLOGY_VERSION
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="WikiKG unified Ontology v1 extractor worker (2.5.0)"
    )
    parser.add_argument("--raw-input", required=True, help="Input raw_data.json path")
    parser.add_argument("--claims-output", required=True, help="Output candidate_claims.json path")
    parser.add_argument("--use-ai", action="store_true", help="Enable strictly grounded Gemini augmentation")
    parser.add_argument("--model", default="gemini-2.5-flash")
    parser.add_argument("--schema-version", default="2.0", choices=["1.0", "2.0"])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    raw = json.loads(Path(args.raw_input).read_text(encoding="utf-8"))
    pages = raw.get("pages") or []
    entities = []
    for p in pages:
        entities.append(base_worker.heuristic_entity(p))
    api_key = os.environ.get("GEMINI_API_KEY", "") if args.use_ai else ""
    doc = create_candidate_claims(
        entities,
        pages,
        extraction_method="hybrid" if (args.use_ai and api_key) else "rules",
        schema_version=args.schema_version,
        use_ai=bool(args.use_ai and api_key),
        api_key=api_key,
        model=args.model,
    )
    out_path = Path(args.claims_output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"claims": len(doc["claims"]), "version": EXTRACTOR_VERSION}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
