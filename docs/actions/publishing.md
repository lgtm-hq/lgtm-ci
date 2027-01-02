# Publishing and deployment actions

Package publishing (PyPI, npm, RubyGems, Homebrew), Docker builds, and
GitHub Pages deployment. See
[python-release-publish.md](../python-release-publish.md) for a full
production tag-push layout and
[pages-publishing.md](../pages-publishing.md) for Pages models.

## build-python-package

Build Python sdist/wheel and validate with twine. Does not upload to PyPI.

```yaml
- uses: actions/checkout@<sha>
  with:
    fetch-depth: 0 # or a shallow checkout with persist-credentials: true, see below
    persist-credentials: false
- uses: lgtm-hq/lgtm-ci/.github/actions/build-python-package@<sha> # vX.Y.Z
  with:
    validate: "true"
```

**Outputs:** `version`, `package-name`.

**Prerequisite for `ensure-tag-on-default-branch` (default `true`):** the
check compares the tagged commit against `refs/remotes/origin/<default-branch>`.
A default `actions/checkout` on a tag is shallow (depth 1) and has no such ref,
so the preflight fetches that one branch, without tags, through the remote the
checkout configured. Pick one, in order of preference:

- `fetch-depth: 0` with `persist-credentials: false` on `actions/checkout`:
  the ref already exists, no fetch runs, and no token stays in `.git/config`
  while the build backend (third-party code) runs. This is what the reusable
  workflow does.
- A shallow checkout with `persist-credentials: true` (the `actions/checkout`
  default): the preflight fetches `refs/heads/<default-branch>` itself with
  the checkout's credentials. Caveat: that token remains in `.git/config` for
  the rest of the job, including the build step.

A private repository needs the credentials for that fetch; a public one can
fetch anonymously. A private repository on a shallow checkout with
`persist-credentials: false` has its fetch rejected and fails the preflight
with a message naming both options. Set
`ensure-tag-on-default-branch: "false"` to skip the check. `default-branch`
(default `main`) must name the branch the tag is expected on; a branch that
does not exist on the remote fails the same step with a hint to set it.

## prepare-pypi-upload

Download a workflow artifact, validate distributions, and expose metadata
for a caller-level `pypa/gh-action-pypi-publish` step. Use only in a job
defined in the **caller** repository workflow.

```yaml
- name: Prepare PyPI upload
  id: prepare
  uses: lgtm-hq/lgtm-ci/.github/actions/prepare-pypi-upload@<sha> # vX.Y.Z
  with:
    artifact-name: python-dist
    python-version: "3.12"
    require-attestation: "true" # default; verifies every dist file first
    # signer-workflow: default is the lgtm-ci build reusable; set it only
    # for distributions attested by another workflow

- name: Upload to PyPI # the last step of the job
  uses: pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086 # v1.14.3
  with:
    repository-url: https://upload.pypi.org/legacy/
    packages-dir: ${{ steps.prepare.outputs.dist-path }}
```

