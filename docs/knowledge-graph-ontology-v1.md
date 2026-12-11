# WikiCrop Knowledge Graph Ontology v1

- Status: Active full-product ontology specification (`ontology_version = "1.0"`)
- Supersedes: `docs/knowledge-graph-ontology-v0.9.md` for post-v0.9 full-product pipelines (`v0.9` remains frozen for historical week-11 snapshot compatibility)
- Authority: `docs/knowledge-graph-final-product-spec.md` (§5, §6.1, §6.2, §21.2) and Topic 3 brief (`detai.pdf`)

---

## 1. Entity Classes (4)

| Class | Definition | Canonical ID Pattern | Display Example | Canonical ID Example |
| --- | --- | --- | --- | --- |
| `Crop` | Cultivated crop category | `crop:<slug>` | `Lúa`, `Bưởi` | `crop:lua`, `crop:buoi` |
| `Variety` | Cultivar, landrace, or named variety scoped by crop | `variety:<crop_slug>-<slug>` (or `variety:<slug>` when standalone) | `OM5451`, `Bưởi da xanh` | `variety:lua-om5451`, `variety:buoi-da-xanh` |
| `Pest` | Insect pest, plant disease, or harmful biological agent | `pest:<slug>` | `Rầy nâu`, `Bệnh đạo ôn` | `pest:ray-nau`, `pest:benh-dao-on` |
| `Region` | Agro-ecological zone, province, or cultivation region | `region:<slug>` | `Đồng bằng sông Cửu Long`, `Bến Tre` | `region:dong-bang-song-cuu-long`, `region:ben-tre` |

### Canonical ID Normalization Rules
1. Convert `đ`/`Đ` to `d`, apply Unicode `NFKD`, strip combining diacritics, and lowercase ASCII.
2. Replace whitespace and punctuation runs with `-`, trim leading/trailing `-`.
3. For `Variety`, prefix with the owning crop slug when crop context is known (`variety:<crop_slug>-<variety_slug>`, avoiding duplicate prefix if already present) so identically named cultivars across different crops do not collide.
4. Display labels and `wikikg_canonical_label` always preserve Vietnamese spelling and diacritics; the ASCII slug is used solely as a stable canonical key (`wikikg_entity_id`).
5. Unreviewed source-label claims from v0.9 (`"Lúa"`, `"OM5451"`) remain valid legacy snapshots via approved aliases in `wikikg_entity_alias`.

---

## 2. Relationship Predicates (9)

| Predicate | Subject Class | Object Class | Optional Qualifiers | Semantics & Emission Rule |
| --- | --- | --- | --- | --- |
| `HAS_VARIETY` | `Crop` | `Variety` | none | Links a crop species/category to a named variety belonging to it. |
| `CROSSBRED_FROM` | `Variety` | `Variety` | `role` | Parental cross lineage; requires explicit cross cues (`lai tạo từ`, `lai từ`, `lai giữa`, `tổ hợp lai`, `chọn tạo từ tổ hợp lai`). Split multiple parents only after the cue. |
| `EVOLVED_FROM` | `Variety`, `Crop` | `Variety`, `Crop` | `condition`, `stage` | Selection, mutation, or domestication lineage where explicit mutation/selection cues appear without bi-parental crossing (`đột biến từ`, `chọn lọc từ`, `thuần hóa từ`, `tuyển chọn từ`). |
| `BELONGS_TO` | `Variety` | `Crop`, `Variety` | `condition` | Variety subgroup/classification membership (e.g., `nhóm lúa thơm`, taxonomic family/subgroup when not duplicating `HAS_VARIETY`). |
| `RESISTANT_TO` | `Variety` | `Pest` | `severity`, `season`, `condition` | Varietal resistance or tolerance toward a pest/disease. |
| `SUSCEPTIBLE_TO` | `Variety` | `Pest` | `severity`, `season`, `condition` | Varietal susceptibility toward a pest/disease. |
| `AFFECTED_BY` | `Crop`, `Variety` | `Pest` | `season`, `condition`, `stage` | Pest/disease incidence affecting a crop or variety without claiming resistance/susceptibility polarity. |
| `GROWN_IN` | `Crop`, `Variety` | `Region` | `season`, `condition` | Regions, deltas, or provinces where a crop/variety is cultivated or adapted. |
| `REQUIRES_TREATMENT` | `Crop`, `Variety` | `Pest` | `treatment`, `condition`, `stage` | Agronomic treatment/control requirement targeting a pest or disease (with method/agent stored in `qualifiers.treatment`). |

