# Calling a reusable workflow

<!-- Begin guidance -->

Use reusable workflows from consumer repositories with a thin caller job.

**Tag/release and non-PR pipelines** should call lint/test/coverage reusables
directly with the permissions each declares. For example, the quality job
needs `packages: read` to pull the lint image.

**Grant what the workflow declares, not what your inputs use.** GitHub validates
a reusable workflow's permission requests **statically**, before any job `if:` is
evaluated, so the caller job must grant at least the union of every scope
declared across the called workflow's jobs — including jobs your inputs disable.
A caller that grants less does not get a step failure: the run dies at
`startup_failure` with nothing executed. Copy the permission block from the
example for the workflow you call instead of trimming it to the scopes the
feature you enabled appears to need. Where a scope looks broader than a
snippet's inputs warrant, that is the static check talking, and the fix belongs
in the workflow (see #730 for that pattern), not in the caller.

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
```

Pull-request pipelines with PR summaries and reports call both reusables directly:

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read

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
```

Production callers should pin the workflow ref to a commit SHA and omit
`tooling-ref`: the tooling checkout follows the workflow pin on its own (#995).

A `tooling-ref` that checks out a commit other than the workflow's own
(`job.workflow_sha`) now fails the job before any tooling script runs (#1368),
because the new workflow YAML would run against old scripts (an external
consumer hit exit 127 from a stale `tooling-ref` this way). The error names both
SHAs; the fix is to remove `tooling-ref`. On GHES `job.workflow_sha` is empty,
so the guard has nothing to compare against and does not run. Mirror callers on
GitHub.com that must diverge can set `tooling-ref-allow-divergence: true`
(default `false`) to downgrade the failure to a warning. It is an escape hatch,
not a way to test unreleased branches: use a `uses:` ref for that.

## Scopes a caller cannot avoid granting

Sometimes a snippet asks for a scope that the inputs it shows plainly do not use.
That is either a bug in the workflow (a scope declared but never exercised —
the #730 case, fixed by deleting the declaration) or a scope a conditional job
really does need, in which case the static check forces it on everyone.

The audit in #737 classified the broad grants on `reusable-sbom.yml`,
`reusable-coverage.yml` and `reusable-test-e2e-matrix.yml`. **All of them were
real**, so none could be deleted. #770 removed them from those callers the only
way a genuinely-needed scope can be removed: by moving the job that needs it
into its own reusable workflow, which a caller invokes only when it publishes.

<!-- markdownlint-disable MD013 -- citation column exceeds default line length -->

| Scope             | Now declared by                           | Why it is real                                                                                                                                                                                     |
| ----------------- | ----------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `contents: write` | `reusable-sbom-release-upload.yml`        | `gh release upload` with `GITHUB_TOKEN` (`scripts/ci/actions/upload-sbom-release-assets.sh`); the step sets `GH_REPO` because the job has no caller checkout for `gh` to read a remote from (#935) |
| `pages: write`    | `reusable-publish-test-results-pages.yml` | `actions/deploy-pages` posts `/repos/{owner}/{repo}/pages/deployments` with `GITHUB_TOKEN`                                                                                                         |
| `id-token: write` | `reusable-publish-test-results-pages.yml` | `actions/deploy-pages` calls `core.getIDToken()` and sends it as the deployment's `oidc_token`                                                                                                     |
| `actions: write`  | `reusable-publish-test-results-pages.yml` | `gh api --method DELETE /repos/{}/actions/artifacts/{id}` clears stale same-run Pages artifacts on rerun (`scripts/ci/actions/delete-run-pages-artifacts.sh:45-46`, #415)                          |

<!-- markdownlint-enable MD013 -->

The `actions: write` row is worth contrasting with #730. There the scope was
requested for an `actions/upload-artifact/merge` step in
`reusable-test-python.yml`, which authenticates with the per-run
`ACTIONS_RUNTIME_TOKEN` rather than `GITHUB_TOKEN`, so `permissions:` never
gated it and the declaration was pure over-grant. (That step has since been
deleted outright — it was unreachable under every valid input combination, #756.)
Here the same scope name covers a genuine `GITHUB_TOKEN` REST call that
hard-fails without it. The scope string alone proves nothing — the credential
the code path uses decides it.

Scopes still forced on every caller of a producer workflow are the ones its
_unconditional_ jobs need: `reusable-sbom.yml` requires `security-events: write`,
`id-token: write` and `attestations: write` (all declared by its `sbom` job), and
`reusable-coverage.yml` requires `actions: read` and `pull-requests: write` (declared
by `publish-test-summary`). For the complete union a given workflow requires, use
the [caller examples](../reusable-workflows.md). Their permissions are checked by
`tests/bats/integration/test_reusable_permission_unions.bats`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-publish-quality-summary`](../reference/reusable-publish-quality-summary.md)
- [`reusable-publish-test-results-pages`](../reference/reusable-publish-test-results-pages.md)
- [`reusable-quality-lint`](../reference/reusable-quality-lint.md)
- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)

[Back to Reusable Workflows](../reusable-workflows.md)
