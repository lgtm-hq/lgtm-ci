# Irreversible steps are never re-run (#967)

<!-- Begin guidance -->

`gh run rerun --failed` re-runs every failed job of the run, and a job that
published or promoted cannot be undone by a second attempt. Two guards run
before any log is read:

- `protected-workflows` (default empty): newline- or comma-separated workflow
  files (basename or `.github/workflows/...` path) or display names. A run of a
  listed workflow is never re-run, whatever its logs say.
- `protected-job-pattern` (default `publish|promote|release|upload`):
  case-insensitive extended regex over failed job names. One match protects the
  whole run, because a `--failed` re-run cannot exclude jobs; the summary names
  the eligible jobs left un-run. An empty pattern disables the guard.

Both guards fail closed: when the run's workflow or its failed jobs cannot be
read, the reusable reports _inconclusive_ and re-runs nothing. Consumers that
watch a publish workflow should list it in `protected-workflows`; the job
pattern is the backstop for workflows that were not listed.

Signatures are matched as fixed strings, case-sensitively: every default is
stored in the exact case its source emits, so case-insensitive matching would
only widen what auto-rerun fires on.

A string counts only in a failed job whose step shape agrees with it
([job shapes](reruns.md#a-signature-needs-a-matching-job-shape)). Extend the
list via the multiline `signatures` input (newline-separated, appended to the
defaults; see [caller signatures](reruns.md#caller-signatures) for what a line
can match). When no signature matches, the job writes a step
summary and exits successfully without re-running — a real failure stays
failed. `max-reruns` (default `1`) caps automation per run: attempts beyond
the cap exit without re-running, so a persistent outage can never loop.
This repository's own caller and the consumer example set `max-reruns: "3"`
because a single retry does not converge runner-shutdown kill streaks
(#833). The reusable default stays `1` so existing callers keep their
current bound.

`workflow_run: completed` can fire before GitHub finishes ingesting the log
tail, so the matcher refetches the failed-job logs while they come back empty
(or the fetch errors) — up to `LOG_FETCH_ATTEMPTS` times (default `5`, must be at
least `1`) with `LOG_FETCH_DELAY` seconds between attempts (default `5`), both
script-level env knobs rather than workflow inputs. The first non-empty payload is matched
immediately, so the happy path never sleeps. When the logs never arrive the job
reports _inconclusive: logs unavailable_ and exits successfully — deliberately
distinct from "no signature matched … the failure looks real", which is only
claimed when logs were actually read. If the final fetch attempt errors outright
(rather than returning an empty payload) the job fails instead, so a broken
`gh run view` is surfaced rather than reported as a quiet inconclusive.

Every `gh` call runs under `timeout`, bounded by `GH_CMD_TIMEOUT` seconds
(default `60`, must be at least `1`), and the refetch loop as a whole is bounded
by `LOG_FETCH_DEADLINE` seconds (default `180`, checked before each attempt).
Without those bounds a stalled `gh run view --log-failed` consumed the entire
job budget and the safety net never fired at all. A killed fetch is retryable
like an empty one, so a single slow attempt followed by a fast one still
re-runs. When the bounds are exhausted the job reports _timed out reading logs_
— a fourth outcome, deliberately distinct from _inconclusive: logs unavailable_
(GitHub answered with nothing) and from "no signature matched" (logs were read)
— and exits successfully without re-running. A `gh run rerun` that is killed or
errors fails the job loudly instead, because a matched signature the script
could not act on needs a human; a run that is already running is the one
exception ([one re-run per attempt](reruns.md#one-re-run-per-attempt-1618)).
A coreutils `timeout` is required: the script picks whichever of `timeout` or
`gtimeout` is on `PATH` — `runner-image` is a caller input, and macOS runners
ship the binary under the second name — and fails up front when neither is
present rather than silently reverting to unbounded calls. Set `TIMEOUT_BIN`
explicitly to name a different binary.

Those bounds cover `gh`; they cannot cover the shell itself. A quadratic
parameter expansion over a multi-megabyte failed-job log once burned the whole
10-minute job timeout inside a single bash command, with every `gh` bound
untouched and no output at all. So the script also announces itself before any
work, logs the phase and payload size it is working on, reads nothing from
stdin, and runs under its own watchdog: `WATCHDOG_DEADLINE` seconds (default
`420`, must be at least `1`) for the whole script, after which it prints the
phase it was stuck in and exits **successfully**. A safety net declining to act
must never add a second red job to a run that already failed, and a hang that
names itself is triageable where ten minutes of silence is not. Keep
`WATCHDOG_DEADLINE` below the job's `timeout-minutes`, or the job timeout wins
and you are back to the silent version.

Call it from a thin `workflow_run` consumer gated on a failed conclusion
(see [examples/auto-rerun-on-infra-failure.yml](../../examples/auto-rerun-on-infra-failure.yml)):

```yaml
"on":
  workflow_run:
    workflows: ["CI", "Deploy Pages", "Coverage"]
    types: [completed]

jobs:
  rerun:
    if: github.event.workflow_run.conclusion == 'failure'
    # yamllint disable-line rule:line-length
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-auto-rerun-on-infra-failure.yml@<sha> # vX.Y.Z
    permissions:
      actions: write
      checks: read # check-run annotations, for the runner-acquisition signature
      contents: read
    with:
      run-id: ${{ format('{0}', github.event.workflow_run.id) }}
      run-attempt: ${{ format('{0}', github.event.workflow_run.run_attempt) }}
      max-reruns: "3"
      # Never re-run the publish pipeline: its jobs have irreversible steps.
      protected-workflows: publish-python-release.yml
```

Caveats: `workflow_run` triggers only execute from the workflow definition on
the **default branch**, so the caller file must land on main before it fires.
`workflow_run.workflows` matches workflow `name:` values, not file names. The
run id and attempt are numbers in the event payload; wrap them in `format()`
so they arrive as the strings the inputs expect.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)

[Back to Reusable Workflows](../reusable-workflows.md)
