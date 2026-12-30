# All checks gate (`reusable-all-checks-gate.yml`)

<!-- Begin guidance -->

Native auto-merge and the merge queue wait for **required** checks only, so a
PR (Renovate automerge included) can merge while non-required checks are
still running or after one failed. This gate turns "every check passed" into
one required context. It polls the commit's workflow runs, check runs and
commit statuses until nothing is queued or in progress and nothing has
changed for `settle-seconds`, then passes only if every other check
concluded `success`, `skipped` or `neutral`:

- **Workflow runs** for the commit: a run that is not completed keeps the
  gate waiting (this covers jobs still waiting on `needs:`, which have no
  check run yet). A run that concluded `failure`, `cancelled`, `timed_out`,
  `startup_failure` or `action_required` fails the gate. Newer runs of the
  same workflow file can supersede a cancelled run and its checks. They
  must have at least one non-skipped check and a non-skipped check for
  each job the cancelled run left unfinished. Failed checks still count.

  With the default `cancelled-without-jobs: supersede`, **the gate can pass
  even if the tests never ran**. If the cancelled run recorded no unfinished
  job, a newer run that only synced labels can clear it, even if it skipped
  the tests. This includes a run cancelled before any job started or after
  only a successful setup job.

  Set `cancelled-without-jobs: fail` to keep those cancellations red, even
  for a cancelled duplicate of a healthy run. Only the latest attempt of the
  cancelled run counts, and jobs matched by `ignore-checks` do not. Re-run
  the cancelled run itself with `gh run rerun <run-id>` using the ID in the
  gate log or summary. If the gate already finished, refresh it as described
  below.

  **Limit of both settings: the gate cannot see that a green job did nothing.**
  If a job starts, finds no work (an unrelated label, say) and ends green, it
  can stand in for a cancelled job of the same name in an older run, and the
  gate passes although the work never ran. Decide in the job's `if:`, or in an
  earlier job it `needs`, so that a job without work shows as skipped. A skipped
  job never replaces a cancelled one. Take care with `concurrency` as well: a
  workflow-level group can cancel a run before it has any job, and `fail` keeps
  that run red.

  To clear a run that failed only on infrastructure, re-run that run
  (`gh run rerun <run-id> --failed`): the re-run keeps the run ID and its
  latest attempt is what counts, while a new run of the same workflow does
  not replace the failed one. The external consumer canary prints this
  command when its result is inconclusive
  ([workflow contract](../contract/external-verification.md#the-canary)).

- **Check runs** from every app: anything other than `success`, `skipped`
  or `neutral` (`failure`, `cancelled`, `timed_out`, `action_required`,
  `stale`, `startup_failure`, or no conclusion) fails the gate. Actions check runs are
  judged per workflow run and job name (the newest re-run attempt counts),
  so jobs that share a name in different workflows are judged separately.
  Retried Actions runs additionally use complete job-to-check attempt membership,
  preserving every current matrix job ID and retaining ambiguous historical
  failures. A cancelled, never-started `inputs.job-name` placeholder is retired
  only for the audited CodeQL source contract, after both attempts' runner
  headers attest the same immutable reusable revision and evaluated inputs and
  the later setup and analysis actually succeed. This currently supports one
  explicit language and the exact workflow/generator bytes recognized by
  `reconcile_check_retries.py`; auto-detect, multiple languages, other dynamic
  graphs and unavailable evidence keep the cancellation. The one
  successful-run rule: when an older attempt's same-name matrix legs
  concluded `cancelled`, they are retired only if the latest attempt of the
  same run has at least as many legs of that name and every one of them
  completed with `success` (a full re-run of the matrix). Older `failure`,
  `timed_out`, `action_required` or other non-passing legs, a failed-only
  re-run with fewer legs, and any non-success latest leg keep the gate red.
- **Commit statuses**: `pending` (CodeRabbit, `renovate/stability-days`)
  counts as not finished; `failure` and `error` fail the gate.

It gates the PR head SHA on `pull_request` and `merge_group.head_sha` on
`merge_group`, needs no secrets (read-only `GITHUB_TOKEN`, so fork PRs
work; a private mirror passes only the optional `LGTM_CI_TOOLING_TOKEN`)
and has a static job name. Put it in its **own** workflow file, one
per repository: runs of the calling workflow are excluded so a gate never
waits on itself or on an older gate run for the same commit; a gate that
shares its workflow run with other jobs fails and says so. Require the
context `gate / ✅ All Checks Passed` (caller job id `gate`), with GitHub
Actions as its expected source, in the ruleset.

```yaml
name: All Checks Gate

on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  merge_group:

permissions: {}

concurrency:
  group: all-checks-gate-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: true

jobs:
  gate:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-all-checks-gate.yml@<sha>
    permissions:
      actions: read
      checks: read
      contents: read
      statuses: read
```

| Input                    | Purpose                                                             |
| ------------------------ | ------------------------------------------------------------------- |
| `timeout-minutes`        | Job timeout; the wait gives up 3 minutes earlier                    |
| `settle-seconds`         | Quiet period before the verdict                                     |
| `poll-interval-seconds`  | Seconds between API polls                                           |
| `ignore-checks`          | Regex (jq) of check, status or workflow names to skip               |
| `allow-empty`            | Pass when no other check exists                                     |
| `cancelled-without-jobs` | `supersede` (default) or `fail` when no unfinished job was recorded |
| `fail-on-draft`          | Fail draft PRs at once instead of gating them                       |
| `head-sha`               | Override the gated commit                                           |

Choose `timeout-minutes` above the longest dependency path plus setup, queue,
settle time and the three-minute reporting margin. A caller with a 120-minute
Docker job needs a larger gate budget, for example 130 minutes; the reducer
derives its wait budget from that input rather than imposing a one-hour cap.
When the wait ends with nothing pending, the gate uses up to 90 seconds of that
margin, once, to finish the quiet period; a runner without the `timeout` command
gets no extra time. A new or changed check restarts that
period as usual, but the end does not move; a check still pending then fails the
gate by name. A `settle-seconds` that does not fit fails at the limit.

The standard `egress-policy`, `egress-preset` (default `github-results`, for
Actions log downloads as well as the API),
`allowed-endpoints`, `allowed-endpoints-mode` and `runner-image` inputs
apply as in [workflow-contract.md](../workflow-contract.md). Outputs: `status`
(`passed`/`failed`) and `exit-code`.

## Gate for consumers

A repository outside lgtm-ci adopts the gate with one dedicated workflow file
that pins the reusable to an exact SHA and needs no secrets (a caller on a
private mirror adds `LGTM_CI_TOOLING_TOKEN`; see
[Tooling token](../contract/job-names.md#tooling-token-1451)):

```yaml
name: Gate

"on":
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
  merge_group:

permissions: {}

jobs:
  gate:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-all-checks-gate.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      checks: read
      contents: read
      statuses: read
```

- **Permissions:** `actions: read`, `checks: read`, `contents: read` and
  `statuses: read` on the `gate` job, and `permissions: {}` for the workflow.
  Granting less fails the run at parse time.
- **Triggers:** `pull_request` and `merge_group`, and no `push`. The merge
  queue only starts the gate if the workflow listens for `merge_group`, and the
  required context must exist for the queued commit as well as the PR head.
  Leave out `workflow_dispatch`: the gate judges the checks of one commit, and
  a dispatched run has no pull request head to judge.
- **Ruleset:** require `gate / ✅ All Checks Passed` with GitHub Actions as its
  source. The `gate` prefix is the caller job id.

It differs from `reusable-required-check.yml` in what the one required context
stands for. `reusable-required-check.yml` turns the result of a single upstream
job (`needs.<job>.result`, optionally its `passed` output or a `results.v1`
document) into one named required context, and does not look at anything else.
`reusable-all-checks-gate.yml` ignores your job graph and waits on every other
workflow run, check run and commit status on the commit. Use the first to
require one job's verdict under a stable name, and the second so that native
auto-merge and the merge queue wait for everything.

## Ignored checks

`ignore-checks` changes the verdict, not visibility: the final step summary and
log list observed matching workflow runs, check runs and status contexts under
**Ignored (not judged)** with their current conclusion or status. Check runs
belonging to an ignored workflow are listed too, even when their own names do
not match. They do not count toward passing, failing, pending or settling; an
ignored-only head still needs `allow-empty: true` to pass. Own-workflow and
superseded exclusions are not treated as ignored checks. While judged workflows
are pending, only workflow runs are fetched, so timeout summaries can list only
the ignored workflow runs observed at that point.

Limitations:

- **Request budget.** While a workflow run is in progress a poll costs one
  request, otherwise three plus one jobs listing per retried run (more when
  a list passes 100 entries). Placeholder reconciliation also fetches immutable
  source and completed job logs once, caching them for the remaining polls.
  While a workflow run is pending the gate polls every `poll-interval-seconds`,
  so it sees the end of the last run within one interval. While only checks or
  statuses are pending a poll costs three requests, so the pause grows by half
  each time, up to two intervals. `GITHUB_TOKEN` allows 1,000 requests per hour
  per repository on github.com and 15,000 where an Enterprise Cloud account owns
  it, shared by every workflow. About this many requests an hour at the default
  60 s, while the same checks stay pending, before retry lookups and with lists of
  up to 100 entries:

  | Gates waiting at once | On a workflow run | On checks or statuses only | Fits github.com | Fits Enterprise Cloud |
  | --------------------- | ----------------- | -------------------------- | --------------- | --------------------- |
  | One                   | 60                | 93                         | Yes             | Yes                   |
  | Ten                   | 600               | 930                        | Yes             | Yes                   |
  | Thirty                | 1,800             | 2,790                      | No              | Yes                   |

  While what is pending keeps changing, and in the quiet period at the end, a gate needs
  up to 180 an hour. A busy repository on github.com uses more requests than up to
  v0.132, whose pause grew to four intervals. For thirty gates set
  `poll-interval-seconds: 360` (about 300 and 500 requests an hour), or use fewer tools
  that only set a status. A rate-limited poll waits instead of failing.

- **Jobs a cancelled run never started** (still waiting on `needs:`, so
  skipped or without a check run) are not compared against newer runs: if
  a newer run of the same file skips them too (say behind
  `if: github.event.action != 'labeled'`), they go unchecked. Check runs a
  workflow creates through the API are not tied to its run, so
  `ignore-checks` must match them by name.
- **`pull_request_target` workflows** run on the base commit, not the PR
  head, so the gate does not wait for their runs; only check runs that land
  on the PR head commit are gated.
- **Duplicate job names in one run** cannot be told apart from re-run
  attempts, so only the newest counts; the run's own conclusion still fails
  the gate.
- **The verdict is final until refreshed.** The optional
  [re-run companion](gate-rerun.md#gate-re-run-companion-reusable-all-checks-gate-rerunyml)
  refreshes failed gates after successful later workflow attempts. Without it,
  or when a pending status resolves after the gate timed out, re-run the gate
  manually. First-attempt successes, third-party statuses and new workflow runs
  (as opposed to later attempts of an existing run) do not trigger refresh.
  A failed run stays failed even when a later run of the same workflow on
  the same commit is green (for example after close and reopen): re-run the
  failed run itself.
  Statuses that can stay pending for hours (`renovate/stability-days`) or
  jobs waiting on an environment approval will time the gate out; list them
  in `ignore-checks` if they are enforced elsewhere. For a job, match its
  workflow's name: a matched workflow is dropped together with its check
  runs (matching only the job still waits for its workflow run). When
  `reusable-auto-rerun-on-infra-failure` re-runs failed jobs, raise
  `settle-seconds` above its start-up delay (a few minutes) so the gate
  sees the re-run. Workflows that start after the gate finished (for
  example on `labeled` or `edited`) are not gated: add every
  `pull_request` activity type your other workflows use to the gate's
  trigger types.
- **Nothing to gate fails.** When no other check or status exists on the
  commit after the settle period the gate fails, so a merge queue whose
  workflows do not trigger on `merge_group` cannot merge unchecked. Set
  `allow-empty: true` for a repository with no other CI.
- **Same-SHA re-trigger window.** On `ready_for_review` or `reopened` the
  previous gate result for the same commit stays visible until the new run
  registers its check (seconds). Drafts are gated like any PR, and
  workflows that skip on drafts report `skipped`, so a draft's gate can be
  green on nothing real; `fail-on-draft: true` makes it red instead.
- **Trust model.** As with every `pull_request` check, a PR can edit the
  caller workflow (for example `ignore-checks: '.*'`). Protect
  `.github/workflows/` with CODEOWNERS review and pin the required check's
  source to GitHub Actions.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-all-checks-gate`](../reference/reusable-all-checks-gate.md)
- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)

[Back to Reusable Workflows](../reusable-workflows.md)
