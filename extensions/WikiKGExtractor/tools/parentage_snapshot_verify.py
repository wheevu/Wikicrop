"""Verify explicit parentage on the four-page snapshot, read-only.

Run from the extension directory:

    python3 -B tools/parentage_snapshot_verify.py \
        --source-package /path/to/source-package.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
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


def run(module, pages: list[dict]):
    worker = getattr(module, "worker", module)
    entities = [worker.heuristic_entity(page) for page in pages]
    document = module.create_candidate_claims(
        entities,
        pages,
        extraction_method="rules",
        extractor_version=module.EXTRACTOR_VERSION,
    )
    claims = [
        claim for claim in document["claims"]
        if claim["predicate"] == "CROSSBRED_FROM"
    ]
    return document, claims


def rows(claims: list[dict]) -> list[dict]:
    result = []
    for claim in claims:
        for evidence in claim["evidence"]:
            result.append({
                "page_title": evidence["page_title"],
                "revision_id": evidence["revision_id"],
                "subject": claim["subject"]["id"],
                "object": claim["object"]["id"],
                "predicate": claim["predicate"],
                "supporting_span": evidence["supporting_span"],
                "source_offset_start": evidence["source_offset_start"],
                "source_offset_end": evidence["source_offset_end"],
                "extractor_version": evidence["extractor_version"],
                "span_hash": evidence["span_hash"],
            })
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-package", required=True)
    args = parser.parse_args()

    package = json.loads(Path(args.source_package).read_text(encoding="utf-8"))
    pages = [build_page(page) for page in package["pages"]]

    frozen = load("parentage_frozen", BIN / "kg_worker.py")
    extended = load("parentage_extended", BIN / "kg_worker_2_4_0.py")
    frozen_document, frozen_claims = run(frozen, pages)
    extended_document, extended_claims = run(extended, pages)

    parent_rows = rows(extended_claims)
    expected = {
        ("OM5451", "Jasmine 85"),
        ("OM5451", "OM2490"),
        ("OMCS2000", "OM1723"),
        ("OMCS2000", "MRC19399"),
    }
    actual = {(row["subject"], row["object"]) for row in parent_rows}
    result = {
        "source": args.source_package,
        "pages": len(pages),
        "frozen": {
            "claims": len(frozen_document["claims"]),
            "crossbred_from": len(frozen_claims),
        },
        "extended": {
            "claims": len(extended_document["claims"]),
            "crossbred_from": len(extended_claims),
        },
        "expected": [list(item) for item in sorted(expected)],
        "actual": [list(item) for item in sorted(actual)],
        "parents": parent_rows,
        "ok": actual == expected and not frozen_claims and len(extended_claims) == 4,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
