"""Opt-in scalar extraction successor; never changes the frozen pilot worker.

Load a private instance of 2.3.1 to reuse its CLI, graph and evidence contracts.
Scalar handling and consumer-limit refusals change only in this instance.
Existing callers and hash-pinned evaluation continue to use kg_worker.py.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys
import unicodedata

EXTRACTOR_VERSION = "2.3.2"


class ScalarRefusal(ValueError):
    """Content-free failure: preserve the source instead of simplifying its meaning."""


def sentence_slices(text: str):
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


def sentence_bounds(text: str, position: int, max_chars: int = 500) -> tuple[int, int]:
    for start, end in sentence_slices(text):
        if start <= position < end:
            return start, min(end, start + max_chars)
    return 0, min(len(text), max_chars)


_spec = importlib.util.spec_from_file_location(
    "_wikikg_worker_2_3_2_base", Path(__file__).with_name("kg_worker.py"))
worker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(worker)
_frozen_extract = worker.extract_scalar_candidates
_frozen_candidates = worker.create_candidate_claims

# Do not accept a suffix of an integer, signed token or scientific notation.
# Three-digit fractional suffixes are checked separately for grouping ambiguity.
worker.SCALAR_MEASUREMENT_PATTERNS = {
    key: re.compile(r"(?<![\w.,+\-/])" + pattern.pattern.replace(r"\d{1,3}", r"\d+"), pattern.flags)
    for key, pattern in worker.SCALAR_MEASUREMENT_PATTERNS.items()
}
UNSUPPORTED_SCOPE = re.compile(
    r"\b(?:khong|chua|duoi|tren|it nhat|nhieu nhat|toi da|toi thieu|"
    r"co the|khi|neu|hon|kem|khoang|xap xi)\b|[<>≤≥~]")


def scope_for_matching(text: str) -> str:
    """Fold only a validation copy; never use its positions as source offsets."""
    decomposed = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def validate_scalar_sentence(text: str):
    # Only inspect sentences containing a supported scalar label and measurement.
    if not any(re.search(pattern, text, re.IGNORECASE) for key, pattern in worker.HEURISTIC_FIELDS.items()
               if key in worker.SCALAR_MEASUREMENT_PATTERNS):
        return
    # Check malformed complete tokens even when the measurement regex rejects
    # their suffix. Whitespace must not turn a fraction or sign into a value.
    if re.search(r"(?<!\w)\d+(?:[.,]\d+)?\s*[eE]\s*[+−-]?\s*\d", text):
        raise ScalarRefusal("unsupported_numeric_token")
    if re.search(r"\d+(?:[.,]\d+)?(?:\s+[/⁄]\s*|\s*[/⁄]\s+)\d", text):
        raise ScalarRefusal("unsupported_numeric_token")
    measurements = [match for pattern in worker.SCALAR_MEASUREMENT_PATTERNS.values()
                    for match in pattern.finditer(text)]
    if not measurements:
        return
    scope = re.sub(r"\btren\s+hec\s*ta\b", "/ha", scope_for_matching(text))
    if UNSUPPORTED_SCOPE.search(scope):
        raise ScalarRefusal("unsupported_scalar_scope")
    if re.search(r"\bthoi gian sinh truong\b", scope) and re.search(r"\btrung binh\b", scope):
        raise ScalarRefusal("unsupported_scalar_scope")
    if re.search(r"\bdieu kien\b", scope) and not re.search(r"\btham canh\b", scope):
        raise ScalarRefusal("unsupported_scalar_scope")
    for match in measurements:
        if re.search(r"[+\-/−⁄]\s*$", text[:match.start()]):
            raise ScalarRefusal("unsupported_numeric_token")
        for token in [match.group("low"), match.group("high")]:
            if token and re.search(r"[.,]\d{3}$", token):
                raise ScalarRefusal("ambiguous_numeric_separator")
        if re.search(r"\d\s+$", text[:match.start()]):
            raise ScalarRefusal("ambiguous_numeric_separator")


def extract_scalar_candidates(page: dict) -> list[dict]:
    text = str(page.get("wikitext") or page.get("text") or "")
    candidates, seen, counts = [], set(), {}
    for start, end in sentence_slices(text):
        sentence = text[start:end]
        validate_scalar_sentence(sentence)
        if len(sentence) > 500 and any(re.search(pattern, sentence, re.IGNORECASE)
                                      for pattern in worker.HEURISTIC_FIELDS.values()):
            raise ScalarRefusal("scalar_context_limit")
        for candidate in _frozen_extract({"wikitext": sentence}):
            candidate["source_offset_start"] += start
            candidate["source_offset_end"] += start
            semantic = (candidate["predicate"], candidate["value"],
                        tuple(sorted(candidate["qualifiers"].items())))
            identity = (*semantic, candidate["source_offset_start"])
            if identity in seen:
                continue
            seen.add(identity)
            counts[semantic] = counts.get(semantic, 0) + 1
            if counts[semantic] > 20:
                raise ScalarRefusal("claim_evidence_limit")
            candidates.append(candidate)
            if len(candidates) > 50:
                raise ScalarRefusal("total_evidence_limit")
    order = {key: index for index, key in enumerate(worker.HEURISTIC_FIELDS)}
    return sorted(candidates, key=lambda c: (order[c["predicate"]], c["source_offset_start"]))


def create_candidate_claims(*args, **kwargs):
    document = _frozen_candidates(*args, **kwargs)
    claims = document["claims"]
    if len(claims) > 500:
        raise ScalarRefusal("claim_count_limit")
    if any(len(c["evidence"]) > 20 for c in claims):
        raise ScalarRefusal("claim_evidence_limit")
    if sum(len(c["evidence"]) for c in claims) > 50:
        raise ScalarRefusal("total_evidence_limit")
    return document


def main():
    try:
        return worker.main()
    except ScalarRefusal as error:
        print(json.dumps({"status": "refused", "code": str(error)}), file=sys.stderr)
        return 2


# Overrides are confined to this private instance. Existing callers remain on
# the frozen module; successor evidence carries its own version.
worker._sentence_bounds = sentence_bounds
worker.extract_scalar_candidates = extract_scalar_candidates
worker.create_candidate_claims = create_candidate_claims
worker.EXTRACTOR_VERSION = EXTRACTOR_VERSION


if __name__ == "__main__":
    raise SystemExit(main())
