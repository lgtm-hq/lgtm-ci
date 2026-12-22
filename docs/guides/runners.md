# Runner pinning

<!-- Begin guidance -->

Runner-pinnable reusables default `runner-image` to `""`: an explicit input
wins, then the caller's `vars.LGTM_CI_RUNNER`, then `ubuntu-26.04`. Leave it
empty so the org switch applies. Pin only when a job needs a specific runner;
see [Runner selection](../contract/runners.md#runner-selection). This example
follows the org switch:

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
```

Multi-arch Docker builds use `runner-map` instead — see
[Docker workflow inputs](docker.md#docker-workflow-inputs). The generic
control-plane workflows (semantic PR title, labeler and dependency review)
accept the same empty `runner-image` override and org switch. CodeQL,
Scorecard and the gem publish workflow do not expose `runner-image`;
`reusable-publish-npm-set.yml` does, GitHub-hosted labels only, since npm
provenance needs a hosted runner; see
[workflow-contract.md](../contract/runners.md#runner-pinning).

## Switch a private repository to Blacksmith

A repository variable overrides the org variable, so one repository can move
to Blacksmith on its own:

1. Check that the Blacksmith GitHub App is installed for the repository and
   that the repository is private or internal. Blacksmith runners report
   `RUNNER_ENVIRONMENT=self-hosted`, and `Verify harden-runner agent` fails
   a public repository on a self-hosted runner (#1552).
2. Set the variable:

   ```bash
   gh variable set LGTM_CI_RUNNER --repo <owner>/<repo> \
     --body blacksmith-2vcpu-ubuntu-2604
   ```

3. Leave `runner-image` empty for jobs that should move to Blacksmith. For
   `reusable-publish-npm-set.yml`, pin `runner-image: ubuntu-26.04`: live npm
   publishing requires a GitHub-hosted runner, even though dry runs pass on
   Blacksmith. An explicit `runner-image` still wins, and a workflow without
   the input keeps its own runner.
4. Run any caller and open a job. `Set up runner` prints a
   `View this job: https://app.blacksmith.sh/...` line and the runner name
   starts with `blacksmith-`. The label `blacksmith-2vcpu-ubuntu-2604` gave
   Ubuntu 26.04 with 2 vCPUs, systemd and `python3` in the 2026-12-22
   private canary (#1994).

What changes on Blacksmith:

- **Egress is not enforced.** harden-runner logs `TLS_NOT_ENABLED` and
  `Bravo agent installation skipped`; `Verify harden-runner agent` warns
  `harden-runner egress enforcement not verified` and the job goes on. There
  is no blocked-endpoint report. The owner accepted this gap for private
  repositories (#1233); StepSecurity's free tier does not block on a private
  repository on GitHub-hosted runners either.
- **The runner gets every job's credentials**, including release, signing,
  attestation and OIDC jobs. See
  [Runner selection](../contract/runners.md#runner-selection).
- **Minutes.** Blacksmith bills these jobs; they do not use the repository's
  GitHub-hosted minutes.

To switch back, delete the variable. The repository then follows the org
variable, if it can see one, and otherwise `ubuntu-26.04`:

```bash
gh variable delete LGTM_CI_RUNNER --repo <owner>/<repo>
```

## macOS runner images

`runner-image` moves every job that follows it, coordinator jobs included,
so a macOS label runs the aggregate job on macOS too. The hosted macOS
images run `bash` 3.2 and ship no coreutils `timeout`. What is known on them
(#1729):

### Known to work on macOS

- `reusable-test-python.yml` test legs and aggregate job: passed on a hosted
  `macos-26` image, two Python versions, at the commit that added the bound
  described in
  [Matrix aggregation waits for the artifact listing](matrix-aggregation.md#matrix-aggregation-waits-for-the-artifact-listing-803)
  (#1729). The aggregate job needed coreutils `timeout` before that and failed
  there. Not covered by that run: the test-summary publisher, which is listed
  under the known failures below.

### Fixed, not yet proven on a macOS runner

- The aggregate jobs of `reusable-test-node.yml` and `reusable-rust-test.yml`
  (and their `-run` variants) run the same two scripts and no longer need
  coreutils `timeout`.

A hosted image that ships a `timeout` binary (newer macOS releases have a BSD
one in `/usr/bin`) uses it instead of the perl watchdog; it takes the same
arguments and gives the same exit statuses.

### Known to fail on macOS

These reach bash 4 features or coreutils `timeout` on their path:

- `reusable-auto-rerun-on-infra-failure.yml`: its script needs coreutils
  `timeout` and bash 4.1 or newer.
- `reusable-test-shell.yml` (and `-run`) with coverage, including the
  aggregate job, which only runs with coverage and more than one shard: the
  kcov run needs coreutils `timeout` and Linux.
- `reusable-test-python.yml` with private git dependencies
  (`configure-git-deps-auth.sh` lowercases with `${var,,}`).
- `reusable-build-python-dist.yml` checksum generation (`mapfile`).
- `reusable-pr-auto-assign.yml`, and the reviewer assignment step of
  `reusable-release-version-pr.yml` (`mapfile`).
- `reusable-publish-file-breakdown.yml` (`mapfile`),
  `reusable-publish-quality-summary.yml` (`${var,,}`),
  `reusable-publish-test-summary.yml` (`mapfile`, `${var,,}`), and the
  comment-history path of the comment publishers (`mapfile`, associative
  arrays).
- `reusable-sbom.yml` release assets and `reusable-sbom-release-upload.yml`
  (`mapfile`).
- `reusable-link-check.yml` report (`mapfile`).
- `reusable-vuln-suppression-check.yml` (associative arrays).
- `reusable-semantic-pr-title.yml` failure comment when allowed types are
  configured (`mapfile`).
- The release failure notifiers (`reusable-main-failure-notifier.yml`,
  `reusable-release-failure-notifier.yml` and the failure jobs of
  `reusable-release-auto-tag.yml` and `reusable-release-version-pr.yml`) when
  they file an issue (`local -n`); without `timeout` they also skip the log
  fetch and treat the logs as unavailable.

Every other reusable is untested on macOS (#1074). Harden-runner and egress
enforcement on hosted macOS are covered in
[Runner policy tiers](../contract/runner-policy.md).

**Action-only reusables** (labeler, dependency review, semantic PR title,
CodeQL, Scorecard) do not run the full `scripts/ci/` suite in their analysis
jobs; `tooling-ref` is optional and primarily pins egress composites.
**`reusable-codeql.yml`** is an exception when callers pass `languages` or
`language-build-modes`: its setup job sparse-checkouts
`scripts/ci/actions/generate-codeql-matrix.sh` to build per-language matrix
legs. Each leg still uses `github/codeql-action/*` with the resolved
`build-mode` — not caller repo scripts. To test changes, pin the workflow itself
to the new commit. See
[workflow-contract.md](../contract/action-only.md#action-only-reusables).

Consumers do **not** need to vendor anything for egress — reusables carry
their allowlist presets as a workflow literal and invoke
`step-security/harden-runner` directly (#913). Tooling composites are
sparse-checked-out into `.lgtm-ci-tooling/` and invoked as
`./.lgtm-ci-tooling/.github/actions/...` (resolved from `job.workflow_sha`, or
the `tooling-ref` override, like every tooling step).

See [workflow-contract.md](../workflow-contract.md) for the standard input contract,
permissions by mode, egress allowlists, and Rust examples.

Caller examples live under [examples/](../../examples/) (see [examples/README.md](../../examples/README.md)).

For GitHub Pages (coverage, test reports, and static sites), see
[pages-publishing.md](../pages-publishing.md).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-auto-rerun-on-infra-failure`](../reference/reusable-auto-rerun-on-infra-failure.md)
- [`reusable-build-python-dist`](../reference/reusable-build-python-dist.md)
- [`reusable-codeql`](../reference/reusable-codeql.md)
- [`reusable-link-check`](../reference/reusable-link-check.md)
- [`reusable-main-failure-notifier`](../reference/reusable-main-failure-notifier.md)
- [`reusable-pr-auto-assign`](../reference/reusable-pr-auto-assign.md)
- [`reusable-publish-file-breakdown`](../reference/reusable-publish-file-breakdown.md)
- [`reusable-publish-npm-set`](../reference/reusable-publish-npm-set.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-test-summary`](../reference/reusable-publish-test-summary.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-failure-notifier`](../reference/reusable-release-failure-notifier.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)
- [`reusable-semantic-pr-title`](../reference/reusable-semantic-pr-title.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)
- [`reusable-vuln-suppression-check`](../reference/reusable-vuln-suppression-check.md)

[Back to Reusable Workflows](../reusable-workflows.md)
