"""Canonical entity linking with diacritic preservation and explicit ambiguity refusal."""

from __future__ import annotations

import re
import unicodedata
from typing import Any


def fold_ascii(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_key(text: str) -> str:
    folded = fold_ascii(text.strip().casefold())
    return re.sub(r"\s+", " ", re.sub(r"[_/\\]+", " ", folded)).strip()


DEFAULT_CROP_KEYWORDS: dict[str, tuple[str, ...]] = {
    "crop:dua-hau": ("dưa hấu", "dua hau", "citrullus", "hắc mỹ nhân", "mặt trời đỏ"),
    "crop:lua-mi": ("lúa mì", "lua mi", "triticum"),
    "crop:lua-mien": ("lúa miến", "lua mien", "sorghum"),
    "crop:lua": ("lúa", "lua", "om5451", "omcs2000", "jasmine", "st24", "st25", "st21", "ir50404", "rvt"),
    "crop:lac": ("lạc", "lac", "đậu phộng", "dau phong", "arachis"),
    "crop:mia": ("mía", "mia", "saccharum"),
    "crop:sau-rieng": ("sầu riêng", "sau rieng", "durio", "ri6", "black thorn", "musang king"),
    "crop:dau-nanh-rau": ("đậu nành rau", "dau nanh rau", "edamame"),
    "crop:dau-tuong": ("đậu tương", "dau tuong", "đậu nành", "dau nanh", "glycine"),
    "crop:dau-xanh": ("đậu xanh", "dau xanh", "vigna radiata"),
    "crop:dau-den": ("đậu đen", "dau den", "vigna mungo", "vigna cylindrica"),
    "crop:ngo": ("ngô", "ngo", "bắp", "bap", "zea mays"),
    "crop:khoai-lang": ("khoai lang", "ipomoea"),
    "crop:khoai-tay": ("khoai tây", "khoai tay", "solanum tuberosum"),
    "crop:buoi": ("bưởi", "buoi", "da xanh", "năm roi", "lông cổ cò"),
    "crop:xoai": ("xoài", "xoai", "cát hòa lộc", "cat hoa loc", "cát chu"),
    "crop:chuoi": ("chuối", "chuoi", "tiêu hồng", "già lùn", "xiêm"),
    "crop:dua": ("dừa", "xiêm xanh", "sáp cầu kè", "cocos nucifera"),
    "crop:dua-khom": ("dứa", "khóm", "khom", "ananas comosus"),
    "crop:cam": ("cam xoàn", "cam mật", "cam sành", "citrus sinensis", "citrus nobilis"),
    "crop:mit": ("mít", "mit", "artocarpus"),
    "crop:oi": ("ổi", "oi", "psidium"),
    "crop:chom-chom": ("chôm chôm", "chom chom", "nephelium"),
    "crop:dieu": ("điều", "dieu", "anacardium"),
    "crop:man-roi": ("mận an phước", "mận hồng đào", "syzygium"),
    "crop:man-ly": ("mận lý", "man ly", "prunus salicina"),
}

# Explicit Vietnamese crop names that may appear in user queries even when not loaded in the active graph.
KNOWN_VI_CROP_NAMES: dict[str, str] = {
    "dieu": "điều",
    "ca phe": "cà phê",
    "ho tieu": "hồ tiêu",
    "tieu": "tiêu",
    "xoai": "xoài",
    "buoi": "bưởi",
    "chuoi": "chuối",
    "dua": "dừa",
    "ngo": "ngô",
    "bap": "bắp",
    "khoai lang": "khoai lang",
    "khoai mi": "khoai mì",
    "san": "sắn",
    "che": "chè",
    "thanh long": "thanh long",
    "cam": "cam",
    "chanh": "chanh",
    "nhan": "nhãn",
    "vai": "vải",
    "mit": "mít",
    "chom chom": "chôm chôm",
    "mang cut": "măng cụt",
    "bo": "bơ",
    "ca cao": "ca cao",
    "cao su": "cao su",
    "dau tuong": "đậu tương",
    "dau nanh": "đậu nành",
    "dau xanh": "đậu xanh",
    "me": "mè",
    "vung": "vừng",
    "lua mi": "lúa mì",
    "lua mien": "lúa miến",
}

STOP_ALIAS_KEYS = frozenset({
    "tim", "giong", "giong moi", "cay", "co", "tu", "va", "hay", "hoac",
    "lai", "lai tao", "cao", "thap", "ngan", "dai", "tot", "xau", "nhieu",
    "it", "sau", "benh", "vung", "tinh", "nuoc", "dat", "hoa", "qua",
    "ho", "chi", "loai", "nhom", "bo", "vien", "trung tam", "cong ty",
    "nam", "bac", "trung", "dong", "tay", "vn",
})

# Catch explicit alphanumeric cultivar/variety codes including hyphenated/dotted forms (e.g. XYZ-9999, VN08-270, OM9999)
UNRESOLVED_CODE_RE = re.compile(r"\b[A-Z]{2,}(?:[-.]?[0-9]{2,}[A-Z0-9.-]*)\b")
ANAPHORA_RE = re.compile(
    r"\b(?:giong\s+nay|cay\s+nay|loai\s+nay|trang\s+nay|bai\s+nay|o\s+day|cua\s+no|no)\b"
)
BROAD_SEARCH_RE = re.compile(
    r"\b(?:giong\s+nao|cay\s+nao|nhung\s+giong|cac\s+giong|tat\s+ca|danh\s+sach|tong\s+quan|tim\s+giong|liet\s+ke|so\s+sanh|do\s+thi\s+co\s+gi|nhung\s+benh\s+nao|nhung\s+vung\s+nao)\b"
)


class EntityLinker:
    """Resolve user mentions against canonical labels and approved aliases only.

    Precedence:
    1. Exact canonical label or entity ID.
    2. Approved reviewer / source alias.
    3. Page title or redirect alias.
    Fuzzy phonetic merging without a recorded alias is forbidden.
    """

    def __init__(self, entities: list[dict[str, Any]] | None = None) -> None:
        self.entities: dict[str, dict[str, Any]] = {}
        self.exact_index: dict[str, list[str]] = {}
        self.alias_index: dict[str, list[str]] = {}
        if entities:
            for item in entities:
                self.register(item)

    def register(self, entity: dict[str, Any]) -> None:
        eid = str(entity["entity_id"])
        etype = str(entity["entity_type"])
        label = str(entity.get("canonical_label") or entity.get("label") or eid)
        crop_id = entity.get("crop_id")
        aliases = [str(a) for a in (entity.get("aliases") or []) if str(a).strip()]
        record = {
            "entity_id": eid,
            "entity_type": etype,
            "canonical_label": label,
            "crop_id": crop_id,
            "aliases": aliases,
        }
        self.entities[eid] = record

        for exact in (eid, label):
            key = normalize_key(exact)
            if key and key not in STOP_ALIAS_KEYS:
                self.exact_index.setdefault(key, [])
                if eid not in self.exact_index[key]:
                    self.exact_index[key].append(eid)

        extra_aliases: list[str] = []
        # Strip rank / category prefixes cleanly (e.g. "Họ Poaceae" -> "Poaceae", "Giống lúa ST25" -> "ST25")
        short_label = re.sub(
            r"^(?:giống\s+lúa|giống\s+lạc|giống\s+mía|giống\s+sầu\s+riêng|giống|bệnh|họ|chi|loài)\s+",
            "",
            label.strip(),
            flags=re.IGNORECASE,
        ).strip()
        short_key = normalize_key(short_label) if short_label else ""
        if short_label and short_label != label and short_key not in STOP_ALIAS_KEYS and len(short_key) >= 3:
            extra_aliases.append(short_label)

        # Extract parenthetical acronyms or base names for Breeder/Taxonomy/Variety labels
        # e.g. "Viện Nghiên cứu Mía đường Đài Loan (TSRI)" -> "TSRI", "Viện Nghiên cứu Mía đường Đài Loan"
        # e.g. "Sáu Ri (Trần Văn Ri)" -> "Sáu Ri", "Trần Văn Ri"
        if "(" in label and ")" in label:
            base_part = re.sub(r"\s*\([^)]*\)\s*", " ", label).strip()
            if base_part and len(normalize_key(base_part)) >= 3 and normalize_key(base_part) not in STOP_ALIAS_KEYS:
                extra_aliases.append(base_part)
            for inner in re.findall(r"\(([^)]{2,60})\)", label):
                inner_clean = inner.strip()
                inner_key = normalize_key(inner_clean)
                if inner_clean and len(inner_key) >= 3 and inner_key not in STOP_ALIAS_KEYS:
                    extra_aliases.append(inner_clean)

        # Strip honorific prefixes on breeders ("KS. Hồ Quang Cua" -> "Hồ Quang Cua", "TS. Trần Tấn Phương")
        if etype == "Breeder":
            no_title = re.sub(r"^(?:KS\.|TS\.|PGS\.|GS\.|ThS\.|DNTN)\s+", "", label.strip(), flags=re.IGNORECASE).strip()
            if no_title and no_title != label and len(normalize_key(no_title)) >= 4:
                extra_aliases.append(no_title)

        for alias in aliases + extra_aliases:
            key = normalize_key(alias)
            if key and len(key) >= 2 and key not in STOP_ALIAS_KEYS:
                self.alias_index.setdefault(key, [])
                if eid not in self.alias_index[key]:
                    self.alias_index[key].append(eid)

    @classmethod
    def from_claims(cls, claims: list[dict[str, Any]]) -> "EntityLinker":
        seen: dict[str, dict[str, Any]] = {}
        species_to_crop: dict[str, str] = {}
        for claim in claims:
            if claim.get("predicate") == "HAS_SPECIES":
                sub = claim.get("subject") or {}
                obj = claim.get("object") or {}
                if sub.get("type") == "Crop" and obj.get("id"):
                    species_to_crop[str(obj["id"])] = str(sub["id"])

        # Dynamic longest-first crop prefix table from loaded Crop claims + defaults
        crop_prefix_map: dict[str, str] = {
            "sau-rieng-": "crop:sau-rieng",
            "dua-hau-": "crop:dua-hau",
            "dau-nanh-rau-": "crop:dau-nanh-rau",
            "dau-tuong-": "crop:dau-tuong",
            "dau-xanh-": "crop:dau-xanh",
            "lua-mien-": "crop:lua-mien",
            "lua-mi-": "crop:lua-mi",
            "khoai-lang-": "crop:khoai-lang",
            "khoai-tay-": "crop:khoai-tay",
            "chom-chom-": "crop:chom-chom",
            "lua-": "crop:lua",
            "lac-": "crop:lac",
            "mia-": "crop:mia",
            "buoi-": "crop:buoi",
            "xoai-": "crop:xoai",
            "chuoi-": "crop:chuoi",
            "dua-": "crop:dua",
        }
        for claim in claims:
            for slot in ("subject", "object"):
                ref = claim.get(slot)
                if isinstance(ref, dict) and ref.get("type") == "Crop" and str(ref.get("id") or "").startswith("crop:"):
                    cid = str(ref["id"])
                    cslug = cid.split(":", 1)[1]
                    if cslug:
                        crop_prefix_map.setdefault(f"{cslug}-", cid)
        sorted_crop_prefixes = sorted(crop_prefix_map.items(), key=lambda kv: len(kv[0]), reverse=True)

        for claim in claims:
            for slot in ("subject", "object"):
                ref = claim.get(slot)
                if not isinstance(ref, dict) or not ref.get("id"):
                    continue
                eid = str(ref["id"])
                etype = str(ref.get("type") or "Variety")
                label = str(ref.get("label") or eid)
                crop_id = None
                if etype == "Variety" and claim.get("predicate") == "HAS_VARIETY":
                    sub = claim.get("subject") or {}
                    if sub.get("type") == "Crop":
                        crop_id = str(sub["id"])
                    elif sub.get("type") == "Species":
                        crop_id = species_to_crop.get(str(sub["id"]))
                if crop_id is None and etype == "Variety" and eid.startswith("variety:"):
                    slug = eid.split(":", 1)[1]
                    for prefix, cid in sorted_crop_prefixes:
                        if slug.startswith(prefix):
                            crop_id = cid
                            break
                if eid not in seen:
                    seen[eid] = {
                        "entity_id": eid,
                        "entity_type": etype,
                        "canonical_label": label,
                        "crop_id": crop_id,
                        "aliases": [],
                    }
                elif crop_id and not seen[eid].get("crop_id"):
                    seen[eid]["crop_id"] = crop_id
                if label not in seen[eid]["aliases"] and label != seen[eid]["canonical_label"]:
                    seen[eid]["aliases"].append(label)
                for extra_alias in ref.get("aliases") or []:
                    if extra_alias and extra_alias not in seen[eid]["aliases"]:
                        seen[eid]["aliases"].append(str(extra_alias))
            for ev in claim.get("evidence") or []:
                title = str(ev.get("page_title") or "").replace("_", " ").strip()
                sub = claim.get("subject") or {}
                sid = str(sub.get("id") or "")
                # Only attach page_title alias to Variety/Crop subjects (never pollute Taxonomy/Species/Region/etc.)
                if (
                    title
                    and sid in seen
                    and seen[sid]["entity_type"] in ("Variety", "Crop")
                    and title not in seen[sid]["aliases"]
                ):
                    seen[sid]["aliases"].append(title)
        return cls(list(seen.values()))

    def infer_crop_contexts(self, query: str, page_context: dict[str, Any] | None = None) -> list[str]:
        q_norm = normalize_key(query)
        found: list[str] = []
        loaded_crop_ids = {eid for eid, ent in self.entities.items() if ent["entity_type"] == "Crop"}

        # Build longest-first (normalized_keyword, crop_id) pairs combining loaded Crop labels + defaults
        kw_pairs: list[tuple[str, str]] = []
        for cid, ent in self.entities.items():
            if ent["entity_type"] != "Crop":
                continue
            lbl = str(ent["canonical_label"])
            for part in re.split(r"[/()]", lbl):
                k = normalize_key(part)
                if k and len(k) >= 2 and k not in STOP_ALIAS_KEYS:
                    kw_pairs.append((k, cid))
        for cid, kws in DEFAULT_CROP_KEYWORDS.items():
            if loaded_crop_ids and cid not in loaded_crop_ids:
                continue
            for kw in kws:
                k = normalize_key(kw)
                if k:
                    kw_pairs.append((k, cid))
        kw_pairs.sort(key=lambda x: len(x[0]), reverse=True)

        used_spans: list[tuple[int, int]] = []
        for k, cid in kw_pairs:
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", q_norm):
                s, e = m.start(), m.end()
                if any(s >= us and e <= ue for us, ue in used_spans):
                    continue
                used_spans.append((s, e))
                if cid not in found:
                    found.append(cid)

        if not found and page_context and not BROAD_SEARCH_RE.search(q_norm):
            title = normalize_key(str(page_context.get("title") or page_context.get("page_title") or ""))
            for k, cid in kw_pairs:
                if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", title):
                    if cid not in found:
                        found.append(cid)
                        break
        return found

    def infer_crop_context(self, query: str, page_context: dict[str, Any] | None = None) -> str | None:
        ctxs = self.infer_crop_contexts(query, page_context=page_context)
        return ctxs[0] if len(ctxs) == 1 else None

    def _detect_unloaded_crops(self, q_norm: str, matched: dict[str, dict[str, Any]]) -> list[str]:
        """Detect explicit mentions of known agricultural crops not present in the loaded graph."""
        loaded_crop_keys: set[str] = set()
        for ent in self.entities.values():
            if ent["entity_type"] != "Crop":
                continue
            lbl = str(ent["canonical_label"])
            loaded_crop_keys.add(normalize_key(lbl))
            for part in re.split(r"[/()]", lbl):
                pk = normalize_key(part)
                if pk:
                    loaded_crop_keys.add(pk)
        matched_keys = {normalize_key(ent["canonical_label"]) for ent in matched.values()}
        unloaded: list[str] = []
        for crop_key, display in KNOWN_VI_CROP_NAMES.items():
            if crop_key in loaded_crop_keys or crop_key in matched_keys:
                continue
            # Require explicit crop/variety context cue ("cây điều", "giống điều", "trồng điều") to avoid false positives
            if re.search(
                rf"\b(?:cay|giong|nhung\s+giong|cac\s+giong|nhom\s+cay)\s+{re.escape(crop_key)}(?![a-z0-9])",
                q_norm,
            ):
                unloaded.append(display)
        return unloaded

    def link(
        self,
        query: str,
        page_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        q_norm = normalize_key(query)
        crop_ctxs = self.infer_crop_contexts(query, page_context=page_context)
        crop_ctx = crop_ctxs[0] if len(crop_ctxs) == 1 else None

        matched: dict[str, dict[str, Any]] = {}
        ambiguities: list[dict[str, Any]] = []

        # Collect candidate keys longest-first across exact and alias indices
        candidate_keys = sorted(
            set(self.exact_index.keys()) | set(self.alias_index.keys()),
            key=len,
            reverse=True,
        )
        matched_spans: list[tuple[int, int]] = []
        for key in candidate_keys:
            if len(key) < 2:
                continue
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", q_norm):
                s, e = m.start(), m.end()
                if any(s >= ms and e <= me for ms, me in matched_spans):
                    continue
                exact_ids = list(self.exact_index.get(key, []))
                alias_ids = [x for x in self.alias_index.get(key, []) if x not in exact_ids]
                ids = exact_ids or alias_ids
                # For Pest/Region mentions, expand synonymous exact + alias IDs (e.g. "đạo ôn" <-> "Bệnh đạo ôn")
                combined_ids = exact_ids + alias_ids
                if combined_ids and {self.entities[eid]["entity_type"] for eid in combined_ids} <= {"Pest", "Region"}:
                    ids = combined_ids
                if len(ids) > 1 and crop_ctxs:
                    scoped = [
                        eid for eid in ids
                        if self.entities[eid].get("crop_id") in crop_ctxs or eid in crop_ctxs
                    ]
                    if scoped:
                        ids = scoped
                if len(ids) > 1:
                    types = {self.entities[eid]["entity_type"] for eid in ids}
                    # Pest/Region aliases are expanded softly rather than failed
                    if types <= {"Pest", "Region"}:
                        pass
                    elif len(types) == 1:
                        ambiguities.append({
                            "mention": key,
                            "candidates": [
                                {"entity_id": eid, "label": self.entities[eid]["canonical_label"]}
                                for eid in ids
                            ],
                        })
                        continue
                    else:
                        # Prefer more specific entity type when exact key collides across types (e.g., Variety > Crop)
                        priority = {"Variety": 1, "Species": 2, "Taxonomy": 3, "Ancestor": 4, "Breeder": 5, "Pest": 6, "Region": 7, "Subgroup": 8, "Crop": 9}
                        best_pri = min(priority.get(self.entities[eid]["entity_type"], 20) for eid in ids)
                        ids = [eid for eid in ids if priority.get(self.entities[eid]["entity_type"], 20) == best_pri]
                matched_spans.append((s, e))
                for eid in ids:
                    matched[eid] = self.entities[eid]

        # Reject explicit alphanumeric variety/cultivar codes (e.g. XYZ-9999, VN08-270) not linked to any known entity
        unresolved_tokens = []
        matched_text_fold = " ".join(
            normalize_key(ent["canonical_label"]) + " " + " ".join(normalize_key(a) for a in ent["aliases"])
            for ent in matched.values()
        )
        matched_compact = re.sub(r"[^a-z0-9]+", "", matched_text_fold)
        for token in UNRESOLVED_CODE_RE.findall(query):
            tok_norm = normalize_key(token)
            tok_compact = re.sub(r"[^a-z0-9]+", "", tok_norm)
            if tok_norm not in matched_text_fold and (not tok_compact or tok_compact not in matched_compact):
                unresolved_tokens.append(token)
        if unresolved_tokens:
            ambiguities.append({
                "mention": ", ".join(unresolved_tokens),
                "candidates": [],
            })

        # Reject explicitly named crops that are absent from the loaded graph
        unloaded_crops = self._detect_unloaded_crops(q_norm, matched)
        if unloaded_crops:
            ambiguities.append({
                "mention": ", ".join(unloaded_crops),
                "candidates": [],
            })

        # Fall back to page_context when user asks an implicit or anaphoric question on a page
        # without hijacking broad cross-wiki searches.
        has_subject = any(
            ent["entity_type"] in ("Crop", "Variety", "Species", "Taxonomy") for ent in matched.values()
        )
        if page_context and not has_subject and not ambiguities:
            is_broad = bool(BROAD_SEARCH_RE.search(q_norm))
            should_use_page = bool(ANAPHORA_RE.search(q_norm)) or not is_broad
            if should_use_page:
                ptitle = normalize_key(str(page_context.get("title") or page_context.get("page_title") or ""))
                if ptitle:
                    for eid in self.exact_index.get(ptitle, []) or self.alias_index.get(ptitle, []):
                        matched[eid] = self.entities[eid]

        return {
            "entities": list(matched.values()),
            "crop_context": crop_ctx,
            "crop_contexts": crop_ctxs,
            "ambiguities": ambiguities,
        }
