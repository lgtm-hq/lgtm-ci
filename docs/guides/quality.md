# Quality And Validation

<!-- Begin guidance -->

For merge checks, see the [ruleset gate](ruleset-gate.md),
[all checks gate](all-checks.md) and [rerun companion](gate-rerun.md).

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
    with:
      job-name: "Lintro Quality Checks"
      egress-preset: quality

  publish-quality-summary:
    needs: quality
    if: >-
      !cancelled()
      && github.event_name == 'pull_request'
      && github.event.pull_request.head.repo.fork == false
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-quality-summary.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
    with:
      exit-code: ${{ needs.quality.outputs.exit-code }}

  # The `linting-report` artifact is best-effort. `reusable-quality-lint`
  # uploads it with `continue-on-error`, and this workflow downloads it the
  # same way — a storage hiccup emits a warning and skips the summary, and
  # never turns a passing lint run red. `status` and `exit-code` always
  # reflect the lint result alone. The upload also sets `overwrite: true`, so
  # a caller that runs the lint twice in one run (a bounded retry) publishes
  # the latest attempt's report rather than keeping the first one.

  validate:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-validate.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
    with:
      script: scripts/ci/validate.sh
```

## Structured lint report and timeout verdict (`reusable-quality-lint.yml`)

A tool that exceeds its execution timeout makes lintro exit `1` with
`status=failed` — indistinguishable from a genuine finding through `exit-code`
and `status` alone. The lint job therefore also publishes the structured JSON
report from **its own** run and derives a verdict from it.

lintro writes the report to `.lintro/artifacts/json/results.json` (auto-emitted
under GitHub Actions, so `--output-format grid` and the `chk-output.txt` every
consumer parses are untouched). `scripts/ci/actions/classify-lint-timeout.py`
reads it and sets the timeout outputs below.

The workflow and the `run-quality` action default to the digest pinned in
`lintro-image`. Both record the version and source immediately after the pull.
Supplying the same pin explicitly also reports `workflow default`. A different
image reports `caller override`. Blank image references fail before the pull.

<!-- markdownlint-disable MD013 -->

| Input                | Purpose                                                      |
| -------------------- | ------------------------------------------------------------ |
| `upload-json-report` | Upload the JSON report as the `linting-json-report` artifact |
| `lintro-image`       | Select the Lintro image                                      |

| Output            | Value                                                                     |
| ----------------- | ------------------------------------------------------------------------- |
| `timeout-flake`   | `'true'` only when ≥1 tool timed out **and** the run reported zero issues |
| `timed-out-tools` | Comma-separated names of the tools that timed out, `''` when none         |
| `lintro-version`  | Release inside the image, `unknown` if inspection fails                   |
| `lintro-source`   | `workflow default` or `caller override`                                   |

<!-- markdownlint-enable MD013 -->

`upload-json-report` is separate from `upload-report` so a caller can consume
the verdict without paying for the artifact — the outputs are derived either
way. Both uploads are best-effort (`continue-on-error`), so a storage hiccup
warns rather than failing a job whose code passed.

**The classifier fails closed.** `timeout-flake` is `'true'` only when the
report positively proves a timeout with no findings anywhere. A missing or
malformed report, a non-timeout tool failure, an internally inconsistent
report, or any issue at all yields `'false'`. Absence of evidence is never
evidence of a flake.

**The verdict describes only the run that produced it.** A tool that times out
contributes zero findings precisely because it did not finish, so a clean
verdict here cannot clear a failure reported by a different lint job — a
different file scope or ordinary timing variance is enough for the two to
disagree. Consuming it across jobs can turn a required check green over a
genuine finding; only the job that produced the report may act on it.

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read

  # !cancelled() is required: a timeout makes the quality job fail, and a
  # dependent job is skipped by default when what it needs failed — so
  # without it this job never runs in exactly the case it exists for. It is
  # preferred over always(), which would also run on a cancelled run.
  retry-on-timeout:
    needs: quality
    if: >-
      !cancelled()
      && needs.quality.outputs.timeout-flake == 'true'
    runs-on: ubuntu-24.04
    steps:
      - run: |
          echo "::warning::lintro timed out: ${{ needs.quality.outputs.timed-out-tools }}"
```

A caller that sets none of the new inputs and reads none of the new outputs
behaves exactly as before: `exit-code` and `status` keep their existing
meanings and still reflect the lint result alone.

## Semgrep version check (`reusable-quality-lint.yml`)

`semgrep --version` performs an update check against the Semgrep registry.
On a runner where that call stalls, the round trip can outlast lintro's
version-check timeout and the whole lint job hangs
(lgtm-hq/py-lintro#2521). Set the input below to `"0"` to switch the update
check off inside the lintro container.

<!-- markdownlint-disable MD013 -->

| Input                          | Purpose                                                    |
| ------------------------------ | ---------------------------------------------------------- |
| `semgrep-enable-version-check` | `SEMGREP_ENABLE_VERSION_CHECK` inside the lintro container |

<!-- markdownlint-enable MD013 -->

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
    with:
      semgrep-enable-version-check: "0"
```

It only removes the update notice; the scan itself is unchanged. Do **not**
pair it with `SEMGREP_SEND_METRICS=off` — semgrep refuses `--config auto`
(lintro's default) when metrics are disabled, which turns a flaky version
check into a hard scan failure. The scan still reaches `semgrep.dev:443`
for rule packs, so keep those endpoints on the egress allowlist.

## mypy cache (`reusable-quality-lint.yml`, `run-quality`)

lintro runs in a fresh container on a fresh checkout, so without help mypy
type-checks the whole tree cold on every run. In lgtm-ci that took 97-182s on
hosted runners and timed out at 180s on about one run in five (#1955). Warm,
the same check takes seconds.

The workflow and `run-quality` (check mode) restore the cache before lint and
mount it as `MYPY_CACHE_DIR`, overriding mypy's `cache_dir`. GitHub scopes
caches by branch. The key includes the runner OS and architecture, working
directory, lintro image and configuration files. An image or configuration
change starts a new cache. A hit reuses the existing entry without uploading
another copy.

Only a push to the default branch with a passing lint result can save a
cache after a miss. Both `pull_request` and `pull_request_target` runs can
restore the default branch's cache. Neither saves changes made by code in
the container. Avoid running untrusted code under `pull_request_target`,
which can have access to privileged credentials.

Cache failures do not fail lint. The workflow limits each cache operation
to five minutes. For the composite action, set a timeout on the calling
step or job.

The cache is on by default. Set `mypy-cache: false` (`"false"` for the action)
to always check cold. Keep a `mypy:timeout` in `lintro-tool-options` that
covers a cold run, because the first run after a mypy version change or a
cache eviction is still cold.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-validate`](../reference/reusable-validate.md)

[Back to Reusable Workflows](../reusable-workflows.md)
