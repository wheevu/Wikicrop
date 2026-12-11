# Private structured questions for reviewers

Status on 2026-10-08: exercised against the disposable synthetic wiki and synthetic transport fixtures; independent review remains due.
The original no-testing implementation pass did not execute the command.
The subsequent authorized verification demonstrated three evidence-only questions per workflow run with two fresh bridge calls and no generation.
See the [dated verification record](knowledge-graph-remaining-phases.md#authorized-verification-2026-10-08), not earlier October counts.

`extensions/WikiKGExtractor/tools/offline_answer.py` connects the experimental query interpreter to the existing `authorizeOfflineEvidence.php` bridge.
It reads a private question and selected reviewed export, then writes evidence, citation identities, interpretation metadata, and blocking reasons to a new private result.
It never calls a language model or the external `/ask` or `/ingest` backend.
Approval records and traceable citations do not establish agricultural truth.

## Prerequisites and boundaries

- A compatible local MediaWiki runtime with the review extension and its tables already installed.
- PHP with the required MediaWiki extensions and POSIX support, and Python with the tools dependencies installed.
- Python support for `waitid`, `WNOWAIT`, and POSIX signal masking, required by the shared owned-process supervisor.
- An existing named reviewer with `wikikgextractor-review`; the command does not create an account or grant rights.
- A reviewed-projection v1 export and the unchanged pinned development metadata manifest.
- Absolute, non-symlink paths to owner-only directories and files, outside the checkout and actual document root.
- Directories require `0700`; request, export, and manifest files require `0600`.

The separate tools container contains Python, not the PHP wiki runtime.
Run this command where both runtimes and their private paths are available, using the same operating-system owner.
Use a compatible POSIX runtime, preferably the prepared Linux wiki environment.
A native Python runtime without the required non-reaping process APIs refuses before starting PHP; macOS support has not been established.
CPython documents macOS `waitid` availability from Python 3.13, but that API availability is not a demonstration of this workflow on macOS.
Windows ACL enforcement is not implemented.
The actual server document root must be supplied, not a guessed convenient directory.
Installation, migrations, candidate imports, review decisions, and graph loading remain separate actions with their own approval boundaries.
See the [installation guide](knowledge-graph-offline-installation.md).

Real-data authorization remains restricted to the protocol-pinned source page and permitted development pages.
`--synthetic-only` replaces `--corpus-manifest` only for a disposable synthetic wiki.
Neither flag permits held-out access or new parent pages.

## Private question format

The wrapper schema is `schema/offline-question.v1.schema.json`.
The nested `query` uses the [experimental reviewed-query contract](knowledge-graph-query-contract.md).
The command rejects unknown wrapper fields, duplicate JSON keys, non-finite numbers, and malformed requests at runtime.
There is no free-form query parser, Cypher input, or LLM routing.

For an evidence listing, a question file may contain:

```json
{
  "version": "wikikg.offline-question.v1",
  "query": {
    "intent": "lookup",
    "purpose": "evidence",
    "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}]
  }
}
```

This names source labels and does not prove that a matching approved membership exists.
Identity must resolve inside the selected export and pass current authorization.
With `purpose: "answer"`, a requested season or condition must be established by the source scope.
Evidence listing retains original qualifiers; it is not an affirmative answer about an unspecified field or season.

Optional `bindings` refer to exact reviewed membership snapshots and source page identities, rather than alias strings alone.
Their shape is defined in the wrapper schema.
Optional `text_candidates` are page/revision/hash identities, never supplied source text.
The default evidence-only command does not use text to substitute for a blocked graph question.
No generator transport or text-fallback workflow is enabled here.

The brief's compound question can be expressed without connecting the wrong subjects:

```json
{
  "version": "wikikg.offline-question.v1",
  "query": {
    "intent": "conjunction",
    "purpose": "answer",
    "entities": [{"type": "Variety", "id": "OM5451", "crop_id": "Lúa"}],
    "filters": [{"predicate": "growth_duration", "op": "<", "value": "100 ngày"}],
    "branches": [
      {"path": ["HAS_PARENT"], "target": {"type": "Variety", "id": "Jasmine 85"}},
      {"path": ["RESISTANT_TO"], "target": {"type": "Pest", "id": "Bệnh đạo ôn"}}
    ]
  }
}
```

This illustrates one bounded candidate, not a result saying OM5451 qualifies.
A range of 95-105 days straddles the threshold.
A scalar pedigree string does not create a resolved parent edge.
Missing, uncertain, opposing, or unsupported evidence blocks a definitive answer.
Requests accept at most 20 roots, three branches, and three traversal steps per branch.
The query authorizes the entire selected export, with a maximum of 100 claim identities.
The PHP gate also limits that export to 50 evidence entries across its claims; this counts entries, not unique source pages.
Query responses have a separate 50-entry bound, counting claims repeated in different result groups again.
These bounds can refuse or truncate a request even when few roots were supplied.
Use a permitted bounded export and preserve its declared completeness; never relabel a partial selection as a complete full-site export.

## Command template

Use a new output filename for each question.
Use this template only in an explicitly authorized disposable or permitted offline environment.
The passing synthetic demonstration does not authorize real claim decisions or production use.

```bash
python3 extensions/WikiKGExtractor/tools/offline_answer.py \
    --manifest '<private directory>/reviewed.json' \
    --request '<private directory>/question.json' \
    --output '<private directory>/new-result.json' \
    --actor '<existing reviewer>' --offline-only --audience actor-only \
    --wiki-root '<absolute compatible MediaWiki root>' \
    --document-root '<absolute actual server document root>' \
    --corpus-manifest '<private directory>/pinned-manifest.json' \
    --php '<PHP executable>' --timeout 60 \
    --wiki-base 'http://127.0.0.1:8088' --wiki-script-path '/w/index.php'
```

`MW_INSTALL_PATH` and `DOCUMENT_ROOT` are set only for the child PHP process.
No shell interpolates request data or actor names.
Citation URLs must point to an HTTP loopback wiki with a validated `index.php` path.
They are navigation links, not requests made by this command.

## Result and failure behavior

The private result identifies `wikikg.reviewed-answer.v1` and preserves the full experimental query decision.
It contains `status`, `query`, `answer`, `citations`, and `reasons`.
The default `answer` is null; reviewer diagnostics must not be presented as generated agricultural prose.
An authorization failure removes query evidence and citations from the result.
The terminal prints only a bounded JSON summary with status, reason codes, whether the result was written, and authorization-call count.
It does not print question text, claim text, paths, actor names, source spans, or child logs.

Operational errors have stable categories:

| Category | Meaning and next step |
| --- | --- |
| `runtime_missing`, `runtime_failure` | Install or repair the local PHP/wiki/Python runtime before retrying with a new result path |
| `authorization_refused` | Confirm the named reviewer's current permission and permitted source scope |
| `source_revision_changed`, `source_content_changed` | Recollect and review the intended permitted source version; never transplant old revision IDs |
| `claim_review_changed`, `source_approval_changed` | Inspect the current review or source-approval state before making a new export |
| `export_watermark_changed` | Create a fresh reviewed export; do not use cached approval |
| `authorization_timeout` | Inspect the retained private attempt, then choose an explicit new invocation; no automatic retry |
| `malformed_authorization_response` | Repair the bridge/runtime response; do not bypass authorization |
| `authorization_output_limit`, `result_output_limit` | Reduce the bounded request or export; do not silently truncate evidence into an answer |
| `unsafe_private_path`, `private_write_failed` | Choose secure private storage and a new output filename |

Exit 0 denotes a complete evidence interpretation within the selected manifest, not scientific correctness.
Exit 3 denotes a blocked or incomplete interpretation; exit 2 denotes an input or operational failure.
Interruption returns 130 when handled by the command.
Unknown arguments fail without an interactive prompt or an echo of their values.

### Neo4j source

The [connected demonstration](knowledge-graph-connected-demo.md) uses an opt-in Neo4j source for invented fixtures.
Supply `--graph-uri 'bolt://127.0.0.1:7687'` and `--graph-password-file '<private directory>/graph-password'` with either `--synthetic-only` or the pinned development `--corpus-manifest`, never both.
The optional `--graph-user` defaults to `neo4j`.
Both modes require `--offline-only --audience actor-only`.
Development execution uses the existing PHP bridge's manifest hash, permitted source identities, and fresh authority checks; supplying a manifest path does not bypass them.
The selected manifest still binds generation identity and completeness; actual claims must come from Neo4j and match that binding exactly.
Graph failure never falls back to manifest claims.
The command preserves the existing response version and interpreter and adds `execution.graph` with the source, generation and activation epoch.
It rechecks that token after fresh PHP authorization, before writing evidence.
`graph_unavailable`, `graph_corrupt`, `graph_limit`, `graph_timeout` and `graph_generation_changed` are dependency failures with no query evidence or citations.
This does not enable the external assistant backend or ordinary-reader access.

On 6 November 2026, the CLI development-mode gate and partial-evidence behavior passed 20 transport/CLI regression tests in a disposable, network-disabled Linux tools container.
The tests use invented claims, an explicit PHP transport adapter, and a mocked graph transport; they do not prove real MediaWiki development authorization or a live Neo4j integration.
A partial store preserves eligible evidence, `complete=false`, `partial=true`, null answer, and exit code 3.
Revocation removes query evidence and citations.
The existing in-Wiki renderer already handles eligible evidence in incomplete results.
The development runner/runtime policy, shared synthetic runner, and rendering regressions passed 36 PHP integration tests with 168 assertions in a fresh, network-disabled MediaWiki/SQLite container.
These tests cover policy acceptance/refusal, private paths, catalog execution, partial evidence, escaping, and revocation, but not a live development browser-to-Neo4j journey.
No real account or review event was changed by this implementation slice.

### Pinned-development web runner

`Special:WikiKGDevelopmentQuestions` reuses the existing reviewer-only form and canonical evidence renderer through `DevelopmentQuestionRunner`.
It is disabled by default; enabling `WikiKGDevelopmentQuestionsEnabled` alone cannot authorize it.
The runtime also requires `WIKIKG_DEVELOPMENT_STAGING=1`, `WIKIKG_SYNTHETIC=0`, SQLite database name `developmentwiki`, and the canonical database directory `/private/development/db` in both globals and MediaWiki configuration.
`MW_CONFIG_FILE` must name `/private/development/LocalSettings.development.php`.

The owner-private root `/private/development`, its `db` directory, and `connected` directory require mode `0700`.
The settings file, database file `db/developmentwiki.sqlite`, and unchanged pinned `corpus-manifest.json` require mode `0600` and the effective process owner.
Private storage must be outside the checkout and HTTP document root.
These checks do not create accounts, grant permissions, import claims, or record approvals.

The server-owned `connected/questions.json` follows the existing bounded catalog shape, with version `wikikg.development-questions.v1` instead of the synthetic version.
The selected reviewed export is `connected/reviewed.json`; the graph password is read from the private `connected/graph-password` file, not a browser field or command argument.
The runner passes the pinned manifest to both current-evidence authorization and the offline query CLI.
Its child environment contains only the fixed runtime settings and validated HTTP port, not inherited model or graph credentials.
Synthetic policy checks remain unchanged and the synthetic page cannot select this development policy.

Each canonical evidence card now has native expandable source details for claim/snapshot identity, review version, source revision/hashes, offsets, and extractor version.
The renderer uses only the current-authorized canonical fields, escapes values, preserves offset zero, and excludes child-supplied metadata and reviewer/private fields.
The rendering regression exercises both complete and partially reviewed results.

### Live shared-pipeline verification, 8 November 2026

The maintained connected verifier completed with `status=passed` and `cleanup=passed` against actual disposable MediaWiki, Neo4j, and browser requests.
All eight browser cases passed across the pre-source and source-change phases; phase-specific skips do not represent additional tests.
The run verified canonical source-details expansion, the 390-pixel no-JavaScript keyboard flow, signed-out access refusal, CSRF and unknown-question refusal, numeric uncertainty, opposing evidence, review revocation, source changes, and graph outage without fallback.
The development page correctly refused the synthetic runtime.
This is live coverage of the shared question pipeline, not a positive run over genuine reviewed development claims.

Evidence is retained under the system temporary directory's `opencode/wikikg-live-details-20261108-r2/connected/`.
`final-report.json` contains the command-path case outcomes and cleanup result; the two browser directories contain logs and reports.
The expanded source-details screenshot was opened and inspected.
The verifier stopped its owned containers and the session stopped relay PID 69621; databases and evidence remain retained.

The live run exposed and fixed an incorrect verifier URL-scheme comparison, ambiguous test form selectors, stale numeric-diagnostic wording, and a long native-select overflow.
The relay URL regression suite passed 17 host-side package tests.
Earlier failed attempts remain preserved separately and are not counted as successful verification.
Browser-disconnected requests can still produce `BrokenPipeError` logs in the test relay; the successful verification did not require suppressing those logs.

Preparing and running the genuine-data development stack remains gated on Josh's real review decisions and reviewer-account confirmation.
Two independent review rounds completed; the combined implementation is not approved.
The first review found that a narrower document root could expose the development database directory.
The runner now rejects overlap in either direction between the entire private development root and the document root or checkout.
A fresh disposable PHP integration run passed 40 tests and 172 assertions, including private-root, database, attempts-directory, and parent-directory exposure regressions.
The final reviewer inspected hash-matched shell-guard source snapshots because the first reviewer could not read the separate config repository directly.
The reviewer accepted the private-root fix but found that the new unresolved-command approval path could miss a later attached input redirection such as `cat <.env`.
After the second review, the session stopped feature work and removed its approval-path changes, restoring the previous fail-closed guard without reverting pre-existing config work.
Regression tests now require unresolved scripts and the attached-redirection example to remain blocked without requesting approval.
Fresh config verification passed all four stages, including 419 TypeScript tests and typecheck; the retained receipt is `opencode/wikikg-shell-guard-review-20261108/npm-test-fail-closed.json` under the system temporary directory.
This containment is not an independently approved shell-guard repair and does not override the final request-changes verdict.
Further guard work requires escalation and a separately authorized repair/review unit rather than a third review in this unit.
After Josh resumed, a separate input-redirection repair addressed the underlying attached-read flaw without restoring approval escalation.
Its final independent review approved the narrow repair with no remaining major or critical finding.
The repair handles shell line continuations, preserves literal filename prefixes and double-quoted backslashes, and refuses unsupported expansion rather than guessing an input path.
Fresh config verification passed all four stages with 420 TypeScript tests; the receipt is `opencode/shell-input-redirection-round2-verified.json` under the system temporary directory.
This narrow approval does not retroactively approve the withdrawn permission mechanism or complete the genuine-data WikiCrop demonstration.
On 6 November, the session shell guard refused the maintained connected-fixture setup command with `SHELL_GUARD: refusing to run a script with unresolved file access` before setup could execute.
That attempt produced no live-verification result; it must not be counted as a browser or Neo4j pass.
The intended new private verification root is the system temporary directory's `opencode/wikikg-live-details-20261106`.
An attempted shell-guard repair introduced explicit command approval for unresolved-only file access and allowed the setup and later synthetic verification to run.
That attempted repair passed its tests but was rejected during the second independent review and withdrawn, as described above.
The successful live synthetic verification remains dated evidence; it does not establish that the withdrawn approval mechanism was safe.
The current guard again refuses unresolved scripts, so future lifecycle execution may require an authorized human terminal step until a separate guard repair is approved.
The real-data review/export run still requires Josh's explicit account choice and per-claim decisions.

## Bounds and retained attempts

Question and authorization identity requests are bounded to 64 KiB.
The selected export is bounded to 8,000,000 bytes, each authority response or log to 1 MiB, and the result to 2,000,000 bytes.
At most eight fresh bridge calls share a 12,000,000-byte authorization-work budget and the configured deadline, default 60 seconds and maximum 900.
The child inherits a hard per-file output limit and runs in a new process group.
The command observes child exit without reaping it, cleans up that group, and only then releases the child's PID.
It also removes surviving group members after the direct child exits normally.
On a handled timeout or interruption, the caller terminates only its own process group and reaps its child.
Handled SIGTERM follows the same interruption route as SIGINT.
The [CPython 3.13 `waitid` documentation](https://docs.python.org/3.13/library/os.html#os.waitid) defines the non-reaping `WNOWAIT` behavior used here.
These bounds are not a demonstrated aggregate memory guarantee; the extraction runner has a separate [Linux enforcement contract](knowledge-graph-bounded-runner.md).

Each invocation creates private `question-auth-*` directories, including identity requests, bridge responses, and logs.
They remain private diagnostics, not reusable authorization.
Owner-only staging files remain recoverable; the result is installed without overwriting an existing path.
Attempts are not automatically retried or deleted.

## Verification and remaining checks

The 2026-10-08 verification ran successful and blocked synthetic questions through the PHP bridge and seven synthetic CLI transport tests.
Those fixtures covered malformed responses, changed canonical evidence, timeout, and private paths.
The 2026-10-09 continuation targets real process-bridge rejection, permission loss, source changes, and final-authorization denial.
Output-bound and broader interruption cases must remain explicit where a current passing result is absent.
Independent review is due after the whole deliverable is stable and self-verified.
Until then, this is an implementation handoff, not approval to use or deploy it.
