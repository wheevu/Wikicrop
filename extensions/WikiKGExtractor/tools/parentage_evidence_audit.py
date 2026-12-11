"""Read-only evidence audit for a parentage review sheet.

Checks each claim against the exact source package the sheet names: page
revision, content hash, recorded offsets, span text, span hash, cue, subject
and object placement. It never records or changes a review decision.

    python3 -B tools/parentage_evidence_audit.py \
        --review-sheet ~/Study/Thesis/generated/week11-parentage-review-2026-11-16/parentage-review.json

Exit codes: 0 every check passed, 1 input or load error, 3 at least one check failed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "bin" / "kg_worker_2_4_0.py"


def load_worker():
    spec = importlib.util.spec_from_file_location("_parentage_audit_worker", WORKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def find_page(package: dict, page_id: int):
    for page in package.get("pages", []):
        if page.get("page_id") == page_id:
            return page
    return None


def audit_claim(claim: dict, package: dict, worker) -> list[dict]:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    page = find_page(package, claim.get("page_id"))
    add("page_in_package", page is not None, f"page_id={claim.get('page_id')}")
    if page is None:
        return checks

    add(
        "revision_matches",
        page.get("revision_id") == claim.get("revision_id"),
        f"package={page.get('revision_id')} sheet={claim.get('revision_id')}",
    )
    text = str(page.get("text") or page.get("wikitext") or "")
    add(
        "page_content_hash",
        sha256(text.encode("utf-8")) == page.get("content_hash"),
        f"package={page.get('content_hash', '')[:12]}",
    )
    add(
        "claim_content_hash",
        page.get("content_hash") == claim.get("content_hash"),
        f"sheet={str(claim.get('content_hash', ''))[:12]}",
    )

    start, end = claim.get("source_offset_start"), claim.get("source_offset_end")
    bounded = isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text)
    add("offsets_in_bounds", bounded, f"{start}-{end} of {len(text)}")
    if not bounded:
        return checks

    span = text[start:end]
    add("span_matches_recorded", span == claim.get("supporting_span"))
    add("span_hash", sha256(span.encode("utf-8")) == claim.get("span_hash"))
    add(
        "span_starts_sentence",
        start == 0 or text[start - 1] in ".!?\n",
        repr(text[max(0, start - 1):start]),
    )
    add("span_ends_sentence", span.rstrip().endswith((".", "!", "?")), repr(span[-1:]))

    cue = None
    for pattern in worker.CROSS_CUE_PATTERNS:
        cue = pattern.search(span)
        if cue:
            break
    add("explicit_cross_cue", cue is not None, cue.group(0) if cue else "no cue in span")

    subject = str(claim.get("subject") or "")
    obj = str(claim.get("object") or "")
    span_norm = norm(span)
    add("subject_in_span", bool(subject) and norm(subject) in span_norm, subject)
    add("object_in_span", bool(obj) and norm(obj) in span_norm, obj)
    add("subject_is_not_object", bool(subject) and norm(subject) != norm(obj))
    if cue is not None:
        cue_at = span_norm.find(norm(cue.group(0)))
        subject_at = span_norm.find(norm(subject))
        object_at = span_norm.find(norm(obj), cue_at + 1)
        add(
            "subject_before_cue",
            subject_at >= 0 and cue_at >= 0 and subject_at < cue_at,
            f"subject_at={subject_at} cue_at={cue_at}",
        )
        add("object_after_cue", object_at >= 0, f"object_at={object_at}")
        tail = worker.TAIL_CUES.search(span)
        tail_at = tail.start() if tail else -1
        add(
            "object_before_tail_cue",
            tail_at < 0 or (object_at >= 0 and object_at < tail_at),
            f"object_at={object_at} tail_at={tail_at}",
        )
    add("extractor_version_2_4_0", claim.get("extractor_version") == "2.4.0")
    return checks


def render_markdown(sheet: dict, package_path: Path, package_hash_ok: bool, results: list[dict]) -> str:
    lines = [
        "# Parentage evidence audit",
        "",
        f"Review sheet: `{sheet.get('review_state', 'unknown')}` state, no decision read or written.",
        f"Source package: `{package_path}`",
        f"Source package hash matches the sheet: {'yes' if package_hash_ok else 'NO'}",
        "",
        "This audit is mechanical evidence for a human decision.",
        "It does not approve a claim, assert agricultural truth, or fill a decision field.",
        "",
        "## Checks",
        "",
        "| # | Subject | Object | Failed checks | Result |",
        "| --- | --- | --- | --- | --- |",
    ]
    for index, item in enumerate(results, start=1):
        claim = item["claim"]
        failed = [c["check"] for c in item["checks"] if not c["ok"]]
        lines.append(
            f"| {index} | {claim.get('subject')} | {claim.get('object')} | "
            f"{', '.join(failed) if failed else 'none'} | {'pass' if item['ok'] else 'FAIL'} |"
        )
    lines.append("")
    lines.append("## Claims for review")
    lines.append("")
    for index, item in enumerate(results, start=1):
        claim = item["claim"]
        lines += [
            f"### {index}. {claim.get('subject')} -> {claim.get('object')}",
            "",
            f"- Page: `{claim.get('page_title')}` revision {claim.get('revision_id')}",
            f"- Offsets: {claim.get('source_offset_start')}-{claim.get('source_offset_end')}",
            f"- Span SHA-256: `{claim.get('span_hash')}`",
            f"- Exact sentence: \"{claim.get('supporting_span')}\"",
            "- Decision: blank, reason: blank, reviewer: blank, decided_at: blank",
            "",
        ]
    failed_total = sum(1 for item in results if not item["ok"])
    lines += [
        "## Result",
        "",
        f"{len(results) - failed_total} of {len(results)} claims pass every check.",
        f"Source package hash: {'match' if package_hash_ok else 'MISMATCH'}.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--review-sheet", required=True)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    try:
        sheet_path = Path(args.review_sheet).expanduser().resolve()
        sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
        package_path = Path(sheet["source_package"]).expanduser().resolve()
        raw = package_path.read_bytes()
        package = json.loads(raw)
    except (OSError, KeyError, ValueError) as error:
        print(f"audit input error: {error}", file=sys.stderr)
        return 1

    package_hash_ok = sha256(raw) == sheet.get("source_sha256")
    worker = load_worker()
    results = []
    for claim in sheet.get("claims", []):
        checks = audit_claim(claim, package, worker)
        results.append({"claim": claim, "checks": checks, "ok": all(c["ok"] for c in checks)})

    if args.json:
        print(json.dumps(
            {
                "review_sheet": str(sheet_path),
                "source_package": str(package_path),
                "package_hash_ok": package_hash_ok,
                "claims": results,
                "ok": package_hash_ok and all(item["ok"] for item in results),
            },
            ensure_ascii=False,
            indent=2,
        ))
    else:
        print(render_markdown(sheet, package_path, package_hash_ok, results))

    if not package_hash_ok or any(not item["ok"] for item in results):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
