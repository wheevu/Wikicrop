"""Deterministic BM25/overlap text baseline (Arm A0) over authorized wiki passages."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from entity_linker import fold_ascii


def tokenize_vi(text: str) -> list[str]:
    cleaned = fold_ascii(text.casefold())
    tokens = re.findall(r"[a-z0-9]+", cleaned)
    return [t for t in tokens if len(t) >= 2]


class TextRetriever:
    """BM25 passage retriever strictly over authorized, non-heldout passages."""

    def __init__(self, passages: list[dict[str, Any]] | None = None) -> None:
        self.passages: list[dict[str, Any]] = []
        self.doc_tokens: list[list[str]] = []
        self.doc_freq: Counter[str] = Counter()
        self.avgdl: float = 0.0
        if passages:
            self.index(passages)

    def index(self, passages: list[dict[str, Any]]) -> None:
        self.passages = list(passages)
        self.doc_tokens = [tokenize_vi(str(p.get("text") or p.get("span") or "")) for p in self.passages]
        self.doc_freq = Counter()
        for toks in self.doc_tokens:
            for tok in set(toks):
                self.doc_freq[tok] += 1
        self.avgdl = (
            sum(len(t) for t in self.doc_tokens) / len(self.doc_tokens)
            if self.doc_tokens
            else 0.0
        )

    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        if not self.passages:
            return []
        q_tokens = tokenize_vi(query)
        if not q_tokens:
            return []
        n_docs = len(self.passages)
        k1 = 1.5
        b = 0.75
        scored: list[tuple[float, int]] = []
        for idx, toks in enumerate(self.doc_tokens):
            if not toks:
                continue
            tf = Counter(toks)
            dl = len(toks)
            score = 0.0
            for q in q_tokens:
                df = self.doc_freq.get(q, 0)
                if df == 0:
                    continue
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                freq = tf[q]
                if freq > 0:
                    denom = freq + k1 * (1.0 - b + b * (dl / max(self.avgdl, 1.0)))
                    score += idf * (freq * (k1 + 1.0) / denom)
            if score > 0:
                scored.append((score, idx))
        scored.sort(key=lambda item: (-item[0], item[1]))
        results: list[dict[str, Any]] = []
        for score, idx in scored[:top_k]:
            item = dict(self.passages[idx])
            item["score"] = round(score, 4)
            results.append(item)
        return results

    @classmethod
    def from_claims(cls, claims: list[dict[str, Any]]) -> "TextRetriever":
        passages: list[dict[str, Any]] = []
        seen_spans: set[tuple[str, str]] = set()
        for c in claims:
            for ev in c.get("evidence") or []:
                span = str(ev.get("supporting_span") or ev.get("location") or "").strip()
                if not span:
                    continue
                key = (str(ev.get("page_id") or ""), span)
                if key in seen_spans:
                    continue
                seen_spans.add(key)
                passages.append({
                    "claim_id": c["claim_id"],
                    "snapshot_id": c.get("snapshot_id", ""),
                    "page_id": ev.get("page_id"),
                    "revision_id": ev.get("revision_id"),
                    "content_hash": ev.get("content_hash"),
                    "page_title": ev.get("page_title"),
                    "span": span,
                    "text": f"{ev.get('page_title', '')}: {span}",
                })
        return cls(passages)
