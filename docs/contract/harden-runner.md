# Harden-runner distribution

<!-- Begin guidance -->

Egress **enforcement** requires a **direct** remote
`step-security/harden-runner@<pinned SHA>` workflow step. GitHub skips `pre`/`post`
hooks for workspace-local actions and for actions nested inside composites, and
step-security installs its monitoring agent only in `pre` (v2.20.0).

`allowed-endpoints` is composed from workflow **inputs** and the workflow's
literal preset map (`env.LGTM_CI_EGRESS_PRESETS`) — never `steps.*.outputs`,
which are empty when `pre` runs. See [Egress allowlists](egress-allowlists.md#egress-allowlists)
for the expression and the generator. No lgtm-ci composite takes part in
enforcement; hardening is always the remote step-security action.

Do **not** use `lgtm-hq/lgtm-ci/.github/actions/...@\${{ }}` in `steps[*].uses` —
GitHub does not allow expressions in action `@ref` segments
([runner#895](https://github.com/actions/runner/issues/895)).

Only the generated [Enterprise Server stop](../governance.md#platforms), exactly
as `server_stop.py` writes it, may come before harden-runner in a job;
`validate-harden-runner-action-ref.sh` refuses any other step there.
harden-runner's `pre` hook has installed the agent before either runs.

Most reusable workflows call step-security directly as the first step, then use
the shared `checkout-and-harden` composite (#379) to check out tooling:

```yaml
- name: Checkout repository
  uses: actions/checkout@<pin> # v7.0.0
  with:
    persist-credentials: false

- name: Checkout lgtm-ci tooling
  uses: actions/checkout@<pin> # v7.0.0
  with:
    # job.workflow_* identify the repository and commit of the workflow file
    # that defines this job — the reusable itself, not the caller (#995).
    # The final 'tooling-ref-required' fallback makes checkout fail loudly on
    # GHES (no job context) when the caller omits tooling-ref, instead of
    # fetching the tooling default branch.
    repository: ${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}
    path: .lgtm-ci-tooling
    # The bootstrap of checkout-and-harden always follows the workflow's own
    # commit (#1368) so the composite and its divergence guard are never an
    # older copy; tooling-ref steers only the scripts tree inside the composite.
    ref: ${{ job.workflow_sha || inputs.tooling-ref || 'tooling-ref-required' }}
    sparse-checkout: |
      .github/actions/checkout-and-harden
    sparse-checkout-cone-mode: true
    persist-credentials: false

- name: Harden runner
  uses: step-security/harden-runner@<sha> # Use the workflow contract pin
  with:
    egress-policy: ${{ inputs.egress-policy }}
    # Composed from inputs and the literal map in env only: harden-runner's
    # pre hook runs before any step, so nothing computed later can reach it.
    allowed-endpoints: >-
      ${{ (inputs.allowed-endpoints-mode != 'append' && inputs.allowed-endpoints != '')
      && inputs.allowed-endpoints
      || format('{0} {1}',
      fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'github-tooling'],
      inputs.allowed-endpoints) }}

- name: Checkout and harden
  id: egress
  uses: ./.lgtm-ci-tooling/.github/actions/checkout-and-harden
  with:
    # The composite never infers its source; pass the resolved ref, the
    # repository (with the GHES fallback) and the raw override for the warning.
    tooling-ref: ${{ inputs.tooling-ref != '' && inputs.tooling-ref || job.workflow_sha }}
    tooling-repository: ${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}
    tooling-ref-override: ${{ inputs.tooling-ref }}
    tooling-ref-allow-divergence: ${{ inputs.tooling-ref-allow-divergence }}
    workflow-sha: ${{ job.workflow_sha }}
    sparse-checkout-extra: |
      scripts/ci/
```

Workflows that cannot use the composite (the release workflows
`reusable-release-auto-tag`, `reusable-release-version-pr`; the tiered Rust
workflows
`reusable-build-rust-binaries`, `reusable-publish-rust-release`; the
bootstrap/fallback flow in `reusable-validate-lintro-version`) use the same
harden-runner block — the allowlist never depends on the tooling checkout.

Pin the reusable workflow `uses:` line to a commit SHA in production. Reusables
locate their own tooling through `job.workflow_repository` / `job.workflow_sha`,
so `tooling-ref` is no longer needed; passing it emits a deprecation warning, and
a value that resolves to a commit other than `job.workflow_sha` fails the job
unless `tooling-ref-allow-divergence: true` is set (see the divergence guard
below). Never derive the tooling
ref from the `github` context: inside a called workflow it belongs to the caller
(#995). The `job.workflow_*` properties are GitHub.com only; on GHES the
repository falls back to `lgtm-hq/lgtm-ci` and callers must pass `tooling-ref`
explicitly.

**Divergence guard (#1368).** When `tooling-ref` is set, the checked-out tooling
`HEAD` must equal `job.workflow_sha`; otherwise the job fails before any tooling
script runs, with an `::error::` naming both SHAs, the deprecation (#995) and
the fix (remove `tooling-ref`). `checkout-and-harden` runs
`.github/actions/checkout-and-harden/check-tooling-ref-divergence.sh` for this, fed by its
`tooling-ref-override`, `workflow-sha` and `tooling-ref-allow-divergence`
inputs; reusables that check tooling out inline run the same logic in a step
after every inline tooling checkout. That inline step is workflow-owned: its
body is a copy of the script's marked body, generated and drift-checked by
`scripts/ci/bootstrap/sync_inline_blocks.py` (#1450), so the override tree it
judges never supplies its own verdict. The composite path stages the script
from the workflow's own commit before the override checkout, for the same
reason. Every reusable that exposes `tooling-ref` also exposes
`tooling-ref-allow-divergence` (boolean, default `false`), a GHES/mirror escape
hatch only: `true` downgrades the failure to a `::warning::`. The bootstrap
checkout that fetches the composite resolves `ref:` as
`job.workflow_sha || inputs.tooling-ref || 'tooling-ref-required'`, so the
composite and the guard always come from the workflow's own commit even when
`tooling-ref` is stale. An empty
`tooling-ref` skips the guard, as does an empty `job.workflow_sha` (GHES).
`reusable-release-recover*` (an explicit, deliberately different pin) and the
bootstrap-fallback flow in `reusable-validate-lintro-version` are exempt.

**Minimum `tooling-ref` for `reusable-release-version-pr.yml` (#1622).** Its
`version-pr` job runs `scripts/ci/release/stash-tooling-checkout.sh` from the
tooling tree before PR creation. A tooling ref older than the release that
added that script lacks it, so a caller that pins an older `tooling-ref`
(with `tooling-ref-allow-divergence: true`, or on GHES where `tooling-ref` is
required) fails before the PR is created, at the step "Refuse a tooling-ref
without the tooling stash script". Pin a `tooling-ref` at or after the
release that ships the reusable you call.

The mandatory Docker readiness helper is a separate checkout of the workflow's
own immutable revision. Its identity guard, checkout and barrier run only on
GitHub-hosted Linux and fail closed if that identity is missing. All three skip
on self-hosted/GHES and non-Linux runners, so this scoped checkout needs no GHES
fallback. Ordinary tooling checkouts still require the fallback above.

Callers may still pin **other** lgtm-ci composites with
`lgtm-hq/lgtm-ci/.github/actions/foo@<static-sha>` from their own workflow files;
that pattern does not apply inside reusable workflow steps that need dynamic refs.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-rust-binaries`](../reference/reusable-build-rust-binaries.md)
- [`reusable-publish-rust-release`](../reference/reusable-publish-rust-release.md)
- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-recover`](../reference/reusable-release-recover.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-validate-lintro-version`](../reference/reusable-validate-lintro-version.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
