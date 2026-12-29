# Publishing And Deployment

<!-- Begin guidance -->

## npm package set (ordered, idempotent, verified)

`reusable-publish-npm-set.yml` publishes a **set** of npm packages under npm
trusted publishing (OIDC). List platform packages first and the launcher
last. A live public publish checks that each preceding package can be
downloaded before publishing or retagging the launcher. A live re-run skips
already-published packages, reconciles their dist-tag without writing when
the registry already matches, and records (rather than aborts on) OIDC
dist-tag drift so the remaining packages still publish before the run goes
red.

The publisher and recovery job share a 20-minute window across platform
packages. The runner reads the same version metadata an installer uses,
downloads the exact tarball and checks its SHA-512 integrity. A successful
probe confirms availability from that runner only. If any download stays
unavailable, the job reports the package, elapsed time, attempts and
transparency log index when available, and leaves the launcher untouched.
Retry the same set after propagation. Single-package, restricted and dry-run
publishes skip this check.

If you set `timeout-minutes: 30`, remove that override to use the new
55-minute default or allow for both waits explicitly. A shorter timeout
can cancel the job during verification. The download check runs even if
post-publish verification is disabled.

The step order is the contract, asserted by the wiring test:

1. **Verify artifacts** (when `checksums-file` is set): every file
   `npm pack --dry-run` would ship, plus `files-to-verify`, gets sha256 against
   the manifest plus
   `gh attestation verify --repo <signer-repo> --signer-workflow <signer-workflow>`
   — before the real `npm pack`. A packed file the manifest does not list fails.
   The release security policy forbids publishing unverified artifacts.
2. **Publish package set**: the only step that writes to the registry.
   Bounded exponential backoff on transient Sigstore/5xx/429 errors only;
   `EPUBLISHCONFLICT` is an idempotent success; auth failures never retry.
3. **Verify published** (read-only, last): waits for the whole set to
   propagate on one shared clock, polling every package with exponential
   backoff (`propagation-attempts` × up to `propagation-delay` seconds,
   default 30 × 30 s, about fifteen minutes; platform packages routinely lag by
   one to six minutes) until each is visible, carries `dist.integrity` (and
   `dist.attestations` when `provenance` is on), and `dist-tags.<dist-tag>`
   points at the published version, logging when each appeared; only then
   `npm audit signatures` in a scratch install of the meta package and the
   optional `smoke-command` in that install. `post-publish-verify: false`
   skips this step; not recommended for live releases.

```yaml
jobs:
  npm-set:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-npm-set.yml@<sha>
    permissions:
      contents: read
      id-token: write
      attestations: write
    with:
      packages-dir: npm-dist
      artifact-name: npm-dist # upload-artifact name from the staging job
      order: '["darwin-arm64", "linux-x64", "meta"]' # meta last
      dry-run: false
      entry-workflows: .github/workflows/publish-npm-set.yml
      checksums-file: npm-dist/SHA256SUMS # workspace-relative; entries are packages-dir-relative
      files-to-verify: '["*/package.json", "*/bin/*"]'
      signer-repo: <owner>/<repo>
      signer-workflow: .github/workflows/build-binaries.yml
      environment: npm # optional: approval gate on the publish job
```

npm trusted publishing validates the **entry** workflow file of the run —
your top-level workflow, not this reusable — so the consumer's
trusted-publisher registration stays valid when it calls this reusable.
Name that entry file via `entry-workflows` so the built-in guard enforces
the binding before any publish. A live publish (`dry-run: false`) fails
closed before anything is downloaded or packed unless `entry-workflows`,
`checksums-file`, `signer-repo` and `signer-workflow` are set, the
runner is GitHub-hosted, and `access` is `public` while `provenance` or
`post-publish-verify` is on (npm provenance and unauthenticated post-publish
reads need a public package); dry-runs stay permissive. Dry-run packages are
reported with `status: dry-run`, never `published`. A `uses:` job cannot
declare `environment`, so pass the deployment environment through the
`environment` input: the reusable's publish job is bound to it (approval
gate, and the environment claim in the OIDC token, so a trusted publisher
registered with that environment name keeps matching). Empty (the default)
runs without an environment, in which case register the trusted publisher
without an environment name. No npm token: OIDC only. Workflow artifacts
drop file modes, so the publish step restores `+x` on `bin/*` and on
package.json `bin` targets before `npm pack` records the modes.
`setup-node` writes a placeholder `_authToken`; the publish script strips
it. Do not self-upgrade npm in-place. Full example:
[examples/publish-npm-set.yml](../../examples/publish-npm-set.yml).

