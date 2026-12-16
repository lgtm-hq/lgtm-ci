# Python release publishing

Guide for composing lgtm-ci reusables and composites in Python package release
workflows (tag push or manual dispatch). Callers keep product-specific steps
(Homebrew binary, Docker images) local.

## Components

| Component                        | Purpose                                           |
| -------------------------------- | ------------------------------------------------- |
| `reusable-build-python-dist.yml` | Build sdist/wheel and upload workflow artifact    |
| `prepare-pypi-upload` action     | Download artifact, validate, expose dist metadata |
| `pypa/gh-action-pypi-publish`    | OIDC upload (caller workflow step only)           |
| `build-python-package` action    | Build/validate (used inside build reusable)       |
| `reusable-github-release.yml`    | Attach artifacts to a GitHub Release              |

There is **no orchestrator** workflow. Compose jobs in the caller repository.

`pypa/gh-action-pypi-publish` **must not** be nested inside lgtm-ci composite
actions — GitHub resolves `github.action_repository` to the parent composite
(`lgtm-hq/lgtm-ci`), which breaks the pypa Docker action.

## Production tag push (recommended layout)

Typical caller jobs:

1. **Quality** — `reusable-quality-lint.yml`
2. **SBOM** — `reusable-sbom.yml`
3. **Build (+ attest)** — `reusable-build-python-dist.yml` attests `dist/*` and
   writes `SHA256SUMS`
4. **Upload** — local job: `prepare-pypi-upload` (verifies the attestations) →
   `pypa/gh-action-pypi-publish`, the last step of its job
5. **GitHub Release** — `reusable-github-release.yml` (`needs: upload`); attaches
   `SHA256SUMS` and never overwrites a published asset on a rerun
6. **Product-specific** — Homebrew dispatch, Docker, etc.

Copy-paste starter: [`examples/publish-python-release.yml`](../examples/publish-python-release.yml).

