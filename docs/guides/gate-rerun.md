# Gate re-run companion (`reusable-all-checks-gate-rerun.yml`)

<!-- Begin guidance -->

A gate verdict is final: when a check fails and a re-run of that check then
succeeds, the gate that already failed stays red and auto-merge stalls. The
re-run companion refreshes it. The caller owns a `workflow_run` trigger that
lists the workflows the gate waits on. When one of them completes with
`success` on a **later attempt** (`run_attempt > 1`), the companion re-runs the
failed jobs of every failed run of the caller's gate workflow on the same head
SHA. Add it as a second workflow file beside the gate (`preview` tier until a
consumer run is recorded):

```yaml
name: Gate Refresh

"on":
  workflow_run:
    # The workflows the gate waits on, by their `name:`. Never list the gate
    # or this workflow: no refresh loops.
    workflows: [CI, Lint]
    types: [completed]

permissions: {}

# No workflow-level concurrency: see "Concurrency" below.

jobs:
  refresh:
    if: >-
      github.event.workflow_run.conclusion == 'success'
      && github.event.workflow_run.run_attempt > 1
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-all-checks-gate-rerun.yml@<sha> # vX.Y.Z
    permissions:
      actions: write
      contents: read
    with:
      gate-workflow: gate.yml
```

- **`gate-workflow`** (required): the file name of the workflow that calls
  `reusable-all-checks-gate.yml`, for example `gate.yml`. Only a bare file name
  is accepted: a letter or digit first, then letters, digits, `.`, `_` and
  `-`, ending in `.yml` or `.yaml`, at most 128 characters. Anything else (a
  path, another extension, spaces or shell characters) fails the job before
  the handler makes any API call. The value reaches the handler through the environment, never
  as shell text. Gate runs are matched by that workflow file, not by name.
- **Trigger:** `workflow_run` with `types: [completed]` and an explicit list of
  workflow names. Only a successful later attempt of a listed workflow starts
  a refresh; this repository contract-tests its own list against every pull
  request workflow. Once started, the handler judges the gate against the
  runs of every workflow on the head (see below), so a later-attempt success
  of an unlisted workflow counts when a listed one starts the handler, but
  never starts one on its own. That costs at most one extra gate run per
  failed gate run and newly standing success; each event lane's gate run on
  the head is a separate gate run and can get its own.
- **Concurrency:** give the caller workflow no `concurrency:` of its own. The
  reusable job serializes handlers per gate file and head SHA and never
  cancels a running one. Every listed completion, first attempts and failures
  included, starts a caller run whose job is then skipped; a workflow-level
  group would let such a run take the single waiting place from a handler
  that had a gate to refresh.
- **No loops:** never list the gate workflow or the companion itself. The
  handler refuses, and fails the job, when the completed workflow's file is the
  gate (`gate-workflow`) or the companion (from `github.workflow_ref`), or when
  the event carries no workflow path.
- **Permissions:** `actions: write` and `contents: read` on the calling job,
  and `permissions: {}` for the workflow. `actions: write` is the only scope
  GitHub accepts for re-running another workflow's jobs. No secret is needed;
  a private mirror passes only the optional tooling credential
  (`LGTM_CI_TOOLING_TOKEN` or the tooling App pair).
- **Code it runs:** a `workflow_run` workflow always runs from the default
  branch, and the job checks out only the lgtm-ci tooling at the pinned
  reusable commit (`job.workflow_sha`). It never checks out the pull request's
  code or the event's head SHA and downloads no artifact. The trigger only
  takes effect once the caller file is on the default branch.
- **Egress:** `block` with the `github-minimal` preset by default; the
  standard `egress-policy`, `egress-preset`, `allowed-endpoints`,
  `allowed-endpoints-mode` and `runner-image` inputs apply as in
  [workflow-contract.md](../workflow-contract.md). `timeout-minutes` defaults
  to 5.

What it does on each eligible event: the delivery only wakes the handler,
which then reconciles from the head's current state rather than from its own
event, so a replayed or delayed delivery is not skipped: it runs and decides
from the head's runs like any other.

