# Permissions by mode

<!-- Begin guidance -->

GitHub validates **all** jobs in a called reusable workflow at parse time,
regardless of job `if:` conditions. Workflows that bundle lint/test/coverage with
optional PR summaries and reports therefore split comment posting into dedicated reusables
(for example `reusable-quality-lint.yml` + `reusable-publish-quality-summary.yml`).
Callers that disable comments or run on tag/release events should invoke the
lint/test/coverage reusable only and omit the publish reusable entirely.

## Direct caller pattern (no orchestrator)

Callers invoke `reusable-quality-lint.yml` and `reusable-publish-quality-summary.yml`
directly — there is no intermediate orchestrator workflow. This produces a single
nesting hop (`ci.yml` → `reusable-quality-lint.yml`) so check names read
`quality / Lintro Quality Checks` instead of
`quality / quality / Lintro Quality Checks`. The pattern matches
`reusable-test-python.yml` + `reusable-publish-test-summary.yml`.

All language test reusables route PR summaries through a single
`publish-test-summary` job → `reusable-publish-test-summary.yml` (no skipped
sibling when `coverage: true`). Node no longer uses inline matrix publish jobs
(#292).

<!-- markdownlint-disable MD013 -- permissions matrix; workflow column lists exceed default line length -->

| Mode                  | Caller permissions                                   | Workflow                                      |
| --------------------- | ---------------------------------------------------- | --------------------------------------------- |
| Quality / lint only   | `contents: read`, `packages: read`                   | `reusable-quality-lint.yml`                   |
| Quality summary       | `contents: read`, `pull-requests: write`             | `reusable-publish-quality-summary.yml`        |
| Test only             | `actions: read`, `contents: read`                    | The `-run` variants of the test reusables     |
| Required check        | `actions: read`, `contents: read`                    | `reusable-required-check.yml` (#2123)         |
| Test summary publish  | `actions: read`, `contents: read`,                   | `reusable-publish-test-summary.yml` and every |
|                       | `pull-requests: write`                               | test or coverage reusable that calls it       |
| Report publish        | `contents: read`, `pull-requests: write`             | `reusable-publish-artifact-report.yml`        |
| Publish to Pages      | `contents: read`, `pages: write`, `id-token: write`, | Separate publish job; `actions: write`        |
|                       | `actions: write`                                     | clears stale Pages artifacts (#415)           |
| Release version       | `contents: write`, `pull-requests: write`,           | `reusable-release-version-pr.yml`             |
|                       | `actions: read`, `issues: write`                     |                                               |
| Release auto-tag      | `contents: write`, `actions: read`, `issues: write`  | `reusable-release-auto-tag.yml`               |
| Release failure issue | `actions: read`, `contents: read`, `issues: write`   | `report-release-failure` follow-up job        |
| PyPI upload (OIDC)    | `contents: read`, `id-token: write`                  | `prepare-pypi-upload` + pypa step             |
| PyPI build            | `contents: read`, `id-token: write`,                 | `reusable-build-python-dist.yml`              |
|                       | `attestations: write`                                | (attests `dist/*`; policy section 2)          |
| Build artifact        | `contents: read`                                     | `reusable-build-artifact.yml`                 |
| GitHub Release assets | `contents: write`                                    | `reusable-github-release.yml`                 |
| SBOM (any mode)       | `contents: read`, `security-events: write`,          | `reusable-sbom.yml`; no job in it requests    |
|                       | `id-token: write`, `attestations: write`             | contents write since #770                     |
| SBOM release upload   | `contents: write`                                    | `reusable-sbom-release-upload.yml`, called    |
|                       |                                                      | by the caller when it attaches assets (#770)  |
| Pages report publish  | `contents: read`, `pages: write`,                    | `reusable-publish-test-results-pages.yml`,    |
|                       | `id-token: write`, `actions: write`                  | called by the caller when it publishes (#770) |
| Coverage              | `actions: read`, `contents: read`,                   | `reusable-coverage.yml` (#770)                |
|                       | `pull-requests: write`                               |                                               |
| E2E matrix            | `actions: read`, `contents: read`                    | `reusable-test-e2e-matrix.yml` (#770)         |

<!-- markdownlint-enable MD013 -->

`reusable-test-node.yml` does not include a publish job. Use
`reusable-test-node-publish.yml` in a separate caller job for Pages publishing.

Contract enforcement: `scripts/ci/docs/validate-caller-permissions.py` (CI job
`caller-permissions`, covered by
`tests/bats/integration/test_validate_caller_permissions.bats`) checks every
`uses: lgtm-hq/lgtm-ci/.github/workflows/<file>.yml` call in `examples/**`,
`docs/**` and `README.md`: the governing `permissions:` block must be a
superset of the called workflow's declared union — its workflow-level block
plus every job-level block, nested calls included, `write` outranking `read`.
A call with no block fails unless the snippet is a fragment marked
`permissions omitted for brevity`; the rule is in
[docs/README.md](../README.md#caller-snippets-and-permissions). Print a union
with `--union reusable-test-python.yml`.

## Isolated publish jobs (Pages / coverage badge)

`reusable-test-python-publish.yml` and `reusable-test-node-publish.yml` run in a
**fresh workspace** (separate reusable-workflow job from the test matrix). The
caller repository checkout must initialize `.git` before tooling is added:

1. Harden runner (`uses: step-security/harden-runner@<pinned SHA>` — first step
   after the [Enterprise Server stop](../governance.md#platforms);
   allowlist composed from inputs and the workflow's preset map, see
   [Egress allowlists](egress-allowlists.md#egress-allowlists))
2. Checkout repository (caller repo at workspace root)
3. Checkout lgtm-ci tooling (`.lgtm-ci-tooling/` — sparse-checkout must include
   `checkout-and-harden` and any scripts/actions the job needs)
4. checkout-and-harden (scripts-dir only; it plays no part in egress)
5. Download artifacts, badge generation, GitHub Pages publish (local tooling actions)

Deploy uses official `actions/deploy-pages` (not gh-pages branch push). See
[pages-publishing.md](../pages-publishing.md) for permissions, egress, and
multi-publisher limits.

`clean: false` on the repository checkout does **not** help here: without an
existing `.git`, `actions/checkout` wipes the workspace and deletes
`.lgtm-ci-tooling/` if tooling was checked out first. Match
`reusable-build-python-dist.yml` and `reusable-pr-auto-assign.yml`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-artifact`](../reference/reusable-build-artifact.md)
- [`reusable-build-python-dist`](../reference/reusable-build-python-dist.md)
- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-github-release`](../reference/reusable-github-release.md)
- [`reusable-pr-auto-assign`](../reference/reusable-pr-auto-assign.md)
- [`reusable-publish-artifact-report`](../reference/reusable-publish-artifact-report.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-test-results-pages`](../reference/reusable-publish-test-results-pages.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-publish`](../reference/reusable-test-node-publish.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-python-publish`](../reference/reusable-test-python-publish.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
