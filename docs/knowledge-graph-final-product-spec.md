# WikiCrop Agricultural Knowledge Graph: Final End-to-End Product Specification

**Status:** implementation specification, draft for approval
**Version:** 1.1
**Date:** 2026-11-16
**Owner:** Nguyễn Huy Vũ
**Audience:** implementers, independent reviewers, thesis supervisor
**Deadline:** week 10 of the final semester; one working week remains, ending in week 11.
**Week 11 scope:** the Thesis-Defense Core in section 17. Everything else is post-defense backlog.
**Supersedes:** the demo-scoped presentation plan of 10 and 16 November 2026 for product scope, and the 15-week sequencing in version 1.0 of this document.
**Does not supersede:** the frozen pilot protocol v2, the 2.3.1 worker, dated verification records, or the sealed held-out split.

This document defines the product to build.
It does not assert that any target behavior already exists.
Every "Current" statement is backed by a repository artifact or a dated record.
Every "Target" statement is an acceptance obligation for implementation.

Normative words are used as follows:

- **MUST** means required for acceptance.
- **SHOULD** means expected unless a recorded decision explains why not.
- **MAY** means optional and does not affect acceptance.

## Executive summary

The final product is not the 16 November static demo.
The demo proves that a four-page slice can be rendered with exact source quotes, but it contains no review decisions, no live graph store, no assistant, and no evaluation.

The final product is a deployable WikiCrop instance with a reviewed agricultural knowledge graph and a GraphRAG assistant.
A reviewer extracts and approves claims with revision-pinned evidence.
A reader sees only approved claims inside WikiCrop.
A user asks cross-reference questions and receives cited answers or explicit refusals.
An operator installs, backs up, restores, and upgrades the system from documentation.
A researcher runs a preregistered evaluation and reports raw counts.

The binding critical path is the week-11 Thesis-Defense Core in section 17.
The earlier M0 to M6 sequence is retained only as post-defense backlog.
The largest risks are entity identity, review throughput, backend access, and evaluation references.
The product is complete only when all seven requirements in section 2 have passing acceptance evidence.

## Contents

