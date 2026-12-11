"""Generate a private, review-ready sheet for CROSSBRED_FROM claims.

This tool does not record decisions.
Every decision, reason, reviewer, and timestamp field starts blank.

Run from the extension directory:

    python3 -B tools/parentage_review_sheet.py \
        --source-package /path/to/source-package.json \
        --output /private/path/parentage-review.json
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKER_PATH = Path(__file__).resolve().parents[1] / "bin" / "kg_worker_2_4_0.py"
SCHEMA_VERSION = "wikikg.parentage-review.v1"


def load_worker():
    spec = importlib.util.spec_from_file_location("parentage_review_worker", WORKER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_page(raw: dict) -> dict:
    text = str(raw.get("wikitext") or raw.get("text") or "")
    return {
        "title": raw["title"],
        "kind": raw["kind"],
        "crop": raw["crop"],
        "text": raw.get("text") or text,
        "wikitext": text,
        "page_id": raw["page_id"],
        "revision_id": raw["revision_id"],
        "content_hash": raw["content_hash"],
    }


def build_sheet(source_package: Path) -> dict:
    source_package = source_package.expanduser().resolve()
    package = json.loads(source_package.read_text(encoding="utf-8"))
    pages = [build_page(page) for page in package["pages"]]

    module = load_worker()
    worker = module.worker
    entities = [worker.heuristic_entity(page) for page in pages]
    document = module.create_candidate_claims(
        entities,
        pages,
        extraction_method="rules",
        extractor_version=module.EXTRACTOR_VERSION,
    )

    rows = []
    for claim in document["claims"]:
        if claim["predicate"] != "CROSSBRED_FROM":
            continue
        for evidence in claim["evidence"]:
            rows.append({
                "claim_id": claim["claim_id"],
                "subject": claim["subject"]["id"],
                "predicate": claim["predicate"],
                "object": claim["object"]["id"],
                "page_title": evidence["page_title"],
                "page_id": evidence["page_id"],
                "revision_id": evidence["revision_id"],
                "content_hash": evidence["content_hash"],
                "supporting_span": evidence["supporting_span"],
                "source_offset_start": evidence["source_offset_start"],
                "source_offset_end": evidence["source_offset_end"],
                "span_hash": evidence["span_hash"],
                "extractor_version": evidence["extractor_version"],
                "decision": None,
                "reason": None,
                "reviewer": None,
                "decided_at": None,
            })

    rows.sort(key=lambda row: (
        row["page_title"], row["subject"], row["object"], row["source_offset_start"]
    ))

    return {
        "schema_version": SCHEMA_VERSION,
        "source_package": str(source_package),
        "source_sha256": hashlib.sha256(source_package.read_bytes()).hexdigest(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "review_state": "pending",
        "reviewer": None,
        "claims": rows,
        "instructions": (
            "Review every claim against the cited revision and exact span. "
            "Record approve or reject with a reason. This sheet is not an approval "
            "and does not establish agricultural truth."
        ),
    }


def write_sheet(sheet: dict, output: Path) -> Path:
    output = output.expanduser()
    if not output.is_absolute():
        raise SystemExit("--output must be an absolute path")
    resolved = output.resolve()
    repo = REPO_ROOT.resolve()
    if resolved == repo or repo in resolved.parents:
        raise SystemExit("--output must be outside the repository")

    parent = resolved.parent
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(parent, 0o700)

    payload = json.dumps(sheet, ensure_ascii=False, indent=2) + "\n"
    descriptor = os.open(
        resolved,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(payload)
        os.chmod(resolved, 0o600)
    except Exception:
        try:
            os.unlink(resolved)
        except OSError:
            pass
        raise
    return resolved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-package", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    source = Path(args.source_package).expanduser()
    sheet = build_sheet(source)
    output = write_sheet(sheet, Path(args.output))
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    print(json.dumps({
        "status": "pending",
        "claims": len(sheet["claims"]),
        "output": str(output),
        "source_sha256": sheet["source_sha256"],
        "sheet_sha256": digest,
        "decisions_recorded": sum(
            1 for claim in sheet["claims"] if claim["decision"] is not None
        ),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