1. It lists the gate file's runs on the head SHA
   (`GET /actions/workflows/<gate-workflow>/runs?head_sha=…`). With no failed
   gate run there it stops: nothing to refresh, however busy the head is.
2. Otherwise it lists the runs of every workflow on the head SHA
   (`GET /actions/runs?head_sha=…`, every event lane). The listing must
   contain the run that woke the handler.
3. From that list it takes the newest **standing later-attempt success**: a
   run on the head, from neither the gate nor the companion, whose latest
   attempt is 2 or later and completed with `success`. A run retried again
   since its success no longer stands; its newer attempt decides. With none,
   it refreshes nothing.
4. It re-reads each failed gate run immediately before posting
   `rerun-failed-jobs` and re-runs only one that completed with `failure`
   before that success. A gate that failed at or after it has already judged
   it, so a replayed delivery cannot retry a newly failed attempt. It then
   verifies that the attempt advanced or entered a queued or running state.
   Successful, queued and in-progress gates are left alone. A failed re-run
   request is not retried, since an ambiguous response may already have
   applied; the job fails and names the gate.

**Complete or red.** GitHub answers a `head_sha` search with at most 1,000
runs, and pagination cannot reach past that. Each listing is paginated, keeps
every page's `total_count`, and counts only when every page reports the same
total, that total is below 1,000, and the de-duplicated runs number exactly
that total. Otherwise the job fails red with the reason before any write: a
head with 1,000 or more runs cannot be reconciled, and needs a manual gate
re-run. Malformed data fails too, and every failure names its reason. Every
run the handler reads must have a positive integer `id`, a non-empty `path`
and `status`, a 40-character `head_sha`, a string `conclusion` (or `null`
while the run is not completed), an integer `run_attempt` of 1 or more and a
parseable `updated_at`. That covers every run in both listings, the run in
the event, and each read of a gate run before and after its re-run request.

- An event that is not JSON, has no `workflow_run` object, or carries a
  malformed run fails the job before any API call.
- A listing that is not JSON or holds a malformed run fails the job before
  any write.
- A malformed read of one gate run, or one that is not JSON, fails that gate
  run. Before the request it posts no re-run for it. After the request it is
  never taken as proof that the re-run started. Other gate runs are still
  refreshed, and the job ends red.

Why a replaced handler loses nothing, while the listings are complete: GitHub
keeps one running and one waiting job per concurrency group, a newer job
replaces the waiting one (it shows as cancelled), and start order is not
guaranteed. Whichever job ends up running was queued after the replaced job,
so after that job's success completed. It reads the head's runs when it
starts, so it sees that success and refreshes every gate run it outdates. A
delayed delivery whose own success is older than the gate failure therefore
still refreshes the gate when a newer success stands. When a listing cannot be
shown complete the job fails red instead, so a lost refresh is visible rather
than silent. GitHub's `concurrency.queue: max` (up to 100 waiting) is not
used: it would start one handler per success and cancel new ones once full,
where reconciliation needs only the last one.

What it does not do: it does not re-run a gate after a first-attempt success,
a new run of a workflow (as opposed to a later attempt of the same run), a
third-party status or a check from another app. It does not re-run the failed
check itself (see `reusable-auto-rerun-on-infra-failure.yml`), does not touch
a gate on another head SHA, and does not create a new gate run.

This repository's own `all-checks-gate-rerun.yml` calls the local reusable
with `gate-workflow: all-checks-gate.yml` and, in replace mode, the exact five
hosts it allowed before the reusable form existed. Its behaviour changed with
the reusable form in four ways:

- it reconciles across the head's runs instead of judging only its own
  delivery;
- it counts unlisted workflows' later-attempt successes once a listed one
  wakes it;
- it has no workflow-level concurrency group, and is serialized by the job's
  group per gate file and head SHA;
- it fails red, with the reason, on an incomplete listing or malformed data,
  where it used to skip quietly.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-all-checks-gate`](../reference/reusable-all-checks-gate.md)
- [`reusable-all-checks-gate-rerun`](../reference/reusable-all-checks-gate-rerun.md)
- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)

[Back to Reusable Workflows](../reusable-workflows.md)
