<!-- Generated from catalog/catalog.yml; do not edit. Regenerate with:
     python3 scripts/ci/catalog/render.py --write -->
<!-- markdownlint-disable MD013 -- generated tables and long list items -->

# Support catalog

Every public reusable workflow and composite action, with its support tier,
the evidence behind the tier, the caller permissions it needs, and what it
does not do.
`stable` means a green run from the external fixture [`TurboCoder13/lgtm-ci-consumer-fixture`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture),
which calls lgtm-ci from outside the org at an exact commit with no
`tooling-ref`.

## Tiers

| Tier | Meaning |
| ---- | ------- |
| `stable` | Green from the external consumer fixture at a commit on `main`; the run is linked. Inputs, outputs, permissions and check names change only with a documented migration. |
| `preview` | Shipped and maintained, but not yet proven from outside the org (or only partly). May change without a migration path. |
| `internal` | Exists for lgtm-ci's own workflows or lgtm-hq infrastructure. Not supported for other callers. |
| `deprecated` | Kept as a migration shim with a warning; use the named replacement. Removed only once every known consumer has migrated ([governance](governance.md#deprecation-lifecycle)). |

Permissions are the block the **calling job** must grant. For a reusable
workflow it is the union GitHub validates before any job runs (see
[Caller snippets and permissions](README.md#caller-snippets-and-permissions))
and the validator requires the catalog to equal it. For a composite action it
is maintained by hand; only the scopes the permissions validator derives
(`detect-changes`) are machine-checked.

Check names are the callee job names, which GitHub shows as
`<caller job> / <name>` with matrix values appended. A job that calls a
nested reusable is listed as `<job> / <nested job>`; when that job is skipped
by its `if:`, GitHub reports a single check named `<caller job> / <job>`.

Evidence names the lgtm-ci commit the fixture run was pinned to. The
validator requires that commit to be on lgtm-ci's `main` and in the history
of the commit being checked; the fixture branch the run happened on does not
matter. Evidence is a point-in-time claim: when an entry's file changes after
its evidence commit, the validator prints a notice until the run is refreshed.

Pin an exact release commit SHA with a `# vX.Y.Z` comment; floating refs and
the deprecation and removal rules are in [docs/governance.md](governance.md).

## Summary

| Kind | `stable` | `preview` | `internal` | `deprecated` | Total |
| ---- | ---- | ---- | ---- | ---- | ---- |
| Reusable workflows | 16 | 48 | 9 | 0 | 73 |
| Composite actions | 4 | 46 | 3 | 0 | 53 |

## Platforms

Each entry says on which GitHub setups it runs. Enterprise Cloud means an
Enterprise Cloud account on github.com or a tenant with data residency
(`*.ghe.com`). `yes`: built for the setup and uses nothing it lacks; the tier
says how well it is proven. `untested`: no run there is recorded; an entry
also stays here when it uses something Enterprise Server lacks only in some
runs, or when the effect on a server is not proven. `no`: it cannot do its
work there. On Enterprise Server it stops in its first step and says what is
missing ([what happens on a server](governance.md#platforms)). The **On
Enterprise Server** line of an entry names what it needs, with the source.

| Platform | `yes` | `untested` | `no` |
| -------- | ----- | ---------- | ---- |
| github.com | 126 | 0 | 0 |
| Enterprise Cloud | 0 | 126 | 0 |
| Enterprise Server | 0 | 94 | 32 |

### What GitHub Enterprise Server lacks

Read on 2026-12-29 from the linked sources, when GitHub Enterprise Server
3.23 was the newest version. Nothing here was tried on a server. The
list is [`catalog/enterprise-server-gaps.yml`](../catalog/enterprise-server-gaps.yml); the catalog validator holds every entry's
Enterprise Server value to it.

| A server lacks | A run that reaches it | First server version | Source |
| -------------- | --------------------- | -------------------- | ------ |
| `actions/upload-artifact` and `actions/download-artifact` v4 and later | stops | none yet | [source](https://github.com/actions/upload-artifact#ghes-support) |
| `actions/upload-pages-artifact` v3 and later | stops | none yet | [source](https://github.com/actions/upload-pages-artifact/blob/184611a949513b20f61dfa428290541c8711cfdf/action.yml) |
| `actions/deploy-pages` v4 and later | stops | none yet | [source](https://github.com/actions/deploy-pages/blob/368f82528645a54fb793d4d04e342629a3f51346/src/internal/api-client.js) |
| artifact attestations | stops | none yet | [source](https://github.com/actions/attest#readme) |
| `$/` references to the workflow's own repository | is not proven to work | none yet | [source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsuses) |
| the `attestations` permission | is not proven to work | none yet | [source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions) |
| `concurrency.queue` | is not proven to work | none yet | [source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#concurrency) |
| `cache-mode` on a workflow or a job | is not proven to work | none yet | [source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax) |
| `job.workflow_*` contexts | is not proven to work | none yet | [source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context) |

## Outside tests

Each entry says whether the test project outside the org runs it, and in which
workflow. The external consumer canary holds these names to the test project's
own files. `not yet`: no run there is recorded. The others are left out on
purpose, and the entry says why and what covers it instead. `gate.yml` and
`starter-python.yml` run in the pull requests and merges of the test project, so
they try the released version and not the one under test.
`release-version-pr.yml` runs only on request.

| Kind | Runs outside | Not yet | Left out |
| ---- | ------------ | ------- | -------- |
| Reusable workflows | 27 | 46 | 0 |
| Composite actions | 48 | 1 | 4 |

- Reusable workflows, not yet: [`reusable-ai-review`](#reusable-ai-review), [`reusable-all-checks-gate-rerun`](#reusable-all-checks-gate-rerun), [`reusable-auto-rerun-on-infra-failure`](#reusable-auto-rerun-on-infra-failure), [`reusable-build-artifact`](#reusable-build-artifact), [`reusable-build-python-dist`](#reusable-build-python-dist), [`reusable-codeql`](#reusable-codeql), [`reusable-dependency-review`](#reusable-dependency-review), [`reusable-deploy-pages`](#reusable-deploy-pages), [`reusable-deploy-site-with-reports`](#reusable-deploy-site-with-reports), [`reusable-docker-build`](#reusable-docker-build), [`reusable-docker-smoke-test`](#reusable-docker-smoke-test), [`reusable-ghcr-cleanup`](#reusable-ghcr-cleanup), [`reusable-github-release`](#reusable-github-release), [`reusable-link-check`](#reusable-link-check), [`reusable-main-failure-notifier`](#reusable-main-failure-notifier), [`reusable-pending-approval-reporter`](#reusable-pending-approval-reporter), [`reusable-pr-auto-assign`](#reusable-pr-auto-assign), [`reusable-pr-labeler`](#reusable-pr-labeler), [`reusable-prune-build-staging-tags`](#reusable-prune-build-staging-tags), [`reusable-publish-artifact-preview`](#reusable-publish-artifact-preview), [`reusable-publish-artifact-report`](#reusable-publish-artifact-report), [`reusable-publish-file-breakdown`](#reusable-publish-file-breakdown), [`reusable-publish-gem`](#reusable-publish-gem), [`reusable-publish-npm-set`](#reusable-publish-npm-set), [`reusable-publish-rust-release`](#reusable-publish-rust-release), [`reusable-publish-security-audit-comment`](#reusable-publish-security-audit-comment), [`reusable-publish-site-comment`](#reusable-publish-site-comment), [`reusable-publish-test-results-pages`](#reusable-publish-test-results-pages), [`reusable-registry-health-check`](#reusable-registry-health-check), [`reusable-release-auto-tag`](#reusable-release-auto-tag), [`reusable-release-channel-check`](#reusable-release-channel-check), [`reusable-release-failure-notifier`](#reusable-release-failure-notifier), [`reusable-rust-build`](#reusable-rust-build), [`reusable-sbom`](#reusable-sbom), [`reusable-scorecards`](#reusable-scorecards), [`reusable-security-audit`](#reusable-security-audit), [`reusable-semantic-pr-title`](#reusable-semantic-pr-title), [`reusable-site-quality`](#reusable-site-quality), [`reusable-test-e2e`](#reusable-test-e2e), [`reusable-test-node-custom`](#reusable-test-node-custom), [`reusable-test-node-publish`](#reusable-test-node-publish), [`reusable-test-python-publish`](#reusable-test-python-publish), [`reusable-test-shell`](#reusable-test-shell), [`reusable-trivyignore-check`](#reusable-trivyignore-check), [`reusable-validate`](#reusable-validate), [`reusable-validate-lintro-version`](#reusable-validate-lintro-version)
- Composite actions, not yet: [`docker-login`](#docker-login)

## Reusable workflows

| Entry | Tier | Summary |
| ----- | ---- | ------- |
| [`reusable-all-checks-gate`](#reusable-all-checks-gate) | `stable` | All Checks Gate |
| [`reusable-coverage`](#reusable-coverage) | `stable` | Coverage Workflow |
| [`reusable-docker-multiplatform`](#reusable-docker-multiplatform) | `stable` | Docker Build (multi-platform) |
| [`reusable-docker-multiplatform-validate`](#reusable-docker-multiplatform-validate) | `stable` | Docker Build (multi-platform, validate) |
| [`reusable-release-recover`](#reusable-release-recover) | `stable` | Release Recovery |
| [`reusable-release-recover-plan`](#reusable-release-recover-plan) | `stable` | Release Recovery (plan) |
| [`reusable-release-version-pr`](#reusable-release-version-pr) | `stable` | Release Version PR |
| [`reusable-required-check`](#reusable-required-check) | `stable` | Required Check Gate |
| [`reusable-rust-test`](#reusable-rust-test) | `stable` | Rust Test Workflow |
| [`reusable-rust-test-run`](#reusable-rust-test-run) | `stable` | Rust Test Workflow (read-only) |
| [`reusable-sbom-release-upload`](#reusable-sbom-release-upload) | `stable` | SBOM Release Upload |
| [`reusable-test-e2e-playwright`](#reusable-test-e2e-playwright) | `stable` | Playwright E2E Test Workflow |
| [`reusable-test-node`](#reusable-test-node) | `stable` | Node.js Vitest Test Workflow |
| [`reusable-test-node-run`](#reusable-test-node-run) | `stable` | Node.js Vitest Test Workflow (read-only) |
| [`reusable-test-python`](#reusable-test-python) | `stable` | Python Test Workflow |
| [`reusable-test-shell-run`](#reusable-test-shell-run) | `stable` | Shell Test Workflow (read-only) |
| [`reusable-all-checks-gate-rerun`](#reusable-all-checks-gate-rerun) | `preview` | All Checks Gate Re-run |
| [`reusable-auto-rerun-on-infra-failure`](#reusable-auto-rerun-on-infra-failure) | `preview` | Auto Re-run on Infra Failure |
| [`reusable-build-artifact`](#reusable-build-artifact) | `preview` | Build Artifact Workflow |
| [`reusable-build-python-dist`](#reusable-build-python-dist) | `preview` | Python Distribution Build Workflow |
| [`reusable-build-rust-binaries`](#reusable-build-rust-binaries) | `preview` | Rust Binary Build Workflow |
| [`reusable-codeql`](#reusable-codeql) | `preview` | CodeQL |
| [`reusable-dependency-review`](#reusable-dependency-review) | `preview` | Dependency Review |
| [`reusable-deploy-pages`](#reusable-deploy-pages) | `preview` | Deploy to GitHub Pages |
| [`reusable-deploy-site-with-reports`](#reusable-deploy-site-with-reports) | `preview` | Deploy Site With Reports Workflow |
| [`reusable-docker`](#reusable-docker) | `preview` | Docker Build and Push |
| [`reusable-docker-build`](#reusable-docker-build) | `preview` | Docker Build (single-platform) |
| [`reusable-docker-smoke-test`](#reusable-docker-smoke-test) | `preview` | Docker Smoke Test |
| [`reusable-github-release`](#reusable-github-release) | `preview` | GitHub Release Workflow |
| [`reusable-link-check`](#reusable-link-check) | `preview` | Link Check |
| [`reusable-pending-approval-reporter`](#reusable-pending-approval-reporter) | `preview` | Pending Approval Reporter |
| [`reusable-pr-auto-assign`](#reusable-pr-auto-assign) | `preview` | PR Auto Assign |
| [`reusable-pr-labeler`](#reusable-pr-labeler) | `preview` | PR Auto Label |
| [`reusable-publish-artifact-preview`](#reusable-publish-artifact-preview) | `preview` | Publish Artifact Preview Workflow |
| [`reusable-publish-artifact-report`](#reusable-publish-artifact-report) | `preview` | Publish Artifact Report Workflow |
| [`reusable-publish-file-breakdown`](#reusable-publish-file-breakdown) | `preview` | Publish File Breakdown Workflow |
| [`reusable-publish-gem`](#reusable-publish-gem) | `preview` | RubyGems Publishing Workflow |
| [`reusable-publish-npm-set`](#reusable-publish-npm-set) | `preview` | npm Package-Set Publishing |
| [`reusable-publish-quality-summary`](#reusable-publish-quality-summary) | `preview` | Publish Quality Summary Workflow |
| [`reusable-publish-rust-release`](#reusable-publish-rust-release) | `preview` | Rust Release Publish Workflow |
| [`reusable-publish-security-audit-comment`](#reusable-publish-security-audit-comment) | `preview` | Publish Security Audit Comment Workflow |
| [`reusable-publish-site-comment`](#reusable-publish-site-comment) | `preview` | Publish Site Comment |
| [`reusable-publish-test-results-pages`](#reusable-publish-test-results-pages) | `preview` | Publish Test Results To Pages |
| [`reusable-publish-test-summary`](#reusable-publish-test-summary) | `preview` | Publish Test Summary Workflow |
| [`reusable-quality-lint`](#reusable-quality-lint) | `preview` | Quality Lint Workflow |
| [`reusable-release-auto-tag`](#reusable-release-auto-tag) | `preview` | Release Auto Tag |
| [`reusable-release-channel-check`](#reusable-release-channel-check) | `preview` | Release Channel Check |
| [`reusable-rust-build`](#reusable-rust-build) | `preview` | Rust Build Workflow |
| [`reusable-sbom`](#reusable-sbom) | `preview` | SBOM Workflow |
| [`reusable-scorecards`](#reusable-scorecards) | `preview` | OpenSSF Scorecard |
| [`reusable-security-audit`](#reusable-security-audit) | `preview` | Security Audit Workflow |
| [`reusable-semantic-pr-title`](#reusable-semantic-pr-title) | `preview` | Semantic PR Title |
| [`reusable-site-quality`](#reusable-site-quality) | `preview` | Documentation Site Quality Workflow |
| [`reusable-test-e2e`](#reusable-test-e2e) | `preview` | E2E Test Workflow |
| [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix) | `preview` | E2E Matrix Test Workflow |
| [`reusable-test-node-custom`](#reusable-test-node-custom) | `preview` | Node.js Custom Test Workflow |
| [`reusable-test-node-publish`](#reusable-test-node-publish) | `preview` | Node.js Test Publish Workflow |
| [`reusable-test-python-publish`](#reusable-test-python-publish) | `preview` | Python Test Publish Workflow |
| [`reusable-test-rust-build`](#reusable-test-rust-build) | `preview` | Rust Build Only Workflow |
| [`reusable-test-shell`](#reusable-test-shell) | `preview` | Shell Test Workflow |
| [`reusable-trivyignore-check`](#reusable-trivyignore-check) | `preview` | Trivy Suppression Check Workflow |
| [`reusable-validate`](#reusable-validate) | `preview` | Validation Script |
| [`reusable-validate-action-pinning`](#reusable-validate-action-pinning) | `preview` | Validate Action Pinning |
| [`reusable-vuln-suppression-check`](#reusable-vuln-suppression-check) | `preview` | Vulnerability Suppression Check Workflow |
| [`reusable-ai-review`](#reusable-ai-review) | `internal` | AI Review |
| [`reusable-docker-multiplatform-publish`](#reusable-docker-multiplatform-publish) | `internal` | Docker Build (multi-platform, publish) |
| [`reusable-ghcr-cleanup`](#reusable-ghcr-cleanup) | `internal` | GHCR Cleanup |
| [`reusable-main-failure-notifier`](#reusable-main-failure-notifier) | `internal` | Main Failure Notifier |
| [`reusable-prune-build-staging-tags`](#reusable-prune-build-staging-tags) | `internal` | Prune Build Staging Tags |
| [`reusable-registry-health-check`](#reusable-registry-health-check) | `internal` | Registry Health Check |
| [`reusable-release-failure-notifier`](#reusable-release-failure-notifier) | `internal` | Release Failure Notifier |
| [`reusable-release-recover-resume`](#reusable-release-recover-resume) | `internal` | Release Recovery (resume) |
| [`reusable-validate-lintro-version`](#reusable-validate-lintro-version) | `internal` | Validate Lintro Version |

### Reusable workflows: stable

#### `reusable-all-checks-gate`

All Checks Gate

- **Path:** [`.github/workflows/reusable-all-checks-gate.yml`](../.github/workflows/reusable-all-checks-gate.yml)
- **Tier:** stable
- **Evidence:** [`gate.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/42608219332) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `8f0fd933`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`gate.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/gate.yml)
- **Permissions:** `actions: read`, `checks: read`, `contents: read`, `statuses: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `✅ All Checks Passed`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Limitations:**

- Call it from one dedicated workflow file per repository: runs of the calling workflow are not waited on
- A verdict is final: re-run the gate after re-running a failed check or after a pending status resolves late
- Each poll costs 1-3 GITHUB_TOKEN requests (1,000/hour per repository); about 60-180/hour per waiting gate
- Fails when no other check or status exists on the commit, unless allow-empty

#### `reusable-coverage`

Coverage Workflow

- **Path:** [`.github/workflows/reusable-coverage.yml`](../.github/workflows/reusable-coverage.yml)
- **Tier:** stable
- **Evidence:** [`coverage-lcov.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770062463) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`coverage-lcov.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/coverage-lcov.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Coverage`, `Publish test summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) in artifact `<coverage-artifact-name>-results-tests`
- **Deprecated:** [output `pages-url`](#deprecation-coverage-pages-url), [input `publish-pages`](#deprecation-coverage-publish-pages), [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- Upload coverage as workflow artifacts in the same run before calling; the default `coverage-files` pattern matches the fixture's `node-lcov-coverage` artifact

**Limitations:**

- Line-only LCOV is kept as LCOV and branches/functions render `n/a`; an output format no converter implements fails with `unsupported coverage conversion` instead of passing silently (#1078)
- `publish-pages` and badge generation are untested from the fixture
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-docker-multiplatform`

Docker Build (multi-platform)

- **Path:** [`.github/workflows/reusable-docker-multiplatform.yml`](../.github/workflows/reusable-docker-multiplatform.yml)
- **Tier:** stable
- **Evidence:** [`docker-publish.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37869052424) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5479e741`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`reusable-docker-multiplatform-publish`](#reusable-docker-multiplatform-publish), which is `no` there
- **Outside test:** [`docker-publish.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/docker-publish.yml)
- **Permissions:** `actions: read`, `attestations: write`, `contents: read`, `id-token: write`, `packages: write`, `security-events: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validate / Docker build per platform`, `Validate / Validation Summary`, `Upload Trivy scan results`, `Publish / Docker build per platform`, `Publish / Docker verify per platform`, `Publish / Docker health check per platform`, `Publish / Merge Manifests`, `Publish / Vulnerability Scan`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- With `scan: true`, the runner needs Git 2.28 or newer for sparse checkout of `.trivyignore`
- Grant the caller job every scope listed under Permissions, also for `push: false`: GitHub validates the union statically. A caller that only validates can call `reusable-docker-multiplatform-validate` with `contents: read` instead (#1081)

**Limitations:**

- Since #1081 the per-platform checks are nested one level deeper (`Validate / …`, `Publish / …`); required-check contexts naming the old paths must be updated (migration notes)

#### `reusable-docker-multiplatform-validate`

Docker Build (multi-platform, validate)

- **Path:** [`.github/workflows/reusable-docker-multiplatform-validate.yml`](../.github/workflows/reusable-docker-multiplatform-validate.yml)
- **Tier:** stable
- **Evidence:** [`readonly-docker.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37869051739) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5479e741`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`readonly-docker.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/readonly-docker.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Docker build per platform`, `Validation Summary`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- With `scan: true`, the runner needs Git 2.28 or newer for sparse checkout of `.trivyignore`
- Pass the per-platform `matrix` (platform, slug, runner, qemu per entry), as `reusable-docker.yml`'s classify job does; arm64 legs need an arm64 runner such as `ubuntu-24.04-arm`
- Nothing is pushed, signed, attested or uploaded to code scanning. With `scan: true` the Trivy SARIF (or a `no-sarif.txt` marker when the scan never ran) is the artifact `<artifact-prefix>-trivy-sarif-<slug>` (default prefix `docker`); upload it from a job with `security-events: write` if you want it in code scanning

**Limitations:**

- Base images are pulled anonymously: no `push: false` path logs in, through the facade or not (only the publish path does), so private base images cannot be validated; `cache-registry-ref` is read-only here
- The code-scanning category stays `trivy-<slug>`, so two validate calls in one run with the same slugs share it (as before #1081); `artifact-prefix` only keeps their artifacts apart
- Fixture proves the build, smoke test, Trivy and SARIF hand-off paths, including a failing scan; the local health check is untested

#### `reusable-release-recover`

Release Recovery

- **Path:** [`.github/workflows/reusable-release-recover.yml`](../.github/workflows/reusable-release-recover.yml)
- **Tier:** stable
- **Evidence:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37873426577) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `65f3fe15`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions))
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `actions: read`, `attestations: write`, `contents: write`, `id-token: write`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Plan / Resolve tag, artifacts, and channels`, `Resume / Resume npm channel`, `Resume / Resume GitHub Release channel`, `Resume / Re-dispatch Homebrew`, `Resume / Record recovery outcome`

**Prerequisites:**

- Grant the caller job every scope listed under Permissions, also for `dry-run: true`: GitHub validates the union statically. A dry run that needs no write scope can call `reusable-release-recover-plan` with `actions: read`, `attestations: read` and `contents: read` (#1081)

**Limitations:**

- Since #1081 the checks are nested one level deeper (`Plan / …`, `Resume / …`); required-check contexts naming the old paths must be updated (migration notes)
- The fixture proves the dry run and the live GitHub Release resume; the npm and Homebrew resumes are untested externally

#### `reusable-release-recover-plan`

Release Recovery (plan)

- **Path:** [`.github/workflows/reusable-release-recover-plan.yml`](../.github/workflows/reusable-release-recover-plan.yml)
- **Tier:** stable
- **Evidence:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37873426577) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `65f3fe15`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `actions: read`, `attestations: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Resolve tag, artifacts, and channels`

**Prerequisites:**

- Same required inputs as the facade (`tag`, `source-run-id`, `source-workflow`, `tooling-ref`); nothing is resumed and no issue is written. The outputs `missing`, `missing-count` and `unresumable` carry the detected sets

#### `reusable-release-version-pr`

Release Version PR

- **Path:** [`.github/workflows/reusable-release-version-pr.yml`](../.github/workflows/reusable-release-version-pr.yml)
- **Tier:** stable
- **Evidence:** [`release-version-pr.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37756143865) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `ea934b16`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`release-version-pr.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/release-version-pr.yml)
- **Permissions:** `actions: read`, `contents: write`, `issues: write`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Prepare version update hook`, `Run version update hook`, `Create Version PR`, `Hold auto-merge off after a red run`, `Report release automation failure`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- A GitHub App installed on the caller repository only, with Contents, Pull requests, Issues and Workflows read & write; forward `RELEASE_APP_ID` or `RELEASE_APP_CLIENT_ID` (the client ID wins if both) and `RELEASE_APP_PRIVATE_KEY` explicitly, or through `secrets: inherit` when the organisation defines them. The minted token is scoped to the caller repository (#849, fixture `app-token-probe.yml`)
- A baseline version tag; the bump is computed from conventional commits after it
- `CHANGELOG.md` is created with a Keep a Changelog header when absent (#1092); the PyPI hosts the python updater needs are part of the job's allowlist (#1093)
- A `version-update-script` runs in its own job with no token and a read-only tooling checkout; its edits reach the version PR through a scope-checked diff artifact (#849)

**Limitations:**

- Proven with `ecosystems: python` only; the other ecosystems have no fixture run
- The optional inputs taken over from the removed `reusable-release-multi-ecosystem` (`manifests`, `bump`, `version`, `prerelease-tag`, `changelog`, #1356) have no fixture run; their defaults keep the proven path
- The opt-in release window and bump-change inputs (`release-window`, `urgent-release`, `urgent-release-actors`, `bump-change`, #1870) have no fixture run
- A server that does not sign the commits an App creates (GitHub Enterprise Server without web commit signing) has only been tested with a stand-in (#2219)
- Stable covers calls without `version-update-script`. The hook path FAILS at `ea934b16` (fixture `release-benign-hook.yml`, run 37756136378): the hook job's `git add` exits 1 when the consumer's `.gitignore` lists `.lgtm-ci-tooling`. It was last green at the #1097 head `2339aa8a`
- `uv.lock` and `Gemfile.lock` are not re-resolved: only the project's own version entry is rewritten, and `uv` and Bundler never run, since both would execute caller code in the token-holding job (#1545)
- `Cargo.lock` is regenerated without the caller's `.cargo/config.toml` (source replacement, private registries, `[env]`, `[resolver]`) or the runner's cargo home, since that config can run caller code in the token-holding job (#1545)
- Skips when a version PR is already open; close it before dispatching again
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-required-check`

Required Check Gate

- **Path:** [`.github/workflows/reusable-required-check.yml`](../.github/workflows/reusable-required-check.yml)
- **Tier:** stable
- **Evidence:** [`readonly-shell.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/42608219355) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `2097a900`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`readonly-shell.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/readonly-shell.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `${{ inputs.job-name }}`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-rust-test`

Rust Test Workflow

- **Path:** [`.github/workflows/reusable-rust-test.yml`](../.github/workflows/reusable-rust-test.yml)
- **Tier:** stable
- **Evidence:** [`rust.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770062859) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`rust.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/rust.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `cargo`
- **Check names:** `Prepare Rust Matrix`, `Rust Tests`, `Aggregate Rust Results`, `publish-test-summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) per job in artifact `<prefix>-results-<rust-toolchain>`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- `actions: read` is required by the aggregate job's artifact-availability wait (#803)
- Ship `.config/nextest.toml` with a `ci` profile writing JUnit to `junit.xml` (path relative to nextest's store dir); without it nextest fails with `profile 'ci' not found`. Starter: `examples/nextest-ci.toml` (#1086)
- cargo-nextest and cargo-llvm-cov are installed from releases verified against committed sha256 digests (#1096)
- Egress is enforced in block mode; hosts outside the selected `egress-preset` go in `allowed-endpoints` with `allowed-endpoints-mode: append` (#913, fixture `egress.yml`)
- Sibling calls in one run need distinct `artifact-prefix` values (#1091, fixture `siblings.yml`)
- Callers that do not need the PR comment can call `reusable-rust-test-run` instead and grant read scopes only (#1081)

**Limitations:**

- No bundled fallback nextest profile: a consumer without `.config/nextest.toml` fails (#1086 item 3 not done)
- Fixture proves both `coverage: false` and `coverage: true` calls; Pages coverage upload is untested
- A cached `~/.cargo/bin` at the pinned version is reused without re-verifying its digest; the cache is scoped to the consumer repository and ref (#1096)
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-rust-test-run`

Rust Test Workflow (read-only)

- **Path:** [`.github/workflows/reusable-rust-test-run.yml`](../.github/workflows/reusable-rust-test-run.yml)
- **Tier:** stable
- **Evidence:** [`readonly-rust.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37857465432) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `00a4db8b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`readonly-rust.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/readonly-rust.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `cargo`
- **Check names:** `Prepare Rust Matrix`, `Rust Tests`, `Aggregate Rust Results`
- **Results:** Test record (`results.v2.json`, #2123) per job in artifact `<prefix>-results-<rust-toolchain>`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job `actions: read` and `contents: read`; the aggregate job's artifact-availability wait needs `actions: read` (#803)
- Same inputs, outputs and artifacts as `reusable-rust-test.yml` without `comment-marker`, and its check names without `publish-test-summary / Publish test summary`: when switching, remove `comment-marker` from `with:` and drop that context from required checks
- No PR comment. To post one, call `reusable-publish-test-summary.yml` from a separate job with `pull-requests: write` and `results-artifact-pattern: <artifact-prefix>-results-*`; see docs/reusable-workflows.md "Read-only variants"
- Every other prerequisite of `reusable-rust-test` applies unchanged: `.config/nextest.toml` with a `ci` profile, digest-verified nextest / llvm-cov installs, egress block mode, distinct `artifact-prefix` per sibling call

**Limitations:**

- No bundled fallback nextest profile (#1086 item 3 not done)
- A cached `~/.cargo/bin` at the pinned version is reused without re-verifying its digest; the cache is scoped to the consumer repository and ref (#1096)
- Fixture proves a `coverage: false` call only; coverage and Pages coverage upload are untested through the variant
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-sbom-release-upload`

SBOM Release Upload

- **Path:** [`.github/workflows/reusable-sbom-release-upload.yml`](../.github/workflows/reusable-sbom-release-upload.yml)
- **Tier:** stable
- **Evidence:** [`sbom-release-upload.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37756163922) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `ea934b16`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`sbom-release-upload.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/sbom-release-upload.yml)
- **Permissions:** `contents: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validate SBOM upload inputs`, `Upload SBOM release assets`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- The release for `release-tag` exists and the run carries the SBOM artifact named `artifact-name` (the shape `reusable-sbom.yml` leaves in `release-assets` mode)
- Every SBOM carries the evidence of its `verification` mode from the pinned `reusable-sbom.yml` producer, caller repository, tag commit and run: a Cosign bundle (`keyless`, `keyless-public`), one shared GitHub attestation bundle (`github-attestation`) or same-run `expected-digests` (`digest`). `expected-files` can narrow the expected names (#1750, #1960)
- The runner has `python3` 3.10 or newer; GitHub-hosted runners do (#1750)

**Limitations:**

- Uploads with `github.token`; GitHub does not trigger workflows from events that token causes
- Recovery requires a caller-side `actions: read` relay of the original ZIP and a `source-run-id`. The uploader itself needs only `contents: write` (#1750)
- The historical fixture used synthetic artifacts and predates mandatory verification
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-test-e2e-playwright`

Playwright E2E Test Workflow

- **Path:** [`.github/workflows/reusable-test-e2e-playwright.yml`](../.github/workflows/reusable-test-e2e-playwright.yml)
- **Tier:** stable
- **Evidence:** [`playwright.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770062637) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`playwright.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/playwright.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`
- **Check names:** `${{ inputs.job-name }}`, `publish-test-summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) in artifact `<results-artifact-name>-tests` (default `playwright-results-tests`)
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- Pinned at v0.76.0 or earlier under `egress-policy: block`, append `azure.archive.ubuntu.com:80 storage.googleapis.com:443` (`allowed-endpoints-mode: append`): those `playwright` presets lack the runner apt mirror and the Chrome-for-Testing redirect host, so `playwright install --with-deps` is refused. Later releases include both (#1103)
- On the default `ubuntu-26.04` runner, `@playwright/test` must be 1.61 or newer (first release with Ubuntu 26.04 browser builds, v1.61.0 release notes); an older version fails before `playwright install` with an `::error::` naming the fix. Bump `@playwright/test`; `runner-image: ubuntu-24.04` (or `vars.LGTM_CI_RUNNER`) is a temporary escape hatch (#1313)
- Set `upload-report-when: always` to keep the HTML report on green runs (#804)

**Limitations:**

- Proven with `package-manager: bun` only; npm and pnpm are accepted but have no fixture run
- The failure path is covered by the dispatch-only `playwright-negative.yml` (the HTML report is present in the failure artifact since #1104)
- Fixture runs use GitHub-hosted Ubuntu runners; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-test-node`

Node.js Vitest Test Workflow

- **Path:** [`.github/workflows/reusable-test-node.yml`](../.github/workflows/reusable-test-node.yml)
- **Tier:** stable
- **Evidence:** [`node-bun.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770062303) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`node-bun.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/node-bun.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Prepare Node Matrix`, `Node.js Tests`, `Pages coverage upload status`, `Aggregate Node.js Results`, `publish-test-summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) per job in artifact `<prefix>-results-<node-version>`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- `actions: read` is required by the aggregate job's artifact-availability wait (#803)
- Commit the lockfile of the selected `package-manager` (`bun.lock`, `package-lock.json` or `pnpm-lock.yaml`); installs are frozen and the fixture asserts the lockfile is untouched (#1077)
- pnpm takes its version from the project's `packageManager` field (fixture `node-pnpm.yml`)
- Vitest must be a project dependency: it runs through the manager's no-install exec (`bun x --no-install`, `npx --no-install`, `pnpm exec`)
- Egress is enforced in block mode; hosts outside the selected `egress-preset` go in `allowed-endpoints` with `allowed-endpoints-mode: append` (#913, fixture `egress.yml`)
- Sibling calls in one run need distinct `artifact-prefix` values (#1091, fixture `siblings.yml`)
- Callers that do not need the PR comment can call `reusable-test-node-run` instead and grant read scopes only (#1081)

**Limitations:**

- npm and pnpm are proven by `node-npm.yml` and `node-pnpm.yml` at the same pin; yarn is not supported
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-test-node-run`

Node.js Vitest Test Workflow (read-only)

- **Path:** [`.github/workflows/reusable-test-node-run.yml`](../.github/workflows/reusable-test-node-run.yml)
- **Tier:** stable
- **Evidence:** [`readonly-node.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37852212819) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `16aa956b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`readonly-node.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/readonly-node.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Prepare Node Matrix`, `Node.js Tests`, `Pages coverage upload status`, `Aggregate Node.js Results`
- **Results:** Test record (`results.v2.json`, #2123) per job in artifact `<prefix>-results-<node-version>`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job `actions: read` and `contents: read`; the aggregate job's artifact-availability wait needs `actions: read` (#803)
- Same inputs, outputs and artifacts as `reusable-test-node.yml` without `comment-marker`, and its check names without `publish-test-summary / Publish test summary`: when switching, remove `comment-marker` from `with:` and drop that context from required checks
- No PR comment. To post one, call `reusable-publish-test-summary.yml` from a separate job with `pull-requests: write` and the same `artifact-prefix`
- Every other prerequisite of `reusable-test-node` applies unchanged: committed lockfile of the selected `package-manager`, Vitest as a project dependency, pnpm version from `packageManager`, egress block mode, distinct `artifact-prefix` per sibling call

**Limitations:**

- Yarn is not supported
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-test-python`

Python Test Workflow

- **Path:** [`.github/workflows/reusable-test-python.yml`](../.github/workflows/reusable-test-python.yml)
- **Tier:** stable
- **Evidence:** [`python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770062309) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/python.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `uv`, `pipenv`, `poetry`
- **Check names:** `Validate Python inputs`, `Prepare Python Matrix`, `Python Tests`, `Collect Python Results`, `Aggregate Python Results`, `publish-test-summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) per job in artifact `<prefix>-results-<python-version>`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job every scope listed under Permissions; GitHub validates the union statically and a smaller block is a `startup_failure` (#735, fixture `perms-negative.yml`)
- `actions: read` is required by the aggregate job's artifact-availability wait (#803)
- Commit a current `uv.lock`: dependencies install with `uv sync --frozen`, so a stale lock is installed verbatim and never re-resolved; a `pyproject.toml` without `uv.lock` gets one warned `uv lock` (#1021)
- With `package-manager: pipenv`, a committed `Pipfile` and `Pipfile.lock` in `working-directory` whose dev packages include pytest, pytest-json-report and, with coverage, pytest-cov
- With `package-manager: poetry`, a committed `pyproject.toml` and `poetry.lock` in `working-directory` whose main or non-optional groups include pytest, pytest-json-report and, with coverage, pytest-cov
- Egress is enforced in block mode; hosts outside the selected `egress-preset` go in `allowed-endpoints` with `allowed-endpoints-mode: append` (#913, fixture `egress.yml`)
- Sibling calls in one run need distinct `artifact-prefix` values (#1091, fixture `siblings.yml`)

**Limitations:**

- private git dependencies in installed groups require the explicit GIT_DEPS_TOKEN secret; uv.lock must be committed and current (frozen installs); see #1021
- The external fixture evidence is `uv` only; `pipenv` and `poetry` are exercised by this repository's own `python-pipenv-self-test.yml` and `python-poetry-self-test.yml` (#1982)
- `gh run rerun --job` on a reusable-call job re-runs every job of the caller run; convergence onto the same artifact names is proven (fixture `retry.yml`, `scripts/rerun-sibling.sh`), an isolated sibling re-run is not
- The PR test-summary comment path was last exercised from the fixture on `pull_request` before the current pin; push runs skip it
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `reusable-test-shell-run`

Shell Test Workflow (read-only)

- **Path:** [`.github/workflows/reusable-test-shell-run.yml`](../.github/workflows/reusable-test-shell-run.yml)
- **Tier:** stable
- **Evidence:** [`readonly-shell.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37854613092) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `52423571`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`readonly-shell.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/readonly-shell.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Shell Tests`, `Coverage shard matrix`, `${{ inputs.job-name }} (shard ${{ matrix.shard }}/${{ inputs.coverage-shards }})`
- **Results:** Test record (`results.v2.json`, #2123) in artifact `<prefix>-results-tests` (single and sharded path)
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Grant the caller job `actions: read` and `contents: read`; the sharded aggregate's artifact-availability wait needs `actions: read` (#803)
- Same inputs, outputs and artifacts as `reusable-test-shell.yml` without `publish-test-summary`, and its check names without `publish-test-summary / Publish test summary`: when switching, remove `publish-test-summary` from `with:` and drop that context from required checks
- No PR comment. To post one, call `reusable-publish-test-summary.yml` from a separate job with `pull-requests: write`, `comment-marker` and `results-artifact-pattern: <artifact-prefix>-results`
- Coverage measures the Bash scripts in `coverage-include-path` (default `scripts/ci/lib`, lgtm-ci's own library; callers set their own comma-separated repo-relative paths) and fails when none exists. `coverage-on-empty` (`fail` default, or `not-applicable`) decides what no Bash script means: `not-applicable` reports coverage as `n/a` and skips `coverage-threshold`

**Limitations:**

- The sharded check only appears with `coverage: true` and `coverage-shards` above 1; GitHub expands the listed template per leg, e.g. `Shell Tests (shard 1/4)`
- Fixture proves the single-job `coverage: false` path only; the kcov coverage and sharded paths are exercised by lgtm-ci's own CI through the facade, not by the external fixture

### Reusable workflows: preview

#### `reusable-all-checks-gate-rerun`

All Checks Gate Re-run

> [!WARNING]
> **Preview.** New re-run companion for reusable-all-checks-gate; no external-fixture run recorded yet

- **Path:** [`.github/workflows/reusable-all-checks-gate-rerun.yml`](../.github/workflows/reusable-all-checks-gate-rerun.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: write`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Refresh failed gates after retry`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Limitations:**

- Call it from a workflow_run caller that lists the gate's workflows; never the gate or the caller itself
- Acts only on a successful later attempt (run_attempt > 1); new runs and statuses do not refresh the gate
- Active only once the caller workflow is on the default branch

#### `reusable-auto-rerun-on-infra-failure`

Auto Re-run on Infra Failure

> [!WARNING]
> **Preview.** No external-fixture run yet; starter in `examples/` but never run from outside the org

- **Path:** [`.github/workflows/reusable-auto-rerun-on-infra-failure.yml`](../.github/workflows/reusable-auto-rerun-on-infra-failure.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `concurrency.queue` ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#concurrency)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: write`, `checks: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Re-run failed jobs on infra failure`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-build-artifact`

Build Artifact Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; generic multi-toolchain build matrix

- **Path:** [`.github/workflows/reusable-build-artifact.yml`](../.github/workflows/reusable-build-artifact.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Prepare Build Matrix`, `Build`
- **Deprecated:** [input `node-version-matrix`](#deprecation-build-artifact-node-version-matrix), [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-build-python-dist`

Python Distribution Build Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; PyPI dist build with attestations; only the direct `build-python-package` path is proven

- **Path:** [`.github/workflows/reusable-build-python-dist.yml`](../.github/workflows/reusable-build-python-dist.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`attest-build`](#attest-build), which is `no` there
- **Outside test:** not yet
- **Permissions:** `attestations: write`, `contents: read`, `id-token: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `uv`
- **Check names:** `Build Python distribution`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-build-rust-binaries`

Rust Binary Build Workflow

> [!WARNING]
> **Preview.** Green from the fixture's dispatch-only `rust-release-build.yml` (Linux and windows-latest legs) but outside the initial stable set

- **Path:** [`.github/workflows/reusable-build-rust-binaries.yml`](../.github/workflows/reusable-build-rust-binaries.yml)
- **Tier:** preview
- **Evidence:** [`rust-release-build.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37756155710) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `ea934b16`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); needs artifact attestations ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`rust-release-build.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/rust-release-build.yml)
- **Permissions:** `attestations: write`, `contents: read`, `id-token: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `cargo`
- **Check names:** `Rust binaries (${{ matrix.target }})`
- **Deprecated:** [input `concurrency-scope`](#deprecation-callee-concurrency-scope), [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-codeql`

CodeQL

> [!WARNING]
> **Preview.** No external-fixture run yet; runs on `ubuntu-latest`

- **Path:** [`.github/workflows/reusable-codeql.yml`](../.github/workflows/reusable-codeql.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `security-events: write`
- **Runners:** `ubuntu-latest`
- **Package managers:** —
- **Check names:** `Setup CodeQL matrix`, `CodeQL`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-dependency-review`

Dependency Review

> [!WARNING]
> **Preview.** No external-fixture run yet; pull_request-only gate

- **Path:** [`.github/workflows/reusable-dependency-review.yml`](../.github/workflows/reusable-dependency-review.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Dependency Review`

#### `reusable-deploy-pages`

Deploy to GitHub Pages

> [!WARNING]
> **Preview.** No external-fixture run yet; Pages deployment needs a Pages-enabled fixture

- **Path:** [`.github/workflows/reusable-deploy-pages.yml`](../.github/workflows/reusable-deploy-pages.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); needs `actions/deploy-pages` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/deploy-pages/blob/368f82528645a54fb793d4d04e342629a3f51346/src/internal/api-client.js)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `id-token: write`, `pages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Check the site`, `Deploy to GitHub Pages`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-deploy-site-with-reports`

Deploy Site With Reports Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; Pages deployment needs a Pages-enabled fixture

- **Path:** [`.github/workflows/reusable-deploy-site-with-reports.yml`](../.github/workflows/reusable-deploy-site-with-reports.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** uses `concurrency.queue` ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#concurrency)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`deploy-pages`](#deploy-pages), which is `no` there; may call [`reusable-deploy-pages`](#reusable-deploy-pages), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `id-token: write`, `pages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Build site and bundle reports`, `Publish / Check the site`, `Publish / Deploy to GitHub Pages`
- **Deprecated:** [input `deploy-job-name`](#deprecation-site-with-reports-deploy-job-name), [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-docker`

Docker Build and Push

> [!WARNING]
> **Preview.** No external-fixture run yet; image build and push need a registry the fixture owns

- **Path:** [`.github/workflows/reusable-docker.yml`](../.github/workflows/reusable-docker.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`docker-orchestrator.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/docker-orchestrator.yml)
- **Permissions:** `actions: read`, `attestations: write`, `contents: read`, `id-token: write`, `packages: write`, `security-events: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Classify Platforms`, `Docker build / Build and Push`, `Docker build / Vulnerability Scan`, `Docker multi-platform / Validate / Docker build per platform`, `Docker multi-platform / Validate / Validation Summary`, `Docker multi-platform / Upload Trivy scan results`, `Docker multi-platform / Publish / Docker build per platform`, `Docker multi-platform / Publish / Docker verify per platform`, `Docker multi-platform / Publish / Docker health check per platform`, `Docker multi-platform / Publish / Merge Manifests`, `Docker multi-platform / Publish / Vulnerability Scan`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- With `scan: true`, the runner needs Git 2.28 or newer for sparse checkout of `.trivyignore`

#### `reusable-docker-build`

Docker Build (single-platform)

> [!WARNING]
> **Preview.** No external-fixture run yet; image build and push need a registry the fixture owns

- **Path:** [`.github/workflows/reusable-docker-build.yml`](../.github/workflows/reusable-docker-build.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `attestations: write`, `contents: read`, `id-token: write`, `packages: write`, `security-events: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Build and Push`, `Vulnerability Scan`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- With `scan: true`, the runner needs Git 2.28 or newer for sparse checkout of `.trivyignore`

#### `reusable-docker-smoke-test`

Docker Smoke Test

> [!WARNING]
> **Preview.** No external-fixture run yet; needs a published image

- **Path:** [`.github/workflows/reusable-docker-smoke-test.yml`](../.github/workflows/reusable-docker-smoke-test.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Docker Smoke Test`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-github-release`

GitHub Release Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; release-creation path; an issue #1079 stable candidate awaiting its fixture run

- **Path:** [`.github/workflows/reusable-github-release.yml`](../.github/workflows/reusable-github-release.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Create GitHub Release`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-link-check`

Link Check

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/workflows/reusable-link-check.yml`](../.github/workflows/reusable-link-check.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`reusable-publish-artifact-report`](#reusable-publish-artifact-report), which is `no` there
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Link Check`, `Publish link-check report / Publish link-check report`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-pending-approval-reporter`

Pending Approval Reporter

> [!WARNING]
> **Preview.** New scheduled reporter for runs waiting on an environment approval; no live consumer run recorded yet

- **Path:** [`.github/workflows/reusable-pending-approval-reporter.yml`](../.github/workflows/reusable-pending-approval-reporter.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Report pending environment approvals`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Call it from a scheduled caller on the default branch; GitHub runs schedules only there

**Limitations:**

- Reports only; never approves, rejects or cancels a deployment
- Watches required-reviewer waits only, not wait timers or other protection rules

#### `reusable-pr-auto-assign`

PR Auto Assign

> [!WARNING]
> **Preview.** No external-fixture run yet; pull_request-only

- **Path:** [`.github/workflows/reusable-pr-auto-assign.yml`](../.github/workflows/reusable-pr-auto-assign.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `PR Auto Assign`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-pr-labeler`

PR Auto Label

> [!WARNING]
> **Preview.** No external-fixture run yet; pull_request-only

- **Path:** [`.github/workflows/reusable-pr-labeler.yml`](../.github/workflows/reusable-pr-labeler.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `PR Labeler`

#### `reusable-publish-artifact-preview`

Publish Artifact Preview Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; PR publisher

- **Path:** [`.github/workflows/reusable-publish-artifact-preview.yml`](../.github/workflows/reusable-publish-artifact-preview.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish artifact preview`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-artifact-report`

Publish Artifact Report Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; PR publisher; only exercised nested inside other reusables

- **Path:** [`.github/workflows/reusable-publish-artifact-report.yml`](../.github/workflows/reusable-publish-artifact-report.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish artifact report`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-file-breakdown`

Publish File Breakdown Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; PR publisher

- **Path:** [`.github/workflows/reusable-publish-file-breakdown.yml`](../.github/workflows/reusable-publish-file-breakdown.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish file breakdown`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-gem`

RubyGems Publishing Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; RubyGems trusted publishing

- **Path:** [`.github/workflows/reusable-publish-gem.yml`](../.github/workflows/reusable-publish-gem.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `id-token: write`
- **Runners:** `ubuntu-latest`
- **Package managers:** —
- **Check names:** `Publish to RubyGems`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-npm-set`

npm Package-Set Publishing

> [!WARNING]
> **Preview.** No external-fixture run yet; npm trusted publishing needs a registry package the fixture owns

- **Path:** [`.github/workflows/reusable-publish-npm-set.yml`](../.github/workflows/reusable-publish-npm-set.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `attestations: write`, `contents: read`, `id-token: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish npm package set`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-quality-summary`

Publish Quality Summary Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; PR publisher; skipped on the fixture's push runs

- **Path:** [`.github/workflows/reusable-publish-quality-summary.yml`](../.github/workflows/reusable-publish-quality-summary.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`starter-python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/starter-python.yml)
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish quality summary`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-rust-release`

Rust Release Publish Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; tag-triggered release; builds on `reusable-build-rust-binaries.yml` (preview, fixture-green at `ea934b16`)

- **Path:** [`.github/workflows/reusable-publish-rust-release.yml`](../.github/workflows/reusable-publish-rust-release.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); calls [`reusable-build-rust-binaries`](#reusable-build-rust-binaries), which is `no` there
- **Outside test:** not yet
- **Permissions:** `attestations: write`, `contents: write`, `id-token: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Verify release tag`, `Build release binaries / Rust binaries (${{ matrix.target }})`, `Create GitHub release`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-security-audit-comment`

Publish Security Audit Comment Workflow

> [!WARNING]
> **Preview.** Fixture-green at the #1109 head `ae41597c` only (`security-audit.yml`); no run at a `main` commit yet

- **Path:** [`.github/workflows/reusable-publish-security-audit-comment.yml`](../.github/workflows/reusable-publish-security-audit-comment.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish security audit comment`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-site-comment`

Publish Site Comment

> [!WARNING]
> **Preview.** No external-fixture run yet; it needs a private fixture with a Pages site

- **Path:** [`.github/workflows/reusable-publish-site-comment.yml`](../.github/workflows/reusable-publish-site-comment.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `concurrency.queue` ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#concurrency)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish site comment`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-test-results-pages`

Publish Test Results To Pages

> [!WARNING]
> **Preview.** No external-fixture run yet; Pages deployment needs a Pages-enabled fixture

- **Path:** [`.github/workflows/reusable-publish-test-results-pages.yml`](../.github/workflows/reusable-publish-test-results-pages.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); calls [`publish-test-results`](#publish-test-results), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: write`, `contents: read`, `id-token: write`, `pages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish Test Results`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-publish-test-summary`

Publish Test Summary Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; only exercised nested inside the stable test reusables, on `pull_request`

- **Path:** [`.github/workflows/reusable-publish-test-summary.yml`](../.github/workflows/reusable-publish-test-summary.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`starter-python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/starter-python.yml)
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish test summary`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Limitations:**

- junit-artifact reads at most 16 MiB per JUnit file, 64 MiB, 1,000 files and 50,000 test cases per artifact, and refuses a report with a DOCTYPE or a symbolic link in the artifact; such a report renders as counts unreadable (docs/junit-artifact.md)
- junit-artifact cannot count non-strict unexpected passes: JUnit writes them as passed tests

#### `reusable-quality-lint`

Quality Lint Workflow

> [!WARNING]
> **Preview.** Green from the fixture's verbatim Python starter (`starter-python.yml`) but outside the initial stable set; the PR summary path (`reusable-publish-quality-summary.yml`) is skipped on push

- **Path:** [`.github/workflows/reusable-quality-lint.yml`](../.github/workflows/reusable-quality-lint.yml)
- **Tier:** preview
- **Evidence:** [`starter-python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770063208) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`workflow-lint.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/workflow-lint.yml)
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `🛠️ Lintro Code Quality`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-release-auto-tag`

Release Auto Tag

> [!WARNING]
> **Preview.** No external-fixture run yet; tag mutation path

- **Path:** [`.github/workflows/reusable-release-auto-tag.yml`](../.github/workflows/reusable-release-auto-tag.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: write`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Create Release`, `Report release automation failure`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- A GitHub App installed on the caller repository; forward `RELEASE_APP_ID` or `RELEASE_APP_CLIENT_ID` (the client ID wins if both; the job fails closed if neither) and `RELEASE_APP_PRIVATE_KEY` explicitly, or through `secrets: inherit` when the organisation defines them

#### `reusable-release-channel-check`

Release Channel Check

> [!WARNING]
> **Preview.** New end-of-release gate and scheduled audit; no live consumer run recorded yet

- **Path:** [`.github/workflows/reusable-release-channel-check.yml`](../.github/workflows/reusable-release-channel-check.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Check release channels`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- In `release-gate` mode, pass `expected-version` and call it after every publish job

**Limitations:**

- Reads public packages, taps and images only; a private one gives no verdict
- Expects release tags named `v<version>` and image tags named `<version>`

#### `reusable-rust-build`

Rust Build Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; wrapper over `reusable-test-rust-build.yml` with a fixed job name

- **Path:** [`.github/workflows/reusable-rust-build.yml`](../.github/workflows/reusable-rust-build.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** not yet
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `build / Rust Build`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-sbom`

SBOM Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; the SBOM upload fixture fakes this workflow's artifact

- **Path:** [`.github/workflows/reusable-sbom.yml`](../.github/workflows/reusable-sbom.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`attest-build`](#attest-build), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: read`, `attestations: write`, `contents: read`, `id-token: write`, `security-events: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validate SBOM inputs`, `SBOM & Supply Chain`
- **Deprecated:** [input `upload-release-assets`](#deprecation-sbom-upload-release-assets), [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-scorecards`

OpenSSF Scorecard

> [!WARNING]
> **Preview.** No external-fixture run yet; OpenSSF Scorecard needs a public default branch run

- **Path:** [`.github/workflows/reusable-scorecards.yml`](../.github/workflows/reusable-scorecards.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `id-token: write`, `security-events: write`
- **Runners:** `ubuntu-latest`
- **Package managers:** —
- **Check names:** `Scorecard egress preset`, `OpenSSF Scorecard`

#### `reusable-security-audit`

Security Audit Workflow

> [!WARNING]
> **Preview.** Fixture-green at the #1109 head `ae41597c` only (`security-audit.yml`); no run at a `main` commit yet

- **Path:** [`.github/workflows/reusable-security-audit.yml`](../.github/workflows/reusable-security-audit.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Security Audit`
- **Results:** `results.v1` document (`schemas/results.v1.json`, #1080) in artifact `results-artifact-name` (default `security-audit-results`)
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-semantic-pr-title`

Semantic PR Title

> [!WARNING]
> **Preview.** No external-fixture run yet; pull_request-only

- **Path:** [`.github/workflows/reusable-semantic-pr-title.yml`](../.github/workflows/reusable-semantic-pr-title.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Semantic PR Title`

#### `reusable-site-quality`

Documentation Site Quality Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/workflows/reusable-site-quality.yml`](../.github/workflows/reusable-site-quality.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Build and check documentation site`, `Test documentation site`, `publish-test-summary / Publish test summary`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-test-e2e`

E2E Test Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; single-project Playwright runner; `reusable-test-e2e-playwright.yml` is the proven path

- **Path:** [`.github/workflows/reusable-test-e2e.yml`](../.github/workflows/reusable-test-e2e.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** not yet
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `E2E Tests`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- On the default `ubuntu-26.04` runner, `@playwright/test` must be 1.61 or newer (first release with Ubuntu 26.04 browser builds, v1.61.0 release notes); an older version fails before `playwright install` with an `::error::` naming the fix. Bump `@playwright/test`; `runner-image: ubuntu-24.04` (or `vars.LGTM_CI_RUNNER`) is a temporary escape hatch (#1313)

#### `reusable-test-e2e-matrix`

E2E Matrix Test Workflow

> [!WARNING]
> **Preview.** One external-fixture gate (`e2e-matrix.yml`: two shards, Bun, chromium, `ubuntu-24.04`, #1446); with Bun under `egress-policy: block` the caller must append an endpoint until #1467 is fixed

- **Path:** [`.github/workflows/reusable-test-e2e-matrix.yml`](../.github/workflows/reusable-test-e2e-matrix.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** [`e2e-matrix.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/e2e-matrix.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Setup Matrix`, `E2E tests`, `Merge Reports`
- **Deprecated:** [input `pages-target-dir`](#deprecation-e2e-matrix-pages-target-dir), [input `publish-allowed-endpoints`](#deprecation-e2e-matrix-publish-allowed-endpoints), [input `publish-egress-preset`](#deprecation-e2e-matrix-publish-egress-preset), [input `publish-results`](#deprecation-e2e-matrix-publish-results), [output `report-url`](#deprecation-e2e-matrix-report-url), [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- On the default `ubuntu-26.04` runner, `@playwright/test` must be 1.61 or newer (first release with Ubuntu 26.04 browser builds, v1.61.0 release notes); an older version fails before `playwright install` with an `::error::` naming the fix. Bump `@playwright/test`; `runner-image: ubuntu-24.04` (or `vars.LGTM_CI_RUNNER`) is a temporary escape hatch (#1313)

#### `reusable-test-node-custom`

Node.js Custom Test Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; custom test command variant generated from `reusable-test-node.yml` and an overlay (#1356)

- **Path:** [`.github/workflows/reusable-test-node-custom.yml`](../.github/workflows/reusable-test-node-custom.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `bun`, `npm`, `pnpm`
- **Check names:** `Prepare Node Matrix`, `Node.js Tests`, `Pages coverage upload status`, `Aggregate Node.js Results`, `publish-test-summary / Publish test summary`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-test-node-publish`

Node.js Test Publish Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; Pages publisher

- **Path:** [`.github/workflows/reusable-test-node-publish.yml`](../.github/workflows/reusable-test-node-publish.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`publish-test-results`](#publish-test-results), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: write`, `contents: read`, `id-token: write`, `pages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish Results`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-test-python-publish`

Python Test Publish Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet; Pages publisher

- **Path:** [`.github/workflows/reusable-test-python-publish.yml`](../.github/workflows/reusable-test-python-publish.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`publish-test-results`](#publish-test-results), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: write`, `contents: read`, `id-token: write`, `pages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Publish Results`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-test-rust-build`

Rust Build Only Workflow

> [!WARNING]
> **Preview.** Green from the fixture's `rust-build-siblings.yml` (two sibling calls with distinct `concurrency-scope`) but outside the initial stable set

- **Path:** [`.github/workflows/reusable-test-rust-build.yml`](../.github/workflows/reusable-test-rust-build.yml)
- **Tier:** preview
- **Evidence:** [`rust-build-siblings.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061949) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`rust-build-siblings.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/rust-build-siblings.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `cargo`
- **Check names:** `Rust Build`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-test-shell`

Shell Test Workflow

> [!WARNING]
> **Preview.** No external-fixture run of the facade itself (only its publish job differs from the stable `reusable-test-shell-run`, whose jobs the fixture proves); input or check-name changes here also change that stable variant and need a migration note

- **Path:** [`.github/workflows/reusable-test-shell.yml`](../.github/workflows/reusable-test-shell.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`upload-test-record`](#upload-test-record), which is `no` there
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Shell Tests`, `Coverage shard matrix`, `${{ inputs.job-name }} (shard ${{ matrix.shard }}/${{ inputs.coverage-shards }})`, `publish-test-summary / Publish test summary`
- **Results:** Test record (`results.v2.json`, #2123) in artifact `<prefix>-results-tests` (single and sharded path)
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Callers that do not need the PR comment can call `reusable-test-shell-run` instead and grant read scopes only (#1081)
- Coverage measures the Bash scripts in `coverage-include-path` (default `scripts/ci/lib`, lgtm-ci's own library; callers set their own comma-separated repo-relative paths) and fails when none exists. `coverage-on-empty` (`fail` default, or `not-applicable`) decides what no Bash script means: `not-applicable` reports coverage as `n/a` and skips `coverage-threshold`

**Limitations:**

- The sharded check only appears with `coverage: true` and `coverage-shards` above 1; GitHub expands the listed template per leg, e.g. `Shell Tests (shard 1/4)`

#### `reusable-trivyignore-check`

Trivy Suppression Check Workflow

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/workflows/reusable-trivyignore-check.yml`](../.github/workflows/reusable-trivyignore-check.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Audit Trivy suppressions`, `Check Trivy suppressions`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- Name registry images or a Docker build context. Opted-in cleanup requires a GitHub App with contents and pull requests write access to this repository.

**Limitations:**

- Plain CVE policies only. Images without package evidence fail closed.

#### `reusable-validate`

Validation Script

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/workflows/reusable-validate.yml`](../.github/workflows/reusable-validate.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context)); may call [`reusable-publish-artifact-report`](#reusable-publish-artifact-report), which is `no` there
- **Outside test:** not yet
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validation`, `Publish validation report / Publish validation report`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-validate-action-pinning`

Validate Action Pinning

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/workflows/reusable-validate-action-pinning.yml`](../.github/workflows/reusable-validate-action-pinning.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`tooling-app.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/tooling-app.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validate Action Pinning`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-vuln-suppression-check`

Vulnerability Suppression Check Workflow

> [!WARNING]
> **Preview.** The scan path is green from the fixture (`vuln-suppression.yml`); the cleanup-PR mutation path has no external run

- **Path:** [`.github/workflows/reusable-vuln-suppression-check.yml`](../.github/workflows/reusable-vuln-suppression-check.yml)
- **Tier:** preview
- **Evidence:** [`vuln-suppression.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061794) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`vuln-suppression.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/vuln-suppression.yml)
- **Permissions:** `contents: write`, `pull-requests: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Check Vulnerability Suppressions`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

### Reusable workflows: internal

#### `reusable-ai-review`

AI Review

> [!NOTE]
> **Internal.** Org AI review posting as the lgtm-hq `lintro-review` GitHub App

- **Path:** [`.github/workflows/reusable-ai-review.yml`](../.github/workflows/reusable-ai-review.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `pull-requests: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** `uv`
- **Check names:** `AI Review`
- **Deprecated:** [input `concurrency-scope`](#deprecation-callee-concurrency-scope), [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-docker-multiplatform-publish`

Docker Build (multi-platform, publish)

> [!NOTE]
> **Internal.** Push path of `reusable-docker-multiplatform.yml` (#1081); call the facade, not this file

- **Path:** [`.github/workflows/reusable-docker-multiplatform-publish.yml`](../.github/workflows/reusable-docker-multiplatform-publish.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`docker-publish.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/docker-publish.yml)
- **Permissions:** `actions: read`, `attestations: write`, `contents: read`, `id-token: write`, `packages: write`, `security-events: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Docker build per platform`, `Docker verify per platform`, `Docker health check per platform`, `Merge Manifests`, `Vulnerability Scan`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

**Prerequisites:**

- With `scan: true`, the runner needs Git 2.28 or newer for sparse checkout of `.trivyignore`

#### `reusable-ghcr-cleanup`

GHCR Cleanup

> [!NOTE]
> **Internal.** Prunes lgtm-hq GHCR packages

- **Path:** [`.github/workflows/reusable-ghcr-cleanup.yml`](../.github/workflows/reusable-ghcr-cleanup.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Clean Untagged Images`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-main-failure-notifier`

Main Failure Notifier

> [!NOTE]
> **Internal.** Opens lgtm-hq failure issues for lgtm-ci's own `main`

- **Path:** [`.github/workflows/reusable-main-failure-notifier.yml`](../.github/workflows/reusable-main-failure-notifier.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Report main workflow failure`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-prune-build-staging-tags`

Prune Build Staging Tags

> [!NOTE]
> **Internal.** Prunes lgtm-hq GHCR build-staging tags

- **Path:** [`.github/workflows/reusable-prune-build-staging-tags.yml`](../.github/workflows/reusable-prune-build-staging-tags.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Prune Build Staging Tags`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-registry-health-check`

Registry Health Check

> [!NOTE]
> **Internal.** Checks lgtm-hq registry pins

- **Path:** [`.github/workflows/reusable-registry-health-check.yml`](../.github/workflows/reusable-registry-health-check.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `issues: write`, `packages: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Registry Health Check`, `Open Registry Health Issue`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-release-failure-notifier`

Release Failure Notifier

> [!NOTE]
> **Internal.** Opens lgtm-hq release-failure issues

- **Path:** [`.github/workflows/reusable-release-failure-notifier.yml`](../.github/workflows/reusable-release-failure-notifier.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `actions: read`, `contents: read`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Report release tag publish outcome`
- **Deprecated:** [input `tooling-ref`](#deprecation-tooling-ref)

#### `reusable-release-recover-resume`

Release Recovery (resume)

> [!NOTE]
> **Internal.** Resume stage of `reusable-release-recover.yml` (#1081); call the facade, not this file

- **Path:** [`.github/workflows/reusable-release-recover-resume.yml`](../.github/workflows/reusable-release-recover-resume.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme)); uses the `attestations` permission ([source](https://docs.github.com/en/enterprise-server@3.23/actions/reference/workflows-and-actions/workflow-syntax#permissions)); uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `actions: read`, `attestations: write`, `contents: write`, `id-token: write`, `issues: write`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Resume npm channel`, `Resume GitHub Release channel`, `Re-dispatch Homebrew`, `Record recovery outcome`

#### `reusable-validate-lintro-version`

Validate Lintro Version

> [!NOTE]
> **Internal.** Keeps lgtm-hq py-lintro pins in sync

- **Path:** [`.github/workflows/reusable-validate-lintro-version.yml`](../.github/workflows/reusable-validate-lintro-version.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** uses `job.workflow_*` contexts ([source](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#job-context))
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** `ubuntu-26.04`
- **Package managers:** —
- **Check names:** `Validate Lintro Version`

## Composite actions

| Entry | Tier | Summary |
| ----- | ---- | ------- |
| [`run-lighthouse`](#run-lighthouse) | `stable` | Run Lighthouse CI audits with configurable thresholds |
| [`run-playwright`](#run-playwright) | `stable` | Run E2E tests using Playwright |
| [`run-pytest`](#run-pytest) | `stable` | Run Python tests using pytest with coverage support |
| [`run-vitest`](#run-vitest) | `stable` | Run JavaScript/TypeScript tests using vitest with coverage support |
| [`attest-build`](#attest-build) | `preview` | Create build attestations using GitHub attestations |
| [`build-docker`](#build-docker) | `preview` | Build and optionally push Docker images with multi-platform support |
| [`build-python-package`](#build-python-package) | `preview` | Preflight tag checks, validate metadata, build sdist/wheel, and twine-check dist |
| [`bundle-workflow-artifacts`](#bundle-workflow-artifacts) | `preview` | Download CI workflow artifacts into a GitHub Pages site tree via manifest |
| [`calculate-version`](#calculate-version) | `preview` | Calculate the next semantic version based on conventional commits |
| [`check-coverage-threshold`](#check-coverage-threshold) | `preview` | Check if coverage meets its minimum thresholds, per metric |
| [`collect-coverage`](#collect-coverage) | `preview` | Aggregate coverage from multiple sources and formats |
| [`create-github-release`](#create-github-release) | `preview` | Create a GitHub release with changelog and optional assets |
| [`create-release-tag`](#create-release-tag) | `preview` | Create an annotated git tag for release |
| [`create-signed-commit`](#create-signed-commit) | `preview` | Create a GitHub-signed commit from working-tree files via the GraphQL createCommitOnBranch mutation |
| [`deploy-pages`](#deploy-pages) | `preview` | Prepare and upload content for GitHub Pages deployment |
| [`detect-changes`](#detect-changes) | `preview` | Map changed paths to named filters so conditional jobs always run and early-exit green when their paths didn't change (required-check-safe replacement for on.&lt;event&gt;.paths) |
| [`docker-login`](#docker-login) | `preview` | Login to GHCR or Docker Hub based on registry input |
| [`egress-audit`](#egress-audit) | `preview` | Audit and restrict network egress from workflows |
| [`generate-changelog`](#generate-changelog) | `preview` | Generate changelog from conventional commits |
| [`generate-coverage-badge`](#generate-coverage-badge) | `preview` | Generate coverage badge SVG/JSON for README display |
| [`generate-coverage-comment`](#generate-coverage-comment) | `preview` | Generate coverage test summary markdown from coverage results |
| [`generate-lighthouse-comment`](#generate-lighthouse-comment) | `preview` | Generate Lighthouse audit summary markdown from CI results |
| [`generate-playwright-comment`](#generate-playwright-comment) | `preview` | Generate Playwright test summary markdown from test results |
| [`generate-sbom`](#generate-sbom) | `preview` | Generate Software Bill of Materials (SBOM) using Syft |
| [`install-playwright-browsers`](#install-playwright-browsers) | `preview` | Install Playwright browsers and their Linux system packages through any launcher (pipenv run playwright, uv run playwright, npx playwright) |
| [`merge-playwright-reports`](#merge-playwright-reports) | `preview` | Merge multiple Playwright reports from sharded or matrix test runs |
| [`notify-discord`](#notify-discord) | `preview` | Send a Discord notification via webhook |
| [`notify-slack`](#notify-slack) | `preview` | Send a Slack notification via incoming webhook |
| [`post-pr-comment`](#post-pr-comment) | `preview` | Post or update a comment on a pull request with marker-based identification |
| [`prepare-pypi-upload`](#prepare-pypi-upload) | `preview` | Download a workflow artifact, optionally validate with twine, and expose dist metadata for a caller-level pypa/gh-action-pypi-publish step |
| [`publish-gem`](#publish-gem) | `preview` | Build and publish Ruby gem to RubyGems using OIDC trusted publishing |
| [`publish-test-results`](#publish-test-results) | `preview` | Publish test results and coverage to GitHub Pages |
| [`pytest-results`](#pytest-results) | `preview` | Turn a pytest JSON report (pytest-json-report) that the caller's job wrote into a test record (results.v2), show its report on the page of the run and expose its counts |
| [`run-quality`](#run-quality) | `preview` | Run lintro via full ghcr.io/lgtm-hq/py-lintro image (all bundled tools) |
| [`run-tests`](#run-tests) | `preview` | Generic test runner that delegates to language-specific runners |
| [`scan-vulnerabilities`](#scan-vulnerabilities) | `preview` | Scan for vulnerabilities using Grype |
| [`secure-checkout`](#secure-checkout) | `preview` | Checkout repository with security-hardened defaults |
| [`setup-env`](#setup-env) | `preview` | Configure common CI environment variables and PATH |
| [`setup-node`](#setup-node) | `preview` | Setup Node.js with bun, npm or pnpm and dependency caching |
| [`setup-python`](#setup-python) | `preview` | Setup Python with uv, Pipenv or Poetry and dependency caching |
| [`setup-ruby`](#setup-ruby) | `preview` | Setup Ruby with bundler and gem caching |
| [`setup-rust`](#setup-rust) | `preview` | Setup Rust toolchain with cargo caching |
| [`sign-artifact`](#sign-artifact) | `preview` | Sign release artifacts with Sigstore/Cosign keyless signing |
| [`trigger-homebrew-update`](#trigger-homebrew-update) | `preview` | Dispatch an update-formula event to lgtm-hq/homebrew-tap (or another tap repository) after a release publishes to PyPI and GitHub Releases |
| [`upload-test-record`](#upload-test-record) | `preview` | Upload the test record (results.v2) that the job wrote into lgtm-ci-record in the runner's temporary folder |
| [`validate-action-pinning`](#validate-action-pinning) | `preview` | Ensure GitHub Actions references use SHA pins with Renovate version comments |
| [`validate-package`](#validate-package) | `preview` | Validate package before publishing to PyPI, npm, or RubyGems |
| [`verify-attestation`](#verify-attestation) | `preview` | Verify build attestations using gh attestation verify |
| [`verify-signature`](#verify-signature) | `preview` | Verify Sigstore/Cosign signatures on artifacts |
| [`wait-for-package`](#wait-for-package) | `preview` | Wait for a package to be available on a registry |
| [`checkout-and-harden`](#checkout-and-harden) | `internal` | Shared reusable-workflow preamble: sparse-checkout lgtm-ci tooling into .lgtm-ci-tooling |
| [`docker-auth`](#docker-auth) | `internal` | Validate the target registry and log in to GHCR or a secondary registry (Docker Hub) |
| [`validate-runner-policy`](#validate-runner-policy) | `internal` | Enforce tiered egress policy before harden-runner; audit needs the LGTM_CI_EGRESS_POLICY opt-out |

### Composite actions: stable

#### `run-lighthouse`

Run Lighthouse CI audits with configurable thresholds

- **Path:** [`.github/actions/run-lighthouse/action.yml`](../.github/actions/run-lighthouse/action.yml)
- **Tier:** stable
- **Evidence:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061230) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support))
- **Outside test:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-direct.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-24.04`
- **Package managers:** `npm`, `bun`, `pnpm`

**Prerequisites:**

- Check out the caller repository first; the action resolves lgtm-ci scripts from its own path (#1075)
- Pass `package-manager` (no default) and `url`; `@lhci/cli` must be a project dependency

**Limitations:**

- The direct path is proven with `npm` only (fixture `actions-direct.yml`)
- Runs without its own harden-runner step; egress policy is the calling job's responsibility
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `run-playwright`

Run E2E tests using Playwright

- **Path:** [`.github/actions/run-playwright/action.yml`](../.github/actions/run-playwright/action.yml)
- **Tier:** stable
- **Evidence:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061230) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support))
- **Outside test:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-direct.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-24.04`
- **Package managers:** `npm`, `bun`, `pnpm`

**Prerequisites:**

- Check out the caller repository first; the action resolves lgtm-ci scripts from its own path (#1075)
- Pass `package-manager` (no default); browsers are installed by the action

**Limitations:**

- The direct path is proven with `bun` only (fixture `actions-direct.yml`)
- Runs without its own harden-runner step; egress policy is the calling job's responsibility
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `run-pytest`

Run Python tests using pytest with coverage support

- **Path:** [`.github/actions/run-pytest/action.yml`](../.github/actions/run-pytest/action.yml)
- **Tier:** stable
- **Evidence:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061230) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-direct.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-24.04`
- **Package managers:** `uv`, `pipenv`, `poetry`

**Prerequisites:**

- Check out the caller repository first; the action resolves lgtm-ci scripts from its own path (#1075)
- Python project with a committed `uv.lock`; installs with `uv sync --frozen` (#1021)
- With `package-manager: pipenv`, a committed `Pipfile` and `Pipfile.lock` whose dev packages include pytest, pytest-json-report and, with coverage, pytest-cov
- With `package-manager: poetry`, a committed `pyproject.toml` and `poetry.lock` whose main or non-optional groups include pytest, pytest-json-report and, with coverage, pytest-cov

**Limitations:**

- The direct path is proven with `uv` only (fixture `actions-direct.yml`)
- Runs without its own harden-runner step; egress policy is the calling job's responsibility
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

#### `run-vitest`

Run JavaScript/TypeScript tests using vitest with coverage support

- **Path:** [`.github/actions/run-vitest/action.yml`](../.github/actions/run-vitest/action.yml)
- **Tier:** stable
- **Evidence:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061230) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-direct.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-24.04`
- **Package managers:** `npm`, `bun`, `pnpm`

**Prerequisites:**

- Check out the caller repository first; the action resolves lgtm-ci scripts from its own path (#1075)
- Pass `package-manager` (no default); Vitest must be a project dependency

**Limitations:**

- The direct path is proven with `npm` only (fixture `actions-direct.yml`)
- Runs without its own harden-runner step; egress policy is the calling job's responsibility
- Proven on GitHub-hosted ubuntu-24.04 only; macOS, Windows and GHES runners are untested (#1074)

### Composite actions: preview

#### `attest-build`

Create build attestations using GitHub attestations

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/attest-build/action.yml`](../.github/actions/attest-build/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs artifact attestations ([source](https://github.com/actions/attest#readme))
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `attestations: write`, `contents: read`, `id-token: write`
- **Runners:** —
- **Package managers:** —

#### `build-docker`

Build and optionally push Docker images with multi-platform support

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/build-docker/action.yml`](../.github/actions/build-docker/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`, `packages: write`
- **Runners:** —
- **Package managers:** —

#### `build-python-package`

Preflight tag checks, validate metadata, build sdist/wheel, and twine-check dist

> [!WARNING]
> **Preview.** The direct build path is green from the fixture (`build-python-direct.yml`) but outside the initial stable set; tag preflight needs `fetch-depth: 0` (#1087)

- **Path:** [`.github/actions/build-python-package/action.yml`](../.github/actions/build-python-package/action.yml)
- **Tier:** preview
- **Evidence:** [`build-python-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/actions/runs/37770061099) in `TurboCoder13/lgtm-ci-consumer-fixture`, green at lgtm-ci `5185136b`
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`build-python-direct.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/build-python-direct.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** `uv`

#### `bundle-workflow-artifacts`

Download CI workflow artifacts into a GitHub Pages site tree via manifest

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/bundle-workflow-artifacts/action.yml`](../.github/actions/bundle-workflow-artifacts/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `actions: read`, `contents: read`
- **Runners:** —
- **Package managers:** —

#### `calculate-version`

Calculate the next semantic version based on conventional commits

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/calculate-version/action.yml`](../.github/actions/calculate-version/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `check-coverage-threshold`

Check if coverage meets its minimum thresholds, per metric

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/check-coverage-threshold/action.yml`](../.github/actions/check-coverage-threshold/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `collect-coverage`

Aggregate coverage from multiple sources and formats

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/collect-coverage/action.yml`](../.github/actions/collect-coverage/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`coverage-lcov.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/coverage-lcov.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `create-github-release`

Create a GitHub release with changelog and optional assets

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/create-github-release/action.yml`](../.github/actions/create-github-release/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `contents: write`
- **Runners:** —
- **Package managers:** —

#### `create-release-tag`

Create an annotated git tag for release

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/create-release-tag/action.yml`](../.github/actions/create-release-tag/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: write`
- **Runners:** —
- **Package managers:** —

#### `create-signed-commit`

Create a GitHub-signed commit from working-tree files via the GraphQL createCommitOnBranch mutation

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/create-signed-commit/action.yml`](../.github/actions/create-signed-commit/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `deploy-pages`

Prepare and upload content for GitHub Pages deployment

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/deploy-pages/action.yml`](../.github/actions/deploy-pages/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support)); needs `actions/upload-pages-artifact` v3 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-pages-artifact/blob/184611a949513b20f61dfa428290541c8711cfdf/action.yml))
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `actions: write`, `contents: read`
- **Runners:** —
- **Package managers:** —

#### `detect-changes`

Map changed paths to named filters so conditional jobs always run and early-exit green when their paths didn't change (required-check-safe replacement for on.&lt;event&gt;.paths)

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/detect-changes/action.yml`](../.github/actions/detect-changes/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`, `pull-requests: read`
- **Runners:** —
- **Package managers:** —

#### `docker-login`

Login to GHCR or Docker Hub based on registry input

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/docker-login/action.yml`](../.github/actions/docker-login/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** not yet
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** —
- **Package managers:** —

#### `egress-audit`

Audit and restrict network egress from workflows

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/egress-audit/action.yml`](../.github/actions/egress-audit/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-changelog`

Generate changelog from conventional commits

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-changelog/action.yml`](../.github/actions/generate-changelog/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-coverage-badge`

Generate coverage badge SVG/JSON for README display

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-coverage-badge/action.yml`](../.github/actions/generate-coverage-badge/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`coverage-lcov.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/coverage-lcov.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-coverage-comment`

Generate coverage test summary markdown from coverage results

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-coverage-comment/action.yml`](../.github/actions/generate-coverage-comment/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-lighthouse-comment`

Generate Lighthouse audit summary markdown from CI results

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-lighthouse-comment/action.yml`](../.github/actions/generate-lighthouse-comment/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-playwright-comment`

Generate Playwright test summary markdown from test results

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-playwright-comment/action.yml`](../.github/actions/generate-playwright-comment/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `generate-sbom`

Generate Software Bill of Materials (SBOM) using Syft

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/generate-sbom/action.yml`](../.github/actions/generate-sbom/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `install-playwright-browsers`

Install Playwright browsers and their Linux system packages through any launcher (pipenv run playwright, uv run playwright, npx playwright)

> [!WARNING]
> **Preview.** No external-fixture run yet; exercised in this repository by the playwright-python-self-test workflow on ubuntu-24.04 and ubuntu-26.04 (#1800)

- **Path:** [`.github/actions/install-playwright-browsers/action.yml`](../.github/actions/install-playwright-browsers/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** `ubuntu-24.04`, `ubuntu-26.04`
- **Package managers:** —

**Prerequisites:**

- Check out the caller repository first; the action resolves lgtm-ci scripts from its own path (#1075)
- Install Playwright first (the `playwright` PyPI package or `@playwright/test`) and pass the command that runs its CLI as `launcher`; the action installs no project dependency
- Python 3.10 or newer on PATH for the browser cache and the system package step

**Limitations:**

- Runs without its own harden-runner step; egress policy is the calling job's responsibility
- The launcher is split on spaces with no shell: no quoting, variables or globs (#1800)
- macOS, Windows and GHES runners are untested

#### `merge-playwright-reports`

Merge multiple Playwright reports from sharded or matrix test runs

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/merge-playwright-reports/action.yml`](../.github/actions/merge-playwright-reports/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`e2e-matrix.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/e2e-matrix.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `notify-discord`

Send a Discord notification via webhook

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/notify-discord/action.yml`](../.github/actions/notify-discord/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `notify-slack`

Send a Slack notification via incoming webhook

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/notify-slack/action.yml`](../.github/actions/notify-slack/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `post-pr-comment`

Post or update a comment on a pull request with marker-based identification

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/post-pr-comment/action.yml`](../.github/actions/post-pr-comment/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** left out, because it works only in a pull request. reusable-semantic-pr-title runs it in the pull requests of lgtm-ci.
- **Permissions:** `contents: read`, `pull-requests: write`
- **Runners:** —
- **Package managers:** —

#### `prepare-pypi-upload`

Download a workflow artifact, optionally validate with twine, and expose dist metadata for a caller-level pypa/gh-action-pypi-publish step

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/prepare-pypi-upload/action.yml`](../.github/actions/prepare-pypi-upload/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support)); needs artifact attestations in steps that a run can skip or that may fail ([source](https://github.com/actions/attest#readme))
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`, `id-token: write`
- **Runners:** —
- **Package managers:** —

**Limitations:**

- Copies `.github/actions`, `scripts` and `schemas` of its own repository into `.lgtm-ci-tooling` in the workspace and replaces any directory already at that path as a whole; a warning is logged when the action did not stage it (#1451)
- `tooling-ref` is ignored: the tooling is always that of the `uses:` pin, and a differing value is reported as a warning (#1451)
- Use from a fork or mirror and on GitHub Enterprise Server is covered by tests of the runner's `_actions` layout only; no live run from either yet (#1451)
- An empty `signer-workflow` (the default) requires attestations signed by `lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml`; a fork, a copy under another namespace or a caller attesting in its own workflow sets `signer-workflow`. Default verification is proven by local simulation only, not by a live consumer run (#1226)

#### `publish-gem`

Build and publish Ruby gem to RubyGems using OIDC trusted publishing

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/publish-gem/action.yml`](../.github/actions/publish-gem/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** left out, because it publishes to a public place. Only our own tests cover it, with a stand-in for RubyGems.
- **Permissions:** `contents: read`, `id-token: write`
- **Runners:** —
- **Package managers:** `bundler`

#### `publish-test-results`

Publish test results and coverage to GitHub Pages

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/publish-test-results/action.yml`](../.github/actions/publish-test-results/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-pages-artifact` v3 and later ([source](https://github.com/actions/upload-pages-artifact/blob/184611a949513b20f61dfa428290541c8711cfdf/action.yml)); needs `actions/deploy-pages` v4 and later ([source](https://github.com/actions/deploy-pages/blob/368f82528645a54fb793d4d04e342629a3f51346/src/internal/api-client.js))
- **Outside test:** left out, because it publishes to a public place. Only our own tests cover it.
- **Permissions:** `actions: write`, `contents: read`, `id-token: write`, `pages: write`
- **Runners:** —
- **Package managers:** —

#### `pytest-results`

Turn a pytest JSON report (pytest-json-report) that the caller's job wrote into a test record (results.v2), show its report on the page of the run and expose its counts

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/pytest-results/action.yml`](../.github/actions/pytest-results/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

**Prerequisites:**

- pytest has already run in the job and written a pytest-json-report file (`--json-report --json-report-file=<path>`), with any installer (pipenv, poetry, pip, uv); the action sets up no Python, installs nothing and runs no test (#1834)
- `bash` and `jq` on the runner; a `junit` or Cobertura XML `coverage` input is read with the runner's `python3`

**Limitations:**

- Fails on a missing or unusable report, JUnit or coverage file, naming the file: the report must be one pytest-json-report document whose summary `total` is the sum of its outcome counts, the JUnit file must read whole, and coverage must be coverage.py JSON, Cobertura XML or LCOV that reads whole. A valid report of a failing run still yields a document with status `failed` (#1834)
- Without an `exit-code` input the report's own `exitcode` is recorded (except 0, and 5 for a run of no tests), so a collection error is published as `failed`, never `no-tests` or `passed`; a failed collector with no failing exit code fails the action, and so does `exit-code: 0` with a failed collector
- Uploads nothing: upload `results-json` yourself and pass the artifact to `reusable-publish-test-summary.yml` with `results-artifact-pattern`
- Writes `results/pytest/<matrix-value or default>/results.v2.json` under the workspace; two calls in one job need distinct `matrix-value`s
- Copies `.github/actions`, `scripts` and `schemas` of its own repository into `.lgtm-ci-tooling` in the workspace and replaces any directory already at that path as a whole; a warning is logged when the action did not stage it (#1451)
- pytest only; other test runners are out of scope

#### `run-quality`

Run lintro via full ghcr.io/lgtm-hq/py-lintro image (all bundled tools)

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/run-quality/action.yml`](../.github/actions/run-quality/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** —
- **Package managers:** —

#### `run-tests`

Generic test runner that delegates to language-specific runners

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/run-tests/action.yml`](../.github/actions/run-tests/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `scan-vulnerabilities`

Scan for vulnerabilities using Grype

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/scan-vulnerabilities/action.yml`](../.github/actions/scan-vulnerabilities/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `secure-checkout`

Checkout repository with security-hardened defaults

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/secure-checkout/action.yml`](../.github/actions/secure-checkout/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `setup-env`

Configure common CI environment variables and PATH

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/setup-env/action.yml`](../.github/actions/setup-env/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `setup-node`

Setup Node.js with bun, npm or pnpm and dependency caching

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/setup-node/action.yml`](../.github/actions/setup-node/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** `bun`, `npm`, `pnpm`

#### `setup-python`

Setup Python with uv, Pipenv or Poetry and dependency caching

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/setup-python/action.yml`](../.github/actions/setup-python/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** `uv`, `pipenv`, `poetry`

#### `setup-ruby`

Setup Ruby with bundler and gem caching

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/setup-ruby/action.yml`](../.github/actions/setup-ruby/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** `bundler`

#### `setup-rust`

Setup Rust toolchain with cargo caching

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/setup-rust/action.yml`](../.github/actions/setup-rust/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`rust.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/rust.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** `cargo`

#### `sign-artifact`

Sign release artifacts with Sigstore/Cosign keyless signing

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/sign-artifact/action.yml`](../.github/actions/sign-artifact/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later in steps that a run can skip or that may fail ([source](https://github.com/actions/upload-artifact#ghes-support))
- **Outside test:** left out, because each run leaves an entry in a public log that nobody can delete. Only our own tests cover it; docker-publish.yml signs an image with Cosign without it.
- **Permissions:** `contents: read`, `id-token: write`
- **Runners:** —
- **Package managers:** —

#### `trigger-homebrew-update`

Dispatch an update-formula event to lgtm-hq/homebrew-tap (or another tap repository) after a release publishes to PyPI and GitHub Releases

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/trigger-homebrew-update/action.yml`](../.github/actions/trigger-homebrew-update/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`recover.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/recover.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `upload-test-record`

Upload the test record (results.v2) that the job wrote into lgtm-ci-record in the runner's temporary folder

> [!WARNING]
> **Preview.** For the test workflows of this repository

- **Path:** [`.github/actions/upload-test-record/action.yml`](../.github/actions/upload-test-record/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs `actions/upload-artifact` and `actions/download-artifact` v4 and later ([source](https://github.com/actions/upload-artifact#ghes-support))
- **Outside test:** [`python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/python.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `validate-action-pinning`

Ensure GitHub Actions references use SHA pins with Renovate version comments

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/validate-action-pinning/action.yml`](../.github/actions/validate-action-pinning/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`tooling-app.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/tooling-app.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `validate-package`

Validate package before publishing to PyPI, npm, or RubyGems

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/validate-package/action.yml`](../.github/actions/validate-package/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `verify-attestation`

Verify build attestations using gh attestation verify

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/verify-attestation/action.yml`](../.github/actions/verify-attestation/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `no`
- **On Enterprise Server:** needs artifact attestations ([source](https://github.com/actions/attest#readme))
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `attestations: read`, `contents: read`
- **Runners:** —
- **Package managers:** —

#### `verify-signature`

Verify Sigstore/Cosign signatures on artifacts

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/verify-signature/action.yml`](../.github/actions/verify-signature/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `wait-for-package`

Wait for a package to be available on a registry

> [!WARNING]
> **Preview.** No external-fixture run yet

- **Path:** [`.github/actions/wait-for-package/action.yml`](../.github/actions/wait-for-package/action.yml)
- **Tier:** preview
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`actions-tests.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/actions-tests.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

### Composite actions: internal

#### `checkout-and-harden`

Shared reusable-workflow preamble: sparse-checkout lgtm-ci tooling into .lgtm-ci-tooling

> [!NOTE]
> **Internal.** Preamble of every reusable; not an egress boundary and not for direct use

- **Path:** [`.github/actions/checkout-and-harden/action.yml`](../.github/actions/checkout-and-harden/action.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`python.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/python.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

#### `docker-auth`

Validate the target registry and log in to GHCR or a secondary registry (Docker Hub)

> [!NOTE]
> **Internal.** Registry login step shared by the Docker reusables

- **Path:** [`.github/actions/docker-auth/action.yml`](../.github/actions/docker-auth/action.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`docker-publish.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/docker-publish.yml)
- **Permissions:** `contents: read`, `packages: read`
- **Runners:** —
- **Package managers:** —

#### `validate-runner-policy`

Enforce tiered egress policy before harden-runner; audit needs the LGTM_CI_EGRESS_POLICY opt-out

> [!NOTE]
> **Internal.** Runner/egress tier gate used by the Rust release reusables

- **Path:** [`.github/actions/validate-runner-policy/action.yml`](../.github/actions/validate-runner-policy/action.yml)
- **Tier:** internal
- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, Enterprise Server `untested`
- **Outside test:** [`rust-release-build.yml`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture/blob/main/.github/workflows/rust-release-build.yml)
- **Permissions:** `contents: read`
- **Runners:** —
- **Package managers:** —

## Deprecations

Every deprecated input, output and entry point. Each keeps working as a
shim that warns when used, and is removed only once no
[known consumer](governance.md#known-consumers) still uses it, or an
exception naming the approving issue is recorded
([removal gate](governance.md#removal-gate)).

### Deprecation `build-artifact-node-version-matrix`

- **Retires:** input `node-version-matrix`
- **Deprecated since:** v0.61.0 (#760)
- **Replacement:** Pass `matrix` (a JSON array of objects) instead; `node-version` covers a single version
- **Entries (1):** [`reusable-build-artifact`](#reusable-build-artifact)

### Deprecation `callee-concurrency-scope`

- **Retires:** input `concurrency-scope`
- **Deprecated since:** v0.125.0 (#1352)
- **Replacement:** None: delete the input and set concurrency on the caller (AI review: the per-PR block in docs/reusable-workflows.md; Rust: docs/workflows/testing.md)
- **Entries (2):** [`reusable-ai-review`](#reusable-ai-review), [`reusable-build-rust-binaries`](#reusable-build-rust-binaries)

### Deprecation `coverage-pages-url`

- **Retires:** output `pages-url`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Read the `pages-url` output of `reusable-publish-test-results-pages`
- **Entries (1):** [`reusable-coverage`](#reusable-coverage)

### Deprecation `coverage-publish-pages`

- **Retires:** input `publish-pages`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Call `reusable-publish-test-results-pages` from its own caller job
- **Entries (1):** [`reusable-coverage`](#reusable-coverage)

### Deprecation `e2e-matrix-pages-target-dir`

- **Retires:** input `pages-target-dir`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Pass it as `pages-target-dir` to `reusable-publish-test-results-pages`
- **Entries (1):** [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix)

### Deprecation `e2e-matrix-publish-allowed-endpoints`

- **Retires:** input `publish-allowed-endpoints`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Pass `allowed-endpoints` to `reusable-publish-test-results-pages`
- **Entries (1):** [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix)

### Deprecation `e2e-matrix-publish-egress-preset`

- **Retires:** input `publish-egress-preset`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Pass `egress-preset` to `reusable-publish-test-results-pages`
- **Entries (1):** [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix)

### Deprecation `e2e-matrix-publish-results`

- **Retires:** input `publish-results`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Call `reusable-publish-test-results-pages` from its own caller job
- **Entries (1):** [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix)

### Deprecation `e2e-matrix-report-url`

- **Retires:** output `report-url`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Read the `pages-url` output of `reusable-publish-test-results-pages`
- **Entries (1):** [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix)

### Deprecation `sbom-upload-release-assets`

- **Retires:** input `upload-release-assets`
- **Deprecated since:** v0.62.0 (#770)
- **Replacement:** Call `reusable-sbom-release-upload` from its own caller job
- **Entries (1):** [`reusable-sbom`](#reusable-sbom)

### Deprecation `site-with-reports-deploy-job-name`

- **Retires:** input `deploy-job-name`
- **Deprecated since:** v0.136.0 (#2203)
- **Replacement:** Remove it; the check is called `Publish / Deploy to GitHub Pages`
- **Entries (1):** [`reusable-deploy-site-with-reports`](#reusable-deploy-site-with-reports)

### Deprecation `tooling-ref`

- **Retires:** input `tooling-ref`
- **Deprecated since:** v0.75.3 (#995)
- **Replacement:** Delete the input; the tooling checkout follows the workflow pin (`job.workflow_sha`), and a diverging value now fails unless `tooling-ref-allow-divergence` is true (#1368)
- **Entries (65):** [`reusable-ai-review`](#reusable-ai-review), [`reusable-all-checks-gate`](#reusable-all-checks-gate), [`reusable-all-checks-gate-rerun`](#reusable-all-checks-gate-rerun), [`reusable-auto-rerun-on-infra-failure`](#reusable-auto-rerun-on-infra-failure), [`reusable-build-artifact`](#reusable-build-artifact), [`reusable-build-python-dist`](#reusable-build-python-dist), [`reusable-build-rust-binaries`](#reusable-build-rust-binaries), [`reusable-codeql`](#reusable-codeql), [`reusable-coverage`](#reusable-coverage), [`reusable-deploy-pages`](#reusable-deploy-pages), [`reusable-deploy-site-with-reports`](#reusable-deploy-site-with-reports), [`reusable-docker`](#reusable-docker), [`reusable-docker-build`](#reusable-docker-build), [`reusable-docker-multiplatform`](#reusable-docker-multiplatform), [`reusable-docker-multiplatform-publish`](#reusable-docker-multiplatform-publish), [`reusable-docker-multiplatform-validate`](#reusable-docker-multiplatform-validate), [`reusable-docker-smoke-test`](#reusable-docker-smoke-test), [`reusable-ghcr-cleanup`](#reusable-ghcr-cleanup), [`reusable-github-release`](#reusable-github-release), [`reusable-link-check`](#reusable-link-check), [`reusable-main-failure-notifier`](#reusable-main-failure-notifier), [`reusable-pending-approval-reporter`](#reusable-pending-approval-reporter), [`reusable-pr-auto-assign`](#reusable-pr-auto-assign), [`reusable-prune-build-staging-tags`](#reusable-prune-build-staging-tags), [`reusable-publish-artifact-preview`](#reusable-publish-artifact-preview), [`reusable-publish-artifact-report`](#reusable-publish-artifact-report), [`reusable-publish-file-breakdown`](#reusable-publish-file-breakdown), [`reusable-publish-gem`](#reusable-publish-gem), [`reusable-publish-npm-set`](#reusable-publish-npm-set), [`reusable-publish-quality-summary`](#reusable-publish-quality-summary), [`reusable-publish-rust-release`](#reusable-publish-rust-release), [`reusable-publish-security-audit-comment`](#reusable-publish-security-audit-comment), [`reusable-publish-site-comment`](#reusable-publish-site-comment), [`reusable-publish-test-results-pages`](#reusable-publish-test-results-pages), [`reusable-publish-test-summary`](#reusable-publish-test-summary), [`reusable-quality-lint`](#reusable-quality-lint), [`reusable-registry-health-check`](#reusable-registry-health-check), [`reusable-release-auto-tag`](#reusable-release-auto-tag), [`reusable-release-channel-check`](#reusable-release-channel-check), [`reusable-release-failure-notifier`](#reusable-release-failure-notifier), [`reusable-release-version-pr`](#reusable-release-version-pr), [`reusable-required-check`](#reusable-required-check), [`reusable-rust-build`](#reusable-rust-build), [`reusable-rust-test`](#reusable-rust-test), [`reusable-rust-test-run`](#reusable-rust-test-run), [`reusable-sbom`](#reusable-sbom), [`reusable-sbom-release-upload`](#reusable-sbom-release-upload), [`reusable-security-audit`](#reusable-security-audit), [`reusable-site-quality`](#reusable-site-quality), [`reusable-test-e2e`](#reusable-test-e2e), [`reusable-test-e2e-matrix`](#reusable-test-e2e-matrix), [`reusable-test-e2e-playwright`](#reusable-test-e2e-playwright), [`reusable-test-node`](#reusable-test-node), [`reusable-test-node-custom`](#reusable-test-node-custom), [`reusable-test-node-publish`](#reusable-test-node-publish), [`reusable-test-node-run`](#reusable-test-node-run), [`reusable-test-python`](#reusable-test-python), [`reusable-test-python-publish`](#reusable-test-python-publish), [`reusable-test-rust-build`](#reusable-test-rust-build), [`reusable-test-shell`](#reusable-test-shell), [`reusable-test-shell-run`](#reusable-test-shell-run), [`reusable-trivyignore-check`](#reusable-trivyignore-check), [`reusable-validate`](#reusable-validate), [`reusable-validate-action-pinning`](#reusable-validate-action-pinning), [`reusable-vuln-suppression-check`](#reusable-vuln-suppression-check)
