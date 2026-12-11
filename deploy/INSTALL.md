# Install and operate WikiCrop

For someone who has not built this system.
Two install paths: use a delivered image, or build from source.
Every command is copy-pasteable and states the directory it runs from.

Measured host for this revision: macOS 26.6.2 arm64, Docker 28.5.1, Compose
v2.40.3. Linux is expected to work; Windows is untested and recorded separately.

## 1. Prerequisites

| Requirement | Check | Expected |
| --- | --- | --- |
| Docker Engine or Desktop | `docker version --format '{{.Server.Version}}'` | 28.x or newer |
| Compose v2.24 or newer | `docker compose version` | v2.24+, needed for `!reset` in the prebuilt override |
| Free disk | `df -h ~ \| tail -1` | 5 GiB for a build, 2 GiB for a delivered image |
| Free port | `lsof -nP -iTCP:${WIKI_PORT:-8080} -sTCP:LISTEN` | no output |
| Snapshot dump | `ls -lh /path/to/mediawiki_20261027.sql` | about 73 MB |

The demo image is `linux/amd64`.
On an arm64 host Docker runs it under emulation, which works but is slower.
On Linux, use an amd64 host or accept the same emulation.

## 2. Prepare the directory

Copy the release tree to a work directory and enter `deploy/`.
The check tools live under `extensions/WikiKGExtractor/`, not under `deploy/`.
Keep a copy of the two check files inside `deploy/` so one command form works everywhere.
All commands below run from `deploy/` unless a step says otherwise.

```bash
mkdir -p ~/wikicrop && cd ~/wikicrop
# copy the release here: deploy/ and extensions/WikiKGExtractor/
ls deploy/compose.yml deploy/INSTALL.md \
   extensions/WikiKGExtractor/tools/ask_live_check.py \
   extensions/WikiKGExtractor/protocol/week-11-questions.v1.json
cd deploy
mkdir -p tools protocol
cp ../extensions/WikiKGExtractor/tools/ask_live_check.py tools/
cp ../extensions/WikiKGExtractor/protocol/week-11-questions.v1.json protocol/
```

If you received only `deploy/`, copy the same two files from the release into
`deploy/tools/` and `deploy/protocol/`.

## 3. Configure

```bash
cp .env.example .env
chmod 600 .env
```

Edit `.env`. Every `replace-me` must change; the stack refuses to start otherwise.

| Variable | Meaning |
| --- | --- |
| `WIKI_PORT` | Host port for the wiki; default 8080 |
| `WIKI_DB_NAME` | Database name; `wikicrop` |
| `WIKI_DB_USER` | Database user; `wikicrop` |
| `WIKI_DB_PASSWORD` | Database password; choose a long random value |
| `WIKI_DB_ROOT_PASSWORD` | MariaDB root password; choose a different long value |
| `WIKI_SECRET_KEY` | MediaWiki secret; long random value |
| `WIKI_UPGRADE_KEY` | MediaWiki upgrade key; random value |
| `WIKI_ENABLE_WIKIKG` | `1` loads the extractor and its pages; `0` serves a plain wiki |
| `NEO4J_PASSWORD` | Neo4j password; long random value |
| `WIKIKG_UID`, `WIKIKG_GID` | Host user and group so bind mounts stay writable; `id -u`, `id -g` |

`id -u` and `id -g` are 501 and 20 on this macOS host, and 1000 and 1000 on most Linux hosts.

## 4. Local settings and writable directories

```bash
mkdir -p private/images private/cache private/exports private/import
cp wiki/LocalSettings.php.template private/LocalSettings.php
chmod 700 private
chmod 600 private/LocalSettings.php
```

`private/` holds the local settings, images, cache, exports, and import inputs.
It is ignored by Git and must never be packaged.

## 5. Choose the image

### 5.1 Delivered image

Load the image if it arrives as a tar archive:

```bash
docker load -i /path/to/wikicrop-week11-wiki.tar
```

Confirm the digest before trusting it:

```bash
docker image inspect wikicrop-week11-wiki:latest --format '{{.Id}}'
```

Expected for this revision:
`sha256:49ae780e68b5c5492fc2659c61c83447d5096b5c23f7f40609ca4d1c2253bda9`.
A different digest means a different build; record it and do not call it the same release.

### 5.2 Build from source

From the repository root, not from `deploy/`:

```bash
cd ..
docker build -f deploy/wiki/Dockerfile -t wikicrop-week11-wiki:latest .
cd deploy
```

