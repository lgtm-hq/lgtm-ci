# Deployment and supply-chain workflows

Docker builds, GitHub Pages deployment, SBOM/signing, and registry
maintenance. Full inputs/outputs/examples:
[reusable-workflows.md](../reusable-workflows.md#build-coverage-and-supply-chain).

## Docker

`reusable-docker.yml` builds and pushes multi-platform images with
provenance/SBOM attestations and optional Trivy scanning. Since #381 it is
a thin orchestrator: a `classify` job resolves the strategy and delegates
to `reusable-docker-build.yml` (single-platform / QEMU path) or
`reusable-docker-multiplatform.yml` (runner-map matrix + manifest merge +
signing; since #1081 a facade over the read-only
`reusable-docker-multiplatform-validate.yml` and the internal
`reusable-docker-multiplatform-publish.yml`); `reusable-docker-smoke-test.yml`
validates an already published image by digest. See the
[migration path](../workflow-contract.md#docker-workflow-family-and-migration-path).
Callers only pin the workflow — no vendored `scripts/ci` tree required;
registry logins use the shared `docker-auth` composite resolved from the
lgtm-ci tooling checkout. Supports native per-platform split builds
(`runner-map`) with an optional per-platform smoke-test or
detached-container health check gating the final manifest merge. See
[Docker workflow inputs](../reusable-workflows.md#docker-workflow-inputs)
for caller examples (push, PR validation, health checks).
When scanning, all paths honor the caller's root `.trivyignore` at the
triggering commit. See the [suppression contract](../workflow-contract.md#docker-trivy-suppressions)
for file restrictions and the coordinated audit rollout.

```yaml
jobs:
  docker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-docker.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      contents: read
      packages: write
      id-token: write
      attestations: write
      security-events: write
    with:
      context: "."
      platforms: "linux/amd64,linux/arm64"
      registry: "ghcr.io"
      push: true
      provenance: true
      sbom: true
      scan: true
      smoke-test: "--version"
```

**Inputs:** `context` (default '.'), `file` (default 'Dockerfile'),
`platforms` (default 'linux/amd64,linux/arm64'), `registry` (ghcr.io or
docker.io), `image-name` (default `github.repository`), `version` (semver
tags), `push` (default false), `provenance`/`sbom` (default true; apply only when
`push: true`, and on a push an opt-out is overridden with a warning because a
published image must carry both under the
[release-security policy](../release-security-policy.md)), `scan` (default false), `runner-map` (JSON
platform → runner label; unmapped split platforms use the fixed standard
`ubuntu-26.04`, with QEMU for non-amd64),
`smoke-test` (word-split command run inside each per-platform staging
image) or `smoke-test-script` (caller-owned script with env `IMAGE`,
`PLATFORM`, `REGISTRY`; mutually exclusive), `health-check-cmd` /
`health-check-port` / `health-check-timeout` (detached-container health
gate before publish), `free-disk-space` / `resource-monitor` (opt-in
runner disk reclaim and 30s memory/disk sampler; default false),
`tooling-ref`.

**Outputs:** `tags`, `digest`.

Upgrading across #1241 renames fallback-derived matrix checks: the runner in
`(linux/amd64, ubuntu-24.04, linux-amd64, false)` becomes `ubuntu-26.04`.
Explicit ARM mappings and single-platform behavior are unchanged. Eleven
caller definitions in py-lintro, Rustume, podex and winnow can hit that AMD64
fallback; the prerequisite snapshot found no affected required context.
The operator must repeat the inventory before merge and validate a canary.
See the [rename notice](../workflow-contract.md#docker-runner-fallback-rename-1241)
for exact nesting and rollout exposure.

**Permissions:** `packages: write`, `id-token: write`,
`attestations: write`, `security-events: write` (when `scan` is enabled).
Docker Hub pushes additionally need `DOCKERHUB_USERNAME` /
`DOCKERHUB_TOKEN` secrets. Caller repos that previously vendored
`scripts/ci/actions/build-docker.sh`, `scripts/ci/lib/**`, or
`docker-login`/`docker-metadata` composites can delete those copies — the
workflows resolve all tooling (scripts and the `docker-auth` composite)
from the lgtm-ci checkout.

## GitHub Pages

Two site deployers live here. "Model A" and "Model B" are the names
[pages-publishing.md](../pages-publishing.md) gives to the two ways of
publishing CI reports; that document has the full comparison.

- **Deploy-only** (`reusable-deploy-pages.yml`): the caller builds the site
  and uploads the Pages artifact; this workflow deploys it. It is neither
  model.
- **Model B, bundled site** (`reusable-deploy-site-with-reports.yml`): builds
  a site, bundles HTML report artifacts from other workflow runs via a
  manifest, and hands the result to `reusable-deploy-pages.yml`, which deploys
  once — for monorepos aggregating multiple CI reports.

**Model A, report subtree**, is the `publish-test-results` action and the
publish workflows built on it (`reusable-publish-test-results-pages.yml`,
`reusable-test-python-publish.yml`, `reusable-test-node-publish.yml`); see
[testing.md](testing.md).

All of them use official OIDC Pages actions, and every deployment waits in the
`pages-${{ github.repository }}-${{ github.ref }}` concurrency group.

### reusable-deploy-pages.yml

The caller builds and uploads via `actions/upload-pages-artifact` in a
prior job; this workflow deploys that named artifact.

**Inputs:** `artifact-name` (default 'github-pages'), `environment`
(default 'github-pages'), `runner-image` (default empty: explicit override,
then `LGTM_CI_RUNNER`, then `ubuntu-26.04`), `tooling-ref`, `egress-policy`,
`egress-preset` (default 'github-pages'),
`allowed-endpoints`, `allowed-endpoints-mode`, `timeout-minutes` (default
10).

**Outputs:** `page-url`. Requires `pages: write` and `id-token: write`. The
shared concurrency group above, with `cancel-in-progress: false`, serializes
deploys.

### reusable-deploy-site-with-reports.yml

**Inputs:** `site-root` (default `dist`), `build-command`,
`bundle-manifest` (inline JSON or path in caller repo),
`bundle-after-build` (default `true`), `commit-sha` (default
`github.sha`), `fallback-ref` (optional branch fallback), `strict-bundle`
(default `false`), `node-version` / `package-manager` /
`working-directory` / `frozen-lockfile` (build tooling), plus the standard
contract inputs (`tooling-ref`, `egress-policy`, `allowed-endpoints`,
`runner-image`, `timeout-minutes`, `artifact-name`, `environment`) and
`confirm-public` ([who can read the site](../pages-publishing.md#who-can-read-the-site)).

**Outputs:** `page-url`, `site-facts`. Requires `contents: read`, `pages: write`,
`id-token: write`, and `actions: read`, with which the build job reads the
artifacts of other workflow runs for the bundle. Each attempt of a run uploads a
package with a name of its own, so a re-run has nothing to delete (#2203).

**Triggers:** the build job refuses, before its checkout, any trigger other
than `push`, `workflow_dispatch`, `schedule`, or a `workflow_run` whose
triggering run is from this repository and was started by one of those three
events. On `workflow_run`, `commit-sha` must be empty or the triggering run's
head commit. A refusal fails the build job, so nothing is deployed (#1739).
The rules, the manifest schema and the `workflow_run` caller pattern:
[pages-publishing.md](../pages-publishing.md#triggers-the-deployer-accepts).

## Supply chain

`reusable-sbom.yml` generates an SBOM (Syft), optionally scans it with Grype, and
can create a Sigstore attestation. `fail-on-severity` defaults to `critical` —
the job fails when Grype finds vulnerabilities at that severity or higher. Opt
out of the gate with `fail-on-severity: ""` (or `none`) for advisory-only scans.
See [workflow-contract.md](../workflow-contract.md#sbom--attestation) and
[reusable-workflows.md](../reusable-workflows.md#sbom-reusable-sbomyml).

For release uploads, keep `sign: true` in `release-assets` mode. Pass the
artifact ID to [the uploader](../guides/sbom-upload.md) with its `sbom-upload`
preset. [From v0.125](../migration/v0.125.md#sbom-release-uploads-require-signed-pairs),
each SBOM needs a matching Cosign bundle and a trusted producer SHA.

### Rust release binaries

`reusable-build-rust-binaries.yml` cross-compiles a target matrix from
Linux (strict runner-policy tier, `rust-release` egress preset); called by
`reusable-publish-rust-release.yml` on tag pushes. See
[workflow-contract.md](../workflow-contract.md#rust-release-contract) for
artifact naming and the default target matrix.

## Documentation sites

`reusable-site-quality.yml` runs an Astro (or similar) docs build, a
lychee link check on the built HTML, and caller-provided check/test
commands in two parallel jobs. Consumer repo scripts (for example
`scripts/ci/site/build.sh`) stay in the consumer and are passed as command
inputs.

## Registry maintenance

`reusable-ghcr-cleanup.yml` prunes aged untagged container versions and
ephemeral build-cache tags (`pr-*`, `mq-*`, `dispatch-*`), skipping the
prune when referenced-digest collection is incomplete (protects multi-arch
manifest children and cosign/SLSA attestations from accidental deletion). Its
opt-in `prune-tagged` input adds tagged retention — `main`/`sha-*` at
`main-retention-days` (default 30), pre-release at
`prerelease-retention-days` (default 90), `latest`/semver never — deleting a
version only when every tag on it is deletable. See
[reusable-workflows.md](../reusable-workflows.md#tagged-retention-prune-tagged)
for the full policy and its interaction with `sha-`-pinned GitOps consumers.
`reusable-registry-health-check.yml` scans workflow files for digest-pinned
images and verifies the digests still resolve, optionally opening an issue
on failure — used by lgtm-ci's own `registry-health-check.yml` caller.