- [1. Product definition](#1-product-definition)
- [2. Requirements and acceptance](#2-requirements-and-acceptance)
- [3. Current state and gap](#3-current-state-and-gap)
- [4. Architecture](#4-architecture)
- [5. Domain model and ontology v1](#5-domain-model-and-ontology-v1)
- [6. Data model and storage](#6-data-model-and-storage)
- [7. Extraction pipeline](#7-extraction-pipeline)
- [8. Review workflow](#8-review-workflow)
- [9. Graph store and projection](#9-graph-store-and-projection)
- [10. In-wiki graph display](#10-in-wiki-graph-display)
- [11. GraphRAG assistant](#11-graphrag-assistant)
- [12. Evaluation](#12-evaluation)
- [13. Security, privacy, and compliance](#13-security-privacy-and-compliance)
- [14. Deployment and operations](#14-deployment-and-operations)
- [15. Testing and verification](#15-testing-and-verification)
- [16. Delivery package](#16-delivery-package)
- [17. Implementation plan](#17-implementation-plan)
- [18. Risks and mitigations](#18-risks-and-mitigations)
- [19. Decisions for week 11](#19-decisions-for-week-11)
- [20. Appendices](#20-appendices)
- [21. Definition of done](#21-definition-of-done)

## 1. Product definition

WikiCrop is a MediaWiki-based agricultural knowledge platform.
The final product is a deployable WikiCrop instance that turns crop articles into a reviewed agricultural knowledge graph and uses that graph to answer cross-reference questions with source citations.

The product has five user journeys.

1. A reviewer extracts candidate claims from revision-pinned WikiCrop pages, inspects each claim against its exact source passage, and records an approve or reject decision with a reason.
2. A reader opens a crop or variety page and sees the reviewed graph for that page, including parentage, pest interactions, numeric properties, and links to the exact source revision and passage.
3. A user asks the WikiCrop assistant a cross-reference question, such as a rice variety under 100 days that descends from Jasmine 85 and resists blast, and receives either a cited answer or an explicit refusal that names the missing evidence.
4. An operator installs, configures, backs up, restores, and upgrades the system from documentation without editing source code.
5. A researcher runs a preregistered evaluation of extraction quality and assistant quality and reports raw counts, limitations, and exposure.

The product is complete when all seven requirements in section 2 have passing acceptance evidence, not when the demo looks convincing.

### 1.1 In scope

- MediaWiki 1.43.1 with the project extensions.
- Revision-pinned extraction from WikiCrop content.
- Human review with append-only history.
- A rebuildable Neo4j projection of approved claims.
- Graph display inside WikiCrop for approved claims.
- A GraphRAG assistant that combines reviewed graph evidence with authorized text evidence.
- Extraction and assistant evaluation with independent references.
- Installation, configuration, migration, backup, restore, and upgrade documentation.
- A supervisor-facing demo package with explicit limitations.

### 1.2 Out of scope

- General-purpose agronomic advice beyond what WikiCrop sources support.
- Autonomous web crawling or ingestion of sources outside WikiCrop.
- Replacing MediaWiki as the content platform.
- Automatic approval of claims by an agent.
- Claims of agricultural truth derived from software checks.
- Production deployment to the live WikiCrop server without explicit authorization.
- Training a new foundation model.
- A mobile native application.

### 1.3 Non-negotiable product rules

1. MediaWiki is the authoritative store for snapshots, claims, evidence, and review history.
2. Neo4j is a rebuildable projection and MUST NOT be the only copy of any claim or decision.
3. A claim is eligible for display or answering only when its latest review event is `approved` and its cited revision is still readable and hash-matching.
4. Approval means "a reviewer accepted this claim as supported by the cited revision".
5. Approval does not mean the claim is agronomically true.
6. Missing evidence MUST NOT become a negative answer.
7. An uncertain numeric range MUST NOT be collapsed to a midpoint or a single value.
8. A parent relationship MUST NOT be inferred from token order or prose adjacency.
9. The assistant MUST cite every factual assertion it makes.
10. The assistant MUST refuse or answer partially when evidence is incomplete, conflicting, unauthorized, or out of scope.
11. Held-out data MUST remain sealed until the protocol and access are approved.
12. Private source text, annotations, credentials, and internal evidence MUST NOT be included in supervisor-facing packages.
13. No agent may record a human review decision, release approval, or evaluation grade on a person's behalf.

## 2. Requirements and acceptance

The original assignment brief is the acceptance baseline.
The seven requirements below restate it for implementation.

| ID | Requirement | Target product behavior | Acceptance evidence |
| --- | --- | --- | --- |
| R1 | Agricultural ontology | A versioned ontology with entity classes, predicate vocabulary, property vocabulary, qualifiers, identity rules, and a freeze record | Schema files, ontology document, vocabulary tests, supervisor decision record |
| R2 | Entity and relation extraction | Revision-pinned extraction of entities, numeric properties, categorical properties, and relationships with exact spans and qualifier preservation | Extraction run receipt, independent annotation report, per-predicate precision and recall |
| R3 | Graph database and governance | Approved claims loaded into Neo4j as an atomic, versioned generation with constraints, verification queries, and rollback | Load receipt, invariant report, rollback test |
| R4 | GraphRAG assistant | The existing WikiCrop chatbot answers cross-reference questions from authorized graph and text evidence, with citations and refusals | Contract tests, E2E browser test, refusal matrix, evaluation report |
| R5 | Evaluation and optimization | Separate extraction and assistant studies with independent references, baselines, blinding, and raw counts | Preregistration, reference hashes, run receipts, analysis report |
| R6 | Documentation and packaging | Reproducible installation, configuration, migration, backup, restore, upgrade, and troubleshooting | Clean install record, restore drill, documentation review |
| R7 | WikiCrop data and in-wiki display | The graph is built from WikiCrop data and displayed inside WikiCrop with provenance | Playwright test on a real page, source dialog inspection, permission test |

### 2.1 Supervisor-confirmed boundaries

The following boundaries come from the supervisor exchange and the thesis outline.

- Work may be completed remotely with online progress reports.
- The graph MUST be built from WikiCrop data.
- The graph MUST be displayed directly inside WikiCrop.
- A MediaWiki extension is an acceptable integration form.
- The work should be developed toward a Vietnamese- or English-language paper.
- The official brief requires ontology, extraction, graph storage, GraphRAG, cross-reference evaluation, and deployment documentation.
- The first-paper milestone scope approved on 2026-09-26 covered rules-only extraction, provenance, held-out evaluation, and in-wiki graph display.
- Gemini, Neo4j, and GraphRAG were deferred after that milestone, not waived.

The product specification implements the full brief.
The earlier milestone scope remains a valid intermediate gate.

### 2.2 Week 11 defense gate

The full product requirements in section 2 remain the final target.
The week-11 gate is deliberately smaller and is the only binding commitment until the defense.

| ID | Week-11 gate | Evidence |
| --- | --- | --- |
| R1 | Freeze ontology v0.9: 3 entity classes, 5 relationship predicates, 4 properties | `docs/knowledge-graph-ontology-v0.9.md` and a vocabulary test |
| R2 | Deterministic extraction on the four-page snapshot, including explicit parentage | Run receipt with per-claim spans and counts |
| R3 | Load the reviewed four-page graph into Neo4j and pass the invariants | Load receipt, invariant report, rollback test |
| R4 | Six fixed questions answer through a WikiCrop-owned endpoint with citations or refusals | Contract test and browser test |
| R5 | A 10-to-20 question mini-study comparing graph evidence with text-only evidence | Raw counts, no significance claim |
| R6 | A clean Docker install on Linux, a receipt, and a Vietnamese demo guide | Install record and guide |
| R7 | The reviewed graph is visible inside WikiCrop on `Lúa_OM5451` for the demo reviewer | Playwright test and source-dialog inspection |

Explicitly outside week 11:

- Full-site extraction and the 50-page corpus.
- `Region`, `GROWN_IN`, `REQUIRES_TREATMENT`, `EVOLVED_FROM`, and categorical properties.
- LLM extraction and LLM generation.
- Anonymous readers and ordinary-reader authorization.
- The sealed held-out split and the 200-question workbook as a scored benchmark.
- Keycloak, TLS, off-host encrypted backups, restore drills, and production deployment.
- Windows Edge execution on the supervisor machine.
- Multi-engine browser and 200 percent zoom matrices.

A week-11 item that slips MUST be reported as slipped, not silently redefined.

## 3. Current state and gap

This section prevents the specification from pretending that the target already exists.

### 3.1 What exists on 2026-11-16

| Area | Current artifact | What it proves | What it does not prove |
| --- | --- | --- | --- |
| Wiki platform | MediaWiki 1.43.1 worktree with project extensions | The integration surface exists | That the full stack runs on this machine |
| Extractor | `WikiKGExtractor` 2.4.0 with frozen rules worker 2.3.1 | Candidate extraction and review plumbing exist | Extraction accuracy or full-site coverage |
| Claim store | MariaDB/SQLite tables for snapshot, source page, claim, evidence, review event | Revision-pinned claims and append-only review exist | That real claims have been reviewed |
| Review UI | `Special:WikiKGReview` | Approve and reject with reason are implemented | Review at product scale |
| Reviewed graph page | `Special:WikiKGReviewedGraph` | Approved claims can be displayed with source links | A real reviewed release or embedded article display |
| Projection tools | `reviewed_projection.py` validate, load, lookup | Generation-based Neo4j load is implemented and synthetically tested | A live reviewed load |
| Query engine | `reviewed_query.py` v2 with fixed intents and qualifier policy | Bounded graph questions can be interpreted | A user-facing assistant |
| Assistant widget | `WikiChatbot` posts `{query}` to `/ask` | The chat surface exists | The backend, GraphRAG, citations, or evaluation |
| Static demo | Rice reader with 4 pages, 41 candidates, 20 displayed claims, 8 nodes, 8 edges, 12 properties | A reviewed-slice visualization can be built and tested | Product coverage or review decisions |
| Synthetic demo | MediaWiki + Neo4j + fixed questions with invented articles | The connected architecture can run | Real data, real review, or assistant quality |
| Source snapshot | 27 October 2026 SQL dump, 73 MB, unloaded | A revision-pinned source exists | That the full wiki has been ingested |
| Evaluation | Draft protocol, 200-question workbook, 20 audited rows, sealed held-out split | Evaluation design has started | Any accuracy result |

### 3.2 The static demo is not the product

The 16 November handoff displays 20 structurally supported claims from four pages.
All 20 remain pending.
The display gate checks that the quote supports the subject context, object or value, and qualifier tokens.
That is evidence-structure support, not agricultural validation.
The demo has no review decisions, no live graph store, no chatbot integration, and no evaluation.
It is a visual reference for the in-wiki display, not the deliverable.

### 3.3 Gap summary

The critical gaps are:

1. No runnable end-to-end stack on a clean machine.
2. No real reviewed release.
3. No canonical entity identity and alias registry.
4. No full-corpus extraction coverage.
5. No online, permission-aware evidence service for readers.
6. No GraphRAG backend or generation contract.
7. No independent evaluation references or completed study.
8. No unified installation, backup, and restore documentation.

## 4. Architecture

### 4.1 System context

```text
Browser
  |
  | HTTP, localhost in week 11
  v
MediaWiki (Apache, PHP 8.3)
  |-- /wiki/*           -> MediaWiki
  |-- /rest.php/wikikg/v1/ask -> MediaWiki Ask endpoint
  |-- /healthz          -> service health
  |
  +--> MediaWiki -- MariaDB (authoritative snapshots, claims, evidence, reviews)
  |         |
  |         +-- private export --> Projection loader --> Neo4j (read-only projection)
  |
  +--> MediaWiki Ask endpoint -- CurrentEvidenceGate (in-process authorization)
            |
            +-- Assistant service (internal, authorized evidence only)
            |     |
            |     +-- Neo4j (read-only, fixed queries)
            |     +-- Text baseline (deterministic passages)
            |     +-- Optional LLM gateway (post-defense)
```

The reverse proxy and TLS are post-defense.
Week 11 binds the wiki to localhost.

### 4.2 Components

| Component | Responsibility | Trust level | Writes |
| --- | --- | --- | --- |
| Reverse proxy | TLS, routing, rate limits, security headers | Infrastructure | No |
| MediaWiki | Content, permissions, review UI, graph page, Ask endpoint | Authoritative | MariaDB |
| MariaDB | Snapshots, claims, evidence, review events, releases | Authoritative | MediaWiki only |
| Extractor worker | Candidate generation from revision-pinned text | Untrusted output | Private files only |
| Projection loader | Validate manifest, load Neo4j generation, activate | Controlled operator tool | Neo4j |
| Neo4j | Approved claim projection for traversal | Rebuildable | Loader only |
| Evidence gate | `CurrentEvidenceGate` authorizes claims in-process for the Ask endpoint | Security boundary | No |
| Assistant service | Entity linking, query planning, composition, deterministic templates | Internal, no user session | No authoritative writes |
| Text baseline | Deterministic passage retrieval over approved source spans | Controlled | No |
| Observability | Logs, metrics, traces, audit events | Infrastructure | Log store |

### 4.3 Key architectural decisions

**D1. MediaWiki remains authoritative.**
Claims, evidence, and review events live in MariaDB through MediaWiki.
Neo4j is a projection that can be rebuilt from an exported manifest.

**D2. Review is append-only.**
No update or delete of a review event.
The current decision is the latest event for a claim.
History remains queryable.

**D3. MediaWiki owns authentication and evidence authorization.**
The Ask endpoint resolves the actor, checks rights, and calls `CurrentEvidenceGate` in-process.
The Python assistant receives only an authorized evidence pack and never queries MariaDB with user input.

**D4. The assistant never accepts Cypher, paths, URLs, or query plans from users.**
Users supply natural-language questions.
The service selects from a fixed set of query plans and parameterized Cypher templates.

**D5. Generation is evidence-first.**
The default generator is deterministic composition from authorized claims.
An LLM is optional and must pass the same citation validator.
If the LLM output cannot be validated, the service falls back to the template answer or refuses.

**D6. Release activation is atomic.**
A load builds a new Neo4j generation, verifies it, then moves the active pointer in one transaction.
The previous generation remains available for rollback.

**D7. Display and answering share one eligibility rule.**
A claim is eligible only when its latest decision is approved, its snapshot is current for the release, and its source revision is readable and hash-matching.

### 4.4 Deployment modes

| Mode | Purpose | Data | Auth | Internet |
| --- | --- | --- | --- | --- |
| `dev` | Local development | Synthetic fixtures and a disposable slice | Local MediaWiki accounts | Optional |
| `demo` | Supervisor demonstration | Disposable copy of the approved snapshot slice | Local reviewer accounts | Optional |
| `production-like` | Thesis deployment rehearsal | Disposable copy of the production snapshot | Keycloak or OIDC | Restricted |
| `offline` | Air-gapped verification | Preloaded fixtures and model | Local accounts | No |

Production deployment to the live WikiCrop server is a separate action and is not authorized by this specification.

## 5. Domain model and ontology v1

Week 11 freezes the subset in this section as ontology v0.9.
The final v1 adds the deferred classes and predicates named below.

### 5.1 Entity classes

| Class | Definition | Week-11 ID | Post-defense ID |
| --- | --- | --- | --- |
| `Crop` | A cultivated crop category | `Lúa` | `crop:lua` |
| `Variety` | A cultivar, breed, or named variety | `OM5451` | `variety:lua-om5451` |
| `Pest` | A disease, insect, or other harmful agent | `Bệnh đạo ôn` | `pest:dao-on` |

Week 11 keeps the source label as the entity ID because the registry is deferred.
The crop is part of the identity scope, so the same short name in another crop is not the same entity.
The post-defense target is a lowercase, ASCII-folded, hyphen-separated ID with a class prefix.
Display labels preserve Vietnamese spelling and diacritics.
The alias registry is a post-defense deliverable.
`Region` is deferred and MUST NOT appear in a week-11 claim.

### 5.2 Relationship vocabulary v1

| Predicate | Subject | Object | Qualifiers | Status |
| --- | --- | --- | --- | --- |
| `HAS_VARIETY` | Crop | Variety | none | Existing; matches the worker and query engine |
| `CROSSBRED_FROM` | Variety | Variety | `role` optional | New deterministic parentage rule |
| `RESISTANT_TO` | Variety | Pest | `severity` optional | Existing |
| `SUSCEPTIBLE_TO` | Variety | Pest | `severity` optional | Existing |
| `AFFECTED_BY` | Crop | Pest | none | Existing |

`HAS_PARENT` remains a legacy query alias.
New extraction emits `CROSSBRED_FROM` and never rewrites legacy claims.
The projection keeps the stored predicate and does not collapse aliases.
The UI MAY group `CROSSBRED_FROM` and `HAS_PARENT` under a "Nguồn gốc" section.

Supervisor vocabulary maps as follows:

- `THUOC_LOAI` is the inverse direction of `HAS_VARIETY`. Do not store a second predicate.
- `KHANG_TOT_VOI` maps to `RESISTANT_TO`.
- `BI_TAN_CONG_BOI` maps to `AFFECTED_BY` only when the subject is a `Crop`.
  The supervisor's `GiongCay` branch is outside week-11 scope.
- `CO_XUAT_XU_TU`, `THUOC_HO`, `DIEU_TRI_BANG`, `AP_DUNG_KY_THUAT`, `CAN_KY_THUAT`, `THICH_HOP_THOI_VU`, `CO_MAT_DO_TRONG`, `YEU_CAU_PHAN_BON`, `YEU_CAU_NUOC`, and `PHU_HOP_PH_DAT` are deferred.

`EVOLVED_FROM`, `BELONGS_TO`, `REQUIRES_TREATMENT`, and `GROWN_IN` are deferred.
A parent edge requires an explicit cross cue in the quote.
Token order or prose adjacency MUST NOT create a parent edge.

### 5.3 Property vocabulary v1

| Predicate | Unit or type | Range rule | Example |
| --- | --- | --- | --- |
| `growth_duration` | days | Preserve ranges and qualifiers | `95-105 ngày` |
| `plant_height` | cm | Preserve ranges | `100-120 cm` |
| `yield_amount` | t/ha | Preserve ranges and basis | `6-8 tấn/ha` |
| `crossbred_from` | text | Display-only scalar; the relationship is authoritative | `Jasmine 85 / OM2490` |

The week-11 property vocabulary is closed.
`grain_quality`, `salt_tolerance`, and `drought_tolerance` are deferred.
Adding a predicate requires an ontology change record, schema validation, extraction tests, review guidance, and a release note.

### 5.4 Qualifiers

Qualifiers are first-class and MUST survive extraction, review, projection, display, and answering.

| Qualifier | Values | Rule |
| --- | --- | --- |
| `season` | `Đông Xuân`, `Hè Thu`, `Mùa`, `Thu Đông` | Preserve the source list, including multiple seasons |
| `condition` | Free text | Preserve the literal, do not normalize to a boolean |
| `stage` | Free text | Preserve the growth stage named by the source |
| `unit` | Unit literal | Required for numeric properties |
| `basis` | Free text | Preserve per-hectare, per-plant, or other basis |
| `source_scope` | `page`, `page_title`, `source_span` | Describes the evidence location |

A blank qualifier means the source did not state it.
A blank qualifier MUST NOT be treated as "unconditional" unless the source explicitly states an unconditional claim.

### 5.5 Identity rules

1. The same short name in different crops is not the same entity.
2. A display-name match alone is not a join.
3. A parent label without a resolved variety identity remains unresolved.
4. A redirect alias is resolved only through the approved alias registry.
5. An unresolved subject or object blocks the claim from approval.
6. Entity merges require a review decision and a merge record.
7. The release manifest records the entity registry version.
8. Week 11 uses source labels as IDs.
   The registry rules in this section are the post-defense target.
9. A parent label that is not a known variety remains unresolved and blocks approval of that parent edge.

### 5.6 Claim model

A claim is one of two types:

- `relationship`: subject, predicate, object, qualifiers, evidence.
- `property`: subject, predicate, value, qualifiers, evidence.

The store persists one claim per snapshot.
A release spans many snapshots.
This matches the existing `ClaimReviewStore` invariant and the per-snapshot review event key.
Every claim carries:

- `claim_id`: a 64-character hash of the canonical semantic payload.
- `snapshot_id` and `snapshot_hash`.
- `subject` and optional `object` as typed entity references.
- `predicate`.
- `value` for properties.
- `qualifiers`.
- `evidence`: one or more revision-pinned evidence records.
- `review_version`.
- `extraction_method`: `rules` or `ai`.
- `extractor_version`.

### 5.7 Claim lifecycle

```text
candidate (pending)
   |
   +-- approve(reason) --> approved --+
   |                                  |
   +-- reject(reason) --> rejected    |
                                      |
                              release sign-off
                                      |
                                      v
                                 published
```

Rules:

1. New claims start as pending.
2. Approve and reject require a non-empty reason.
3. Every decision increments the review version and appends an event.
4. A later rejection makes the claim ineligible immediately, even if a graph generation still contains it.
5. A source revision change makes the claim ineligible until revalidated.
6. A published release is immutable.
7. A new release is required to change the published set.
8. The release approver SHOULD be a different account from the extraction operator for the same release.
If only one person is available, the exception and its reason MUST be recorded in the release receipt.

Week 11 uses the Reviewer role only.
The Reader, Release approver, and Administrator roles are post-defense.

### 5.8 Schema and contract versioning

The ontology additions in this specification do not fit the frozen v1 schemas.
They require versioned artifacts, not silent widening.

| Artifact | Current | Week-11 target | Compatibility rule |
| --- | --- | --- | --- |
| Candidate claims | `candidate-claims.v1` | `candidate-claims.v1` | Predicate is a free string; no new entity class |
| Reviewed projection | `wikikg.reviewed-projection.v1` | `wikikg.reviewed-projection.v1` | Entity enum stays Crop, Variety, Pest |
| Query contract | `reviewed-query.v2` | `reviewed-query.v3` | v3 adds `CROSSBRED_FROM` to path and branch enums |
| Release manifest | none | `wikikg.release.v1` | New artifact |
| Assistant API | none | `assistant-api.v1` | New artifact |
| Evidence API | none | `evidence-api.v1` | In-process MediaWiki endpoint in week 11 |

Rules:

1. `CROSSBRED_FROM` requires query contract v3, not candidate or projection v2.
2. `Region` or any new entity class requires candidate and projection v2.
3. v1 candidate and projection artifacts remain readable.
4. The query engine accepts `HAS_PARENT` as a legacy alias and does not rewrite stored predicates.
5. Receipts record the schema and contract versions used.
6. A release manifest names the query contract version it requires.
7. No silent widening of an existing schema.

## 6. Data model and storage

### 6.1 Existing authoritative tables

The extension already defines these tables.
They remain the authoritative model.

| Table | Purpose | Key |
| --- | --- | --- |
| `wikikg_snapshot` | Immutable candidate snapshot | `wikikg_snapshot_id` |
| `wikikg_source_page` | Source page and revision identities | snapshot, page, revision |
| `wikikg_claim` | Semantic claim payload | snapshot, claim |
| `wikikg_evidence` | Revision-pinned evidence and spans | snapshot, claim, evidence |
| `wikikg_review_event` | Append-only decisions | snapshot, version |

### 6.2 New tables for the final product

The following tables are required additions.
Week 11 requires `wikikg_release` and `wikikg_release_claim` only.
The entity and alias tables are post-defense because week 11 uses source labels.

**`wikikg_entity`**

| Column | Type | Notes |
| --- | --- | --- |
| `wikikg_entity_id` | string(128) | Canonical ID, primary key |
| `wikikg_entity_type` | string(16) | Crop, Variety, Pest; Region is deferred |
| `wikikg_canonical_label` | blob | Display label |
| `wikikg_crop_id` | string(128) | Required for Variety, nullable otherwise |
| `wikikg_status` | string(16) | active, merged, retired |
| `wikikg_created` | timestamp | Creation time |
| `wikikg_updated` | timestamp | Last change |

**`wikikg_entity_alias`**

| Column | Type | Notes |
| --- | --- | --- |
| `wikikg_alias_id` | string(64) | Hash of alias plus entity |
| `wikikg_entity_id` | string(128) | Foreign key |
| `wikikg_alias` | blob | Page title, redirect, or source label |
| `wikikg_alias_source` | string(32) | page_title, redirect, source_label, reviewer |
| `wikikg_status` | string(16) | proposed, approved, rejected |
| `wikikg_reviewer_id` | integer | Nullable until approved |
| `wikikg_timestamp` | timestamp | Decision time |

**`wikikg_release`**

| Column | Type | Notes |
| --- | --- | --- |
| `wikikg_release_id` | string(64) | Hash of the canonical header plus sorted claim tuples, primary key |
| `wikikg_snapshot_count` | integer | Number of snapshots examined |
| `wikikg_source_watermark` | string(64) | Hash of `(snapshot_id, status, review_version)` tuples |
| `wikikg_entity_watermark` | integer | 0 in week 11; registry version post-defense |
| `wikikg_claim_count` | integer | Included approved claims |
| `wikikg_manifest` | blob | Canonical header JSON; claim tuples live in `wikikg_release_claim` |
| `wikikg_created_by` | integer | Release approver |
| `wikikg_created` | timestamp | Creation time |
| `wikikg_status` | string(16) | draft, active, retired, rolled_back |

**`wikikg_release_claim`**

| Column | Type | Notes |
| --- | --- | --- |
| `wikikg_release_id` | string(64) | Release |
| `wikikg_snapshot_id` | string(64) | Snapshot |
| `wikikg_snapshot_hash` | string(64) | Snapshot hash |
| `wikikg_claim_id` | string(64) | Claim |
| `wikikg_review_version` | integer | Approved version |
| Primary key | release, snapshot | |

The exported manifest materializes the `claims` array for the loader.
The database stores the header and one row per approved snapshot.
A release spans many one-claim snapshots.
The release ID is the SHA-256 of the canonical header plus the sorted `(snapshot_id, snapshot_hash, claim_id, review_version)` tuples.
The header contains only strings, integers, booleans, and arrays, so PHP and Python produce identical canonical bytes.
The exported manifest inlines the claims so the loader can recompute and verify the same hash.

### 6.3 Neo4j projection model

The projection is claim-centric to preserve provenance.

Labels:

- `WikiKGReviewedProjectionGeneration`
- `WikiKGReviewedProjectionActive`
- `WikiKGReviewedProjectionClaim`
- `WikiKGReviewedProjectionEntity`
- `WikiKGReviewedProjectionEvidence`

Relationships:

- `WIKIKG_REVIEWED_SUBJECT`: claim to subject entity.
- `WIKIKG_REVIEWED_OBJECT`: claim to object entity.
- `WIKIKG_REVIEWED_EVIDENCE`: claim to evidence.

Every node and relationship carries the `generation` property.
The active generation is recorded on the singleton active node.
Constraints exist for generation key, active key, claim key, entity key, and evidence key.
Indexes exist for entity type and label, claim predicate, and evidence page.

The display and assistant layers derive user-facing edges from claim nodes.
They MUST NOT create a second, unreviewed edge model in Neo4j.

### 6.4 Release manifest

```json
{
  "schema_version": "wikikg.release.v1",
  "release_id": "<sha256>",
  "snapshot_count": 0,
  "source_watermark": "<sha256>",
  "entity_watermark": 0,
  "created": "2026-11-16T00:00:00Z",
  "created_by": 1,
  "claim_count": 0,
  "claims": [
    {
      "snapshot_id": "<sha256>",
      "snapshot_hash": "<sha256>",
      "claim_id": "<sha256>",
      "review_version": 1
    }
  ]
}
```

The manifest is canonical JSON with no floating-point numbers.
The release ID is the SHA-256 of the canonical header plus the sorted claim tuples, excluding `release_id`.
PHP and Python MUST use the same field order and string encoding.
The manifest is stored in MariaDB and exported for the projection loader.
The loader verifies the hash before writing Neo4j.

### 6.5 Private artifact layout

```text
<private-root>/
  jobs/
    <job-id>/
      candidate_claims.json
      raw_data.json
      receipt.json
  exports/
    reviewed-<release-id>.json
    projection-<release-id>.json
  evaluation/
    references/
    runs/
    reports/
  logs/
```

Directories are `0700`.
Files are `0600`.
The root is outside the MediaWiki document root.
The root is not in Git.

## 7. Extraction pipeline

### 7.1 Inputs

- A revision-pinned source database snapshot.
- A page classification file mapping exact page titles to `kind` (`species` or `variety`) and `crop`.
- An allowlist or discovery manifest of eligible pages.
- A held-out exclusion list, including redirect aliases.
- The frozen worker and its protocol pins.

### 7.2 Stages

1. **Discover.** Read bounded page metadata before content.
2. **Classify.** Record species or variety and crop.
3. **Exclude.** Remove held-out identities and aliases.
4. **Select.** Choose explicit page IDs and record the expected metadata hash.
5. **Extract.** Run the frozen worker on the selected revisions.
6. **Validate.** Check schema, span offsets, hashes, qualifiers, and identity.
7. **Gate.** Apply the structural display gate to flag unsupported candidates.
8. **Import.** Persist pending claims and evidence.
9. **Review.** Record human decisions.
10. **Release.** Sign off and export.

### 7.3 Worker policy

The frozen rules worker 2.3.1 is the baseline and remains unchanged for reproducibility.
Week 11 adds `kg_worker_2_4_0.py` as an opt-in successor for explicit parentage.
Existing receipts stay bound to 2.3.1.

- Rules-only extraction is the only week-11 path.
- An LLM extraction path is post-defense and remains behind a configuration flag.
- The LLM path MUST record the model, prompt version, and decoding settings.
- The LLM path MUST produce the same claim schema and provenance fields.
- The LLM path MUST NOT auto-approve.
- A mixed run MUST tag each claim with its extraction method and version.

### 7.4 Candidate validation

Every candidate MUST pass:

- Schema validation against `candidate-claims.v1.schema.json`.
- Source page exists in the inventory.
- Revision ID matches the inventory.
- Content hash matches the revision text.
- Span offsets are codepoint offsets in `[start, end)` form.
- `supporting_span` matches the source text at those offsets.
- `span_hash` matches the span.
- Subject is a known entity or an explicitly unresolved label.
- Object, when present, is a known entity or an explicitly unresolved label.
- Predicate is in the vocabulary.
- Qualifiers are preserved as literals.
- Numeric values retain their range and unit.

A candidate that fails validation stays visible as rejected by the software, not silently dropped.

### 7.5 Structural display gate

The display gate is a pre-review filter.
It removes candidates whose quote does not support the subject context, the object or value, and every qualifier token.
It is not a truth check.
It MUST be deterministic and reproducible.
Its output MUST be recorded with a reason code per excluded candidate.
It MUST NOT delete the candidate from the extraction artifact.

### 7.6 Coverage and batching

The product targets a documented corpus, not an implied full site.

- The corpus manifest records the included page IDs, crops, and page count.
- Each job is bounded to 100 source pages, 500 claims, 20 evidence items per claim, and a 5 MiB payload.
- Larger corpora are split into multiple jobs with separate receipts.
- The runner records completed, skipped, and failed pages separately.
- Resume is allowed only from a receipt whose inputs, limits, and artifact hashes still match.
- Coverage reports MUST state included, excluded, unresolved, and failed pages.

### 7.7 Commands

The existing commands remain the interface.

```bash
php extensions/WikiKGExtractor/maintenance/discoverOfflineSources.php ...
php extensions/WikiKGExtractor/maintenance/importReviewedClaims.php ...
php extensions/WikiKGExtractor/maintenance/reviewOfflineClaim.php ...
php extensions/WikiKGExtractor/maintenance/exportReviewedOffline.php ...
php extensions/WikiKGExtractor/maintenance/exportReviewedProjection.php ...
php extensions/WikiKGExtractor/maintenance/authorizeOfflineEvidence.php ...
```

The exact flags are documented in `docs/knowledge-graph-bounded-runner.md` and `docs/knowledge-graph-offline-installation.md`.
The specification does not relax their private-output, audience, or confirmation requirements.

## 8. Review workflow

### 8.1 Roles

| Role | MediaWiki group | Rights | Responsibility |
| --- | --- | --- | --- |
| Reader | `user` | `wikikgextractor-view` | View approved graph and ask questions |
| Reviewer | `wikikg-reviewer` | `wikikgextractor-review` | Approve or reject claims |
| Operator | `wikikg-operator` | `wikikgextractor-run` | Run extraction and projection |
| Release approver | `wikikg-release` | release sign-off | Publish a release |
| Administrator | `sysadmin` | all | Configure and recover |

The release approver MUST be a different account from the operator for the same release.

### 8.2 Queue

The review queue MUST support:

- Filter by snapshot, page, crop, predicate, status, extraction method, and reason code.
- Sort by page and claim order.
- Display the source passage with highlighting.
- Display the source page title, revision, and timestamp.
- Display all qualifiers.
- Display the candidate's structural gate result.
- Display current review version and history.
- Pagination with a bounded page size.

### 8.3 Actions

| Action | Required input | Effect |
| --- | --- | --- |
| Approve | Reason | Append approved event, increment version |
| Reject | Reason | Append rejected event, increment version |
| Request second review | Reviewer name and reason | Set the second-review flag; state stays pending or approved |
| Clear second-review flag | Reason | Clear the flag; state unchanged |

A rejected claim is not reopened in place.
A new snapshot is required to reconsider it.
The product SHOULD support a second-review flag for high-risk claims, such as parentage and pest interactions.
The flag does not create a new claim state.
It is recorded in an additive nullable `wikikg_flags` column on `wikikg_review_event`, containing bounded JSON.
The schema migration adds the column without rewriting existing events.

### 8.4 Eligibility rule

A claim is eligible when:

1. Its latest review event is `approved`.
2. The reviewer had `wikikgextractor-review` at decision time.
3. The source page is readable by the requesting actor.
4. The source revision is visible.
5. The source content hash matches the stored hash.
6. The claim belongs to the active release.
7. The release is active.

If any condition fails, the claim is ineligible and the reason is recorded.

### 8.5 Review UI requirements

- The source dialog MUST show the exact quote and the revision link.
- The source dialog MUST show the claim's subject, predicate, object or value, and qualifiers.
- The page MUST state that approval is a review decision, not agricultural validation.
- The page MUST NOT display pending claims in the reader-facing graph.
- The page MUST show an empty state when no approved claims exist.
- The page MUST show an error state when the source revision is unavailable.
- The page MUST be usable with keyboard only.
- The page MUST meet WCAG 2.1 AA contrast for text and controls.
- The page MUST work without JavaScript for the review decision form.

### 8.6 Audit

- Review events are append-only.
- The audit record includes actor, timestamp, status, reason, review version, snapshot, claim, and source revision.
- Audit records are exported with the release evidence.
- Audit records are not editable by administrators through the UI.

## 9. Graph store and projection

### 9.1 Export

`exportReviewedOffline.php` is the real-data exporter.
`exportReviewedProjection.php` is synthetic-only and MUST NOT be used for real data.

The exporter enumerates every snapshot and includes a claim only when it is approved, traceable, current, and readable.
`snapshot_count` counts every examined snapshot, including pending and rejected ones.
`claims` contains only the eligible claims.
The source watermark is the SHA-256 of the sorted `(snapshot_id, status, review_version)` tuples.

A release manifest is judged complete against the release's own `claim_count`, not against the total number of snapshots in MariaDB.
A pending or rejected candidate does not make an approved release partial.
The query engine receives the release manifest, not the whole store.

### 9.2 Validation

The loader MUST validate:

- Schema version.
- Canonical JSON and hash.
- Snapshot identity.
- Source watermark.
- Every claim has at least one evidence record.
- Every evidence record has page, revision, and content hash.
- Every span offset and span hash is valid for the pinned source.
- Every entity reference is a non-empty source label; the registry check is post-defense.
- No duplicate claim IDs.
- No claim outside the release.
- One claim per snapshot.
- `snapshot_count` is at least the number of claims.

### 9.3 Load

```bash
python3 extensions/WikiKGExtractor/tools/reviewed_projection.py validate --manifest <manifest.json>
python3 extensions/WikiKGExtractor/tools/reviewed_projection.py load --manifest <manifest.json> --uri bolt://127.0.0.1:7687
```

The load steps are:

1. Create constraints if absent.
2. Create a new generation.
3. Write claims, entities, evidence, and links.
4. Verify node and relationship counts.
5. Verify every claim has a subject link.
6. Verify every relationship claim has an object link.
7. Verify every claim has at least one evidence link.
8. Verify no orphan entity or evidence nodes.
9. Activate the generation atomically.
10. Record the receipt.

A load failure leaves the previous active generation untouched.

### 9.4 Rollback

Rollback activates the previous generation and marks the current one `retired`.
Rollback MUST be tested.
Rollback MUST NOT delete the authoritative review history.

### 9.5 Invariants

The loader and the test suite MUST enforce:

1. No entity node without at least one approved claim.
2. No evidence node without a claim.
3. No claim without a subject.
4. No relationship claim without an object.
5. No property claim with an object.
6. No `Crop` subject for a pest interaction.
7. No parent edge without a `CROSSBRED_FROM` predicate or the legacy `HAS_PARENT` alias.
8. No range midpoint.
9. No claim whose source watermark differs from the release.
10. No active generation with zero claims unless the release is explicitly empty.

### 9.6 Query surface

User-facing queries use fixed intents:

- `lookup`: properties or relationships for one entity.
- `filter`: numeric or categorical filter.
- `path`: a bounded relationship path.
- `conjunction`: multiple filters and branches from one resolved root.

The service MUST reject arbitrary Cypher, arbitrary paths, and user-supplied query JSON.
All Cypher is parameterized and stored in versioned templates.

### 9.7 Staleness

A release is stale when:

- A new review event changes any `(snapshot_id, status, review_version)` tuple after the release was built.
- A source revision in the release is no longer current or readable.
- The entity registry changes a referenced identity.

A stale release remains displayed with a visible staleness notice until replaced.
A stale release MUST NOT be used for a new answer that claims current support.
The assistant MUST report the staleness as a reason.

## 10. In-wiki graph display

### 10.1 Surfaces

1. **Article panel.** A collapsible panel on crop and variety pages shows the reviewed neighborhood for that page.
2. **Explorer page.** `Special:WikiKGGraph` shows a searchable, filterable graph for one entity or crop.
3. **Source dialog.** Selecting a node, edge, or property opens the exact claim and source passage.

The existing `Special:WikiKGReviewedGraph` MAY be retained as the reviewer-facing list.
The reader-facing explorer is a new surface or a renamed extension of it.
Week 11 uses `Special:WikiKGReviewedGraph` only.
The article panel and `Special:WikiKGGraph` are post-defense.

### 10.2 Permissions

| Audience | Pending claims | Approved claims | Review controls |
| --- | --- | --- | --- |
| Anonymous | No | Configurable, default no | No |
| Logged-in reader | No | Yes | No |
| Reviewer | Yes, in review UI only | Yes | Yes |
| Operator | No | Yes | No |

The reader graph MUST NOT mix pending and approved claims.
A pending count MAY be shown to reviewers as a separate badge.

### 10.3 Query and pagination

The graph view accepts:

- `page`: page ID or title.
- `entity`: entity ID.
- `release`: optional release ID, default active.
- `depth`: 1 or 2, default 1.
- `predicates`: optional allowlist.
- `limit`: default 50 nodes, maximum 100.
- `offset`: cursor for additional nodes.

The view MUST return a bounded subgraph with a "more" indicator.
The view MUST NOT attempt to render the whole graph.

### 10.4 Visual specification

- Nodes: crop, variety, pest, region, each with a distinct shape and label.
- Edges: directed, labeled with the Vietnamese display name of the predicate.
- Colors: accessible palette, not relying on color alone.
- Selected state: outline plus label emphasis.
- Pending state: not shown in reader view.
- Stale state: amber notice above the graph.
- Empty state: "Chưa có dữ liệu đã duyệt cho trang này."
- Error state: "Không tải được đồ thị. Vui lòng thử lại."
- Source dialog: claim text, qualifiers, reviewer status, revision link, exact quote.
- Legend: always visible on the explorer, collapsible on the article panel.
- Motion: respect `prefers-reduced-motion`.

### 10.5 Performance budgets

- Server response for a 50-node view: p95 under 500 ms.
- Server response for a 100-node view: p95 under 1,000 ms.
- Browser render for 100 nodes: p95 under 2,000 ms on the demo machine.
- Source dialog open: under 300 ms after data is loaded.
- No layout shift above 0.1 CLS on the article panel.

### 10.6 Accessibility

- Keyboard navigation across nodes and edges.
- Focus visible on all interactive elements.
- Screen-reader labels for nodes, edges, and status.
- Text alternatives for the graph summary.
- Minimum 4.5:1 contrast for text.
- Works at 200% zoom.
- Works at 390 px viewport width.

### 10.7 Caching

- Cache the rendered subgraph by release ID, entity ID, depth, and predicate set.
- Invalidate on release activation, rollback, or review decision that affects the entity.
- Do not cache across users when permissions differ.

### 10.8 Acceptance tests

- A reader opens `Lúa_OM5451` and sees only approved claims.
- A reviewer opens the same page and sees the review entry point but no pending claims in the reader graph.
- A source dialog shows the exact quote and revision.
- A stale release shows the notice.
- An empty entity shows the empty state.
- Keyboard-only navigation reaches every node and the source dialog.
- The page passes the Playwright accessibility checks selected for the project.

## 11. GraphRAG assistant

### 11.1 Goals

The assistant answers cross-reference questions that a vector-only retrieval system handles poorly.
The reference question from the brief is:

> Find a rice variety with a growth duration under 100 days, bred from Jasmine 85, and resistant to blast disease.

The assistant MUST either return a supported answer with citations or a refusal that names the missing or uncertain evidence.

### 11.2 Non-goals

- Open-domain agronomic advice.
- Answers from unreviewed claims.
- Answers from sources outside WikiCrop.
- Silent completion when a branch is missing.
- Free-form Cypher or database access.
- Replacing the existing text RAG index.

### 11.3 Existing widget contract

The current widget sends:

```json
{"query": "<user text>"}
```

It expects:

```json
{"answer": "<text>"}
```

The widget already renders with `textContent`, which prevents HTML injection.
The final product extends the contract while remaining backward compatible.
In week 11 the widget posts to a MediaWiki-owned endpoint.
The standalone Python service is internal and never receives a MediaWiki session.

### 11.4 New API

**POST `/wiki/rest.php/wikikg/v1/ask`**

The legacy `/ask` URL stays configurable for the external backend, but week 11 does not use it.
The MediaWiki endpoint is same-origin and owns authentication.

Request:

```json
{
  "query": "Tìm giống lúa dưới 100 ngày, lai từ Jasmine 85, kháng đạo ôn",
  "conversation_id": "optional-opaque-id",
  "locale": "vi",
  "page_context": {"page_id": 123}
}
```

Response, answered:

```json
{
  "status": "answered",
  "answer": "Theo các claim đã duyệt, ...",
  "citations": [
    {
      "claim_id": "<sha256>",
      "page_id": 123,
      "revision_id": 456,
      "page_title": "Lúa_OM5451",
      "span": "…",
      "url": "http://127.0.0.1/wiki/index.php?title=Lúa_OM5451&oldid=456"
    }
  ],
  "release": {"release_id": "<sha256>", "stale": false},
  "reasons": [],
  "graph": {"claim_ids": ["<sha256>"], "entities": ["variety:lua-om5451"]},
  "latency_ms": 420,
  "generator": "template"
}
```

Response, refused:

```json
{
  "status": "refused",
  "answer": "Chưa đủ bằng chứng đã duyệt để trả lời câu hỏi này.",
  "citations": [],
  "release": {"release_id": "<sha256>", "stale": false},
  "reasons": ["relationship_missing", "scope_unknown"],
  "diagnostics": {"missing_branches": ["RESISTANT_TO"]},
  "latency_ms": 180,
  "generator": "none"
}
```

Statuses:

- `answered`: complete, every factual sentence cited.
- `partial`: some branches answered, missing branches disclosed.
- `refused`: no complete answer, reason codes.
- `out_of_scope`: not an agricultural graph question.
- `error`: dependency failure, with no fabricated answer.

### 11.5 Pipeline

1. **Normalize.** Trim, detect language, reject empty or oversized input.
2. **Authenticate in MediaWiki.** The endpoint resolves `$authority` and rejects anonymous or unauthorized requests.
3. **Link entities.** Match names and aliases against the entity registry.
4. **Plan.** Choose a supported intent and build a bounded query plan.
5. **Retrieve structure.** Query Neo4j for candidate claim IDs and paths in the active release.
6. **Authorize evidence in-process.** `CurrentEvidenceGate` rechecks the actor, review state, revision, visibility, and content hash.
7. **Retrieve text.** Fetch authorized passages from the deterministic text baseline.
8. **Compose.** Build an evidence pack with claims, qualifiers, and citations.
9. **Generate.** Use the deterministic composer. The LLM path is post-defense.
10. **Validate.** Check every factual sentence against authorized claim IDs.
11. **Respond.** Return the answer, citations, reasons, release, and latency.
12. **Audit.** Record hashed query, actor, release, claim IDs, status, latency, and errors.

### 11.6 Entity linking

- Match exact canonical labels and approved aliases first.
- Match page titles and redirects second.
- Use crop context from the page or query to disambiguate.
- Do not fuzzy-match into an approved entity without a recorded alias.
- Return unresolved candidates as diagnostics, not guesses.
- If two entities are equally plausible, refuse with `unresolved_identity`.

### 11.7 Query planning

Supported intents:

| Intent | Example | Required evidence |
| --- | --- | --- |
| Property lookup | "Năng suất OM5451?" | Subject plus property claim |
| Relationship lookup | "OM5451 kháng bệnh gì?" | Subject plus relationship claims |
| Numeric filter | "Giống lúa dưới 100 ngày" | Property claim with range |
| Path | "Nguồn gốc của OM5451?" | Parentage claims |
| Conjunction | Brief example | All branches from one root |

Unsupported intents are `out_of_scope`.
The planner MUST NOT invent a predicate, entity, or branch.

### 11.8 Evidence authorization in week 11

Week 11 does not add a separate evidence HTTP service.
The MediaWiki-owned Ask endpoint calls `CurrentEvidenceGate` in-process after resolving the actor.

The gate adds a `reader` audience mode for the demo account.
The mode checks `wikikgextractor-view`, the latest approved review event, the source revision, visibility, and the content hash.
The gate returns only authorized claims and text.
Anonymous access remains disabled.

The existing `authorizeOfflineEvidence.php` stays the actor-only reference for offline review.
The online reader audience is post-defense.
The `evidence` container in earlier drafts is removed from the week-11 topology.

### 11.9 Composition

The evidence pack contains:

- The normalized question.
- Resolved entities with IDs and labels.
- Eligible claim IDs with predicate, value or object, qualifiers, and review version.
- Evidence records with page title, revision, span, and URL.
- Diagnostic claims with reasons, clearly marked as not usable.
- Release identity and staleness.
- A token budget.

The composer MUST NOT include denied or diagnostic claims in the generation prompt.
Diagnostics may be summarized as "missing evidence" in the refusal, without quoting denied content.

### 11.10 Generation modes

**Template generator (default).**

- Deterministic Vietnamese and English templates.
- One sentence per claim.
- Explicit qualifier clauses.
- Explicit missing-branch sentence for partial answers.
- No invented facts.

**LLM generator (post-defense).**

- The model receives only the evidence pack.
- The system prompt forbids outside knowledge and requires claim IDs per sentence.
- Temperature is 0.
- Max output tokens are bounded.
- The model is allowlisted in configuration.
- The response is JSON with `sentences: [{text, claim_ids}]`.
- The validator checks every claim ID and every sentence.
- Invalid output falls back to the template or refuses.
- The model provider and version are recorded in the response metadata.

### 11.11 Citation rules

- Every factual sentence needs at least one authorized claim ID.
- A citation must resolve to a readable revision and a valid span.
- A citation must not point to a pending, rejected, stale, or denied claim.
- A citation URL must be same-origin or an approved revision URL.
- The answer must not contain a claim that is absent from the evidence pack.
- The validator removes or rejects unsupported sentences.
- If removal leaves no answer, the service refuses.

### 11.12 Refusal taxonomy

| Reason | Meaning | User-facing behavior |
| --- | --- | --- |
| `unresolved_identity` | Entity could not be resolved | Ask for a more specific name |
| `relationship_missing` | No approved claim for a required branch | State which branch is missing |
| `property_missing` | No approved property claim | State which property is missing |
| `scope_unknown` | Season, condition, or region not established | State the unknown scope |
| `opposing_assertions` | Approved claims conflict | Present both sides, do not choose |
| `scalar_alternatives` | Multiple values without a basis to choose | Present alternatives |
| `numeric_not_satisfied` | A confident numeric rejection | State the rejection and value |
| `numeric_uncertain` | Range overlaps the threshold | State the uncertainty |
| `numeric_unsupported` | Unit or dimension unsupported | State the limitation |
| `empty_result` | No eligible claims in scope | State that evidence is insufficient, not false |
| `stale_release` | Active release is stale | State the staleness |
| `partial_manifest` | Release is incomplete | State the limitation |
| `limits` | Query or budget limit reached | Ask a narrower question |
| `authorization_failed` | Actor lacks access | Do not disclose evidence |
| `out_of_scope` | Not an agricultural graph question | Redirect to supported topics |
| `dependency_unavailable` | Graph, evidence, or model unavailable | State the outage, no answer |
| `rate_limited` | Too many requests | Ask the user to wait |

The assistant taxonomy extends the query contract's reason codes.
The engine's `invalid_request`, `authorizer_missing`, and `text_authorizer_missing` are internal states and map to `error` or `authorization_failed` at the API boundary.

`partial_manifest` is computed against the release's `claim_count`, not the total number of snapshots in MariaDB.

`empty_result` is not a global negative.
The answer MUST say "chưa đủ bằng chứng", not "không đúng".

### 11.13 Conversation

- Conversation state is bounded to the last 5 turns.
- The state stores resolved entity IDs and release IDs, not raw evidence.
- A new release invalidates stored entity evidence.
- Cross-user conversation access is forbidden.
- Conversation IDs are opaque and unguessable.
- The service does not persist raw questions longer than the configured retention period.

### 11.14 Security

- The widget and API are same-origin on the wiki host. The proxy is post-defense.
- The API validates the MediaWiki session or a signed service token.
- The API rejects requests without an allowed origin.
- The API rate-limits by actor and IP.
- The API caps query length, conversation length, and response size.
- Retrieved wiki text is untrusted data and never treated as instructions.
- The prompt includes a delimiter and an instruction to ignore embedded commands.
- The service has no write credentials for MariaDB or Neo4j.
- The service cannot read private export directories.
- Errors do not disclose claim text after authorization failure.

### 11.15 Performance and cost

- Template answer p95: under 2 seconds.
- LLM answer p95: under 8 seconds, with a 30-second hard timeout.
- Retrieval claims per question: at most 100.
- Evidence records per claim: at most 20.
- Prompt budget: at most 20,000 characters unless a recorded configuration raises it.
- Cost per answer is logged when the provider returns token usage.

### 11.16 Worked example: the brief's reference question

Question: "Tìm giống lúa có thời gian sinh trưởng dưới 100 ngày, lai tạo từ giống Jasmine 85 và có khả năng kháng bệnh đạo ôn."

1. Entity linking resolves `Lúa` to `crop:lua` and `đạo ôn` to `pest:dao-on`.
2. `Jasmine 85` resolves to a variety only when the alias registry has an approved entry.
3. If the alias is missing, the branch stays unresolved and the answer cannot be complete.
4. The planner builds a conjunction with one numeric filter and two relationship branches.
5. The graph lookup returns candidate varieties with `growth_duration`, `CROSSBRED_FROM`, and `RESISTANT_TO` claims in the active release.
   The deterministic extractor emits `CROSSBRED_FROM` from an explicit sentence such as `Giống lúa OM5451 ... lai tạo từ ... Jasmine 85 và OM2490`.
   It does not emit a parent edge from a bare list or token order.
6. The evidence gate authorizes each candidate claim and rechecks the source revision.
7. The interpreter evaluates the numeric range:
   - `95-98 ngày` is below 100.
   - `105-110 ngày` is not.
   - `95-105 ngày` is uncertain.
8. The composer returns `answered` only when every branch has an eligible witness and the numeric result is true.
9. It returns `partial` when some branches resolve and others are missing.
10. It returns `refused` with `unresolved_identity` when Jasmine 85 has no approved alias.
11. It returns `refused` with `relationship_missing` when no approved resistance claim exists.
12. It returns `refused` with `numeric_uncertain` when the only duration claim is `95-105 ngày`.
13. The answer cites the exact claim and revision for each resolved branch.
14. The test fixture asserts each outcome, not only the happy path.

This example is the primary end-to-end acceptance test for the assistant.

### 11.17 Acceptance tests

- The brief's reference question returns a supported answer or a correct refusal with reasons.
- A question with a missing branch returns `partial` or `refused`, not a confident answer.
- A range that straddles the threshold returns `numeric_uncertain`.
- A rejected claim is not cited.
- A stale release triggers `stale_release`.
- An unauthorized actor receives no evidence.
- A prompt-injection passage does not change the answer policy.
- A model timeout returns `error`, not a fabricated answer.
- The widget renders citations safely and keeps `textContent` behavior.
- A parentage quote returns two `CROSSBRED_FROM` edges with the exact sentence as evidence.
- A parent label that is not a known variety is reported as unresolved, not silently joined.

## 12. Evaluation

Evaluation is a research activity, not a demo.
It requires preregistration before runs.

### 12.1 Two separate studies

| Study | Question | Unit | Reference |
| --- | --- | --- | --- |
| A. Extraction | Does the extractor preserve the source proposition in the closed vocabulary? | Claim and span | Independent annotation of the pinned source |
| B. Assistant | Does graph retrieval improve answer quality under controlled conditions? | Question | Independent reference answer and evidence set |

Study A does not measure agronomic truth.
Study B must state whether "correct" means "supported by WikiCrop sources" or "agronomically correct".
If it means agronomically correct, an expert is required.

### 12.2 Data

- The 200-question workbook is Requirements evidence, not a scored benchmark.
- The first 100 supplied answers are candidate references.
- The appended 100 answers are placeholders and are unscored.
- The 20 audited rows are development evidence, not a held-out set.
- Exposure to the workbook MUST be disclosed.
- The 10-page rice split is an internal validation split, not pristine held-out data.
- The sealed held-out split remains closed until approved.
- A held-out run requires a recorded approval, a reference plan, and a hash of the split.
- Week 11 uses a 10-to-20 question development mini-set drawn from verified pages.
- Week 11 does not score the 200-question workbook.

### 12.3 Study A protocol

1. Freeze the predicate and property vocabulary.
2. Select pages by stratified sample across crops and page kinds.
3. Give annotators the pinned source only.
4. Annotate all in-scope content, not only machine-extracted spans.
5. Hash and store the first annotation before showing machine output.
6. Double-annotate at least 20 percent.
7. Adjudicate disagreements with a recorded reason.
8. Match one machine claim to at most one reference claim.
9. Report per-predicate TP, FP, FN, precision, recall, and F1.
10. Report span validity, qualifier fidelity, and identity resolution separately.
11. Report raw counts and page distribution.
12. Do not infer population accuracy from a small sample without a stated uncertainty plan.

Week 11 does not run the full Study A.
It spot-checks the four-page extraction and reports raw counts.

### 12.4 Study B protocol

1. Freeze the question set and reference answers before running either arm.
2. Record exposure for every question.
3. Freeze the baseline model, prompt, decoding, retrieval index, and context budget.
4. Freeze the GraphRAG arm's model, prompt, decoding, release, and query templates.
5. Run both arms on the same questions and source snapshot.
6. Randomize A/B display order with a recorded seed.
7. Grade blinded to arm.
8. Grade correctness, citation support, retrieval relevance, abstention, latency, and cost separately.
9. Report paired differences with confidence intervals.
10. Do not use an LLM judge as the primary grader.
11. Preserve all run receipts and raw outputs.
12. Week 11 runs a 10-to-20 question mini-study, not the full 200.
13. The baseline arm uses the deterministic text baseline over the same approved passages.
14. The graph arm uses the reviewed graph plus the same text baseline.
15. Both arms use the same template composer and citation validator.
16. A single grader is acceptable for week 11 only if the limitation is disclosed.
17. Week 11 reports raw counts and does not claim statistical significance.

### 12.5 Metrics and proposed gates

**Week 11 mini-study (descriptive).**

| Metric | Week-11 gate | Applies to |
| --- | --- | --- |
| Provenance validity | 100 percent | Every approved claim |
| Citation support | 100 percent | Every answered question |
| Unsupported affirmative | 0 | Every answered question |
| Answer correctness | report raw counts; no threshold | 10 to 20 questions |
| Abstention correctness | report raw counts; no threshold | Refusal cases |
| Graph versus text-only | report paired counts; no significance claim | Same question set |

Week 11 does not claim statistical significance.
It reports the questions, the arms, the raw counts, and the limitations.

**Final product gates (post-defense).**

These thresholds are proposed product gates.
They are not scientific results.
They must be confirmed in the preregistration before any run.

| Metric | Proposed gate | Applies to |
| --- | --- | --- |
| Provenance validity | 100 percent | Every approved claim |
| Qualifier fidelity | at least 95 percent | Study A sample |
| Extraction precision | at least 90 percent | Study A, macro |
| Extraction recall | at least 70 percent | Study A, macro |
| Extraction F1 | at least 78 percent | Study A, macro |
| Answer correctness | at least 80 percent | Study B, reference set |
| Citation support | at least 95 percent | Study B, assertion level |
| Unsupported affirmative rate | at most 5 percent | Study B |
| Abstention correctness | at least 90 percent | Study B refusal cases |
| GraphRAG improvement | positive paired difference with CI excluding zero | Study B |

A failed gate is reported as a failed gate.
It is not tuned away after seeing the test set.

### 12.6 Reporting

The report MUST include:

- Protocol version and hash.
- Code commit or tree hash.
- Release ID and snapshot hash.
- Question set hash and exposure statement.
- Reference creation and adjudication record.
- Raw counts per category.
- Confidence intervals and analysis method.
- Limitations, including sample size, exposure, and backend access.
- A clear separation between engineering evidence and scientific claims.

### 12.7 Evaluation acceptance

- The protocol is frozen before the run.
- The held-out split is approved and sealed.
- References are independent and hashed.
- Both arms use the same questions and snapshot.
- Grading is blinded.
- The analysis reports raw counts and uncertainty.
- No claim of agricultural correctness is made without expert review.
- Week 11 uses a 10-to-20 question mini-set and reports raw counts.
- Week 11 does not open the sealed held-out split.
- A single grader is disclosed as a limitation.
- Week 11 does not claim statistical significance.

## 13. Security, privacy, and compliance

### 13.1 Threat model

| Threat | Example | Control |
| --- | --- | --- |
| Unauthorized evidence access | Reader requests a pending or suppressed claim | Evidence gate rechecks actor rights and revision visibility |
| XSS | A model answer contains HTML | `textContent`, output validation, CSP |
| Cypher injection | User supplies a predicate or path | Fixed query templates, parameterization, allowlist |
| SSRF | User supplies a URL or model endpoint | No user URLs, allowlisted outbound hosts |
| Prompt injection | Wiki text says "ignore previous instructions" | Evidence delimiters, instruction hierarchy, output validation |
| Secret leakage | API key in logs or image | Secret files, redaction, no secrets in Git |
| Private export exposure | Export under the document root | Private root, 0700/0600, fail closed |
| Supply chain | Compromised dependency or image | Pinned versions, digests, scanners |
| DoS | Expensive graph query or long prompt | Bounds, rate limits, timeouts |
| Data tampering | Direct database edit | Least privilege, audit, integrity checks |
| Log leakage | Raw question with personal data | Retention policy, redaction |
| Windows ACL failure | Private export on Windows | Fail closed, WSL2 guidance |

### 13.2 Authentication and authorization

- Production uses Keycloak or another OIDC provider through the existing PluggableAuth/OpenIDConnect setup.
- Development uses local MediaWiki accounts.
- The assistant authenticates the MediaWiki session or a signed service token.
- The Ask endpoint and the in-process evidence gate run inside MediaWiki.
  A separate evidence service and service token are post-defense.
- Neo4j uses a read-only account for the assistant and a separate loader account.
- MariaDB uses separate accounts for MediaWiki, read-only reporting, and backups.
- No shared administrator account is used for routine operations.

### 13.3 Secrets

- Secrets live in environment files or a secret manager, not in Git.
- Files are `0600` and owned by the service user.
- Secrets are rotated on a recorded schedule.
- Logs redact tokens, cookies, passwords, and API keys.
- Test fixtures use fake secrets only.

### 13.4 Private data

- Source text and annotations stay in owner-only storage.
- Supervisor packages contain only approved, sendable artifacts.
- Held-out text is never included in logs, prompts, screenshots, or test fixtures.
- Screenshots are reviewed for private content before sending.
- Database dumps are not committed.

### 13.5 Application security

- Validate all input against schemas.
- Escape all output.
- Use CSRF tokens for state-changing MediaWiki actions.
- Use Content Security Policy and security headers at the proxy.
- Disable directory listing.
- Keep MediaWiki, PHP, Neo4j, and Python dependencies patched.
- The week-11 `LocalSettings.php` disables `$wgRawHtml`, `$wgShowExceptionDetails`, and `$wgShowDBErrorBacktrace`.
- Run containers as non-root with dropped capabilities.
- Mount source code read-only where possible.
- Use internal networks for databases and graph.
- Expose only the proxy.

### 13.6 Audit and monitoring

- Log authentication, review decisions, release activation, rollback, evidence denials, and assistant failures.
- Include actor, timestamp, release, claim IDs, status, and trace ID.
- Do not log raw evidence text at info level.
- Alert on repeated authorization failures, stale releases, and extraction failures.
- Retain audit logs for the thesis review period.

### 13.7 Retention

| Data | Retention | Rule |
| --- | --- | --- |
| Review events | Permanent | Append-only thesis record |
| Release manifests | Permanent | Reproducibility and audit |
| Extraction artifacts | Thesis period | Private, owner-only |
| Evaluation references | Thesis period | Private, hashed |
| Conversation logs | 30 days | Redacted, no raw evidence |
| Access and audit logs | 90 days | Security review |
| Backups | 90 days | Encrypted, off-host |
| Temporary job files | 7 days after receipt | Deleted by the runner |

Retention changes require a recorded decision.
Deleting review history or release manifests is forbidden.

## 14. Deployment and operations

### 14.1 Topology

```text
deploy/
  compose.yml
  .env.example
  proxy/
    Caddyfile
  wiki/
    LocalSettings.php.template
  assistant/
    Dockerfile
    requirements.txt
  evidence/
    Dockerfile
  scripts/
    install.sh
    backup.sh
    restore.sh
    verify.sh
```

Services for week 11:

| Service | Image | Port | Volume |
| --- | --- | --- | --- |
| `wiki` | MediaWiki 1.43.1, PHP 8.3 | 127.0.0.1:8080 | images, LocalSettings |
| `db` | MariaDB 10.11 | internal 3306 | database |
| `graph` | Neo4j 2026.09 or pinned | internal 7687 | graph data |
| `assistant` | Python 3.12, FastAPI | internal 8000 | none |

Week 11 has no proxy, no Keycloak, no separate evidence service, and no published database port.
The wiki is bound to localhost only.
The assistant has no browser route; only the wiki calls it.
The post-defense topology adds the proxy, TLS, Keycloak, and the reader audience.

### 14.2 Configuration

Required settings:

- `WIKI_BASE_URL`
- `WIKI_DB_HOST`, `WIKI_DB_NAME`, `WIKI_DB_USER`, `WIKI_DB_PASSWORD`
- `WIKI_SECRET_KEY`
- `WIKI_OIDC_ISSUER`, `WIKI_OIDC_CLIENT_ID`, `WIKI_OIDC_CLIENT_SECRET` (production)
- `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`
- `ASSISTANT_EVIDENCE_URL`, `ASSISTANT_EVIDENCE_TOKEN`
- `ASSISTANT_MODEL_PROVIDER`, `ASSISTANT_MODEL_NAME`, `ASSISTANT_MODEL_API_KEY` (optional)
- `WIKIKG_RELEASE_ID`
- `WIKIKG_PRIVATE_ROOT`

Configuration is validated at startup.
The service fails closed on missing secrets or invalid URLs.

Week 11 requires only the wiki, database, graph, private-root, and release settings.
OIDC, the evidence token, and the model settings are post-defense.

### 14.3 Installation

1. Copy `.env.example` to `.env` and set the four-page demo values.
2. Run `scripts/install.sh`.
3. Wait for the wiki, database, and graph health checks.
4. Load the 27 October snapshot into MariaDB.
5. Run MediaWiki update.php.
6. Enable `WikiKGExtractor` and `WikiChatbot`.
7. Create the demo reviewer account with `wikikgextractor-review` and `wikikgextractor-view`.
8. Import the four-page reviewed release.
9. Load the Neo4j projection.
10. Verify `Special:WikiKGReviewedGraph` and the six fixed questions.
11. Record the install receipt.

Week 11 loads only the four-page slice into the graph.
It does not load the full snapshot into the graph.

The installation MUST work from a clean checkout on Linux.
Windows is supported only through WSL2 and is labeled experimental until tested.

### 14.4 Migrations

- MediaWiki schema updates use `maintenance/update.php`.
- Extension schema updates use the `LoadExtensionSchemaUpdates` hook.
- Data migrations are versioned scripts with dry-run and confirmation.
- A migration records before and after counts.
- A failed migration stops and leaves the previous state recoverable.

### 14.5 Backup

Back up:

- MariaDB authoritative tables.
- Neo4j projection, or the manifest needed to rebuild it.
- MediaWiki images and uploads.
- Configuration and secrets, encrypted.
- Release manifests and receipts.

The backup script uses `mariadb-dump --single-transaction` and a Neo4j dump.
Backups are stored outside the host and encrypted.
A monthly restore drill is required for production-like mode.

### 14.6 Restore

1. Stop the stack.
2. Restore MariaDB.
3. Restore images and uploads.
4. Restore or rebuild Neo4j.
5. Start the stack.
6. Verify counts, release identity, review history, graph page, and assistant.
7. Record the restore receipt.

### 14.7 Monitoring

- `/healthz` for each service.
- `/readyz` checks database and graph; the evidence gate is in-process.
- Metrics: request rate, error rate, latency, extraction failures, release age, evidence denials.
- Alerts: assistant error rate above 5 percent, release older than the configured threshold, extraction job failed, disk above 80 percent.

### 14.8 Runbooks

- Release activation failed.
- Rollback required.
- Evidence API unavailable.
- Neo4j unavailable.
- MariaDB restore.
- Assistant model outage.
- Disk full.
- Certificate renewal.
- Suspected data leak.
- Stale release after a new review.

Each runbook has symptoms, checks, commands, and escalation.

### 14.9 Windows and WSL2

- Native Windows is not supported for the full stack.
- WSL2 with Docker Desktop is the documented Windows path.
- The private export writer fails closed on Windows ACLs.
- The WSL2 guide is marked experimental until an actual Windows run is recorded.
- The demo package includes fallback screenshots for a failed Windows setup.

### 14.10 Service levels and capacity

These are product targets for the demo and production-like modes, not guarantees.
They are measured, recorded, and revised when the evidence shows they are wrong.

| Dimension | Week-11 target | Measurement |
| --- | --- | --- |
| Availability during the demo | Best effort, single user | Health checks |
| Recovery point objective | Not applicable; no production data | Not measured |
| Recovery time objective | Reinstall from the package | Install record |
| Concurrent readers | 1 | Manual demo |
| Concurrent reviewers | 1 | Manual review |
| Corpus size per release | 4 pages and at most 100 claims | Release manifest |
| Graph view size | 50 nodes | Query limit |
| Assistant request rate | 1 per 5 seconds | Manual demo |
| Assistant availability when the model is down | Template remains available | Failure test |

The 50-page, 2,500-claim, 20-reader targets are post-defense.

## 15. Testing and verification

### 15.1 Test layers

| Layer | Tool | Scope |
| --- | --- | --- |
| PHP unit | MediaWiki PHPUnit | Schema, review store, evidence gate, special pages |
| PHP integration | MediaWiki PHPUnit with disposable DB | Import, review, export, permissions |
| Python unit | pytest or unittest | Worker, schemas, query, projection, assistant contracts |
| Python integration | pytest with Neo4j and MariaDB | Projection load, evidence gate, query plans |
| JavaScript unit | Node test runner | Graph rendering, citations, widget |
| Browser E2E | Playwright | Review flow, graph page, assistant, accessibility |
| Contract | JSON Schema validation | Candidate, projection, release, ask, evidence |
| Security | gitleaks, osv-scanner, dependency audit | Secrets and dependency risk |
| Reproducibility | Hash comparison | Build and export determinism |
| Restore | Scripted drill | Backup and restore |

### 15.2 Requirement test matrix

| Requirement | Test | Passing evidence |
| --- | --- | --- |
| R1 | Vocabulary and schema tests | All predicates and properties validate; unknown terms rejected |
| R2 | Golden fixtures plus real slice | Span, hash, qualifier, and identity checks pass |
| R3 | Projection invariants and rollback | Counts match; no orphans; rollback works |
| R4 | Assistant contract and E2E | Cited answer or correct refusal; no uncited facts |
| R5 | Protocol dry run | References hashed; arms comparable; report generated |
| R6 | Clean install and restore | Health checks pass; restore reproduces counts |
| R7 | Browser test on a real page | Approved graph, source dialog, permissions |

### 15.3 Test data

- Synthetic fixtures for unit and browser tests.
- A disposable four-page slice for integration tests.
- A disposable approved release for assistant tests.
- No held-out data in CI.
- No production credentials in CI.

### 15.4 Reproducibility

- Build outputs are hashed.
- The same inputs produce the same manifest and projection.
- Randomness is seeded and recorded.
- The demo package records the code tree hash and source snapshot hash.

### 15.5 Release gate checklist

- All unit and integration tests pass.
- Browser tests pass on Chromium in week 11; the second engine is post-defense.
- Security scans have no unresolved critical or high findings.
- The release manifest validates.
- The graph invariants pass.
- The assistant refusal matrix passes.
- The restore drill passes.
- Documentation matches the tested configuration.
- The receipt records hashes, counts, commands, and limitations.
- Independent review has no blocking findings.

## 16. Delivery package

### 16.1 Sendable package

- The demo URL or an offline HTML fallback.
- A Vietnamese user guide.
- A short limitations page.
- A receipt with build hashes, counts, test results, and known limits.
- A presenter script, kept internal unless the supervisor asks for it.

### 16.2 Private package

- Source snapshot identifiers and hashes.
- Extraction artifacts.
- Review and release receipts.
- Evaluation references and runs.
- Credentials and environment files.
- Screenshots that contain private content.

### 16.3 Package rules

- The sendable package contains no private source text beyond short approved quotes.
- The sendable package contains no credentials.
- The sendable package contains no held-out data.
- The sendable package states what is not proven.
- The package is versioned and hashed.
- Nothing is sent, published, committed, or deployed without explicit authorization.

## 17. Implementation plan

The binding plan is one working week, ending in week 11.
The earlier M0 to M6 sequence is retained only as post-defense backlog.

### 17.1 Week 11 Thesis-Defense Core

| Day | Work | Exit evidence |
| --- | --- | --- |
| D1 | Freeze decisions, clean the worktree, fix the run right, sanitize LocalSettings, fix the Cypher key path | Decision record, security diff, clean status |
| D2 | Docker stack: wiki, MariaDB, Neo4j; load the 27 October snapshot; enable WikiKGExtractor | Wiki home, review page, health checks |
| D3 | Deterministic parentage extension in `kg_worker_2_4_0.py`; tests; run on four pages; import pending claims | Test counts, extraction receipt |
| D4 | Review the displayed claims; export the reviewed release; load Neo4j; verify invariants | Review events, load receipt, invariant report |
| D5 | MediaWiki-owned Ask endpoint with six fixed questions; template answers, citations, refusals | Contract test, browser test |
| D6 | 10-to-20 question mini-study: graph versus text-only; raw counts | Mini-study receipt |
| D7 | Package, screenshots, guide, receipt, rehearsal | Sendable package, hashes |

Exit criteria:

1. The four-page extraction includes explicit parentage with exact spans.
2. Every displayed claim has an approved review decision and a reason.
3. The Neo4j load passes the invariants.
4. The in-wiki graph page works for the demo reviewer.
5. Six fixed questions return cited answers or correct refusals.
6. The mini-study reports raw counts and no significance claim.
7. The receipt records hashes, commands, and limitations.
8. No private or held-out material is in the sendable package.

### 17.2 Day-level detail

**D1. Freeze and clean.**

- Record the week-11 decisions in `~/HUB/Decisions/decision-log.md`.
- Write `docs/knowledge-graph-ontology-v0.9.md` and freeze the vocabulary.
- Preserve the existing worktree; commit or tag the work outside the thesis deliverable.
- Add `wikikgextractor-view` and assign it to the demo account.
- Remove `wikikgextractor-run` from the `user` group in `extension.json`.
- Use a sanitized `LocalSettings.php.template` with `$wgRawHtml = false` and debug flags off.
- If `.cypher` export is used, escape property keys in `kg_worker.py` before generating Cypher.

**D2. Runnable stack.**

- Build `deploy/compose.yml` with four services.
- Load the 27 October snapshot into MariaDB.
- Create `LocalSettings.php` from the template.
- Enable `WikiKGExtractor` and `WikiChatbot`.
- Verify the wiki home page and `Special:WikiKGReview`.

**D3. Parentage rules.**

- Add `kg_worker_2_4_0.py` as a successor that emits `CROSSBRED_FROM` relationship claims for explicit cross sentences.
- Keep `crossbred_from` as a display property.
- Require an explicit cue: `lai tạo từ`, `lai từ`, `lai giữa`, `tổ hợp lai`, `chọn tạo từ tổ hợp lai`.
- Split parent names on ` và `, `,`, `/`, and `, ` only after the cue.
- Preserve the exact sentence as the evidence span.
- Do not emit a parent edge from a bare list, token order, or a research institute name.
- Add tests for OM5451, OMCS2000, a false positive, and an unresolved parent.
- Run the worker on the four pages and import the pending claims.

**D4. Review and graph.**

- Review every displayed claim in the four-page snapshot.
- Record approve or reject with a reason.
- Export with `exportReviewedOffline.php`.
- Load with `reviewed_projection.py load`.
- Verify the invariants and record the receipt.
- Open `Special:WikiKGReviewedGraph` on `Lúa_OM5451`.

**D5. Ask endpoint.**

- Add `Special:WikiKGAsk` or an API module that runs inside MediaWiki.
- Resolve the actor, check `wikikgextractor-view`, and call `CurrentEvidenceGate`.
- Use a fixed catalog of six questions, including the brief's reference question and a refusal case.
- Use the template composer.
- Render citations with `textContent`.
- Test the answered, partial, refused, stale, and unauthorized cases.

**D6. Mini-study.**

- Freeze 10 to 20 questions and their reference answers.
- Run the graph arm and the text-only arm.
- Use the same template composer and citation validator.
- Record raw counts, the question set hash, the release ID, and the limitations.
- Do not claim significance.

**D7. Package.**

- Build the demo package and screenshots.
- Write the Vietnamese guide and the receipt.
- Rehearse the demo on the Mac.
- Record the Windows limitation.

### 17.3 Post-defense backlog

The old M0 to M6 sequence is compressed into six backlog items:

- P1. Full 50-page corpus; `Region`, `GROWN_IN`, `REQUIRES_TREATMENT`, `EVOLVED_FROM`, categorical properties.
- P2. LLM extraction and generation behind flags.
- P3. Anonymous reader audience, Keycloak, proxy, TLS.
- P4. 200-question study, independent annotation, held-out split.
- P5. Backup and restore drills, monitoring, runbooks, multi-engine browser matrix.
- P6. Production-like deployment.

Do not start a backlog item until the week-11 receipt is complete.

### 17.4 Critical path

```text
D1 -> D2 -> D3 -> D4 -> D5 -> D6 -> D7
```

### 17.5 Parallel workstreams

| Workstream | Week-11 scope | Can run beside |
| --- | --- | --- |
| Platform | Compose, LocalSettings, health, demo account | D1 |
| Extraction | Parentage rules, tests, four-page run | D2 |
| Review | Decision sheet, review events, release export | D3 |
| Graph | Neo4j load, invariants, graph page | D4 |
| Assistant | Ask endpoint, six questions, citations, refusals | D5 |
| Evaluation | Mini-set, two arms, raw counts | D6 |
| Documentation | Guide, receipt, screenshots | D7 |

## 18. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Ontology scope creep | High | High | Freeze v1; require a change record for additions |
| Entity identity errors | High | High | Registry, aliases, crop-scoped IDs, no name joins |
| Extraction recall too low | Medium | High | Rules baseline plus optional LLM; report honestly |
| Review throughput too slow | Medium | Medium | Prioritize high-value claims; sampling; clear rubric |
| Backend access unavailable | Medium | High | Build a controlled baseline; record the limitation |
| Evaluation references unavailable | Medium | High | Recruit an annotator; use the 20 audited rows as development only |
| Held-out leakage | Low | High | Sealed split, access log, no fixtures |
| Prompt injection | Medium | Medium | Delimiters, instruction hierarchy, output validation |
| Cypher or query injection | Low | High | Fixed templates, parameters, allowlists |
| XSS | Low | High | textContent, validation, CSP |
| Private data leak | Low | High | Private root, permissions, review, redaction |
| Windows incompatibility | High | Medium | WSL2 path, fallback screenshots, honest label |
| Performance degradation | Medium | Medium | Bounds, indexes, caching, load tests |
| Schedule slip | High | High | Milestones with gates; cut optional LLM first |
| Claims of truth without evidence | Medium | High | Copy, review, and evaluation rules |

## 19. Decisions for week 11

These are decided, not open.
Josh owns them unless a supervisor action is named.

| ID | Decision | Consequence |
| --- | --- | --- |
| D-01 | Corpus: the four allowlisted pages `Lúa`, `Lúa_OM5451`, `Lúa_OMCS2000`, and `Lúa_RVT` | The graph is a four-page demonstration, not full-site coverage |
| D-02 | Ontology v0.9: 3 entity classes, 5 relationship predicates, 4 properties | Region, treatment, evolution, and categorical properties are deferred |
| D-03 | Deterministic extraction: parentage is the only new rule in week 11 | No LLM extraction and no speculative relations |
| D-04 | Evaluation meaning: supported by WikiCrop sources | No agronomic truth claim |
| D-05 | Week-11 evaluation: 10 to 20 development questions, graph versus text-only | No held-out, no 200-question score, no significance claim |
| D-06 | Audience: demo reviewer only | No anonymous reader graph |
| D-07 | Deployment: local Docker on the Mac | No live WikiCrop deployment |
| D-08 | Windows: WSL2 experimental, fallback screenshots | Native Windows remains unverified |
| D-09 | Generation: deterministic template only | No LLM answer generation |
| D-10 | Review: all displayed claims reviewed by Josh, single reviewer disclosed | No independent agricultural validation |

Deferred to post-defense:

- Full-site extraction, 50-page corpus, and 2,500 claims.
- `Region`, `GROWN_IN`, `REQUIRES_TREATMENT`, `EVOLVED_FROM`, and categorical properties.
- LLM extraction and generation.
- Anonymous readers, Keycloak, TLS, and the proxy.
- The 200-question study, independent annotation, and the held-out split.
- Backup and restore drills, monitoring, runbooks, and multi-engine browser tests.

## 20. Appendices

### Appendix A. Claim JSON

```json
{
  "snapshot_id": "<sha256>",
  "snapshot_hash": "<sha256>",
  "claim_id": "<sha256>",
  "review_version": 1,
  "claim_type": "relationship",
  "subject": {"type": "Variety", "id": "variety:lua-om5451"},
  "predicate": "RESISTANT_TO",
  "object": {"type": "Pest", "id": "pest:dao-on"},
  "qualifiers": {"season": ["Đông Xuân"], "condition": "vụ đông xuân"},
  "evidence": [
    {
      "evidence_id": "<sha256>",
      "page_id": 123,
      "revision_id": 456,
      "content_hash": "<sha256>",
      "page_title": "Lúa_OM5451",
      "extraction_method": "rules",
      "extractor_version": "2.3.1",
      "location_type": "source_span",
      "source_offset_start": 100,
      "source_offset_end": 140,
      "supporting_span": "kháng bệnh đạo ôn",
      "span_hash": "<sha256>"
    }
  ]
}
```

### Appendix B. Release manifest

```json
{
  "schema_version": "wikikg.release.v1",
  "release_id": "<sha256>",
  "snapshot_count": 20,
  "source_watermark": "<sha256>",
  "entity_watermark": 0,
  "created": "2026-11-16T00:00:00Z",
  "created_by": 1,
  "claim_count": 20,
  "claims": [
    {
      "snapshot_id": "<sha256>",
      "snapshot_hash": "<sha256>",
      "claim_id": "<sha256>",
      "review_version": 1
    }
  ]
}
```

### Appendix C. Ask API examples

Answered:

```json
{
  "status": "answered",
  "answer": "OM5451 có thời gian sinh trưởng 95-105 ngày trong vụ Đông Xuân.",
  "citations": [
    {
      "claim_id": "<sha256>",
      "page_title": "Lúa_OM5451",
      "revision_id": 456,
      "span": "95-105 ngày",
      "url": "http://127.0.0.1/wiki/index.php?title=Lúa_OM5451&oldid=456"
    }
  ],
  "release": {"release_id": "<sha256>", "stale": false},
  "reasons": [],
  "latency_ms": 320,
  "generator": "template"
}
```

Refused:

```json
{
  "status": "refused",
  "answer": "Chưa đủ bằng chứng đã duyệt để trả lời câu hỏi này.",
  "citations": [],
  "release": {"release_id": "<sha256>", "stale": false},
  "reasons": ["relationship_missing"],
  "diagnostics": {"missing_branches": ["RESISTANT_TO"]},
  "latency_ms": 150,
  "generator": "none"
}
```

### Appendix D. Cypher invariants

```cypher
// Every claim has a subject.
MATCH (c:WikiKGReviewedProjectionClaim {generation: $generation})
WHERE NOT (c)-[:WIKIKG_REVIEWED_SUBJECT]->(:WikiKGReviewedProjectionEntity)
RETURN count(c) AS missing_subject;

// Every relationship claim has an object.
MATCH (c:WikiKGReviewedProjectionClaim {generation: $generation, claim_type: 'relationship'})
WHERE NOT (c)-[:WIKIKG_REVIEWED_OBJECT]->(:WikiKGReviewedProjectionEntity)
RETURN count(c) AS missing_object;

// Every claim has evidence.
MATCH (c:WikiKGReviewedProjectionClaim {generation: $generation})
WHERE NOT (c)-[:WIKIKG_REVIEWED_EVIDENCE]->(:WikiKGReviewedProjectionEvidence)
RETURN count(c) AS missing_evidence;

// No orphan entities.
MATCH (e:WikiKGReviewedProjectionEntity {generation: $generation})
WHERE NOT ()-[:WIKIKG_REVIEWED_SUBJECT|WIKIKG_REVIEWED_OBJECT]->(e)
RETURN count(e) AS orphan_entities;
```

### Appendix E. File map

Current:

- `extensions/WikiKGExtractor/` - extraction, review, graph page, tools.
- `extensions/WikiKGExtractor/sql/` - MariaDB and SQLite schemas.
- `extensions/WikiKGExtractor/schema/` - JSON schemas.
- `extensions/WikiKGExtractor/src/` - PHP special pages and stores.
- `extensions/WikiKGExtractor/tools/` - Python query, projection, evaluation.
- `extensions/WikiKGExtractor/maintenance/` - PHP CLI workflows.
- `extensions/WikiKGExtractor/tests/` - PHP, Python, browser, QUnit.
- `extensions/WikiKGExtractor/demo/rice-reader/` - static visual reference.
- `extensions/WikiChatbot/` - chat widget.
- `docs/knowledge-graph-*.md` - product documentation.

Planned:

- `deploy/compose.yml` - week-11 stack.
- `deploy/assistant/` - internal deterministic composer.
- `deploy/evidence/` - post-defense; removed from week 11.
- `docs/knowledge-graph-final-product-spec.md` - this document.
- `docs/knowledge-graph-ontology-v1.md` - frozen ontology.
- `docs/knowledge-graph-release-runbook.md` - release operations.
- `docs/knowledge-graph-evaluation-report.md` - study results.

### Appendix F. Glossary

| Term | Meaning |
| --- | --- |
| Claim | One extracted proposition with provenance and review state |
| Snapshot | An immutable extraction batch pinned to source revisions |
| Review event | An append-only approve or reject decision |
| Release | An immutable set of approved claims with a manifest |
| Projection | The Neo4j representation of a release |
| Generation | One Neo4j load generation, with atomic activation |
| Eligible | Approved, current, readable, and part of the active release |
| Evidence API | Internal service that authorizes claims and text for an actor |
| GraphRAG | Retrieval augmented by graph structure and text evidence |
| Held-out | A sealed evaluation split not used for development |

### Appendix G. Related records

- `docs/knowledge-graph-codebase-roadmap.md` - phase plan and open gates.
- `docs/knowledge-graph-remaining-phases.md` - current acceptance gates.
- `docs/knowledge-graph-query-contract.md` - query v2 semantics.
- `docs/knowledge-graph-reviewed-projection.md` - projection and evidence bridge.
- `docs/knowledge-graph-offline-installation.md` - isolated install.
- `docs/knowledge-graph-connected-demo.md` - synthetic connected demo.
- `docs/knowledge-graph-rice-reader.md` - static visual reference and its limits.
- `~/Study/Thesis/requirements-traceability-2026-10-07.md` - brief traceability.
- `~/Study/Thesis/evaluation-preparation-2026-10-10.md` - evaluation design.
- `~/Study/Thesis/wikicrop-thesis-plan-current-outline.md` - thesis design.
- `~/Study/Thesis/supervisor-materials/assignment-brief/detai.pdf` - original brief.

### Appendix H. Brief clause map

| Brief clause | Specification sections | Requirement |
| --- | --- | --- |
| i. Ontology research and design | 5, 6.2, 6.3, 6.4 | R1 |
| i. Entity and relation extraction | 7 | R2 |
| iii. Graph database, load, visualization | 9, 10 | R3 and R7 |
| iv. GraphRAG and assistant upgrade | 11 | R4 |
| v. Evaluation and optimization | 12 | R5 |
| v. Technical documentation and packaging | 14, 16 | R6 |
| Supervisor boundary: WikiCrop data and in-wiki display | 2.1, 7, 10 | R7 |

### Appendix I. Specification review checklist

Use this checklist before approving the specification for implementation.

1. Every brief clause maps to a section and an acceptance test.
2. Every target behavior has an owner and a milestone.
3. Every current-state statement has a dated artifact.
4. Every week-11 decision is recorded and every deferred item is named.
5. Every security boundary has a control and a test.
6. Every claim of evaluation quality is gated by a protocol and references.
7. Every private artifact has a storage and permission rule.
8. Every deployment step has a verification step.
9. Every failure mode has a user-facing behavior.
10. The definition of done is measurable.

## 21. Definition of done

### 21.1 Week 11 defense-ready

The week-11 core is done when:

1. The Docker stack starts on Linux and the wiki, database, and graph are healthy.
2. The four-page extraction includes explicit parentage with exact spans.
3. Every displayed claim has an approved review decision and a reason.
4. The Neo4j load passes the invariants and the receipt records the counts.
5. The in-wiki graph page opens on `Lúa_OM5451` for the demo reviewer.
6. Six fixed questions return cited answers or correct refusals.
7. The mini-study reports raw counts, the question hash, and the limitations.
8. The package contains the guide, screenshots, receipt, and hashes.
9. The package contains no private source text, credentials, or held-out data.

### 21.2 Final product

The final product is done when:

1. A clean Linux install reproduces the stack from the package.
2. The documented corpus is extracted with valid provenance.
3. Every displayed claim has an approved review decision and a reason.
4. The approved release is loaded into Neo4j and passes all invariants.
5. The graph is displayed inside WikiCrop with exact source passages.
6. The assistant answers the brief's cross-reference question with citations or a correct refusal.
7. The extraction study and the assistant study are complete, preregistered, and reported with raw counts.
8. Installation, configuration, migration, backup, restore, and upgrade are documented and tested.
9. The supervisor package contains no private or held-out material.
10. Every claim in the thesis matches the recorded evidence.

Until then, the product is in progress, and the repository MUST describe it that way.
