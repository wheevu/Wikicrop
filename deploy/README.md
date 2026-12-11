# WikiCrop Full-Corpus KG & GraphRAG Local Stack (`deploy/`)

This directory deploys the 4-service thesis stack (`wiki` MediaWiki 1.43.1 on `127.0.0.1:8092`, `db` MariaDB 10.11, `graph` Neo4j, and `assistant` FastAPI GraphRAG + Gemini reranker). Requires Docker Engine + Docker Compose v2.24+.

## Quick start (Full-Corpus stack on port `8092`)

```bash
cd deploy
cp .env.example .env
# Fill MariaDB/Neo4j passwords and GEMINI_API_KEY in .env
mkdir -p private/full-images private/full-cache private/exports
cp wiki/LocalSettings.php.template private/LocalSettings.full.php

# Build the base MediaWiki image required by wiki/Dockerfile.full, then launch all 4 services
docker build -f wiki/Dockerfile -t wikicrop-week11-wiki:latest ..
docker compose -p wikicrop-full -f compose.yml -f compose.full.yml --env-file .env up -d --build
docker compose -p wikicrop-full -f compose.yml -f compose.full.yml --env-file .env ps
```

Then import the private WikiCrop SQL snapshot (`mediawiki_20261027.sql`) into `db`, run `php maintenance/run.php update --quick` on `wiki`, and load the reviewed Cypher export (`reviewed_full_corpus_wikicrop_full_import.cypher`, delivered outside public GitHub) into `graph` via `cypher-shell`. Access the wiki at `http://127.0.0.1:8092/w/index.php/Main_Page`.

---

## Earlier Week-11 base deploy reference (`compose.yml`, port `8080`)

This is the D2 local stack for the week-11 defense core.
It runs MediaWiki 1.43.1, MariaDB 10.11, and Neo4j on localhost.
It also serves the D5 Ask endpoint when `WIKI_ENABLE_WIKIKG=1`.
It does not include a proxy, Keycloak, or production hardening.

## Services

| Service | Purpose |
| --- | --- |
| `wiki` | MediaWiki 1.43.1 with `WikiKGExtractor` |
| `db` | MariaDB for the wiki and the review store |
| `graph` | Neo4j for the reviewed projection |

The wiki is bound to `127.0.0.1:8080` only.
The database and graph are on an internal Docker network and publish no host port.

## Prepare

```bash
cd deploy
cp .env.example .env
# Edit .env and replace every replace-me value.
mkdir -p private/images private/cache private/exports
cp wiki/LocalSettings.php.template private/LocalSettings.php
chmod 700 private
chmod 600 private/LocalSettings.php
```

The `private/` directory holds the local settings, images, cache, exports, and later the reviewed manifest.
It is ignored by Git.

## Build and start

```bash
docker compose -f compose.yml --env-file .env build wiki
docker compose -f compose.yml --env-file .env up -d
docker compose -f compose.yml --env-file .env ps
```

The wiki is at `http://127.0.0.1:8080/w/index.php/Main_Page`.

## Load the wiki

Load the 27 October snapshot into MariaDB before running the MediaWiki updater.
Use a disposable copy. Do not point this stack at a live database.

```bash
docker compose -f compose.yml --env-file .env exec -T db sh -c \
  'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE"' \
  < /path/to/mediawiki_20261027.sql
docker compose -f compose.yml --env-file .env exec wiki \
  php maintenance/run.php update --quick
docker compose -f compose.yml --env-file .env exec wiki \
  php maintenance/run.php createAndPromote --sysop --force <username> <password>
```

`update.php` applies the core patches the older dump predates and creates the extension tables through `LoadExtensionSchemaUpdates`.
Confirm them with `SHOW TABLES LIKE 'wikikg%';` on the same database.

## Enable the extensions

`WIKI_ENABLE_WIKIKG=1` in `.env` loads `WikiKGExtractor` and its review page; `0` serves a plain wiki.
Restart after changing it:

```bash
docker compose -f compose.yml --env-file .env up -d wiki
```

`WikiChatbot` has no load line and stays absent for D2.

Then open:

```text
http://127.0.0.1:8080/w/index.php/Special:WikiKGReview
```

## Expected checks

| Check | Expected |
| --- | --- |
| `docker compose -f compose.yml config` | exits 0; run from `deploy/`, where Compose auto-loads `.env` |
| `docker compose -f compose.yml --env-file .env ps` | `wiki`, `db`, `graph` healthy |
| `curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/w/index.php` | `200` |
| `curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/w/index.php/Special:WikiKGReview` | `302` signed out, `200` as the sysop |
| `curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/w/index.php/Special:WikiKGAsk` | `200` signed out with a permission error, `200` with the six-question form as the sysop |
| `SELECT COUNT(*) FROM page;` | non-zero, matching the loaded snapshot |
| `SHOW TABLES LIKE 'wikikg%';` | snapshot, claim, evidence and review-event tables |
| `docker compose -f compose.yml config` output for `db` and `graph` | no published ports; only `127.0.0.1:8080` on `wiki` |

## Authorization

No live deployment is authorized.
This stack is a local, single-reviewer demonstration on the Mac; nothing here authorizes a public, shared, or supervisor-facing WikiCrop instance.

## D4 reviewed projection

The parentage worker is `extensions/WikiKGExtractor/bin/kg_worker_2_4_0.py`.
The review sheet is generated privately with:

```bash
python3 extensions/WikiKGExtractor/tools/parentage_review_sheet.py \
  --source-package /path/to/source-package.json \
  --output /path/to/private/parentage-review.json
```

After the human review decisions, export and load the reviewed projection with the existing
`exportReviewedOffline.php` and `reviewed_projection.py` workflow.
The graph URI inside the compose network is `bolt://graph:7687`.

## D5

D5 adds the WikiCrop-owned Ask endpoint and the six-question catalog.
D2 intentionally leaves the chatbot off.

## Limits

This is a local demonstration stack, not a production deployment.
It has no TLS, no proxy, no Keycloak, no backup or restore drill, and no anonymous reader graph.
Native Windows is not supported; use WSL2 and expect the same limits.
`WINDOWS-REHEARSAL.md` stages the PowerShell path: the static package is host-independent,
the live stack is unverified on Windows.