A single package is a set of one: pass the package directory as
`packages-dir` with `order: "."`. The single-package wrapper
`reusable-publish-npm.yml` was removed in v0.97.0 (#1526); see
[migration/v0.97.md](../migration/v0.97.md) for the input and output mapping.

Configure an npm trusted publisher for the **caller** workflow filename and
allow the `npm publish` action. Use Node 24 (default); never
`npm install -g npm`. Full recipe:
[workflows/publishing.md](../workflows/publishing.md#reusable-publish-npm-setyml).

The snippet below is abbreviated: it shows 2 of the 140 GitHub results
storage hosts. Copy the full list from
[`examples/publish-python-release.yml`](../../examples/publish-python-release.yml)
or the list under [PyPI upload (OIDC + attestation)](../contract/pypi.md#pypi-upload-oidc--attestation);
both are tested against `egress_github_results_storage_endpoints` in
`scripts/ci/lib/egress/presets.sh`.

```yaml
jobs:
  pypi-build:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml@<sha>
    permissions:
      contents: read
      id-token: write # attestation of dist/*
      attestations: write
    with:
      artifact-name: python-dist

  pypi-upload:
    needs: pypi-build
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      contents: read
      id-token: write
      attestations: write
    steps:
      - name: Harden runner
        uses: step-security/harden-runner@<pin> # v2.22.1
        with:
          egress-policy: block
          # workflow-contract.md § PyPI upload (OIDC)
          allowed-endpoints: >
            github.com:443
            api.github.com:443
            codeload.github.com:443
            objects.githubusercontent.com:443
            pipelines.actions.githubusercontent.com:443
            productionresultssa0.blob.core.windows.net:443
            productionresultssa1.blob.core.windows.net:443
            ghcr.io:443
            pkg-containers.githubusercontent.com:443
            pypi.org:443
            upload.pypi.org:443
            files.pythonhosted.org:443
            tmaproduction.blob.core.windows.net:443
            releases.astral.sh:443
            release-assets.githubusercontent.com:443
            raw.githubusercontent.com:443
            fulcio.sigstore.dev:443
            rekor.sigstore.dev:443
            tuf-repo-cdn.sigstore.dev:443
            oauth2.sigstore.dev:443
      - name: Prepare PyPI upload
        id: prepare
        uses: lgtm-hq/lgtm-ci/.github/actions/prepare-pypi-upload@<sha> # vX.Y.Z
        with:
          artifact-name: python-dist
          require-attestation: "true"
      - name: Upload to PyPI
        uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086 # v1.14.3
        with:
          repository-url: https://upload.pypi.org/legacy/
          packages-dir: ${{ steps.prepare.outputs.dist-path }}

  github-release:
    needs: pypi-upload
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-github-release.yml@<sha>
    permissions:
      contents: write
    with:
      artifact-name: python-dist

  gem:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-gem.yml@<sha>
    permissions:
      contents: read
      id-token: write

  # reusable-deploy-pages.yml is deploy-only: the caller builds the site and
  # uploads the Pages artifact, then this workflow deploys it.
  build-site:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@<sha> # v6.x
        with:
          persist-credentials: false
      # ... build the site into ./dist however the repo builds ...
      - uses: actions/upload-pages-artifact@<sha> # v4.x
        with:
          name: github-pages
          path: dist

  pages:
    needs: build-site
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-deploy-pages.yml@<sha>
    permissions:
      contents: read
      pages: write
      id-token: write
    with:
      artifact-name: github-pages
```

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-build-python-dist`](../reference/reusable-build-python-dist.md)
- [`reusable-deploy-pages`](../reference/reusable-deploy-pages.md)
- [`reusable-github-release`](../reference/reusable-github-release.md)
- [`reusable-publish-gem`](../reference/reusable-publish-gem.md)
- [`reusable-publish-npm-set`](../reference/reusable-publish-npm-set.md)

[Back to Reusable Workflows](../reusable-workflows.md)