### Legacy Query Aliases & Supervisor Vocabulary Mapping
- Query-only legacy aliases preserved for backward compatibility: `HAS_PARENT -> CROSSBRED_FROM`, `PARENT_OF -> CROSSBRED_FROM`, `height -> plant_height`, `maturity -> growth_duration`, `duration -> growth_duration`, `yield -> yield_amount`.
- Supervisor schema mapping (`wikicrop_extracted_kg.json` terms):
  - `THUOC_LOAI` -> inverse of `HAS_VARIETY` (`BELONGS_TO` retained strictly for subgroup/taxonomy if needed)
  - `KHANG_TOT_VOI` -> `RESISTANT_TO`
  - `BI_TAN_CONG_BOI` -> `AFFECTED_BY` or `SUSCEPTIBLE_TO` (polarity-aware)
  - `CO_XUAT_XU_TU` -> `GROWN_IN` (when geographic region) or `EVOLVED_FROM` (when origin line/variety)
  - `THUOC_HO` -> `BELONGS_TO` / property context
  - `DIEU_TRI_BANG` -> `REQUIRES_TREATMENT` (pest target + `qualifiers.treatment`)

---

## 3. Property Predicates (7)

| Predicate | Kind | Unit / Value Domain | Range & Qualifier Rule | Example |
| --- | --- | --- | --- | --- |
| `growth_duration` | numeric | days (`ngày`) | Preserve ranges (`min-max`); do not midpoint; preserve `season` qualifiers | `95-105 ngày` |
| `plant_height` | numeric | `cm` | Preserve ranges; reject decimal truncation (`1.120` preserved cleanly) | `100-115 cm` |
| `yield_amount` | numeric | `t/ha`, `kg/ha`, `tạ/ha` | Preserve ranges and `basis` (`thâm canh`, `vụ Đông Xuân`) | `6-8 tấn/ha` |
| `crossbred_from` | display | text | Display summary of parentage text alongside authoritative `CROSSBRED_FROM` edges | `Jasmine 85 / OM2490` |
| `grain_quality` | categorical | text | Preserve exact quality descriptor literal (`thơm nhẹ`, `dẻo`, `tỷ lệ gạo nguyên cao`) | `Cơm dẻo, thơm nhẹ` |
| `salt_tolerance` | categorical | text | Preserve salinity threshold / rating literal verbatim (`chịu mặn 3-4‰`, `khá`) | `Chịu mặn 3-4‰` |
| `drought_tolerance` | categorical | text | Preserve drought rating literal verbatim (`chịu hạn tốt`, `trung bình`) | `Chịu hạn khá` |

Numeric comparisons support filter queries on `growth_duration`, `plant_height`, and `yield_amount`. Categorical filters on `grain_quality`, `salt_tolerance`, and `drought_tolerance` match via case-insensitive literal/token containment on approved values without fabricating normalized grades.

---

## 4. First-Class Qualifiers & Gap G2 Closure

All qualifiers are first-class JSON objects attached to each claim and preserved across extraction (`candidate-claims.v2`), review (`wikikg_claim`), Neo4j projection (`reviewed-projection.v2`), UI source dialogs, and GraphRAG answers:
- `season`, `condition`, `stage`, `unit`, `basis`, `role`, `severity`, `treatment`, `source_scope`.

To close implementation gap **G2**, `candidate-claims.v2.schema.json` and `reviewed-projection.v2.schema.json` record `extraction_method` (`"rules" | "ai" | "hybrid"`) and `extractor_version` directly on every claim object in addition to every `evidence` item.