The snippet below is abbreviated: it shows 2 of the 140 GitHub results
storage hosts. Copy the full list from
[`examples/publish-python-release.yml`](../examples/publish-python-release.yml)
or the list under [PyPI upload (OIDC + attestation)](workflow-contract.md#pypi-upload-oidc--attestation);
both are tested against `egress_github_results_storage_endpoints` in
`scripts/ci/lib/egress/presets.sh`.

```yaml
permissions: {}

jobs:
  sbom:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha> # vX.Y.Z
    permissions:
      actions: read
      contents: read
      security-events: write
      id-token: write
      attestations: write
    # ...

  pypi-build:
    needs: [sbom]
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml@<sha>
    permissions:
      contents: read
      id-token: write # attestation of dist/*
      attestations: write
    with:
      python-version: "3.12"
      artifact-name: python-dist
      egress-policy: block
      # workflow-contract.md § PyPI build
      allowed-endpoints: >
        github.com:443
        api.github.com:443
        codeload.github.com:443
        release-assets.githubusercontent.com:443
        objects.githubusercontent.com:443
        github-releases.githubusercontent.com:443
        raw.githubusercontent.com:443
        astral.sh:443
        releases.astral.sh:443

  pypi-upload:
    name: Upload to PyPI
    needs: [pypi-build]
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      contents: read
      id-token: write
      attestations: write
    steps:
      - uses: step-security/harden-runner@<pin>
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
      - name: Prepare PyPI upload # verifies every dist file's attestation
        id: prepare
        uses: lgtm-hq/lgtm-ci/.github/actions/prepare-pypi-upload@<sha> # vX.Y.Z
        with:
          artifact-name: python-dist
          python-version: "3.12"
          require-attestation: "true"
      - name: Upload to PyPI # last step of the job: nothing that can fail follows
        uses: pypa/gh-action-pypi-publish@<pin> # v1.14.0
        with:
          repository-url: https://upload.pypi.org/legacy/
          packages-dir: ${{ steps.prepare.outputs.dist-path }}

  github-release:
    needs: [pypi-upload]
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-github-release.yml@<sha>
    permissions:
      contents: write
    with:
      artifact-name: python-dist
```

Use the same `artifact-name` for `reusable-build-python-dist.yml` and
`reusable-github-release.yml`.

`prepare-pypi-upload` clones nothing and names no repository. It copies the
tooling of its own repository (`.github/actions`, `scripts` and `schemas`) from
the runner's download of the action into `.lgtm-ci-tooling` in the workspace, runs
its scripts from that copy and calls `setup-python` by that local path. The
tooling is therefore always the commit of the `uses:` pin, a fork or mirror
serves its own copy, and the action does not need `$/` self-repository
references or the server and runner support they require (#1451). A
`.lgtm-ci-tooling` directory already in the workspace is replaced as a whole.
The action's `tooling-ref` input is deprecated and ignored. See
[workflow-contract.md](workflow-contract.md) for the composite action
local-path contract.

## TestPyPI

Same split: build reusable + caller upload job with
`repository-url: https://test.pypi.org/legacy/` on the pypa step and
`environment: testpypi` (or your TestPyPI environment).

## Caller permissions summary

| Job                   | Required permissions                                       |
| --------------------- | ---------------------------------------------------------- |
| PyPI build (reusable) | `contents: read`                                           |
| PyPI upload (local)   | `contents: read`, `id-token: write`, `attestations: write` |
| GitHub Release        | `contents: write`                                          |

## PyPI trusted publishing

OIDC upload **must** run in a job defined in the **caller** workflow file (e.g.
`publish-pypi-on-tag.yml`), not inside a cross-repo `workflow_call` reusable.

Configure PyPI trusted publisher for:

- Repository: `your-org/your-repo`
- Workflow: **caller** workflow filename (e.g. `publish-pypi-on-tag.yml`)
- Environment: `pypi` (if used)

Do **not** register `lgtm-hq/lgtm-ci` as a trusted publisher.

Cross-repo reusables cannot perform OIDC upload until PyPI supports it
([warehouse#11096](https://github.com/pypi/warehouse/issues/11096)).

## Provenance attestation

Attestation is mandatory evidence and is produced **before** the first
irreversible publish ([release-security policy](release-security-policy.md),
section 2). The layout is:

1. `reusable-build-python-dist.yml` attests every file in `dist/` with the
   `attest-build` composite as part of the build job (`attest: true`, the
   default; the caller grants `id-token: write` and `attestations: write`).
   There is no `continue-on-error`: an attestation failure fails the build and
   nothing is published. The job also writes `dist/SHA256SUMS`. The grants are
   requested statically, so a caller must grant them even with `attest: false`.
2. `prepare-pypi-upload` verifies a valid attestation for every distribution
   file (`require-attestation: true`, the default) and only then exposes
   `dist-path`. `SHA256SUMS` is staged beside `dist/` so twine never sees it.
   Each attestation must name the calling repository as its source and be
   signed by `signer-workflow`. See [Signer identity](#signer-identity).
3. The caller's `pypa/gh-action-pypi-publish` step is the **last step of its
   job**. An irreversible write is never followed by a step that can fail;
   anything that must run after the upload belongs in a later job that
   `needs` it.

### Signer identity

A reusable workflow signs with its own identity, not the caller's. Every
attestation `reusable-build-python-dist.yml` creates is signed by
`lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml`, while its
source repository is the caller. `prepare-pypi-upload` therefore runs

```bash
gh attestation verify <file> --repo <caller> \
  --signer-workflow lgtm-hq/lgtm-ci/.github/workflows/reusable-build-python-dist.yml
```

when `signer-workflow` is omitted or empty, so the documented layout needs no
signer input. It never falls back to `--signer-repo`, which would accept any
workflow of the signer repository.

Set `signer-workflow` only when another workflow attests the distributions.
A workflow of the calling repository is written as its path; the action
prefixes the caller:

```yaml
- name: Prepare PyPI upload
  uses: lgtm-hq/lgtm-ci/.github/actions/prepare-pypi-upload@<sha> # vX.Y.Z
  with:
    signer-workflow: .github/workflows/publish.yml
```

A fork or a copy under another namespace names its own build reusable in
full, `owner/repo/.github/workflows/<file>`:

```yaml
- name: Prepare PyPI upload
  uses: <owner>/<repo>/.github/actions/prepare-pypi-upload@<sha> # vX.Y.Z
  with:
    signer-workflow: <owner>/<repo>/.github/workflows/reusable-build-python-dist.yml
```

The value may start with a host (`github.com/owner/repo/...`) and may end in
a ref pin, `@refs/...` or `@<full commit SHA>`, which the attestation must
then carry exactly. The workflow file is matched exactly: a pin on
`build.yml` never admits `build.yml.extra.yml`. Any other shape, such as a URL
with a scheme, a nested path or a value with whitespace, fails before
`gh attestation verify` runs.

An attestation signed by any other workflow, or built from another
repository, fails verification and nothing is uploaded. Callers that pass the
build reusable explicitly keep working; the input can be removed.

The former layout, a caller-level `attest-build-provenance` step with
`continue-on-error: true` after the upload, is withdrawn: once the upload has
succeeded a re-run can never reach the attestation step, because PyPI rejects
the re-uploaded filenames first.

## Upload validation

When `validate: true` (default), `prepare-pypi-upload` runs twine check with
`VALIDATE_STRICT=true` after `setup-python`. Validation tries `twine check`
directly, then `uv run --with twine twine check` when twine is not on PATH. The
upload job **fails** if neither method can run — distributions are never uploaded
without a passing check.

## Egress allowlists

Split allowlists between **build** (reusable `with:`) and **upload** (caller job
harden-runner). See [workflow-contract.md](workflow-contract.md) (§ PyPI build, §
PyPI upload).

## Homebrew tap dispatch (lgtm-hq/homebrew-tap)

Org products publish Homebrew formulas through a central tap. After PyPI upload
and GitHub Release succeed, dispatch an `update-formula` event to
[lgtm-hq/homebrew-tap](https://github.com/lgtm-hq/homebrew-tap). The tap
repository owns formula configuration, generation, and commit/PR logic (see
[homebrew-tap#44](https://github.com/lgtm-hq/homebrew-tap/issues/44)).

### Job ordering

Run the Homebrew dispatch job after both publish steps complete:

```yaml
homebrew-dispatch:
  needs: [pypi-upload, github-release]
```

### Required secret

Store a GitHub PAT or fine-grained token on `lgtm-hq/homebrew-tap` as
`HOMEBREW_TAP_DISPATCH_TOKEN` in the caller repository. The token is used for
the `repository_dispatch` API:

- **Classic PAT** — `repo` scope (or `public_repo` for public repositories)
- **Fine-grained token** — `contents: write` and `metadata: read` on the tap
  repository

### Dispatch payload

The `trigger-homebrew-update` action sends `repository_dispatch` with
`event-type: update-formula`. Action inputs are mapped into `client_payload` as
follows:

| Action input       | `client_payload` field / location                  |
| ------------------ | -------------------------------------------------- |
| `formula`          | `formula`                                          |
| `version`          | `version`                                          |
| `pypi-package`     | `pypi-package` (defaults to `formula`)             |
| `binary-arm64-sha` | `binary-assets.arm64-sha`                          |
| `binary-x86-sha`   | `binary-assets.x86-sha` (needs `binary-arm64-sha`) |

Omit `binary-arm64-sha` and `binary-x86-sha` for PyPI-only products — the action
then omits `binary-assets` from the payload entirely. When both SHA inputs are
non-empty, `binary-assets` is included with `arm64-sha` and `x86-sha`. When only
`binary-arm64-sha` is set, `binary-assets` carries `arm64-sha` alone — the
`x86-sha` key is absent rather than an empty string — for products that ship an
arm64-only bottle. Setting `binary-x86-sha` without `binary-arm64-sha` fails the
step.

Resulting `client_payload` schema:

| Field           | Required | Description                                    |
| --------------- | -------- | ---------------------------------------------- |
| `formula`       | yes      | Homebrew formula name                          |
| `version`       | yes      | Release version                                |
| `pypi-package`  | no       | PyPI project name (defaults to `formula`)      |
| `binary-assets` | no       | Object with `arm64-sha` and optional `x86-sha` |

Version typically comes from `reusable-build-python-dist.yml` (`version` output),
not from `reusable-github-release.yml`.

### Example: PyPI-only (winnow)

```yaml
homebrew-dispatch:
  name: Update Homebrew formula
  needs: [pypi-upload, github-release, pypi-build]
  runs-on: ubuntu-latest
  steps:
    - uses: lgtm-hq/lgtm-ci/.github/actions/trigger-homebrew-update@<sha> # vX.Y.Z
      with:
        formula: winnow
        version: ${{ needs.pypi-build.outputs.version }}
        token: ${{ secrets.HOMEBREW_TAP_DISPATCH_TOKEN }}
```

### Example: PyPI + macOS binaries (lintro)

Wire SHA256 outputs from the caller's macOS release build job (names vary by
repository):

```yaml
homebrew-dispatch:
  name: Update Homebrew formula
  needs: [pypi-upload, github-release, pypi-build, macos-release]
  runs-on: ubuntu-latest
  steps:
    - uses: lgtm-hq/lgtm-ci/.github/actions/trigger-homebrew-update@<sha> # vX.Y.Z
      with:
        formula: lintro
        version: ${{ needs.pypi-build.outputs.version }}
        pypi-package: lintro
        binary-arm64-sha: ${{ needs.macos-release.outputs.arm64-sha256 }}
        binary-x86-sha: ${{ needs.macos-release.outputs.x86-sha256 }}
        token: ${{ secrets.HOMEBREW_TAP_DISPATCH_TOKEN }}
```

To add a new product, configure the formula in
[homebrew-tap](https://github.com/lgtm-hq/homebrew-tap) and wire a dispatch job
in the product repository release workflow.

## Migration from v0.23.x

<!-- Wide migration table; MD013 disabled — row content cannot wrap without breaking pipes. -->
<!-- markdownlint-disable MD013 -->

| Removed                                  | Replacement                                            |
| ---------------------------------------- | ------------------------------------------------------ |
| `reusable-publish-pypi-release.yml`      | `reusable-build-python-dist.yml` + caller upload steps |
| `reusable-publish-pypi.yml`              | Same pattern; TestPyPI via `repository-url` on pypa    |
| `publish-pypi` action                    | `build-python-package` + `prepare-pypi-upload` + pypa  |
| `upload-pypi-oidc` action                | `prepare-pypi-upload` + caller-level pypa publish step |
| `github-environment` on reusable `with:` | `environment:` on caller upload **job**                |

<!-- markdownlint-enable MD013 -->

## Related docs

- [release-security-policy.md](release-security-policy.md) — the evidence,
  ordering and recovery rules every release on this page is held to
- [workflow-contract.md](workflow-contract.md)
- [reusable-workflows.md](reusable-workflows.md)
- [release-changelog.md](release-changelog.md) — migrating consumer changelogs
  to the Keep a Changelog generator (v0.43.1+)
- [homebrew-tap](https://github.com/lgtm-hq/homebrew-tap) — formula config and dispatch handler