The build downloads MediaWiki 1.43.1 and checks its SHA-256, installs the pinned Python
requirements, and copies the extension.
It needs several GiB of free disk.

## 6. Start

Define one helper for every later command. It works in bash and zsh:

```bash
dc() { docker compose -f compose.yml -f compose.prebuilt.yml --env-file .env "$@"; }
dc up -d
dc ps
```

Source build:

```bash
docker compose -f compose.yml --env-file .env up -d
docker compose -f compose.yml --env-file .env ps
```

Expected: `db` and `graph` are `healthy`; `wiki` is `running`; the wiki publishes
the port in `WIKI_PORT` (default 8080).
Before the snapshot is imported, the entry page returns HTTP 500 with
"Cannot access the database"; that is expected until section 7.

If a project name was used before, its named volumes still hold the old database and
its old root password. Use a fresh project name, or remove only that project's volumes
after confirming they are not needed. A stale volume produces
`Access denied for user 'root'@'localhost'` during import, not a clean first-run.

To run beside another stack on the same host, give this install its own project name and
port. `compose.yml` sets `name: wikicrop-week11`; the `-p` flag overrides it.

```bash
export WIKI_PORT=8090                  # replace with your free port
export PROJECT=wikicrop-second         # replace with your project name
dc() { docker compose -p "$PROJECT" -f compose.yml -f compose.prebuilt.yml --env-file .env "$@"; }
dc up -d
dc ps
docker compose ls    # the new project must appear, not only wikicrop-week11
```

Use the same `PROJECT` and `WIKI_PORT` for every later `dc` call and for `BASE` in
section 10. Do not redefine `dc()` without them.

The prebuilt override moves the internal subnets to `10.98.0.0/24` and `10.98.1.0/24`
so the two stacks do not collide. For a third concurrent stack, export unique free
ranges before `dc up`, for example:

```bash
export WIKI_SUBNET_INTERNAL=10.97.0.0/24
export WIKI_SUBNET_EDGE=10.97.1.0/24
```

## 7. Load the wiki

The database starts empty.
Import the snapshot, then let MediaWiki apply its schema updates.

Use the `dc()` helper from section 6; do not redefine it, or an isolated `-p` is lost.

```bash
dc exec -T db sh -c \
  'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE"' \
  < /path/to/mediawiki_20261027.sql
dc exec wiki php maintenance/run.php update --quick
```

`update --quick` also creates the extension tables through `LoadExtensionSchemaUpdates`.

Confirm the wiki content and the extension tables:

```bash
dc exec -T db sh -c \
  'mariadb -u root -p"$MARIADB_ROOT_PASSWORD" "$MARIADB_DATABASE" -N -e \
   "select count(*) from page; show tables like \"wikikg%\";"'
```

Expected: `865` pages, then five `wikikg%` tables.

## 8. Create the operator account

```bash
dc exec wiki php maintenance/run.php createAndPromote --sysop --force WikiCropAdmin '<local-password>'
```

Store the password only in `private/sysop.txt` with mode 600; never commit it.

## 9. Load the demo claims (needed for Ask)

Skip this section for a plain wiki.
The Ask demo answers five of six questions only when the 45 candidate claims and the
four parentage approvals are loaded.

Put these files in `private/import/`:

| File | SHA-256 |
| --- | --- |
| `candidate_claims.json` | `f6132b986a2f23b926a19666cadb87dfcaa1a3b6185090884f6c2933034e9351` |
| `raw_data.json` | `2f009412e77a4befdcdf92ee7e77f5957a4d022f05effa8ea0178a92c8c19ee0` |
| `corpus-manifest.demo-four-page.json` | `13e18dda995160ad7724a73af92677692342f6eb093adade9ea5a22fd9667ca4` |

The import refuses artifacts that are not private. Set the directory and files to
owner-only mode, then run the import as the host user that owns them:

```bash
chmod 700 private/import
chmod 600 private/import/*
```

`dc exec` runs as root by default; pass the host IDs explicitly so the ownership check
passes:

Dry run first:

```bash
dc exec --user "$(id -u):$(id -g)" -T wiki \
  php extensions/WikiKGExtractor/maintenance/importReviewedClaims.php \
  --actor WikiCropAdmin --audience actor-only --offline-only \
  --corpus-manifest /private/wikicrop/import/corpus-manifest.demo-four-page.json \
  --manifest-sha256 13e18dda995160ad7724a73af92677692342f6eb093adade9ea5a22fd9667ca4 \
  --claims /private/wikicrop/import/candidate_claims.json \
  --raw-data /private/wikicrop/import/raw_data.json \
  --document-root /var/www/html
```

