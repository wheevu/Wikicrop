# WikiCrop Knowledge Graph Release & Operations Runbook

- Covers: Full-product topology (`wiki`, `db`, `graph`, `assistant`, optional `proxy`)
- Scripts: `deploy/scripts/{install.sh,backup.sh,restore.sh,verify.sh}`

---

## 1. Architecture Summary

- `db` (`mariadb:10.11`): Authoritative store for MediaWiki content, claim snapshots (`wikikg_snapshot`, `wikikg_source_page`, `wikikg_claim`, `wikikg_evidence`), append-only review events (`wikikg_review_event`), entity registry (`wikikg_entity`, `wikikg_entity_alias`), and releases (`wikikg_release`, `wikikg_release_claim`).
- `graph` (`neo4j:2026.09.0`): Read-only projection organized by immutable `WikiKGReviewedProjectionGeneration` and atomic `WikiKGReviewedProjectionActive` epoch switch.
- `wiki` (`deploy/wiki/Dockerfile`): MediaWiki 1.43.1 + `WikiKGExtractor` + `WikiChatbot`. Owns authentication, `CurrentEvidenceGate` in-process authorization (`reader` and `reviewer` audiences), `Special:WikiKGGraph`, `Special:WikiKGReview`, Article Panel (`BeforePageDisplay`), and `POST /w/rest.php/wikikg/v1/ask`.
- `assistant` (`deploy/assistant/Dockerfile`): Internal-network FastAPI GraphRAG & BM25 service with `/healthz`, `/readyz`, `/ask`. Never receives browser cookies or write DB credentials.
- `proxy` (optional `profiles: ["proxy"]`, `deploy/proxy/Caddyfile`): TLS termination and security headers on `:8443`.

---

## 2. Standard Procedures

1. **Install:** `cd deploy && cp .env.example .env` (set strong passwords), then `./scripts/install.sh`.
2. **Sync Entities & Publish Release:**
   - `php maintenance/run.php WikiKGExtractor:manageEntityRegistry --action=sync-from-claims --reviewer=<reviewer>`
   - `php maintenance/run.php WikiKGExtractor:manageRelease --action=publish --actor=<reviewer> --document-root=/var/www/html --output=/private/wikicrop/exports/release.json`
   - `python3 extensions/WikiKGExtractor/tools/reviewed_projection.py load --manifest /private/wikicrop/exports/release.json --uri bolt://graph:7687`
3. **Backup & Restore:**
   - `./scripts/backup.sh` -> writes MariaDB single-transaction dump, manifests, and `SHA256SUMS` under `deploy/private/backups/`.
   - `./scripts/restore.sh deploy/private/backups/<dir>` -> verifies checksums, restores DB, runs `update.php --quick`, records restore receipt.
4. **Verify Health:** `./scripts/verify.sh`.

---

## 3. Incident Runbooks (§14.8)

- **Stale Release after New Review (`review_watermark_changed`):** Re-run `manageRelease --action=publish` and reload Neo4j generation; until then the UI displays an amber staleness warning and `/rest.php/wikikg/v1/ask` refuses current answers with `stale_release`.
- **Release Activation Failed:** Existing active generation and active pointer remain unchanged; inspect stderr of `reviewed_projection.py` and MariaDB `wikikg_release` status.
- **Rollback Required:** Run `php maintenance/run.php WikiKGExtractor:manageRelease --action=rollback --release-id=<sha256>` and `python3 extensions/WikiKGExtractor/tools/reviewed_projection.py rollback --generation=<sha256> --uri bolt://graph:7687`. Review history is untouched.
- **Neo4j Unavailable:** `/readyz` returns HTTP 503; MediaWiki review store and `/w/rest.php/wikikg/v1/ask` return structured `dependency_unavailable` refusal cleanly with zero fabricated claims.
- **Assistant Model Outage:** If Gemini API key is expired/throttled/unreachable, the service automatically falls back to deterministic Vietnamese template synthesis with zero uncited facts.
- **Suspected Private Data Leak:** Rotate DB/Neo4j/secret keys in `deploy/.env`, purge unauthorized exports under `deploy/private/exports/`, inspect Apache and REST logs.
