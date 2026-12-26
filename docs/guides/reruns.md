# Auto re-run on infra failure

<!-- Begin guidance -->

Read the [publish safeguards](rerun-safety.md) before enabling automatic retries.

`reusable-auto-rerun-on-infra-failure.yml` re-runs the failed jobs of a
completed workflow run when — and only when — the failed-job logs match a
known transient-infrastructure signature.

## A signature needs a matching job shape

Any step can print a signature, so the string alone never counts (#1617). It
must appear in the log of a failed job whose steps agree with it:

<!-- markdownlint-disable MD013 -->

| Signature                                                                         | Rule           | The failed job must have                                                              |
| --------------------------------------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------- |
| `The runner has received a shutdown signal`, `lost communication with the server` | `runner-loss`  | no step that concluded `failure` (the interrupted step is `cancelled` or unfinished)  |
| `Failed to resolve action download info`                                          | `set-up-job`   | its first step, `Set up job`, as the failed step                                      |
| the cosign OIDC give-up line (below)                                              | `signing-step` | a first failed step named exactly `Sign image`, `Sign SBOM files` or `Sign artifacts` |

<!-- markdownlint-enable MD013 -->

So a test, a build script or a Dockerfile step that prints a signature and
fails is not re-run. The step summary names the job, the step and the rule
behind each re-run. When a signature is in the logs but no job agrees, it says
so. Failed jobs that share a name must all agree, because a log line names its
job only by name; one listed without its steps, or that concluded `timed_out`
or another non-`failure` result whose log `--log-failed` prints, never agrees. A
signature is read from the log message, never from the job or step name beside
it. When `gh` names the step a line came from, a rule that asks for a failed
step (`set-up-job`, `signing-step`, a `<step name>` line) also needs the line to
come from that step; for `UNKNOWN STEP` (reusable workflow jobs) the job's
shape alone decides. A job listing that is unreadable or names no such job is
inconclusive: nothing is re-run and the summary says so.

`--failed` re-runs every failed job, so one job that qualifies also re-runs a
job that failed for real beside it.

## Caller signatures

The `signatures` input takes one signature per line, matched as a fixed string
in one of two forms:

- `<step name><TAB><text>` counts when the job's first failed step is named
  exactly `<step name>` and the job's log contains `<text>`. In YAML, a
  double-quoted scalar writes the tab as `\t`:
  `signatures: "Run tests\tconnection reset by peer"`.
- `<text>` alone counts only in a failed job with no step that concluded
  `failure`. It never matches a step that failed by itself.

A line whose tab was turned into spaces is read as the second form. For a step
inside a composite action, the name is that of the step that uses the action:
GitHub reports the action as one step.

## The cosign give-up line

cosign's transient ambient-OIDC
markers (`fetching ambient OIDC credentials`, `retrieving ID token`,
`reading ID token`) are single-sourced from `scripts/ci/lib/cosign.sh`, so the
in-step signing retry and this after-the-fact safety net cannot drift apart.
The in-step retry is the fast path; this matcher covers the case where that
retry is exhausted and the publish fails outright. Since #1706 a marker counts
only in the line that retry prints when it gives up (`[ERROR] <operation>
failed for <target> after <N> attempt(s): transient OIDC failure persisted
(matched '<marker>')`), and only when the job's next line is GitHub's
`##[error]Process completed with exit code <N>.`. Anywhere else, such as a
test that prints the marker, it is not a signature: run 44749053360 failed on
one ordinary test and was re-run because a passing cosign test had printed
`fetching ambient OIDC credentials`. Since #1617 the job's first failed step
must also be the signing step, and when `gh` names the step both lines must come
from it. This reads the log and the step names, it does
not prove where a line came from: a caller's own step with one of those names
that prints the pair still gets its job re-run, at the cost of compute up to
`max-reruns`, for the current head only.

Egress refusals are deliberately not signatures: under harden-runner's block
policy a host missing from the allowlist fails identically on every attempt
(`Error resolving allowed domain`, `connect: connection refused`,
`ECONNREFUSED`), so a re-run never helps and, on a publish workflow, repeats
jobs that already published. `Error resolving allowed domain` was a built-in
signature until 0.74.2 and re-ran a publish run into the npm approval gate
(#967). A caller that knows a refusal is transient in its own environment can
still add it through `signatures`, with the step name of the step that hits it.

A job that GitHub could not place on a runner ("The job repeatedly failed to
be acquired (5 attempts)") never starts, so it leaves no log for the matcher.
The reusable reads the check-run annotations of failed jobs that ran zero
steps instead (`ACQUISITION_MAX_JOBS` of them, default `10`, `0` disables) and
treats `failed to be acquired`, `failed to acquire` and `was not acquired`
as a transient signature. That check runs both when the failed-job log is
empty and when it matched nothing: a matrix can lose one runner while another
leg fails for real. Reading annotations needs `checks: read`, which the
reusable declares and every caller must grant alongside `actions: write`.

A harden-runner agent that did not start (#1616), or harden-runner's eBPF
fallback agent refused at job start (#1668), is checked at the same two
points. The `Verify harden-runner agent` step still fails the job: a job
never continues without a verified standard agent. The reusable only decides
whether the failure was transient, and re-runs it on attempt 1 only, whatever
`max-reruns` allows: a failure that comes back on the re-run is not
transient. A job counts when three things agree:

- **Step shape.** The first failed step is `Verify harden-runner agent`, and
  every step before it is `Set up job`, `Pre Harden runner` or
  `Harden runner`.
- **Annotations.** The job's only own annotation is the message of one
  cause, with at most one `Process completed with exit code N.` line per step
  that ran from the verify step on:
  - `agent.service is not active; egress is not enforced` (the agent did
    not start);
  - `harden-runner installed its eBPF fallback agent; only the standard
agent is trusted` (#1668).

  When the reusable test workflows' `always()` step
  `Fail if any matrix leg failed` failed after the verify step, its own
  message is allowed once: with nothing aggregated, it fails whether or not
  a leg did.

- **Job log** (`GET /repos/{owner}/{repo}/actions/jobs/{job_id}/logs`),
  evidence of that same cause:
  - agent did not start: the agent's own `Error resolving allowed domain`
    line for an allowed host, ending in `status 2` (SERVFAIL) or `status 5`
    (REFUSED). The pinned agent resolves every allowed host at start and
    exits on one such answer. NXDOMAIN (`status 3`) and every other agent
    failure are not matched;
  - eBPF fallback: harden-runner's own line
    `[!] Unable to check TLS_STATUS. Defaulting to TLS enabled.` in its
    pre-step. When its TLS-status call
    fails, harden-runner v2.22.3 installs the eBPF agent v1.9.5 in place of
    the standard agent v0.18.0; the re-run usually gets the standard agent.

The runner prints caller-controlled text verbatim (a `run:` step's caption
is its script's first line; an action's inputs and environment are printed
raw), so the log line counts only where its provenance is structural:

- **harden-runner's own output**: after its `[harden-runner] pre-step` or
  `[harden-runner] main-step` marker, which must directly follow the details
  group of a `step-security/harden-runner@<sha>` action (one that opens with
  `with:`), and before the next group. The TLS-status line counts only in
  the pre-step.
- **the verify step's own output** (DNS line only, #1669). harden-runner
  waits only 9 seconds for the agent, so an agent that fails later is
  otherwise reported only in harden-runner's post step, after job steps ran.
  When the verify step finds the agent inactive, it prints the agent's own
  start-up errors from `agent.log`, each prefixed with
  `verify-harden-runner-agent: agent.log:` and a space. No job step has run at that
  point. The prefixed line counts only in the output of the first step after
  harden-runner, whose caption must be the verify step's
  (`Run # lgtm-ci-inline:begin verify-harden-runner-agent`), between its
  details group and the next group or the runner's `Post job cleanup.`
  line, and before that step's own `##[error]` line for the start-up
  message. The log must hold that caption and that `##[error]` line exactly
  once.

`Set up job`, the runner configuration dumps, `Initialize containers`, the
action's or step's inputs and environment, and any later step never count.
Any forged group end, marker, caption or `##[error]` line makes the whole
check fail closed: no re-run. Of the three late-failing occurrences on #1616
(fixture runs 43858549864, 43924199865 and 43983818529), the agent failed
while the verify step was polling, so each now matches.

A failed end-of-job `Recheck harden-runner agent` (the agent stopped
enforcing mid-job) is never re-run. Its known benign cause was the eBPF
fallback agent, which the verify step now refuses at job start.

A caller whose repository or organization variable
`LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT` is exactly `true` opts in to the eBPF
agent: the verify step accepts it only with its own proof of block mode
([workflow-contract.md](../workflow-contract.md), "Opting in to the eBPF
agent"), so the refusal above does not happen. An eBPF agent that lacks part
of that proof fails with a different message and is never re-run.

At most `AGENT_CHECK_MAX_JOBS` failed jobs with an agent-failure shape
(default `3`, `0` disables) have their annotations and log read; a job ruled
out before any read (no numeric id) does not count. When the budget runs out
with shape-matching jobs left unread, the run says so with a warning and none
of them is re-run. The step summary names the job, the step and the rule.

## One re-run per attempt (#1618)

The `workflow_run` event can be delivered twice, and a person can re-run the
target while the job is still deciding. So the reusable:

- queues its jobs per target run id (`concurrency` with
  `cancel-in-progress: false` and `queue: max`), so two jobs for one run never
  decide at the same time;
- reads the failed-job log of the attempt it was given, not of the latest one;
- reads the run again just before `gh run rerun`, and re-runs only while it is
  `completed`, its conclusion is `failure` and its attempt is still the one the
  verdict was computed for. That attempt is within `max-reruns`, so the live
  attempt decides the budget.

Anything else is a skip: the job passes and the step summary says whether the
run is now running, was already re-run, changed attempt or is no longer
failed. A live state that cannot be read re-runs nothing and passes with a
warning. `gh run rerun` answering that the run is already running is a skip
too; any other error still fails the job.

## A superseded commit is not re-run (#1706)

Immediately before re-running, the reusable compares the run's head commit
with the current commit of the branch or tag it ran on, in the run's head
repository. A re-run of an old commit's run would join the concurrency group
of the current commit's run and, with `cancel-in-progress`, cancel it. Every
event is handled explicitly:

| Event                                 | Re-run only when                                                                                        |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `pull_request`, `pull_request_target` | the pull request's head branch is still at the run's commit                                             |
| `merge_group`                         | the queue branch (`gh-readonly-queue/...`) is still at it                                               |
| `schedule`                            | the branch the schedule ran on is still at it                                                           |
| `push`, `workflow_dispatch`           | a branch of that name, and no tag, is still at it; or a tag of that name, and no branch, still names it |
| any other, or none                    | never                                                                                                   |

Refs are read fully qualified,
`GET /repos/{owner}/{repo}/commits/refs%2Fheads%2F<name>` for a branch and
`.../commits/refs%2Ftags%2F<name>` for a tag, which resolves an annotated tag
to the commit it names. One namespace never stands in for the other, and a
name that looks like a commit SHA is never read as one. A `push` or
`workflow_dispatch` run can be on a branch or a tag, and the run payload does
not say which (`head_branch` holds either name, and the run has no `ref`), so
the reusable lists both
(`GET /repos/{owner}/{repo}/git/matching-refs/{heads,tags}/<name>`, exact
name): a branch alone is compared by its tip, a tag alone by its commit, and
both or neither is not re-run. A tag does not move in normal use, so a failed
tag publish is re-run while its tag still names the run's commit. A pushed
branch that has since been deleted, while a tag has its name, reads as a tag
run too, and is re-run only when that tag names the run's own commit: with
no branch there is no newer run in that branch's concurrency group to cancel,
and the commit re-run is the one the tag names. Pull request, merge-queue and
schedule runs are always on a branch, so for them a same-named tag is never
read. All reads need `contents: read`; each is bounded by `HEAD_CMD_TIMEOUT`
(15 s).

Since #1706 the failed jobs are **not** re-run, and the step summary says
why, when:

- the run is for a superseded commit: its branch has moved on. This includes
  a `push` run on a busy default branch where another commit landed during
  the run;
- the run's tag no longer names its commit (the tag was moved);
- the run's branch or tag is gone (a pull request merged with auto-delete, a
  finished merge-queue entry, a deleted branch with no tag of its name, a
  deleted tag);
- a `push` or `workflow_dispatch` run's name is both a branch and a tag;
- the head repository cannot be read, such as a private fork;
- any of the head check's reads (the run, the branches, the tags, the commit
  of the branch or tag) fails or times out, even transiently;
- the run payload has no valid head SHA, event, branch or head repository
  (for example a deleted fork);
- the run's event is not in the table above (for example `release`).

The [release failure notifier](notifications.md#release-failure-notifier-tag-publishes)
does not depend on this check: it files every failed release at once, and
the issue closes itself when a re-run publishes every channel, so a re-run
the head check declines never leaves a failure unreported.

The check narrows the window, it does not close it. The tip read and the
re-run request are two requests, so a push that lands between them, or a
force-push back to the run's commit, can still let the re-run join the
current commit's group and cancel its run. It avoids re-running stale work;
it is not a guarantee. The guarantee that an automatic re-run never cancels
another run comes only from the caller's concurrency group: give every attempt
above the first a group of its own and no `cancel-in-progress`, as this
repository's CI does (#1706):

```yaml
concurrency:
  group: >-
    ci-caller-${{ github.workflow_ref }}-${{ github.event_name }}-${{
    github.event_name == 'pull_request' && github.run_attempt == '1'
    && github.event.pull_request.number || github.run_id }}-${{
    github.event_name == 'pull_request' && github.run_attempt == '1' && 'pr' || github.run_attempt }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' && github.run_attempt == '1' }}
```

A first attempt still cancels the previous commit's run. A re-run attempt
neither cancels nor shares a group, so it can replace no pending run either
(`cancel-in-progress: false` alone does not prevent that). The other
direction is not expressible: a later push cannot cancel a re-run attempt,
because cancelling needs a shared group, and in a shared group the re-run
could replace the newer run while that run is pending. Details:
[Caller concurrency](../workflows/testing.md#caller-concurrency).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)

[Back to Reusable Workflows](../reusable-workflows.md)
