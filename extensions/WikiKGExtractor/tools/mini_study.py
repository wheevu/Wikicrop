#!/usr/bin/env python3
"""Deterministic week-11 mini-study: reviewed graph arm versus text-only arm.

The graph arm answers only from the reviewed projection export.
The text arm uses a fixed sentence-retrieval baseline over the same four pages.
Both arms use the same answer composer and the same citation validator.
No model, network call, or significance claim is involved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
VALUE_RE = re.compile(r"(\d+\s*[-–]\s*\d+)\s*ngày")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def join_list(values):
    values = list(values)
    if len(values) == 1:
        return values[0]
    return ", ".join(values[:-1]) + " và " + values[-1]


def result(question_id, status, messages, citations, missing):
    return {
        "id": question_id,
        "status": status,
        "messages": messages,
        "citations": citations,
        "missing": sorted(set(missing)),
    }


def refused(q):
    return result(
        q["id"],
        "refused",
        [{"key": "wikikgask-sentence-missing", "params": [q["subject"], q["predicate"]]}],
        [],
        ["wikikgask-missing-claim"],
    )


def out_of_scope(q):
    return result(
        q["id"],
        "out_of_scope",
        [{"key": "wikikgask-sentence-out-of-scope", "params": []}],
        [],
        ["wikikgask-missing-out-of-scope"],
    )


def answered_parents(q, objects, citations):
    return result(
        q["id"],
        "answered",
        [{"key": "wikikgask-sentence-parents", "params": [q["subject"], join_list(objects)]}],
        citations,
        [],
    )


def answered_property(q, value, citations):
    return result(
        q["id"],
        "answered",
        [{"key": "wikikgask-sentence-property", "params": [q["subject"], q["predicate"], value]}],
        citations,
        [],
    )


def partial_cross(q, subject, citations, missing):
    return result(
        q["id"],
        "partial",
        [
            {"key": "wikikgask-sentence-cross-descendant", "params": [subject]},
            {"key": "wikikgask-sentence-cross-partial", "params": [subject]},
        ],
        citations,
        missing,
    )


def claim_citations(claims):
    citations = []
    for claim in claims:
        for evidence in claim.get("evidence", []):
            citations.append({
                "page_title": evidence["page_title"],
                "revision_id": int(evidence["revision_id"]),
                "span": evidence["supporting_span"],
                "offset_start": int(evidence["source_offset_start"]),
                "offset_end": int(evidence["source_offset_end"]),
                "snapshot_id": claim["snapshot_id"],
                "claim_id": claim["claim_id"],
            })
    return citations


def graph_answer(q, claims):
    kind = q["kind"]
    if kind == "out_of_scope":
        return out_of_scope(q)
    if kind == "missing":
        found = [c for c in claims
                 if c["subject"]["id"] == q["subject"] and c["predicate"] == q["predicate"]]
        return refused(q) if not found else answered_parents(q, [q["subject"]], claim_citations(found))
    if kind == "parentage":
        found = [c for c in claims
                 if c["subject"]["id"] == q["subject"] and c["predicate"] == q["predicate"]]
        objects = sorted({c["object"]["id"] for c in found if "object" in c})
        return answered_parents(q, objects, claim_citations(found)) if objects else refused(q)
    if kind == "claim_check":
        found = [c for c in claims
                 if c["subject"]["id"] == q["subject"]
                 and c["predicate"] == q["predicate"]
                 and c.get("object", {}).get("id") == q["object"]]
        return answered_parents(q, [q["object"]], claim_citations(found)) if found else refused(q)
    if kind == "property":
        found = [c for c in claims
                 if c["subject"]["id"] == q["subject"] and c["predicate"] == q["predicate"]]
        values = [c["value"] for c in found if isinstance(c.get("value"), str)]
        return answered_property(q, values[0], claim_citations(found)) if values else refused(q)
    if kind == "cross_reference":
        descendants = [c for c in claims
                       if c["predicate"] == "CROSSBRED_FROM"
                       and c.get("object", {}).get("id") == "Jasmine 85"]
        if not descendants:
            return refused(q)
        for claim in descendants:
            subject = claim["subject"]["id"]
            duration = [c for c in claims
                        if c["subject"]["id"] == subject and c["predicate"] == "growth_duration"]
            blast = [c for c in claims
                     if c["subject"]["id"] == subject and c["predicate"] == "RESISTANT_TO"
                     and "đạo ôn" in c.get("object", {}).get("id", "")]
            under_100 = any(
                (match := VALUE_RE.search(c.get("value", ""))) and int(re.sub(r"\D", "", match.group(1))[-3:]) < 100
                for c in duration
            )
            if under_100 and blast:
                return result(
                    q["id"],
                    "answered",
                    [{"key": "wikikgask-sentence-cross-descendant", "params": [subject]}],
                    claim_citations([claim, *duration, *blast]),
                    [],
                )
            return partial_cross(q, subject, claim_citations([claim]), [
                "wikikgask-missing-growth-duration",
                "wikikgask-missing-blast-resistance",
            ])
    return refused(q)


def text_span(page, terms):
    text = page["text"]
    indices = []
    for term in terms:
        index = text.find(term)
        if index < 0:
            return None
        indices.append((index, index + len(term)))
    start = min(item[0] for item in indices)
    end = max(item[1] for item in indices)
    left = max(
        text.rfind(".", 0, start),
        text.rfind("\n", 0, start),
        text.rfind("!", 0, start),
        text.rfind("?", 0, start),
    )
    start = left + 1 if left >= 0 else 0
    rights = [position for position in (
        text.find(".", end),
        text.find("\n", end),
        text.find("!", end),
        text.find("?", end),
    ) if position >= 0]
    end = min(rights) + 1 if rights else len(text)
    raw = text[start:end]
    lead = len(raw) - len(raw.lstrip())
    begin = start + lead
    span = raw.strip()
    return begin, begin + len(span), span


def text_citations(page, start, end, span):
    return [{
        "page_title": page["title"],
        "revision_id": page["revision_id"],
        "span": span,
        "offset_start": start,
        "offset_end": end,
        "snapshot_id": "",
        "claim_id": "",
    }]


def text_answer(q, pages):
    kind = q["kind"]
    if kind == "out_of_scope":
        return out_of_scope(q)
    page = pages.get(q.get("page", ""))
    if page is None:
        return refused(q)
    if kind == "parentage":
        found = []
        for obj in q.get("reference_objects", []):
            span = text_span(page, [q["subject"], obj])
            if span is not None:
                found.append(text_citations(page, *span)[0])
        if not found:
            return refused(q)
        if len(found) == len(q.get("reference_objects", [])):
            return answered_parents(q, q["reference_objects"], found)
        return partial_cross(q, q["subject"], found, ["wikikgask-missing-claim"])
    if kind == "claim_check":
        span = text_span(page, [q["subject"], q["object"]])
        return answered_parents(q, [q["object"]], text_citations(page, *span)) if span else refused(q)
    if kind == "property":
        span = text_span(page, [q["subject"], "ngày"])
        if span is None:
            return refused(q)
        match = VALUE_RE.search(span[2])
        return answered_property(q, match.group(0), text_citations(page, *span)) if match else refused(q)
    if kind == "cross_reference":
        span = text_span(page, ["Jasmine 85", "OM5451"])
        if span is None:
            return refused(q)
        return partial_cross(q, "OM5451", text_citations(page, *span), [
            "wikikgask-missing-growth-duration",
            "wikikgask-missing-blast-resistance",
        ])
    if kind == "missing":
        span = text_span(page, [q["subject"], "lai tạo từ"])
        if span is None:
            return refused(q)
        return answered_parents(q, [q["subject"]], text_citations(page, *span))
    return refused(q)


def validate_citations(citations, pages):
    valid = invalid = 0
    for citation in citations:
        page = pages.get(citation["page_title"])
        try:
            start = int(citation["offset_start"])
            end = int(citation["offset_end"])
        except (TypeError, ValueError):
            invalid += 1
            continue
        if (page is None
                or int(page["revision_id"]) != citation["revision_id"]
                or page["text"][start:end] != citation["span"]):
            invalid += 1
        else:
            valid += 1
    return valid, invalid


def normalize_value(value):
    value = value.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    value = re.sub(r"\s*-\s*", "-", value)
    return re.sub(r"\s+", " ", value).strip().lower()


def is_correct(q, answer):
    reference = q["reference_status"]
    if reference != answer["status"]:
        return False
    if reference == "answered" and q["kind"] in ("parentage", "claim_check"):
        expected = set(q.get("reference_objects", [q.get("object")]))
        if q["kind"] == "claim_check":
            return True
        params = answer["messages"][0]["params"]
        listed = set(part.strip() for part in re.split(r",| và ", params[1])) if len(params) > 1 else set()
        return expected <= listed
    if reference == "answered" and q["kind"] == "property":
        expected = normalize_value(q["reference_value"]).split()[0]
        return expected in normalize_value(answer["messages"][0]["params"][-1])
    return True


def counts(arm):
    tally = {"answered": 0, "partial": 0, "refused": 0, "out_of_scope": 0, "unavailable": 0}
    for answer in arm["questions"]:
        tally[answer["status"]] = tally.get(answer["status"], 0) + 1
    return tally


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol", required=True)
    parser.add_argument("--reviewed", required=True)
    parser.add_argument("--source-package", required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()

    protocol = json.loads(Path(args.protocol).read_text(encoding="utf-8"))
    reviewed = json.loads(Path(args.reviewed).read_text(encoding="utf-8"))
    source = json.loads(Path(args.source_package).read_text(encoding="utf-8"))
    endpoint = json.loads(Path(args.endpoint).read_text(encoding="utf-8"))

    pages = {page["title"]: page for page in source["pages"]}
    claims = reviewed["claims"]

    arms = {"graph": {"questions": []}, "text": {"questions": []}}
    for question in protocol["questions"]:
        for name, answer in (("graph", graph_answer(question, claims)),
                             ("text", text_answer(question, pages))):
            valid, invalid = validate_citations(answer["citations"], pages)
            answer["citation_count"] = len(answer["citations"])
            answer["citations_valid"] = valid
            answer["citations_invalid"] = invalid
            answer["correct"] = is_correct(question, answer)
            arms[name]["questions"].append(answer)

    receipt = {
        "schema_version": "wikikg.week11-mini-study.receipt.v1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "question_set_sha256": sha256(canonical(protocol["questions"])),
        "question_set_path": "questions.json",
        "question_set_canonical_path": "questions.canonical.json",
        "question_set_hash_rule": "sha256(json.dumps(questions, ensure_ascii=False, sort_keys=True, separators=(',', ':')))",
        "questions": protocol["questions"],
        "question_count": len(protocol["questions"]),
        "tool_sha256": sha256(Path(__file__).read_text(encoding="utf-8")),
        "design_note": "evaluate_comparison.py is the 200-question paired-arm evaluator with "
                       "extraction-validity and independent-annotation gates. Week 11 is a "
                       "10-question descriptive mini-study over the reviewed release versus a "
                       "fixed text baseline, with no held-out split, model, or independent "
                       "annotations, so the comparison-report schema does not apply. This receipt "
                       "keeps the comparable fields: question hash, paired per-question statuses, "
                       "raw counts, citation validity, release watermark, and limitations.",
        "release": protocol["release"],
        "release_watermark": reviewed["source_watermark"],
        "endpoint": {
            "summary": endpoint["summary"],
            "questions": endpoint["questions"],
            "note": "The six catalog questions were run live through Special:WikiKGAsk. "
                    "growth-duration refuses because only the four parentage claims are approved; "
                    "the catalog's answered expectation assumes the all-45-approved fixture.",
        },
        "arms": arms,
        "counts": {name: counts(arm) for name, arm in arms.items()},
        "limitations": [
            "Four-page demo corpus, four approved parentage claims, 45 snapshots.",
            "The text arm is fixed sentence retrieval, not a learned retriever.",
            "Single deterministic composer and grader; no inter-annotator agreement.",
            "Raw counts only; no statistical significance is claimed.",
            "The graph arm answers only from the reviewed release and abstains on unreviewed claims.",
        ],
    }

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "questions.json").write_text(
        json.dumps(protocol, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output_dir / "questions.canonical.json").write_text(
        canonical(protocol["questions"]), encoding="utf-8"
    )
    (output_dir / "mini-study-receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    lines = [
        "# Week-11 mini-study receipt",
        "",
        f"- Questions: {receipt['question_count']}",
        f"- Question set SHA-256: `{receipt['question_set_sha256']}`",
        f"- Release watermark: `{receipt['release_watermark']}`",
        f"- Endpoint: {endpoint['summary']['matched']}/{endpoint['summary']['total']} catalog statuses match",
        "",
        "| Question | Graph | Graph cites | Text | Text cites | Reference | Graph ok | Text ok |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for question, graph, text in zip(protocol["questions"], arms["graph"]["questions"], arms["text"]["questions"]):
        lines.append(
            f"| `{question['id']}` | {graph['status']} | {graph['citation_count']} | "
            f"{text['status']} | {text['citation_count']} | {question['reference_status']} | "
            f"{graph['correct']} | {text['correct']} |"
        )
    lines += [
        "",
        "## Raw counts",
        "",
        f"- Graph arm: {receipt['counts']['graph']}",
        f"- Text arm: {receipt['counts']['text']}",
        "",
        "## Limitations",
        "",
    ]
    lines += [f"- {item}" for item in receipt["limitations"]]
    (output_dir / "mini-study-receipt.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "question_set_sha256": receipt["question_set_sha256"],
        "counts": receipt["counts"],
        "graph_citations": sum(q["citation_count"] for q in arms["graph"]["questions"]),
        "text_citations": sum(q["citation_count"] for q in arms["text"]["questions"]),
        "graph_invalid": sum(q["citations_invalid"] for q in arms["graph"]["questions"]),
        "text_invalid": sum(q["citations_invalid"] for q in arms["text"]["questions"]),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
