# WikiCrop knowledge-graph ontology v0.9

Status: week-11 freeze record prepared on 2026-11-16 for the thesis-defense scope.
It narrows section 5 of `knowledge-graph-final-product-spec.md` to the vocabulary the four-page demo may emit and answer over.
It is not ontology v1, not a supervisor decision, and not agricultural approval.

## 1. Freeze record

| Field | Value |
| --- | --- |
| Ontology version | `0.9` |
| Frozen for | Week-11 defense scope: four allowlisted pages, reviewer-only demo |
| Frozen on | 2026-11-16 |
| Authority | `docs/knowledge-graph-final-product-spec.md` sections 2.2, 5.1, 5.2, 5.3, 5.5 |
| Machine-readable record | `extensions/WikiKGExtractor/schema/ontology-v0.9.json` |
| Vocabulary test | `extensions/WikiKGExtractor/tests/python/test_ontology_vocabulary.py` |
| Supervisor acknowledgement | Not recorded |
| Human vocabulary decision | Josh only |

What the freeze covers:

- Three entity classes.
- Five stored relationship predicates.
- Four stored property predicates.
- Two query-only relationship aliases and four query-only property aliases.
- The deferred terms that week-11 claims must not contain.

What it does not cover:

- The post-defense entity registry and canonical identifiers.
- Deferred classes, predicates, and categorical properties.
- Any claim that a displayed value is agronomically correct.
- Any release, review, or held-out decision.

## 2. Entity classes v0.9

| Class | Definition | Week-11 ID | Post-defense ID |
| --- | --- | --- | --- |
| `Crop` | A cultivated crop category | Source label, for example `Lúa` | `crop:lua` |
| `Variety` | A cultivar, breed, or named variety | Source label, for example `OM5451` | `variety:lua-om5451` |
| `Pest` | A disease, insect, or other harmful agent | Source label, for example `Bệnh đạo ôn` | `pest:dao-on` |

Week 11 uses the source label as the entity ID because the registry is deferred.
The crop is part of the identity scope, so the same short name under another crop is not the same entity.
Display labels keep Vietnamese spelling and diacritics.
A display-name match alone is not a join.
`Region` is outside this freeze and must not appear in a week-11 claim.

## 3. Relationship predicates v0.9

| Predicate | Subject | Object | Qualifiers | Origin |
| --- | --- | --- | --- | --- |
| `HAS_VARIETY` | `Crop` | `Variety` | none | Existing worker and query engine |
| `CROSSBRED_FROM` | `Variety` | `Variety` | `role` optional | Deterministic parentage rule, worker 2.4.0 |
| `RESISTANT_TO` | `Variety` | `Pest` | `severity` optional | Existing |
| `SUSCEPTIBLE_TO` | `Variety` | `Pest` | `severity` optional | Existing |
| `AFFECTED_BY` | `Crop` | `Pest` | none | Existing |

A stored predicate is never rewritten into a synonym.
A parent edge requires an explicit cross cue in the quote and the exact sentence as its span.
Token order, a bare list, a section heading, or prose adjacency must not create a parent edge.
The `crossbred_from` scalar remains display-only, and the relationship is authoritative.

## 4. Property predicates v0.9

| Predicate | Unit or type | Range rule | Example |
| --- | --- | --- | --- |
| `growth_duration` | days | Preserve ranges and qualifiers | `95-105 ngày` |
| `plant_height` | cm | Preserve ranges | `100-120 cm` |
| `yield_amount` | t/ha | Preserve ranges and basis | `6-8 tấn/ha` |
| `crossbred_from` | text | Display-only scalar, not filterable | `Jasmine 85 / OM2490` |

The numeric three are filterable through the query contract.
`crossbred_from` is text, so a filter on it is unsupported rather than coerced.

## 5. Query-only aliases

Aliases are accepted input spellings.
They are not stored vocabulary and they do not create claims.

| Alias | Canonical target | Kind | Rule |
| --- | --- | --- | --- |
| `HAS_PARENT` | `CROSSBRED_FROM` | Relationship | Legacy alias, requires `resolved: true` |
| `PARENT_OF` | `CROSSBRED_FROM` | Relationship | Legacy alias, requires `resolved: true` |
| `height` | `plant_height` | Property filter | Input spelling only |
| `maturity` | `growth_duration` | Property filter | Input spelling only |
| `duration` | `growth_duration` | Property filter | Input spelling only |
| `yield` | `yield_amount` | Property filter | Input spelling only |