For release recovery, `run-id` downloads the artifact from another run (the
job needs `actions: read`) and `only-files`, a JSON array of
`{"filename": …, "sha256": …}` objects, copies just those files to a new
directory for validation, attestation checks and `dist-path`; `dist/` is left
alone. A repeated or missing file, a symbolic link or another digest fails the
action ([resuming PyPI](../release-recovery.md#resuming-pypi)).

**Outputs:** `dist-path`, `validated`, `package-name`, `package-version`,
`checksums-path` (the `SHA256SUMS` manifest, staged into
`<working-directory>/.lgtm-ci-sidecars/` and never inside `dist-path`),
`attestations-verified`. Requires `contents: read`,
`id-token: write` (and, in a private repository, `attestations: read` or
`write` to verify); `environment: pypi`. With `require-attestation: "true"`
(default) the action runs `gh attestation verify --repo <caller>
--signer-workflow <signer>` for every distribution file and fails closed before
`dist-path` is exposed. An empty `signer-workflow` (the default) means the
build reusable `lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml`,
which signs what it builds; set it only for distributions attested by another
workflow ([signer identity](../python-release-publish.md#signer-identity)). The upload
step that follows is provably behind attestation
([release-security policy](../release-security-policy.md), section 2). The
upload step must be the last step of its job. When `validate: true` (default),
the step fails if twine check cannot run. Do **not** nest
`pypa/gh-action-pypi-publish` inside lgtm-ci composites.

**Tooling.** The action clones nothing and names no tooling repository. Its first step
copies `.github/actions`, `scripts` and `schemas` of its own repository from
the runner's download of the action into `.lgtm-ci-tooling` in the workspace
(`scripts/ci/actions/stage-action-tooling.sh`), then runs its scripts and the
`setup-python` sibling from that copy. The tooling is always the commit of the
`uses:` pin, including from a fork or mirror, and no `$/` self-repository
reference is involved, so the action does not depend on the server and runner
support that `$/` needs (#1451).

- A `.lgtm-ci-tooling` directory already in the workspace is **replaced as a
  whole**, never merged into; a warning is logged when this action did not
  stage it. Check lgtm-ci out at another path if a later step still needs your
  own checkout.
- Used as `./<path>/.github/actions/prepare-pypi-upload` from a checkout in the
  workspace, the action stages that checkout the same way. A checkout at
  `.lgtm-ci-tooling` itself is used in place.
- `tooling-ref` is deprecated and ignored. A value that differs from the ref
  of the `uses:` pin is reported as a warning.

## publish-npm

**Removed (#965).** The `publish-npm` composite action was retired with the
single-package reusable: a single package is a one-element package set. Use
[`reusable-publish-npm-set.yml`](../workflows/publishing.md#reusable-publish-npm-setyml)
instead, which
adds idempotent re-runs, pre-publish artifact verification, and post-publish
registry verification. See
[reusable-workflows.md](../reusable-workflows.md#npm-package-set-ordered-idempotent-verified).

## publish-gem

Build and publish Ruby gems to RubyGems using OIDC trusted publishing.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/publish-gem@<sha> # vX.Y.Z
  with:
    gemspec: "" # optional, auto-detected
    dry-run: "false" # optional, build only
```

**Outputs:** `published`, `version`, `gem-name`, `gem-file`. Requires
`id-token: write`; configure a trusted publisher in RubyGems.

## trigger-homebrew-update

Dispatch a Homebrew formula update to a tap repository via
`repository_dispatch`. Use after PyPI and GitHub Release jobs complete.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/trigger-homebrew-update@<sha> # vX.Y.Z
  with:
    formula: winnow
    version: "1.2.3"
    token: ${{ secrets.HOMEBREW_TAP_DISPATCH_TOKEN }}
    tap-repository: lgtm-hq/homebrew-tap # optional, default
```

**Outputs:** `dispatched`, `tap-repository`. Token needs
`repository_dispatch` access to the tap repository. See
[python-release-publish.md](../python-release-publish.md) for payload
schema and examples.

## validate-package

Validate package metadata before publishing.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/validate-package@<sha> # vX.Y.Z
  with:
    type: "pypi" # 'pypi', 'npm', or 'gem'
```

**Outputs:** `valid`, `name`, `version`.

## wait-for-package

Wait for a package to become available on a registry.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/wait-for-package@<sha> # vX.Y.Z
  with:
    registry: "pypi" # 'pypi', 'npm', or 'gem'
    package: "my-package"
    version: "1.2.3"
    max-wait: "600" # optional, seconds
```

**Outputs:** `available`, `elapsed`. Exponential backoff polling.

## build-docker

Build and push Docker images with multi-platform support. Prefer
[reusable-docker.yml](../workflows/deployment.md#docker) for a
complete workflow; this composite is the underlying build step.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/build-docker@<sha> # vX.Y.Z
  with:
    context: "."
    platforms: "linux/amd64,linux/arm64"
    registry: "ghcr.io"
    push: "true"
    github-token: ${{ secrets.GITHUB_TOKEN }}
```

**Outputs:** `tags`, `digest`. Multi-platform builds with QEMU, automatic
semver/SHA/branch tag generation, GHA cache integration. Requires
`packages: write` for GHCR.

## docker-login

Login to GHCR or Docker Hub based on the `registry` input.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/docker-login@<sha> # vX.Y.Z
  with:
    registry: "ghcr.io" # or docker.io
    dockerhub-username: "" # required when registry is docker.io
    dockerhub-token: "" # required when registry is docker.io
```

GHCR login uses `github.actor` and `github.token`, so the job needs `packages: read`, or
`packages: write` to push. Without a supported registry, or without the Docker Hub credentials
that it needs, the action fails before it logs in.

## docker-auth

Validate the target registry, then log in to GHCR or Docker Hub (#381).
Replaces the validate + login step sequence previously duplicated across
the reusable-docker workflow family. Designed for the cross-repo
`.lgtm-ci-tooling` checkout: add `.github/actions/docker-auth` to
`sparse-checkout-extra` on `checkout-and-harden`, then:

```yaml
- name: Docker registry auth
  uses: ./.lgtm-ci-tooling/.github/actions/docker-auth
  with:
    registry: ghcr.io # or docker.io
    dockerhub-username: ${{ secrets.DOCKERHUB_USERNAME }} # docker.io only
    dockerhub-token: ${{ secrets.DOCKERHUB_TOKEN }} # docker.io only
```

Fails fast on unsupported registries or missing Docker Hub credentials.
GHCR login uses `github.actor` + `github.token` (no extra secrets).

## deploy-pages

Prepare and upload content for GitHub Pages deployment using OIDC.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/deploy-pages@<sha> # vX.Y.Z
  with:
    source-path: "dist"
    build-command: "bun run build"
    artifact-name: "github-pages"
```

**Outputs:** `artifact-id`, `file-count`. Automatic `.nojekyll` creation and
content validation: a file over 100 MB, a symbolic link, or a directory that cannot
be read fails the step before anything is uploaded (since v0.137.0; before, the step
only warned). Only builds and uploads the Pages artifact (`contents: read`
when checking out the repo); grant `pages: write` and `id-token: write` on the
deployment job calling `reusable-deploy-pages.yml`.

## bundle-workflow-artifacts

Download HTML report artifacts from other workflow runs, or from the same run, into a site
tree before Pages deployment.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/bundle-workflow-artifacts@<sha> # vX.Y.Z
  with:
    commit-sha: ${{ github.sha }}
    site-root: apps/site/dist
    bundle-manifest: examples/bundle-manifest-turbo-themes.json
    fallback-ref: main
    strict: "false"
```

**Outputs:** `files-bundled`, `bundles-applied`, `bundle-warnings`. Requires
`actions: read`. See [pages-publishing.md](../pages-publishing.md) for
the manifest schema.
