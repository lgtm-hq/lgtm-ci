# External verification

<!-- Begin guidance -->

Every structural defect in lgtm-ci's history was found by a consumer after
release, never by the repository's own tests (#279, #294, #412/#420, #935, #995):
BATS asserts YAML shape and shell behaviour, but cannot observe
GitHub's action-path resolution, the harden-runner pre/post hooks,
cross-repository context or permission validation. Internal lgtm-hq callers
mask these because they share the owner and pass `tooling-ref`.

## The fixture

[`TurboCoder13/lgtm-ci-consumer-fixture`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture)
is a public repository outside the `lgtm-hq` org that consumes lgtm-ci only
through `uses: lgtm-hq/lgtm-ci/.github/workflows/<file>.yml@<sha>` and the
direct `lgtm-hq/lgtm-ci/.github/actions/<name>@<sha>` form, pinned to one
exact SHA in every workflow file, with **no `tooling-ref`** and **no copied
lgtm-ci files** (its `scripts/check-no-vendoring.sh` enforces that). Its
`scripts/pin.sh <sha>` rewrites every pin; the README records every
before/after run. What each workflow proves:

<!-- markdownlint-disable MD013 -- evidence table -->

| Fixture workflow                                                                                                                            | Proves                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Role                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `python.yml`, `retry.yml`, `perms.yml`                                                                                                      | Python reusable at an exact SHA with no `tooling-ref` (#995); documented-minimum caller permissions parse (#735/#736); two-leg matrix drives the artifact-availability wait (#803); frozen `uv sync` (#1021)                                                                                                                                                                                                                                                                                                                                          | gate                                                                                                           |
| `node-bun.yml`, `node-npm.yml`, `node-pnpm.yml`                                                                                             | Each package manager installs only its own toolchain and leaves every lockfile untouched (#1077)                                                                                                                                                                                                                                                                                                                                                                                                                                                      | gate                                                                                                           |
| `rust.yml`, `verify-fresh-install.yml`, `vuln-suppression.yml`                                                                              | cargo-nextest, cargo-llvm-cov and osv-scanner install from digest-verified archives under block-mode egress (#1096)                                                                                                                                                                                                                                                                                                                                                                                                                                   | gate                                                                                                           |
| `siblings.yml`, `rust-build-siblings.yml`                                                                                                   | Sibling calls in one run get namespaced artifacts (`artifact-prefix`, #752/#1091) and namespaced concurrency groups (#1076)                                                                                                                                                                                                                                                                                                                                                                                                                           | gate                                                                                                           |
| `egress.yml`                                                                                                                                | The default preset reaches harden-runner's pre hook (a `quality` host is allowed); a host only another preset has (`rubygems.org`) and the replace list are denied (#913)                                                                                                                                                                                                                                                                                                                                                                             | gate                                                                                                           |
| `actions-direct.yml`, `build-python-direct.yml`                                                                                             | Direct composite path with no lgtm-ci checkout: nested `uses:` resolve (#1075), default-branch preflight on a shallow tag checkout (#1087)                                                                                                                                                                                                                                                                                                                                                                                                            | gate                                                                                                           |
| `coverage-lcov.yml`, `playwright.yml`                                                                                                       | Line-only LCOV through `reusable-coverage` (#1078); Playwright report artifact holds HTML + JSON + JUnit (#804)                                                                                                                                                                                                                                                                                                                                                                                                                                       | gate                                                                                                           |
| `e2e-matrix.yml`                                                                                                                            | `reusable-test-e2e-matrix` with `shards: 2`: every matrix key is an array, so both shard legs start and each runs a test (#1446)                                                                                                                                                                                                                                                                                                                                                                                                                      | gate                                                                                                           |
| `python-private-dep.yml`                                                                                                                    | Private git dependency in an uninstalled group does not break a frozen install (#1021)                                                                                                                                                                                                                                                                                                                                                                                                                                                                | gate                                                                                                           |
| `rust-release-build.yml`                                                                                                                    | Default `reusable-build-rust-binaries` matrix builds and runs a Windows binary (#1076)                                                                                                                                                                                                                                                                                                                                                                                                                                                                | gate                                                                                                           |
| `app-token-probe.yml`, `sbom-release-upload.yml`                                                                                            | Scoped App-token reach (#849); SBOM assets attached to a disposable prerelease that the run deletes again (#935)                                                                                                                                                                                                                                                                                                                                                                                                                                      | informational, expected `success`                                                                              |
| `verify-negative.yml`, `playwright-negative.yml`                                                                                            | Negative-by-design: a wrong tool digest refuses to install (#1096); the failure-path Playwright artifact still carries the report (#804)                                                                                                                                                                                                                                                                                                                                                                                                              | informational, expected `failure`; dispatched by its probe                                                     |
| `docker-scan-failure.yml`                                                                                                                   | Negative-by-design (#1081): the Docker multi-platform facade with `scan-exit-code: "1"` on an image with known HIGH/CRITICAL findings fails, and its verify job asserts both `trivy-<slug>` analyses (from its own workflow) still reached code scanning                                                                                                                                                                                                                                                                                              | informational, expected `failure`; dispatched by its probe                                                     |
| `perms-negative.yml`                                                                                                                        | An under-permissioned caller is rejected at parse time                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | informational, expected `startup_failure`; dispatched by its probe                                             |
| `perms-negative-node.yml`, `perms-negative-shell.yml`, `perms-negative-rust.yml`, `perms-negative-docker.yml`, `perms-negative-recover.yml` | The Node, shell, Rust, Docker multi-platform and release-recover facades, called with only the read scopes their read-only entry points need, are rejected at parse time, before any job starts or anything is published (#1081)                                                                                                                                                                                                                                                                                                                      | informational, expected `startup_failure`; no probe yet, so the canary dispatches each directly                |
| `readonly-node.yml` (and one `readonly-<family>.yml` per further variant)                                                                   | The generated read-only variant (`reusable-*-run.yml`, #1081) runs green with read scopes only, and its check job asserts the tests ran. One workflow per variant, so a candidate that predates a variant loses only that gate (`not_applicable`). `readonly-shell.yml`, `readonly-rust.yml` and `readonly-docker.yml` are expected gates, as are the Docker facade's `docker-facade-validate.yml`, `docker-publish.yml` (push to the fixture's GHCR package, keyless Cosign) and `docker-orchestrator.yml` (`reusable-docker.yml` with `runner-map`) | gate                                                                                                           |
| `recover.yml`                                                                                                                               | Release recovery end to end (#1081): the run is its own source run (attested artifact, a non-prerelease release missing that asset); the read-only plan entry must report `github-release` missing, a facade dry run must publish nothing, the facade's live resume must upload the asset, and the run deletes its release and tag. Its file is attested with `attest-build`, and a job beside it uses `create-signed-commit`, `create-github-release` and `trigger-homebrew-update` directly (#2206)                                                 | gate                                                                                                           |
| `docker-scan-failure-probe.yml`                                                                                                             | Dispatches `docker-scan-failure.yml` and is green exactly when its builds failed on Trivy findings and its verify job proved the SARIF still reached code scanning (#1081)                                                                                                                                                                                                                                                                                                                                                                            | gate                                                                                                           |
| `verify-negative-probe.yml`, `playwright-negative-probe.yml`, `perms-negative-probe.yml`                                                    | Each dispatches its negative on the same ref and asserts the designed failure: run conclusion plus job evidence (the `digest mismatch` annotation in both digest jobs; the failing e2e job next to a green report-verdict job; zero jobs for the parse-time rejection). Green exactly when the negative failed as designed; after a pass it deletes the red negative run, keeping its jobs and annotations in the probe's summary and `negative-evidence` artifact                                                                                    | informational, expected `success`                                                                              |
| `tooling-app.yml`                                                                                                                           | Tooling App credential (#1622): with the App pair the token is minted, used by the tooling checkout and revoked; with no secret both App steps skip and the checkout falls back to `github.token`                                                                                                                                                                                                                                                                                                                                                     | informational, expected `success` (needs the owner-held App secrets)                                           |
| `tooling-app-negative.yml`, `tooling-app-negative-probe.yml`                                                                                | Only the App client ID forwarded: the check step fails with `incomplete tooling App credential` before any mint or tooling checkout; the probe asserts that and deletes the red run                                                                                                                                                                                                                                                                                                                                                                   | negative: informational, expected `failure`, dispatched by its probe; probe: informational, expected `success` |
| `release-version-pr.yml`, `release-benign-hook.yml`, `release-tamper-hook.yml`                                                              | `reusable-release-version-pr` from outside the org with the fixture's single-repo App: version PR, well-behaved hook, tampering hook stopped (#849). A dispatch with `include-manual` requires all three results. See the release check below.                                                                                                                                                                                                                                                                                                        | manual                                                                                                         |

<!-- markdownlint-enable MD013 -->

Which of these workflows runs an entry of the catalog stands in the entry itself
([outside tests](../governance.md#outside-tests), #2206). The first job of the canary
compares both and stops it when a name is wrong. So name the workflow there in the pull
request after the one that adds it here.

`starter-python.yml` (the verbatim `examples/ci-python.yml`) runs on the
fixture's own pushes and has no `workflow_dispatch`, so the canary does not
dispatch it. `build-python-direct.yml` enforces the on-default-branch
preflight only on the fixture's `main` and tags: a canary branch commit is
by construction not on `main`, so on `canary/<sha>-<run-id>-<attempt>` the probe proves the
direct build path and the shallow-checkout handling, and the on-main check
is proven by the fixture's own pushes.

## Release check before merging

Before merging a change to a release path, run **External Consumer Canary** with
**include-manual** enabled and **ref** set to the exact candidate commit. Repeat
after any change to that commit. For example, from the candidate branch:

```bash
gh workflow run external-consumer-canary.yml -f ref="$(git rev-parse HEAD)" -f include-manual=true
```

Wait for a green dispatch and check the SHA and three release run links in its
summary. Ordinary dispatches and pull requests leave these rows
`not_dispatched`. The usual pull request canary alone cannot prove a release change.

Opted-in jobs queue across refs before minting the fixture token. GitHub keeps
one pending job per group, so wait for it to start before submitting another.
A cancelled dispatch provides no proof. The first
release workflow gets a slot immediately alongside ordinary gates. Each
successor waits for a verified terminal result. All three share the usual
25-minute admission deadline, each gets the usual 25 minutes from its first
job start, and the job still has 55 minutes. They never retry.

Each run must be unique on the owned fixture commit and call
`reusable-release-version-pr.yml` at the candidate SHA. The plain and benign
callers must publish and verify a version PR in this run. Verifying an
unchanged PR gives `not_published`. The benign hook must run and the publishing
job must download and apply its changes.
The tamper caller must fail only in the hook step with the read-only tooling
write denial and exit code 4, with PR creation skipped. Missing, ambiguous,
skipped or cancelled runs block the check. Release reads allow three seconds
of clock skew and up to two retries within the existing deadlines. A conflicting
commit, duplicate run or changed run ID stops the check immediately.

The fixture token cannot close pull requests. Review the open bot version PRs
linked in the summary and close any opened by this canary. The callers can
refresh the same PR, so verify its origin before closing it.

## The canary

`.github/workflows/external-consumer-canary.yml` runs the whole fixture
against one lgtm-ci candidate from inside lgtm-ci. Because GitHub forbids
expressions in `uses:`, the fixture cannot take the candidate as an input;
`scripts/ci/actions/external-canary.sh` instead:

1. resolves the candidate ref to a full SHA;
2. reads every fixture workflow from the fixture's `main`, rewrites each
   lgtm-ci pin to the candidate (the same pattern as the fixture's
   `scripts/pin.sh`), refuses any lgtm-ci reference that is not then pinned
   to the candidate, and commits the result through the git data API as the
   branch `canary/<sha>-<run-id>-<attempt>`, using `GITHUB_RUN_ID` and
   `GITHUB_RUN_ATTEMPT` so retained refs never block a retry of the same SHA.
   Local invocations use a timestamp and PID in place of the run ID.
   The fixture's `main` is never written;
3. looks up every lgtm-ci path each dispatchable fixture workflow
   references (`.github/workflows/<file>.yml`, `.github/actions/<name>`;
   push-only `starter-python.yml` is not checked) at the candidate through
   the contents API, deciding presence from the HTTP status (#1128), and
   every `with:` input it passes to an lgtm-ci reusable against that
   reusable's `workflow_call` inputs at the same refs (#1134): GitHub refuses
   a run that passes an undeclared input, so a new input the fixture adopts
   (such as `concurrency-scope`) would otherwise fail every older candidate,
   and a removed input is a consumer-breaking change. A path or input missing at the
   candidate is looked up at the candidate's merge base with `main`
   (compare API): present there means the candidate deletes or renames a
   public interface, reported `removed_by_candidate`, which fails the canary
   whatever the workflow's role; missing there too but present on `main`
   means it landed after the candidate branched, reported `not_applicable`
   (not dispatched, not a failure, the summary suggests a rebase). A path
   missing everywhere is dispatched as usual and the run reports it. A
   failed lookup fails the canary before any dispatch;
4. dispatches every gate and informational fixture workflow that declares
   `workflow_dispatch` on that branch (the fixture's `push` triggers are
   limited to `main`, so creating the branch starts nothing by itself);
   manual workflows are listed as `not_dispatched` unless the release check
   above was requested. A negative-by-design
   workflow with a `<name>-probe.yml` is not dispatched directly: its row
   reads `via_probe` and the probe carries the verdict. A run that fails by
   design is red on the fixture's Actions page, a job calling a reusable
   cannot take `continue-on-error`, and a parse-time rejection cannot be
   caught inside its own run, so the assertion has to live in a second
   workflow. A probe inherits a `not_applicable` or `removed_by_candidate`
   verdict from its negative, and a negative whose probe is not dispatched
   is dispatched directly. A run that dispatches nothing at all (every
   workflow `not_applicable`) warns that nothing was exercised;
5. admits workflows, the longest first, with a rolling limit of ten dispatched
   workflows, including queued ones (`CANARY_MAX_IN_FLIGHT`; order and limit:
   [canary timing](canary-timing.md)). A 1,500-second queue
   budget (`CANARY_QUEUE_TIMEOUT_SECONDS`) starts before admission: workflows
   still awaiting admission, run discovery, or their first actual job start
   when it expires are `queued-timeout`, with an `inconclusive` verdict that
   blocks gates (non-zero exit), never a pass or a product failure.
   These rows mean the candidate was **not exercised**, not that it passed.
   For dispatched workflows, this classification requires the latest run-list
   fetch to succeed; an outage at the queue deadline is `monitoring_failed`,
   which fails gates and remains informational for informational workflows.
   Each started workflow gets a separate 1,500-second execution budget
   (`CANARY_TIMEOUT_SECONDS`) from its earliest job's `started_at`, queried
   through the jobs API; workflow `run_started_at` includes queue time and
   is not used. A run GitHub never starts (still `queued` with no job) is
   dispatched once more within the same queue budget; see
   [canary recovery](canary-recovery.md). Execution expiry remains `timeout` and fails gates. This
   bounds scheduling plus execution to about 50 minutes with the defaults,
   within the 55-minute job timeout and one-hour fixture token lifetime.
   A failed dispatch response is ambiguous: polling keeps its slot and checks
   complete workflow-run listings (at most ten pages / 1,000 runs) within the
   original queue budget. Only one observed run on the exact owned branch,
   immutable fixture commit, workflow path and dispatch event, created between
   the pre-POST timestamp and the current poll, can supply its actual conclusion
   and URL. Missing, duplicate, stale, foreign, malformed, incomplete or unreadable
   evidence remains `dispatch_failed` and blocks gates even with the informational
   override. A matched run keeps the normal execution budget and real failure
   semantics. The summary preserves the original API diagnostic. Dispatch writes
   are never replayed because an ambiguous response could create duplicate runs;
6. writes a table (workflow, role, expected, conclusion, verdict, run URL) to
   the job summary, requests cancellation of its own unfinished fixture
   runs on every exit path (including probe children), and deletes its branch
   only after every attempted dispatch is visible and all runs on the owned
   ref are terminal. Unsettled, late-visible, or unqueryable runs retain the
   ref with a warning so pending jobs can still resolve it. A journal under
   `runner.temp` lets an `if: always()` cleanup step retry after cancellation.
   Cleanup also best-effort prunes other `canary/<sha>-*` refs for the same
   candidate, without cancelling their runs: the owning lgtm-ci workflow run ID
   and attempt are parsed from `canary/<sha>-<run-id>-<attempt>`. The exact attempt
   must have `status: completed` from
   `repos/lgtm-hq/lgtm-ci/actions/runs/<run-id>/attempts/<attempt>`; fixture run
   visibility alone cannot establish that the owner is finished. At least one
   fixture run must also be visible, and every fixture run on that exact ref
   (including probe children) must be terminal. Active owning attempts,
   unparsable refs, empty listings, failed lookups, and refs for other SHAs are
   left untouched. The owned ref still uses the dispatch journal rule above.
   `CANARY_KEEP_BRANCH=true` disables deletion of both owned and stale refs.
   The fixture uses the full ref for dispatch, probe children, and concurrency;
   no exact `canary/<sha>` name is assumed.
   No run cancels another one, also not on a new push
   ([when it runs](canary-recovery.md)). The canary fails when any **gate** workflow
   did not succeed (a `not_applicable` gate does not block; an
   `inconclusive` gate does)
   or any workflow is `removed_by_candidate`. Informational rows are
   compared with their expected conclusion and flagged `unexpected`, but
   never fail the run. The gate set is a fixed list in the script: a gate the
   fixture no longer exposes for dispatch is reported `not_dispatchable` and
   fails the canary, and a fixture workflow the script has never seen is a
   gate (fail closed).

With `CANARY_RETRY_INFRA=true` (default), a gate is re-dispatched at most once
after `startup_failure`, or after `failure` when the paginated jobs API proves
every failed job's first failed step was `Set up job`, `Pre Harden runner`,
`Harden runner`, `Checkout*`, or `Prepare .* Matrix`, with only skipped or
unconcluded steps afterward.

A `failure` inside an lgtm-ci step is retried only on a confirmed
infrastructure signature (#1475), read from the failed job's check-run
annotations (`GET /repos/{owner}/{repo}/check-runs/{job_id}/annotations`; a
job's id is its check-run id). Every failed job must have exactly one failed
step, named as the signature entry names it, and the job's failure annotations
must be exactly the signature's message plus at most GitHub's generic
`Process completed with exit code N.`. Annotations carry no step reference, so
that rule is what ties the message to the failed step: any other failure
annotation, from any step, fails closed. So does any job in the run that
ended `timed_out`, `cancelled`, `action_required` or not at all: no
signature explains it, and a retry could hide it. The one exception to the
failed-step rule is an entry in `CANARY_INFRA_DOWNSTREAM_STEPS`
(`scripts/ci/canary/runs.sh`), which names a fixture workflow file, job and
step that only report another job's failure:

- in the `check` job of each Docker gate fixture (`docker-publish.yml`,
  `readonly-docker.yml`, `docker-facade-validate.yml`,
  `docker-orchestrator.yml`) and of `e2e-matrix.yml`, the step that asserts
  only the reusable's result (product assertions run in a later step that is
  never excused);
- the e2e-matrix `Merge reports` step (job `e2e-matrix / Merge Reports`).

Each excused job must carry no failure annotation besides the exit-code line,
and the same step name in any other workflow or job is not excused. At least
one job must carry a signature, and
the canary reads the annotations of at most five jobs per run. The signatures
live in one list, `infra_canary_signatures` in
`scripts/ci/lib/infra-signatures.sh`. Each entry names the run it was seen in:

| Label                 | Failed step                                                                                                                                          | Annotation message (exact)                                                             | Seen in fixture run                                                               |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `docker-readiness`    | `Wait for hardener Docker readiness`                                                                                                                 | `Docker info timed out after harden-runner initialized (10s deadline + 2s kill grace)` | 43070043408 (lgtm-ci run 43069706743)                                             |
| `apt-mirror`          | `Install musl toolchain`, `Install Playwright browsers`, `Install kcov for coverage`, `run-playwright (direct)`, `Run Playwright` (e2e-matrix shard) | `apt could not reach a package mirror (DNS or network failure) after all retries`      | raw apt DNS failures in 43037513862, 43038650658, 43039395926 (before the helper) |
| `playwright-download` | `Install Playwright browsers`                                                                                                                        | `Playwright browser install timed out twice (<N>s per attempt)`                        | hang in 43557274435; message confirmed in 43572970694 (ubuntu, macOS)             |
| `apt-install-timeout` | `run-playwright (direct)`                                                                                                                            | `apt-get install timed out (<N>s per attempt, <M>s per helper run)`                    | 44502323850, 44522476762, 44524211464, 44714808270, 44725802818, 44743903836      |

`apt-mirror` is the one `::error::` that `scripts/ci/lib/apt_helper.py`
(#1432) prints when apt still cannot reach a mirror after its bounded
retries; a test keeps the pattern equal to the helper's
`NETWORK_ERROR_MESSAGE`. apt's own output (`E: Failed to fetch <url>
Temporary failure resolving '<host>'`) is plain text, not an annotation, so a
step that calls apt without the helper is still reported as `❌ gate failed`.
The helper prints it only when the install or update itself ended on a DNS
or network error, never for a package that fails to configure or a bad
name. When an e2e-matrix shard dies on apt, it uploads no report, so its
`Merge Reports` job (`if: always()`) fails too: the merge checks every shard
against the expected matrix. It gets the test job's result (`test-result`),
so with a failed test job each missing report is a `::warning::` and the
`Merge reports` step fails with only GitHub's exit-code annotation. That step
is a downstream entry, so the retry still applies. A missing report after a
green test job, or a malformed or inconsistent report from a leg that ran,
is an `::error::` and blocks the retry. Each failed shard and
downstream job costs one of the five annotation reads, so a run where more
than three shards fail is not retried.

`playwright-download` is the `::error::` that `playwright_install_with_retry`
(`scripts/ci/lib/testing/playwright_runner.sh`, #1563) prints when both
bounded browser download attempts hit their per-attempt timeout; a test keeps
the pattern equal to that message. A download that exits with an error (on
either attempt) prints `Playwright browser install failed twice (timeout or
error)` instead, which is not a signature: a bad browser name or an
unsupported version fails the same way every time. If the step's own
`timeout-minutes` backstop fires first, GitHub's timeout annotation is not a
signature either, so that run is not retried.

`apt-install-timeout` is the `::error::` that `scripts/ci/lib/apt_helper.py`
prints (`TIMEOUT_ERROR_MESSAGE`, #1571) when every `apt-get install` attempt
hit its deadline; a test keeps the pattern equal to that message. The entry
is keyed on the step `run-playwright (direct)`, like every entry on its step
name and not on a workflow; today only the consumer fixture's
`actions-direct.yml` (job `playwright`) has that step. In all six runs listed
there, the archive mirror sent the 21.9 MB of Playwright's nine font packages at
about 30 to 120 kB/s, while the same job downloads them in 0 to 17 s from a
healthy mirror (#1697). That job runs without harden-runner, so the helper
leaves the runner image's own mirror list in place, and apt fails over
between its mirrors on errors, not on a slow transfer. The canary reads no
log, so a slow mirror and a candidate change that makes the install hang read
the same: the first occurrence gets the one retry, and a second one in the
same canary is a gate failure. See the [retry rules](canary-retries.md) for
harden-runner agent failures.
The `did not start` variant (the budget spent before the install) and
`apt-get update timed out` are not signatures. The repeat rule needs the same
kind of label in both runs: `apt-install-timeout` twice, or a harden-runner
agent label twice. When the first run fails on one and the retried run on the
other (an agent failure, then the apt timeout, or the reverse), that is two
different infrastructure causes, and the row is _inconclusive_, which blocks
the canary like any inconclusive gate: it is never a pass.

## Tool-pin releases merge themselves (#1946)

The canary runs the full fixture set on every `release/` branch
([when it runs](canary-recovery.md)). A full run in which at least one gate
passed and none failed ends with one notice, `external canary verdict: pass
<sha>`. A skipped run, a run whose failures the `canary-informational` label
waived, and a run where every gate was `not_applicable` never emit it.

`release-auto-merge.yml` runs whenever the All Checks Gate (which waits for
the canary) or the canary completes for a same-repository `release/` branch.
Its read-only check passes only when all of these hold:

- GitHub reports the version PR `clean`, and it is the release bot's one open
  version PR into the default branch.
- The latest canary run for its head carries the pass verdict for that head. Runs
  whose canary job was skipped are passed over; they never count as a pass.
- The PR is exactly one commit on the default branch's **current** tip: a
  GitHub-verified release-bot commit touching only `CHANGELOG.md`.
- Every commit on the default branch since the latest tag is the merge of one
  Renovate PR whose commits are all Renovate's and verified. It changes only
  managed tool-pin locations (`tool_pin_rules.py`: `versions.env` pins, the
  lintro PyPI and image pins, the AI review CLI manifests and their lock
  files, annotated action pins), by swapping versions or digests pairwise
  with no downgrade. Python pins are ordered by PEP 440 and every other pin
  by SemVer, and a version never turns into a digest or back. Lock files
  must stay on their registry hosts.

The merge step then re-reads the PR head and, last, the default-branch tip,
and squash-merges bound to that head. Nothing is armed, so a later refresh of
the version PR cannot inherit an auto-merge. The release App bypasses only the
`main` ruleset's signature and linear-history rules, not the required-check
rulesets, so GitHub still enforces required checks and resolved threads.
Auto-merge the release bot itself enabled on a version PR that fails the check
is turned off; auto-merge a person enabled is left alone. Patch and minor
releases qualify alike; any other release is merged by hand.

To pause unattended release merges without editing the workflow, set the
repository variable `LGTM_CI_AUTO_MERGE_RELEASES` to `false` (any case:
GitHub compares the strings case-insensitively); the job is then skipped
entirely (no merge and no disarm). Delete the variable, or set any other
value, to resume.

One window remains: a push to the default branch between the tip read and the
merge call. The squash merge body carries a `Release-Base: <checked tip>`
trailer, and `release-auto-tag.yml` verifies it before tagging: a release whose
first parent is not that commit is not tagged, and the job names the unchecked
commits. A release a person merged has no trailer and is tagged as before. The
merge step also fails red after merging in that case. The lintro PyPI pins wait three hours after
a lintro release before Renovate proposes them, so a burst of fix-ups usually
becomes one bump and one release.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-rust-binaries`](../reference/reusable-build-rust-binaries.md)
- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-docker`](../reference/reusable-docker.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
