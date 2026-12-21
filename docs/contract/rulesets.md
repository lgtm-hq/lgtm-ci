# Org ruleset check names

<!-- Begin guidance -->

Reusable workflows report checks as **`caller_job_id / inner_job_name`**. Org
rulesets **must require that exact prefixed path** for every `uses:` gate —
the inner `job-name` alone is never sufficient. Inline `runs-on` jobs are the
only unprefixed contexts: the ruleset matches their `name:` directly (for
example `🔐 Security Audit`). A ruleset that requires an unprefixed name for a
`uses:` gate leaves the PR stuck on **Expected** while Actions shows the green
prefixed check.

The registry of org rulesets, their GitHub ids, and the exact required
contexts lives in [org-rulesets.md](../org-rulesets.md), together with the
export/sync tooling under `scripts/ci/org/`. When a check name must change,
update the org ruleset to the new `{caller_job_id} / {job-name}` path in the
same change.

**Aggregate gate:** The matrix test reusables (`reusable-test-python.yml`,
`reusable-rust-test.yml`, `reusable-test-node.yml`,
`reusable-test-node-custom.yml`) fail their `Aggregate … Results` job whenever
the tests did not pass, so that context (for example
`test / Aggregate Python Results`) is a valid required check on its own (#1058).
It fails closed rather than skipping, because a ruleset treats a skipped
required check as passing:

- a failed or cancelled matrix leg, or missing / empty matrix summaries;
- a failed or cancelled `prepare` job (the matrix never ran);
- in `reusable-test-python.yml`, a failed `validate-inputs` job (#1982).
  There the required `Aggregate Python Results` context is a shell-only
  gate job with `permissions: {}` and no action, checkout or secret. It
  runs with `always()`, so a rejected input fails it instead of skipping
  it, while the credentialed `Collect Python Results` job, which holds the
  steps above, runs only after validation succeeded. The gate fails
  whenever validation or collection did not succeed;
- single-version calls (`python-version` / `rust-toolchain` with an empty
  `python-versions` / `rust-toolchains`) are gated too, on the test job result
  alone. The summary download is matrix-only, because a second call in the
  same run can upload summaries under the same artifact names.

The job is skipped only on the explicit skip paths: a draft PR with
`draft-pr-skip`, and `pipeline-skip` (Python). The job still exposes the
`passed` output for callers that combine it with other jobs.

## Matrix legs and check-run names

The context a ruleset sees is `{caller_job_id} / {inner job name}`, and the
inner name is the called job's `name:` rendered verbatim. GitHub appends the
matrix values as a `(…)` suffix only when a matrix job's `name:` contains no
`${{ }}` expression (or is absent). The test and build reusables name their
work jobs `${{ inputs.job-name }}`, an expression, so a matrix call
(`python-versions`, `node-versions`, `rust-toolchains`,
`reusable-build-artifact.yml`'s `matrix`) produces **one check run per leg
under one shared name**, with no per-leg suffix: `python-versions: "3.12,3.13"`
under caller job `compat` reports two check runs both named
`compat / Python Compat` (observed on the external fixture, #1074; the same
shape #623 recorded for `build / 🏗️ Build & Quality Checks` on
turbo-themes#598). The only way a leg value reaches such a context is the caller
putting it in `job-name` itself. The Docker per-platform jobs in
`reusable-docker-multiplatform-validate.yml` and
`reusable-docker-multiplatform-publish.yml` use literal names
(`Docker build per platform`, `Docker verify per platform`,
`Docker health check per platform`), so their legs **do** carry the platform
values as a suffix.

When several check runs on the head commit share a required name, GitHub
evaluates the most recently created one (see
[Troubleshooting required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks)):
a failing leg can be masked by a later passing leg, and re-running one leg
replaces the verdict. Require a matrix work context directly only when every
leg is green by construction; otherwise require the gate that fails closed —
the `Aggregate … Results` job of the matrix test reusables (#1058), or a
`reusable-required-check.yml` caller job fed by `needs.<job>.result` for
`reusable-build-artifact.yml`, whose only jobs are `prepare` and `build`.
Callers migrating from bespoke suffixed contexts (`… (20)` / `… (22)`) must
require the unsuffixed name; the suffixed form never appears. Check names are
deployment interfaces (#461, #796): nothing here renames a check, and the
reusables will not add per-leg names without a migration.

When a single ruleset context should summarize **multiple** work jobs, add a
thin caller job that calls `reusable-required-check.yml` instead of
hand-rolled `runs-on` shims. The gate itself is a `uses:` job, so
the ruleset must require its prefixed path too (below:
`test-suite-coverage / 🧪 Test Suite & Coverage`). Pass `upstream-result` and
optional `passed-output` / `status-output` from the work job. Use `always()`
on the caller job so the gate still runs when the upstream job fails.

_Fragment: permissions omitted for brevity, not copyable as-is. See
[Permissions by mode](permissions.md#permissions-by-mode)._

```yaml
test:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
  with:
    job-name: Python Compatibility

test-suite-coverage:
  needs: test
  if: always()
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-required-check.yml@<sha>
  with:
    job-name: "🧪 Test Suite & Coverage"
    upstream-result: ${{ needs.test.result }}
    passed-output: ${{ needs.test.outputs.passed }}
```

Do not add per-consumer `job-name` aliases inside work reusables.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-artifact`](../reference/reusable-build-artifact.md)
- [`reusable-docker-multiplatform-publish`](../reference/reusable-docker-multiplatform-publish.md)
- [`reusable-docker-multiplatform-validate`](../reference/reusable-docker-multiplatform-validate.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
