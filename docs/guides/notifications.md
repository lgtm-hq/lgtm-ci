# Main failure notifier

<!-- Begin guidance -->

`reusable-main-failure-notifier.yml` generalizes the same dedup'd-issue
mechanism for **any** main-branch workflow (docker publish, Pages deploy,
dogfood lint, …) — with auto-merge and merge queue landing PRs unattended,
nobody is watching main between merges. Call it from a failure-gated job:

```yaml
notify-failure:
  needs: [build]
  if: failure() && github.ref == 'refs/heads/main'
  # yamllint disable-line rule:line-length
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-main-failure-notifier.yml@<sha> # vX.Y.Z
  with:
    workflow-key: docker-publish # stable key: one open issue per key+branch
  permissions:
    actions: read
    contents: read
    issues: write
```

Repeat failures comment on the existing open issue instead of filing new
ones (tracking key `main-workflow-failure:<key>:<branch>`). Companion
convention: while such an issue is open, treat main as red — disarm pending
auto-merges (`gh pr merge --disable-auto`) until a fix-forward PR lands.

`report-failures` defaults to `true`. GitHub rejects a reusable-workflow call at
startup when the caller job does not grant every permission the reusable
workflow declares. Grant at least `actions: read` and `issues: write` on the
caller job, or pass `report-failures: false` when upgrading from a release that
did not include failure reporting.

## Release failure notifier (tag publishes)

`reusable-release-failure-notifier.yml` is the tag-publish counterpart of the
two notifiers above. The branch-keyed mechanisms go quiet on tag runs
(`GITHUB_REF_NAME` is the tag, so a branch gate never matches), which is how a
half-published release used to stay invisible. This reusable deduplicates by
tag: one open issue per `<workflow-key>` + `<tag>` —
`release-failure:<key>:<tag>` — titled
`fix(release): tag publish failed: <tag> (<key>)`, labelled
`bug,ci,release,automation,infrastructure` (missing labels are skipped; create
`release` in the consumer if absent).

```yaml
release-failure-notifier:
  name: Report release failure
  needs: [pypi-build, pypi-upload, github-release]
  if: always()
  # yamllint disable-line rule:line-length
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-failure-notifier.yml@<sha> # vX.Y.Z
  with:
    workflow-key: publish-python-release # stable key: one open issue per key+tag
    tag: ${{ github.ref_name }}
    channels: ${{ toJson(needs) }}
    max-reruns: 3 # only with the auto-rerun reusable wired; default 0 files every failure
  permissions:
    actions: read
    contents: read
    issues: write
```

`channels` accepts `toJson(needs)` directly; per-job `url` (job link column)
and an optional `probe` (whether the channel already has the version) can be
added by building the JSON in a pre-step. Without a `url` the job column links
to the run, which lists every job.

A tag outside `^[A-Za-z0-9][A-Za-z0-9._+/-]{0,127}$` (a quote, `@` or a space,
for example) is refused: the job fails and no issue is touched.

Verdicts:

- **every channel success/skipped** — comments on and closes the tag's issue.
- **a channel failed** — files or updates the issue at once, with a channel
  table (channel, result, job link, probe) and the recovery tier per
  [release-security-policy.md](../release-security-policy.md). A transient
  failure now opens an issue that closes itself on a successful re-run
  (#1710): when the attempt is within `max-reruns` and its failed-job logs
  match an infra signature (the classifier the auto-rerun reusable acts on),
  the issue says an automatic re-run may follow (`rerun-may-follow`). The
  issue is keyed by workflow and tag, never by attempt, so the re-run's
  notifier (a `--failed` re-run re-runs the jobs that depend on the failed
  ones, and this job depends on every publish job) closes it when every
  channel publishes and updates it when the re-run fails too. Before #1710
  the job stayed quiet in this case, and a re-run the auto-rerun then
  declined left the failure unreported. A run of an event the auto-rerun
  never re-runs (`release`, for one) files with `ref-not-rerun`.

`max-reruns` (default `0`) only words the issue: set it to the caller's
`reusable-auto-rerun-on-infra-failure.yml` input when that reusable watches
this workflow, and pass the same `signatures` extension to both so they
classify alike. A wrong value never keeps a failure from being filed.
The failed-job log fetch is bounded like the auto-rerun script's
(`GH_CMD_TIMEOUT`, `LOG_FETCH_DEADLINE`); logs that stay unavailable file
rather than wait. The filed issue's summary states the classification reason
(re-run budget exhausted, no infra signature, logs unavailable). The contract
section is
[workflow-contract.md](../contract/release-reporting.md#tag-publish-failure-reporting-release-mode).

## Pending approval reporter

`reusable-pending-approval-reporter.yml` says when a run sits waiting for an
environment approval. The release failure notifier cannot: it `needs` the
publish jobs, so behind a protected environment it starts only after a
rejection or after GitHub's 30-day limit. Call the reporter on a schedule (and,
to close issues sooner, on `workflow_run` when the watched workflow completes):

```yaml
name: Pending approvals
on:
  schedule:
    - cron: "17,47 * * * *"
  workflow_dispatch:
permissions: {}
jobs:
  pending-approval:
    # yamllint disable-line rule:line-length
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-pending-approval-reporter.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      contents: read
      issues: write
    with:
      workflow: publish.yml
      environment: pypi
      tracking-key: publish
      threshold-minutes: 60
```

**What a pending approval holds open.** Until a reviewer decides, or GitHub fails
the job after 30 days, the run stays unfinished. Jobs that `needs` the waiting
job, a release failure notifier included, do not start. A concurrency group the
run holds stays held, so a later run in the same group does not proceed past it.

**What the reporter does:**

- A run attempt whose job has waited `threshold-minutes` or longer for a
  required reviewer of `environment` gets one issue, labelled
  `ci,release,automation` by default (missing labels are skipped). It is not
  commented on while the wait goes on, nor filed again if closed by hand.
- An attempt that concludes successfully closes its issue.
- A rejection, an expiry, a cancellation or a failure is commented on the issue
  once and added to its body; the issue stays open for a person.
- State it cannot read fails the job with `unreadable approval state`, after
  the other runs are handled. It never counts as nothing waiting. Wire a
  failure notifier to the caller if a red scheduled run would go unseen.

A decision made before the threshold files no issue; a rejection then reaches
the release failure notifier. When several jobs of one run wait at once, the
wait is counted from the earliest. A wait timer or another protection rule
alone is not an approval wait.

GitHub's review history carries no attempt number, so if a run is re-run and
reviewed before the next tick, the older attempt's issue can take the newer
review. An open issue whose run was deleted fails every tick until a person
closes it.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)
- [`reusable-main-failure-notifier`](../reference/reusable-main-failure-notifier.md)
- [`reusable-pending-approval-reporter`](../reference/reusable-pending-approval-reporter.md)
- [`reusable-release-failure-notifier`](../reference/reusable-release-failure-notifier.md)

[Back to Reusable Workflows](../reusable-workflows.md)