`HAS_PARENT` and `PARENT_OF` survive only because older reviewed claims stored them.
A claim emitted under either alias must carry `resolved: true`, and `CROSSBRED_FROM` does not need it because the parent label is explicitly unresolved until the registry exists.

Supervisor vocabulary maps onto the freeze as follows:

| Supervisor term | Week-11 handling |
| --- | --- |
| `THUOC_LOAI` | Inverse direction of `HAS_VARIETY`, not a second predicate |
| `KHANG_TOT_VOI` | `RESISTANT_TO` |
| `BI_TAN_CONG_BOI` | `AFFECTED_BY` only when the subject is a `Crop` |

## 6. Deferred vocabulary

These terms are named only to keep them out of week-11 output.

| Deferred term | Kind |
| --- | --- |
| `Region` | Entity class |
| `EVOLVED_FROM` | Relationship predicate |
| `BELONGS_TO` | Relationship predicate |
| `REQUIRES_TREATMENT` | Relationship predicate |
| `GROWN_IN` | Relationship predicate |
| `grain_quality` | Property predicate |
| `salt_tolerance` | Property predicate |
| `drought_tolerance` | Property predicate |

Supervisor predicates also deferred: `CO_XUAT_XU_TU`, `THUOC_HO`, `DIEU_TRI_BANG`, `AP_DUNG_KY_THUAT`, `CAN_KY_THUAT`, `THICH_HOP_THOI_VU`, `CO_MAT_DO_TRONG`, `YEU_CAU_PHAN_BON`, `YEU_CAU_NUOC`, and `PHU_HOP_PH_DAT`.
Adding any deferred term requires an ontology change record, schema validation, extraction tests, review guidance, and a release note.

## 7. Qualifiers

Qualifiers survive extraction, review, projection, display, and answering.

| Qualifier | Values | Rule |
| --- | --- | --- |
| `season` | `Đông Xuân`, `Hè Thu`, `Mùa`, `Thu Đông` | Preserve the source list |
| `condition` | Free text | Preserve the literal, never coerce to a boolean |
| `stage` | Free text | Preserve the stage the source names |
| `unit` | Unit literal | Required for numeric properties |
| `basis` | Free text | Preserve per-hectare, per-plant, or another basis |
| `source_scope` | `page`, `page_title`, `source_span` | Evidence location |
| `role` | Free text | Optional on `CROSSBRED_FROM`, for example a parent role |
| `severity` | Free text | Optional on `RESISTANT_TO` and `SUSCEPTIBLE_TO` |
| `resolved` | Boolean | Legacy parent aliases require `true` |

A blank qualifier means the source did not state it.
A blank qualifier is not an unconditional claim.

## 8. Invariants the freeze enforces

1. Every stored predicate belongs to this freeze or to a later recorded change.
2. Every relationship has the subject and object classes in section 3.
3. No week-11 claim uses a deferred term.
4. No `Region` entity appears in a week-11 claim.
5. A parent edge requires `CROSSBRED_FROM` or a legacy alias, an explicit cue, and an exact span.
6. An unresolved subject or object blocks approval.
7. The schema enums, the query engine, the worker, and the question catalog agree with this record.

## 9. Change procedure

A vocabulary change requires, in order:

1. An ontology change record stating the term, its class or range, and why the demo needs it.
2. A schema version bump where the contract changes.
3. Extraction tests for any new predicate.
4. Review guidance for the new term.
5. A release note naming the changed freeze version.

Removing a term follows the same procedure.
Silent aliasing is not allowed.

## 10. Checks and evidence

Run from the extension directory:

```bash
python3 -B -m unittest discover -s tests/python -p 'test_ontology_vocabulary.py'
```

The test asserts:

- The document and the machine-readable record list the same classes, predicates, properties, aliases, and deferred terms.
- `reviewed-query.v3.schema.json` entity enums and predicate enums match the record.
- `tools/reviewed_query.py` alias map, dimension map, and relation transition table match the record.
- Worker 2.4.0 emits `CROSSBRED_FROM` and no deferred term.
- The six-question catalog uses no term outside the freeze.

Observed on 2026-11-16 in the `wikicrop-engineering-20261017` worktree: see the test output quoted in `deploy/HANDOFF.md`.

## 11. Human gates

- Josh confirms the vocabulary and the four-page scope.
- The supervisor acknowledgement of ontology v0.9 remains unrecorded.
- Review decisions stay blank until Josh supplies decision, reason, reviewer, and time.
- This document freezes vocabulary, not truth.
