# Connected synthetic question demo

This demo shows questions answered from a small, invented knowledge graph inside a disposable MediaWiki site.
It connects MediaWiki, Neo4j, and the existing question interpreter.

**This is an engineering demo, not the finished WikiCrop assistant.**
Its articles and review decisions are simulated.
It does not call an LLM, `/ask`, or `/ingest`, and it does not prove agricultural accuracy.
The original thesis requirements still apply.

For Windows, use the [WSL2 setup guide](knowledge-graph-windows-demo.md).
That path has not been tested on Windows.

## What you can show

Sign in as a reviewer and open `Special:WikiKGSyntheticQuestions`.
Choose one of the prepared questions to see evidence, source revisions, and any reasons the answer is blocked.
The form works without JavaScript.

Useful examples:

- **Supported question.** A variety meets a duration condition and has the requested parent and pest-resistance relationships.
- **Uncertain range.** 95-105 days cannot be treated as entirely below 100 days.
- **Wrong root.** The system must not combine relationships from two different varieties into one answer.
- **Missing relationship.** Missing evidence does not mean the agricultural statement is false.

Only an account with the reviewer right can use this page.
The page is disabled by default and also requires the guarded synthetic runtime, the disposable SQLite database, and private fixture files.
It uses the signed-in account, not a submitted actor name.
Users choose from a fixed catalog; they cannot supply their own graph server, paths, query JSON, or Cypher.

## Run on a POSIX system

Use Docker with Compose v2, Python 3.10 or newer, and Node/npm.
Run as a normal user, not root.
The first build needs internet access.

Before running, prepare:

- A **new** absolute demo root outside the checkout and web document root, under a private directory.
- The existing pinned corpus metadata file in a user-owned `0700` directory, with file mode `0600`.
  Keep this file private and do not substitute another corpus or held-out page text.
- A free loopback port from 1024 to 65535.

From the repository root, replace the placeholders and run:

```sh
umask 077
DEMO=extensions/WikiKGExtractor/demo/synthetic/questions/run.py
ROOT='<new absolute path under a private directory>'
METADATA='<absolute path to pinned metadata>'
export WIKIKG_HTTP_PORT='<free loopback port>'

python3 -B "$DEMO" setup --private-root "$ROOT" \
  --corpus-manifest "$METADATA" --synthetic-only
python3 -B "$DEMO" start --private-root "$ROOT" --synthetic-only
python3 -B "$DEMO" serve --private-root "$ROOT" --synthetic-only
```

The relay stays in the foreground and prints a local URL.
Open it, sign in as `Synthetic reviewer`, and read the password from `$ROOT/wiki/reviewer-password`.
Do not put the password in command arguments or shell history.
Then open `Special:WikiKGSyntheticQuestions`.

If Docker's automatic network pools are exhausted, do not delete existing networks or change Docker settings.
Check Docker networks and host routes, then add `--subnet '<unused private IPv4 /24>'` to the setup command.
The runner saves that choice for later actions.

## Stop the demo

Press Ctrl-C to stop the foreground relay.
From another terminal in the repository root, use the same root:

```sh
DEMO=extensions/WikiKGExtractor/demo/synthetic/questions/run.py
ROOT='<the same absolute demo root>'
python3 -B "$DEMO" stop --private-root "$ROOT" --synthetic-only
```

Stopping does not erase the databases, graph volumes, exports, credentials, or logs.
If stop refuses, do not bypass its ownership checks or stop unrelated services.

## Verify separately

The verifier changes synthetic review or source state and stops the wiki and graph.
**Do not run it on the root reserved for a demo.**
Set up, start, and serve a separate fresh root first.

Install `@playwright/test` version 1.63.0 and its browser before starting that runtime.
In a second terminal, use the new root and the absolute path to its `cli.js`:

```sh
DEMO=extensions/WikiKGExtractor/demo/synthetic/questions/run.py
ROOT='<separate verification root>'
PLAYWRIGHT='<absolute path to @playwright/test/cli.js>'
python3 -B "$DEMO" verify --private-root "$ROOT" \
  --playwright-cli "$PLAYWRIGHT" --synthetic-only
```

Require exit code 0 **and** `status=passed` and `cleanup=passed` in `$ROOT/connected/final-report.json`.
Stop the foreground relay with Ctrl-C afterward.
Keep the output files; do not reset or reuse the modified root for a clean demo.

The scenarios cover supported evidence, wrong roots, cross-crop names, unresolved relationships, uncertain ranges, missing scope, conflicting claims, and missing relationships.
They also cover incomplete exports, rejected claims, changed sources, lost permission, and an unavailable graph.
Verification uses real MediaWiki, Neo4j, and browser requests; it must not replace them with a mock authorizer or canned response.

## How the demo is isolated

The fixture has 37 directly stored claims across 12 invented articles, plus nine claims from the frozen workflow.
The direct claims are separate and are not attributed to the extractor.
The 46 evidence entries stay below the existing 50-entry authorization limit.
Expected results are in `demo/synthetic/questions/scenarios.json`.

MediaWiki remains the authority for source revisions, visibility, permissions, and review decisions.
Neo4j stores a projection; the reader checks the selected export against the graph and rechecks MediaWiki authorization.
It does not fall back to the export when Neo4j is unavailable.
The graph is read using fixed parameterized queries, not user-supplied Cypher.
Read routing is not a database security role and does not prove the graph account has no write access.

The containers use an internal network and do not publish a database port.
Browser access is through a host-loopback relay.
Passwords stay in private files or the graph process environment.
The Docker `receipt-state` volume holds receipts because host-file sharing can lack the required locking behavior.
The demo does not change the production chatbot configuration.

## What has been checked

On 2026-10-27, a fresh macOS synthetic runtime returned the supported example in a browser and refused a signed-out visitor.
The supported, numeric-uncertainty, and split-root scenarios also matched their expected results through the command path.
The complete connected-demo verification did not finish, and there is no independent approval for it.

This demo does not open held-out or alias article text, record real claim decisions, load real development claims into Neo4j, start Phase C, or demonstrate the external assistant backend.
It does not implement ordinary-reader graph authorization, free-form questions, production migrations, or deployment.
Human approval and independent references remain necessary for agricultural and scientific claims.

For the underlying question contract, see the [offline question guide](knowledge-graph-offline-question.md).
Earlier checks are recorded in the [hardening guide](knowledge-graph-engineering-hardening.md).
