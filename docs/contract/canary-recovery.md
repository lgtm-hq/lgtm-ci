# External canary recovery

<!-- Begin guidance -->

Read [how the canary runs](external-verification.md#the-canary) and
[which failures it retries](canary-retries.md) before clearing a failure.

**Runs that never start (#1601).** GitHub sometimes creates a dispatched run
and never starts it: the run stays `queued`, the jobs API reports
`total_count: 0`, and the run cannot be cancelled (both cancel and
force-cancel answer HTTP 409 "Cannot cancel a workflow run that has not been
queued yet"). A run that only waits for a runner is different: its jobs exist
and are `queued`. When a dispatched gate or informational run is still
`queued` with no job at all `CANARY_REDISPATCH_AFTER_SECONDS` (default 300)
after its dispatch, the canary dispatches that workflow once more on the same
ref, with the same (no) inputs, and judges it by the new run:

- Detection costs no extra call per poll for healthy runs. The jobs of a run
  are counted (`jobs?per_page=1`, `total_count`) only when the run is still
  `queued`, has no started job and is past the threshold, and only once for
  a run that has jobs. A failed count never triggers a second dispatch.
- The new run is matched like an infrastructure retry: only runs created
  after the second dispatch, other than the first run's URL, can supply its
  result. A failed second dispatch response is reconciled the same way and,
  if no matching run appears, the fixture stays `queued-timeout` with a
  note.
- The first run is asked to cancel (GitHub's answer, normally the 409, is
  logged) and is then left alone. If it starts late, the canary cancels it
  once and keeps watching it. The second run decides, with two exceptions
  that keep a failure from being hidden:
  - If the first run is seen to finish anyway with a conclusion other than
    `cancelled` or the expected one, while the second run concluded as
    expected, the first run's conclusion takes the row: a failure of either
    run counts. That run is classified like any other, so a proven
    fixture infrastructure failure is inconclusive for a gate; it is never
    dispatched a third time. The canary does not wait for the first run once every
    fixture is resolved, so only a conclusion seen while polling counts.
  - If the first run started late and the second run concluded `cancelled`
    (GitHub can cancel it when both runs share a concurrency group), a gate
    is inconclusive, not failed.

  Cleanup cancels every unfinished run on the ref and keeps the ref while a
  run is unsettled, as for any other run. A later canary prunes that ref
  (#1605; for another candidate through the sweep below) once the attempt that owns it has
  completed (read from lgtm-ci's Actions API, using the run and attempt in
  the ref name) and every unfinished run on it is still `queued` and has no
  job. Its latest attempt must also be at least
  `CANARY_NEVER_STARTED_PRUNE_HOURS` old (default 24, and never less). The
  age runs from the later of `created_at` and `run_started_at`, because a
  re-run keeps `created_at`. The canary then lists the ref again. That
  listing must still show every recorded dispatch (below), and every run still
  unfinished on it is read again: it must be one of the runs checked, still
  `queued` on the same attempt, with no job, and old enough. Only then does
  the canary delete the ref, and only once the ref is gone does it try, once,
  to delete each of those runs. A cleanup that fails before or at the ref
  delete has therefore changed nothing, and the next one decides on the same
  evidence. Deleting the ref under such a run is safe for four reasons:
  - GitHub ends a job that waits for a runner after 24 hours, so a run with
    no job at that age has no job that could start.
  - The run is pinned to its head SHA, not to the ref.
  - Deleting the ref was tested live: the fixture's run delete for such a
    run answered HTTP 403 "Could not delete the workflow run", even for the
    repository owner. Deleting its ref answered 204, and the run stayed
    `queued` with no job.
  - The owning canary attempt has completed, so no canary reads the result of
    a fixture run on that ref. The re-reads narrow the race but cannot close
    it, because GitHub has no compare-and-delete: if such a run still started
    after the ref is gone, the cost is one failed fixture run nobody waits for.

  No later canary retries a run delete that failed, because the ref is gone:
  the run stays `queued`, and is logged and counted in the summary so that it
  stays visible. A ref with no run goes only once its owning attempt
  completed at least `CANARY_NEVER_STARTED_PRUNE_HOURS` ago (the attempt's
  `updated_at`; the attempts API has no `completed_at`): no canary attempt
  waits that long for a run to appear, and an earlier empty listing cannot
  prove that an ambiguous dispatch was rejected. A ref
  whose run is younger than the threshold is kept, logged and counted. Any
  API error, missing or unparseable timestamp, job on the run, changed
  attempt or active owning attempt keeps the ref. So does a threshold that is
  unset, malformed or below 24 hours; such refs are logged but not counted.
  The full run rejects such a threshold up front.

  **Dispatch record (#2011).** A listing in which every run is completed does
  not prove that every dispatch is in it: a run can appear late. A canary
  that leaves its ref behind therefore publishes what it tried to dispatch,
  retries and ambiguous responses included, as a notice titled
  `external canary dispatches` on its own check run
  (`<branch> <total> <file>=<count> ...`). A later canary reads it from the
  check run of the owning attempt's canary job and keeps the ref when:
  - the record is missing, unreadable, truncated, contradictory, names
    another branch or has an empty or repeated workflow name. That includes
    refs left by a canary from before this record existed, and by one whose
    runner died before cleanup;
  - GitHub lists some runs on the ref but fewer than the record counts for a
    workflow. A dispatch GitHub really rejected looks the same.

  Neither reason expires with age. An empty listing still follows the 24-hour
  rule above, once the record is readable. A failed read of the record (API or
  auth error, timeout, spent budget) also keeps the ref, reported as an API
  error so a later canary tries again. Reading it takes `checks: read` on the
  canary job and no extra egress host.

  To recover such a ref by hand, check that its owning attempt (the run and
  attempt in the ref name) has completed and that no fixture run on the
  branch is unfinished. If a dispatch is unaccounted for, also wait until the
  attempt completed at least 24 hours ago. Then delete the ref:

  ```bash
  gh run list --repo TurboCoder13/lgtm-ci-consumer-fixture --branch <ref> --limit 100
  gh api -X DELETE repos/TurboCoder13/lgtm-ci-consumer-fixture/git/refs/heads/<ref>
  ```

  **Cross-SHA sweep (#1652).** The steps above alone reach only refs of the
  current candidate, so leftovers of earlier candidates were never revisited.
  After its own cleanup (stale refs of its SHA, then its own ref), every
  canary that created a ref sweeps the `canary/` refs of other candidates
  through the same per-ref decision (one function serves both). The sweep:
  - checks at most `CANARY_SWEEP_MAX_REFS` refs per canary run (default 20,
    0 disables it, at most 999). Three quarters of the cap, rounded up, go
    to the oldest refs by the run id in the name. The last quarter is taken
    from the younger refs, starting at an offset of `GITHUB_RUN_NUMBER`
    modulo their count (one ref further each run, so every younger ref takes
    its turn first), so refs kept for good at the head of the queue cannot
    stop all progress. That rotating quarter is checked first, because it changes
    every run: slow refs at the head of the queue cannot use up the budget
    before it is reached;
  - has a wall-clock budget, `CANARY_SWEEP_BUDGET_SECONDS` (default 120). It
    checks the budget before each ref and stops once it is spent, reporting
    "budget exhausted" and how many refs are left for the next run;
  - bounds every API call it makes: GNU `timeout` ends a call after
    `CANARY_SWEEP_CALL_TIMEOUT_SECONDS` (default 30) or at the budget's end,
    whichever comes first, and starts no call after it. `timeout` signals the
    call's whole process group, and SIGKILL follows 5 seconds after a SIGTERM
    that is ignored. A timed-out call counts as an API error and keeps the
    ref. Only GNU coreutils `timeout` qualifies (`gnutimeout` first, then
    `timeout`, checked by `--version`): the uutils `timeout` that
    ubuntu-26.04 ships as `timeout` sends that SIGKILL to the direct child
    only, so a descendant that ignores SIGTERM survived it (#1656), as
    `scripts/ci/docker/wait-for-harden-runner.sh` already notes. The check
    runs once per sweep, after the job-limit check and inside the budget:
    each candidate must print its banner within 3 seconds (or what is left
    of the budget, if less), read with bash's own `read -t` so that a
    `timeout` that hangs is killed and rejected; no GNU `timeout` in time
    skips the sweep. The call writes its output to files in a per-sweep
    spool directory rather than to the caller's pipe, so even a descendant
    that leaves the process group, which no `timeout` reaches, cannot keep
    the sweep waiting. A response that cannot be read back from those files
    fails the call like an API error (a failed call keeps its own status),
    so it never passes for an empty listing. The files go after each call,
    and the directory when the sweep ends, also on SIGTERM, SIGINT or SIGHUP;
    only a hard SIGKILL leaves them, on a runner VM that is discarded. The
    whole sweep therefore ends within the budget plus 5 seconds;
  - is skipped when the job is too close to its limit. The script records
    its start (`$CANARY_STATE_DIR/started`) when it begins. The sweep runs
    only if its budget plus the 5-second kill grace ends at least 10 minutes
    before `CANARY_JOB_TIMEOUT_MINUTES` (55, the job's `timeout-minutes`,
    contract-tested) counted from that start. The 10 minutes cover the steps
    before the script (harden-runner, checkout, token mint, about one to two
    minutes), the steps after it (the always-run cleanup step and the
    1-minute harden-runner recheck) and slack. A missing or unreadable start,
    or no GNU `timeout`, also skips the sweep;
  - never touches a ref whose name is not `canary/<40-hex>-<run>-<attempt>`
    (for example a bare `canary/<sha>`), and lists it in a `~~~` fenced block
    in the summary, so backticks, `<`, `>` or `|` in a name stay literal text
    (Git forbids `~` in ref names; one is replaced all the same);
  - runs once per canary run, in a subshell, after the verdict is written: a
    sweep error or timeout is logged and ignored, never changing the canary's
    result. Inside that subshell `set -e` is off (it runs on the left of
    `||`), so each call is checked explicitly. The own-ref cleanup's status
    is kept and returned after the sweep;
  - reports in the log and the step summary the refs removed, the refs kept
    with their reason (owning attempt active, dispatch record missing or
    unreadable, dispatched run not listed, unfinished run, never-started
    run too young, no run and owning attempt completed too recently,
    unverifiable, API error or timeout), the refs left for the next run by
    the cap or the budget, the unparseable names and the never-started runs
    left queued without a ref. "Unverifiable" means the owning attempt's
    completion time is unreadable or in the future, or the threshold is
    unset, malformed or below 24 hours.

  The full run rejects a malformed `CANARY_SWEEP_MAX_REFS`,
  `CANARY_SWEEP_BUDGET_SECONDS`, `CANARY_SWEEP_CALL_TIMEOUT_SECONDS` or
  `CANARY_JOB_TIMEOUT_MINUTES` up front; the cleanup-only path skips the
  sweep instead. `CANARY_NEVER_STARTED_PRUNE_HOURS`, `CANARY_SWEEP_MAX_REFS`
  and `CANARY_SWEEP_BUDGET_SECONDS` are set once in the job's `env:`, so the
  canary step (and its EXIT trap) and the always-run `--cleanup` step use the
  same values.

  API cost per canary run: one paginated listing of `canary/` refs, then per
  ref one owner read in lgtm-ci (status and completion time in one call), one
  page of fixture runs, two reads for the dispatch record and the ref delete,
  so 5 calls; a ref held by `k` never-started runs costs `6 + 5k`. With the
  default cap that is about 100 calls when no ref holds a never-started run,
  and the budget bounds the time whatever the count.

- A fixture is dispatched at most twice for any reason: after a second
  dispatch for a never-started run there is no infrastructure retry, and
  after an infrastructure retry there is no second dispatch for a run that
  never starts. At most `CANARY_MAX_REDISPATCHES` (default 3; 0 disables
  it) such second dispatches happen per canary run; further never-started
  runs end `queued-timeout`. One or two of about 45 runs never started per
  canary attempt when this was observed, so three leaves headroom while an
  outage still ends inconclusive. Both settings must be plain decimal
  numbers without leading zeros.
- This path never dispatches a run that started and failed again (only the
  infrastructure retry above does, and only with proof), and a fixture
  whose second run never starts either stays `queued-timeout`
  (inconclusive). Manual workflows are never dispatched a second time;
  `not_dispatched`, `via_probe` and `not_applicable` rows are not dispatched
  at all.
- The second dispatch uses the original queue budget and in-flight limit (a
  never-started run frees its slot), so it adds no time to the canary's
  bound of about 50 minutes; a run detected too close to the queue deadline
  ends `queued-timeout`.

The log has one line per second dispatch (`re-dispatching <file>: run <url>
is still queued with no jobs ...`). The summary links both runs in the Run
column (`[run](<second>) · [first run, not started in time](<first>)`, or
`[run](<first>) · [second run](<second>)` when a late first run decides) and
adds a note per fixture dispatched twice.

**Clearing a commit after an infrastructure failure.** The all-checks gate
keeps every earlier failed or cancelled run on a commit gating it, even after
a later run on that commit succeeds (see
[the all-checks gate](../guides/all-checks.md#all-checks-gate-reusable-all-checks-gateyml)).
So a fresh canary run, an empty commit or a `labeled` re-trigger does not
clear a commit whose only failure was infrastructure. Re-run the failed
canary run instead:

```bash
gh run rerun <canary-run-id> --repo lgtm-hq/lgtm-ci --failed
```

The re-run keeps the run ID and replaces its attempt, so once it succeeds the
run counts as green. `all-checks-gate-rerun.yml` then refreshes the failed
`All Checks Gate` on the same head SHA. The inconclusive annotation prints
this command with the run ID filled in. Re-run only a canary whose failed
rows are `⚠️ inconclusive`. A `❌ gate failed` row is a product failure: fix
it with a new commit. The one exception is an apt DNS failure confirmed in
the fixture job log, which the canary cannot classify yet (see above).

For `pull_request` events, the candidate PR number from the workflow context
is queried through the lgtm-ci GitHub API at start and again after polling,
before the final verdict. A closed or merged candidate ends with `::notice::`
and exit 0 because the canary no longer applies; cleanup still runs. Closed at
the start, it is skipped without fixture writes. Closed while the canary ran,
it keeps the results table and the real `gate-failures` count (`mode=full`),
and never emits the pass verdict (#2011). Failed,
empty, or unrecognized API state lookups fail closed, never as a closed PR.
Manual dispatch has no PR context and is unchanged.

When it runs:

- **Every pull request** starts the workflow (`opened`, `synchronize`,
  `reopened`, `ready_for_review`, `labeled`) so the check always reports. A
  small job, `Decide canary run (<PR number>)`, reads the PR as it is now
  through the API (an `on.pull_request.paths` filter would leave the check
  unreported and deadlock a required check). It starts the canary job when:
  - the branch starts with `release/`, whoever opened the PR;
  - the PR carries the label `needs-external-canary`; or
  - the PR touches, or moves a file out of, `.github/workflows/**`,
    `.github/actions/**`, `scripts/ci/**`, `schemas/**` or `examples/**`.
- **Without work the canary job shows as skipped**, never as green (#1339), and
  the run's summary says why. The all-checks gate could otherwise take a green
  run that did nothing for the replacement of a cancelled canary.
- **One commit gets one canary.** A label or `ready_for_review` leaves the
  commit in place, so its run waits up to five minutes for the older runs on the
  commit to decide. It skips when one of them has its canary queued or running,
  or recorded a full pass meanwhile. If that canary fails or is cancelled, the
  gate stays red until it is re-run, also when GitHub's job list lagged behind
  the failure. A `reopened` PR, a re-run, and a label added after the pass run
  the full set.
- **A push cancels only the canary of the commit it replaced**, as soon as it
  arrives and whether or not the new commit needs a canary. The new run starts
  once that canary has cleaned up. No canary can cancel another one: an old
  commit that wakes up late finds the PR moved on or closed and skips. In the
  seconds after that check it can still start; it then runs beside the new
  commit's canary and stops nothing.
- **How the all-checks gate reads the lanes.** Each PR and commit has a lane with
  one running and at most one waiting canary; when a third arrives, GitHub
  cancels the waiting one. A re-run has a lane of its own, so it runs beside the
  others and is never the third.
  - A cancelled canary of an older commit does not count: the gate reads the
    current commit only. If that commit becomes the head again, its new full run
    replaces the cancelled one.
  - A waiting canary that a newer run of the commit replaced is cleared when the
    newer one passes.
- **Other labels** skip both jobs.
- **Fork PRs skip**: they cannot read the App secrets. Re-run from a same-repo
  branch with the force label when a fork PR needs the evidence. A copy of this
  repository that is itself a GitHub fork skips the canary on all its PRs, as
  before #1339. Any other copy, private ones included, runs it, and a full run
  there still fails without the fixture App secrets.
- **Dispatch it** from the Actions tab with `ref` set to any commit, branch or
  tag (empty means the commit the workflow was dispatched on, e.g. `main`).
  Dispatch always runs the full set.

**Override (owner only, by convention).** The label `canary-informational`
makes a run whose gate failed report success: each failed gate becomes a
`::warning` annotation and the summary says why the run is green. It exists
for the observation period, when a fixture defect or a GitHub incident must
not block unrelated work. GitHub lets anyone with triage access apply a
label, so "owner only" is a convention, not an enforced rule; the table
still shows the red rows so the failure stays visible. The canary reads the
label when it ends, so adding it while the canary runs is enough; after a red
run, add it and re-run that run. Remove the label once the cause is fixed.
Blocking `inconclusive` results cannot be overridden.

**Status.** The canary is **not** a required check yet and the ruleset is
untouched. It is promoted to required after an observation period on real
PRs (#1123). Until then a red canary is a signal to read, not a merge
block. One full run dispatches roughly 25 fixture workflows (one on a
Windows runner), and the release-path workflows open and leave a version PR
in the fixture that is closed by hand.

## Token scope and rotation

The fixture token is a GitHub App installation token minted per run by
`actions/create-github-app-token` from two repository secrets on
`lgtm-hq/lgtm-ci`: `EXTERNAL_FIXTURE_APP_ID` and
`EXTERNAL_FIXTURE_APP_PRIVATE_KEY`. The App (`lgtm-ci-fixture-release`) is
owned by the fixture owner and installed on the single repository
`TurboCoder13/lgtm-ci-consumer-fixture` only, and its permission set must
include the three permissions below: GitHub refuses the mint (HTTP 422,
"The permissions requested are not granted to this installation") when the
App or its installation lacks one. The mint step names that repository and
requests **Actions: write** (dispatch and poll),
**Contents: write** (create and delete the `canary/<sha>-<run-id>-<attempt>` branch) and
**Workflows: write** (GitHub refuses to write anything under
`.github/workflows/` without it, through the git data API too; a token
without it fails at "create tree" with HTTP 403). The token has no access to
any lgtm-hq repository; the candidate ref, PR file list, and stale canary
owners' run status and dispatch records are read with the job's own
`github.token` (`contents: read`, `pull-requests: read`, `actions: read` and
`checks: read`). Only the canary job mints it, so a run without work and a
fork PR never do. The mint step runs with `continue-on-error`, and the canary
step then fails with "GH_TOKEN is required for a full run". The
token reaches the canary step as one named env value, there is no
`secrets: inherit`, and the hardened job can reach only `github.com:443` and
`api.github.com:443` (preset `external-canary`), which is all the mint step
needs as well. The infrastructure retry reads check-run annotations from
`api.github.com`, not job logs, because the job-logs API redirects to a
`productionresultssa<N>.blob.core.windows.net` results host that the preset
deliberately leaves out (#1475).

**Why an App token instead of a PAT (#1123).** The canary used to run on
`EXTERNAL_FIXTURE_TOKEN`, a fine-grained personal access token. A PAT is tied
to a person and expires on a calendar date (a silent red canary once it
lapses). The App belongs to no personal session and has no calendar expiry,
which is what makes the canary fit to become a required check. Each
installation token is scoped to the fixture repository and the three
permissions above and expires one hour after the mint, so a leaked _token_
is short-lived. The App private key is long-lived: this workflow passes it
only to the mint action, but a leaked key stays usable until it is deleted in
the App settings. `EXTERNAL_FIXTURE_TOKEN` is no longer read and can be
deleted.

What that does **not** protect against: on `pull_request` the job runs the
workflow and the script from the PR head, so a same-repository author with
push access can read the installation token or the App secrets, or point the
token at the fixture's `main`. The reach is the fixture only, which exists to
be written by candidates, and fork PRs never see the secrets. Treat the App
as a fixture credential, not an lgtm-ci one; a fixture ruleset on `main` is
the owner's lever against a hostile candidate.

Rotation: installation tokens rotate themselves (one per run). To rotate the
App key, generate a new private key in the App settings, update
`EXTERNAL_FIXTURE_APP_PRIVATE_KEY`, delete the old key, and run the canary
once by dispatch. If the key leaks, delete it in the App settings; nothing
else is affected because the App is installed on the fixture only.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