Expected: `{"status":"dry_run","claim_count":45}`.
Repeat with `--confirm-import` appended to persist the claims.

Approve these four claims in `Special:WikiKGReview` as `WikiCropAdmin`:

| Claim ID | Relation |
| --- | --- |
| `75c316f707e7d4cca83a3f788d22b17931cdbb4e80d514107f49167bc07d3ea1` | OM5451 to Jasmine 85 |
| `ab161dcbdeeb4fc471bbc89e9cb9c029ccca7b4a59e6ad3466a2fdeb63419292` | OM5451 to OM2490 |
| `89650bf972fd81d55165540db03831d7baf3ef8dda59282868c198acbe32a7b6` | OMCS2000 to MRC19399 |
| `9d4cb21e7c87a758b2baac0d9ad2dafe5abeeac94af128aa2fb9972de2af0e02` | OMCS2000 to OM1723 |

The same four decisions are in `parentage-review.json`, which is input data and is not
shipped in the public package. If your input set includes `apply_reviews.php`, run it as
the host user:

```bash
dc exec --user "$(id -u):$(id -g)" -T wiki php /private/wikicrop/import/apply_reviews.php
```

Expected output: four `approved <claim-id> snapshot=<id>` lines.
Otherwise use the review page.
Expected after approval: 4 approved, 41 pending.

## 10. Verify

Set one base URL so an isolated port is tested, not the live stack:

```bash
BASE="http://127.0.0.1:${WIKI_PORT:-8080}"
```

| Check | Command | Expected |
| --- | --- | --- |
| Entry page | `curl -s -o /dev/null -w '%{http_code}\n' "$BASE/w/index.php/Main_Page"` | `200` |
| Review page, signed out | `curl -s -o /dev/null -w '%{http_code}\n' "$BASE/w/index.php/Special:WikiKGReview"` | `200` with a permission message |
| Ask page, signed out | `curl -s -o /dev/null -w '%{http_code}\n' "$BASE/w/index.php/Special:WikiKGAsk"` | `200` with a permission message |
| Ask, six questions | `python3 -B tools/ask_live_check.py --catalog protocol/week-11-questions.v1.json --base-url "$BASE" --user WikiCropAdmin --password-file private/sysop.txt --json` | `matched 5`, `total 6`, exit 1 |
| Stack state | `dc ps` | `db` and `graph` healthy, `wiki` running |

Ask exits 1 on 5 of 6 by design.
`om5451-growth-duration` is refused because its claim is pending, not because the install failed.

## 11. Operate

```bash
dc logs --tail 100 wiki     # application log
dc restart wiki             # restart one service
dc stop                     # stop, keep containers and data
dc up -d                    # start again
dc down                     # remove containers, keep named volumes
```

Never add `-v` unless you intend to delete the database and graph volumes.
`down` without `-v` preserves both.

## 12. Recover

**Database down.** `Main_Page` returns HTTP 500 with "Cannot access the database".
Start it and wait for healthy:

```bash
dc start db
dc ps
```

**Wiki down.** The browser gets a connection error; `curl` returns HTTP 000 and exit 7.
Start it:

```bash
dc start wiki
```

**Port busy.** Stop the other process or set `WIKI_PORT` to a free port; do not silently
move the demo port without telling the operator.

**Wrong password.** Login fails with `login failed: Failed`; the account is not locked.
Retry with the value in `private/sysop.txt`.

## 13. Provenance

- Image: `wikicrop-week11-wiki:latest`, digest recorded in section 5.1.
- Environment facts and gaps: `ENVIRONMENT.md`, in this directory.
- Build inputs: `build-inputs.sha256`; verify with `./check-deploy.sh --release`.
  Plain `./check-deploy.sh` checks syntax and merged config and does not fail while the
  candidate tree is still moving.
- Release identity: `release-identity.json`; verify with `./check-release-identity.sh`.
- Demo package hashes: `receipt.json` and `verify.sh` in the separate
  `week11-demo-package-2026-11-16` directory, not in this install workspace.

A package `verify.sh` PASS is an integrity check, not a claim that this install is the
release that produced the reported results.
For that, compare the image digest and the release identity.
