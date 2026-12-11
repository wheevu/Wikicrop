"""Opt-in deterministic parentage successor; the frozen pilot worker is untouched.

This module loads the frozen `kg_worker` and adds only `CROSSBRED_FROM`
relationship claims that are explicitly supported by a sentence naming the
page variety's parents.

The rule is deliberately narrow:

- only variety pages;
- the sentence must name the page's own variety;
- the sentence must contain an explicit cross cue;
- the exact source sentence is the evidence span;
- a bare list, token order, or a research institute never creates an edge.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path

EXTRACTOR_VERSION = "2.4.0"

_spec = importlib.util.spec_from_file_location(
    "_wikikg_worker_2_4_0_base", Path(__file__).with_name("kg_worker.py")
)
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)
_frozen_create_candidate_claims = worker.create_candidate_claims


def sentence_slices(text: str):
    """Yield exact sentence slices without treating a decimal point as an end."""
    start = 0
    for match in re.finditer(r"[\n.!?]", text):
        index = match.start()
        if (match.group() == "." and index > 0 and index + 1 < len(text)
                and text[index - 1].isdigit() and text[index + 1].isdigit()):
            continue
        yield start, index + 1
        start = index + 1
    if start < len(text):
        yield start, len(text)

# The most specific cue is checked first.
CROSS_CUE_PATTERNS = (
    re.compile(
        r"\bch[ọo]n\s+t[aạ]o\s+t[ừu]\s+t[ổo]\s+h[ợo]p\s+lai\s+(?P<clause>.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bt[ổo]\s+h[ợo]p\s+lai\s*[:\-–—]?\s*(?P<clause>.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blai\s+t[aạ]o\s+t[ừu]\s+(?P<clause>.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blai\s+t[ừu]\s+(?P<clause>.+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blai\s+gi[ữu]a\s+(?P<clause>.+)",
        re.IGNORECASE,
    ),
)

TAIL_CUES = re.compile(
    r"\s+(?:"
    r"c[óo]\s+(?:[đd][ặa]c\s+t[íi]nh|[đd][ặa]c\s+[đd]i[ểe]m)"
    r"|lai\s+c[ổo]\s+truy[ềe]n"
    r"|kh[ảo]\s+nghi[ệe]m"
    r"|[đd][ượu]c\s+c[ôo]ng\s+nh[ậa]n"
    r"|t[ạa]i"
    r"|do"
    r"|c[ủu]a"
    r"|n[ăa]m"
    r"|b[ởo]i"
    r")\b",
    re.IGNORECASE,
)

# A comma followed by explanatory prose is not a parent list. Cut it before
# the generic TAIL_CUES pass so "năng suất 6-8 tấn/ha" cannot become a parent.
PROSE_TAIL = re.compile(
    r",\s*(?:"
    r"n[ăa]ng\s+su[ấa]t"
    r"|c[ôo]ng\s+nh[ậa]n"
    r"|th[ờo]i\s+gian"
    r"|chi[ềe]u\s+cao"
    r"|kh[áa]ng"
    r"|nhi[ễe]m"
    r"|[đd][ượu]c"
    r"|c[óo]"
    r"|m[ộo]t"
    r")\b",
    re.IGNORECASE,
)

LEADING_COUNT = re.compile(
    r"^(?:\d+|m[ộo]t|hai|ba|b[ốo]n|n[ăa]m)\s+(?:gi[ốo]ng\s+(?:l[úu]a\s+)?)?",
    re.IGNORECASE,
)

STOPWORDS = {
    "lua",
    "giong lua",
    "giong",
    "to hop lai",
    "lai",
    "bo",
    "me",
    "khong ro",
    "chua ro",
}


def _normal(value: str) -> str:
    return worker.norm_key(value)


def _clean_clause(clause: str) -> str:
    """Cut the parent clause at the first trailing explanation."""
    clause = PROSE_TAIL.split(clause, maxsplit=1)[0]
    clause = TAIL_CUES.split(clause, maxsplit=1)[0]
    clause = LEADING_COUNT.sub("", clause)
    clause = re.sub(r"^gi[ốo]ng\s+(?:l[úu]a\s+)?", "", clause, flags=re.IGNORECASE)
    return clause.strip(" :-–—")


def _parent_names(clause: str, subject: str) -> list[str]:
    cleaned = _clean_clause(clause)
    names: list[str] = []
    seen: set[str] = set()
    for raw in re.split(r"\s*(?:v[àa]|,|/|;|&)\s*", cleaned):
        name = re.sub(r"\s+", " ", raw).strip(" :-–—().")
        name = re.sub(r"^(?:b[ốo]|m[ẹe])\s+(?:l[àa]\s+)?", "", name, flags=re.IGNORECASE)
        name = re.sub(r"^gi[ốo]ng\s+(?:l[úu]a\s+)?", "", name, flags=re.IGNORECASE)
        if re.match(r"^(?:m[ộo]t|nh[ữu]ng|c[áa]c|m[ộo]t\s+s[ốo])\s+", name, re.IGNORECASE):
            continue
        if not name or len(name) < 2 or len(name) > 80:
            continue
        key = _normal(name)
        if key in STOPWORDS or key == _normal(subject) or key in seen:
            continue
        seen.add(key)
        names.append(name)
    return names[:5]


def _subject_for(page: dict, entity: dict | None) -> tuple[str, str]:
    crop = str((entity or {}).get("crop") or page.get("crop") or "").strip()
    raw = str(
        (entity or {}).get("entity")
        or page.get("title")
        or page.get("page_title")
        or ""
    ).strip()
    subject = worker.short_variety_name(raw, crop) if crop else raw
    return crop, subject


def _evidence(page: dict, sentence: str, start: int, end: int) -> dict:
    return worker.source_span_evidence(
        page,
        sentence,
        start,
        end,
        extraction_method="rules",
        extractor_version=EXTRACTOR_VERSION,
    )


def _claim(subject: str, obj: str, page: dict, sentence: str, start: int, end: int) -> dict:
    semantic = {
        "claim_type": "relationship",
        "subject": {"type": "Variety", "id": subject},
        "predicate": "CROSSBRED_FROM",
        "qualifiers": {},
        "object": {"type": "Variety", "id": obj},
    }
    claim_id = hashlib.sha256(
        json.dumps(semantic, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "claim_id": claim_id,
        **semantic,
        "evidence": [_evidence(page, sentence, start, end)],
        "traceability_complete": True,
        "review": {"status": "pending"},
    }


def _parentage_claims(page: dict, entity: dict | None) -> list[dict]:
    if str(page.get("kind") or "").lower() != "variety":
        return []
    text = str(page.get("wikitext") or page.get("text") or "")
    if not text:
        return []
    crop, subject = _subject_for(page, entity)
    if not subject:
        return []

    subject_key = _normal(subject)
    title_key = _normal(str(page.get("title") or ""))
    claims: list[dict] = []

    for start, end in sentence_slices(text):
        sentence = text[start:end]
        if len(sentence) > 600:
            continue
        for pattern in CROSS_CUE_PATTERNS:
            match = pattern.search(sentence)
            if not match:
                continue
            pre_cue_raw = sentence[:match.start()]
            pre_cue = _normal(pre_cue_raw)
            if subject_key not in pre_cue and title_key not in pre_cue:
                continue
            contrast = False
            for marker in (" còn ", " nhưng ", "; "):
                if marker in pre_cue_raw.casefold():
                    tail = _normal(pre_cue_raw.casefold().rsplit(marker, 1)[-1])
                    if subject_key not in tail and title_key not in tail:
                        contrast = True
                        break
            if contrast:
                continue
            for name in _parent_names(match.group("clause"), subject):
                claims.append(_claim(subject, name, page, sentence, start, end))
            break
    return claims


def _merge(document: dict, claims: list[dict]) -> dict:
    by_id = {claim["claim_id"]: claim for claim in document.get("claims", [])}
    for claim in claims:
        existing = by_id.get(claim["claim_id"])
        if existing is None:
            by_id[claim["claim_id"]] = claim
            continue
        evidence_ids = {item["evidence_id"] for item in existing.get("evidence", [])}
        for item in claim["evidence"]:
            if item["evidence_id"] not in evidence_ids:
                existing["evidence"].append(item)
                evidence_ids.add(item["evidence_id"])

    ordered = sorted(by_id.values(), key=lambda item: item["claim_id"])
    by_predicate: dict[str, int] = {}
    for claim in ordered:
        predicate = str(claim["predicate"])
        by_predicate[predicate] = by_predicate.get(predicate, 0) + 1

    document["claims"] = ordered
    summary = document.setdefault("summary", {})
    summary["claim_count"] = len(ordered)
    summary["traceability_complete_count"] = sum(
        1 for claim in ordered if claim.get("traceability_complete")
    )
    summary["claims_by_predicate"] = by_predicate
    return document


def create_candidate_claims(
    entities: list[dict],
    pages: list[dict],
    *,
    extraction_method: str = "rules",
    extractor_version: str = EXTRACTOR_VERSION,
) -> dict:
    if extractor_version not in (None, "2.3.1", EXTRACTOR_VERSION):
        raise ValueError("kg_worker_2_4_0 accepts 2.3.1 input and emits 2.4.0")

    document = _frozen_create_candidate_claims(
        entities,
        pages,
        extraction_method=extraction_method,
        extractor_version=EXTRACTOR_VERSION,
    )

    entity_by_title = {
        _normal(str(entity.get("page_title") or entity.get("entity") or "")): entity
        for entity in entities
        if isinstance(entity, dict)
    }
    added: list[dict] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        key = _normal(str(page.get("title") or page.get("page_title") or ""))
        entity = entity_by_title.get(key)
        added.extend(_parentage_claims(page, entity))

    return _merge(document, added)


worker.create_candidate_claims = create_candidate_claims
worker.EXTRACTOR_VERSION = EXTRACTOR_VERSION


def main() -> int:
    return worker.main()


if __name__ == "__main__":
    raise SystemExit(main())
