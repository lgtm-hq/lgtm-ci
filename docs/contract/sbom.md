# SBOM + attestation

<!-- Begin guidance -->

```yaml
egress-policy: block
egress-preset: sbom
```

Covers GitHub, Anchore (Syft/Grype), Sigstore attestation/cosign hosts
(`fulcio.sigstore.dev`, `rekor.sigstore.dev`, `oauth2.sigstore.dev`), and
artifact storage. The separate release uploader uses `sbom-upload`. See
`scripts/ci/lib/egress/presets.sh` (preset name `sbom`). With
`allowed-endpoints-mode: replace`, a non-empty `allowed-endpoints` input
overrides the preset — callers that pass a custom allowlist must include the
full baseline (see #512).

## Permissions by mode (`reusable-sbom.yml`)

<!-- markdownlint-disable MD013 -- SBOM mode permissions; columns exceed default line length -->

| Mode               | Job permissions                                                                      | Notes                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------ | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `report` (default) | `contents: read`, `security-events: write`, `id-token: write`, `attestations: write` | Scan/attest path. Since #770 the caller grants `contents: read`: the release-asset upload moved to `reusable-sbom-release-upload.yml`, so no job here declares write                                                                                                                                                                                                       |
| `release-assets`   | `contents: read`, `id-token: write`, `security-events: write`, `attestations: write` | Multi-format generate + cosign sign, then upload as the `artifact-name` **workflow artifact**; requires `release-tag`. Attaching it to the release is `reusable-sbom-release-upload.yml`'s job (#770). The last two belong to the scan job this mode skips, but reusable permission requests are validated statically — omitting them fails the run with `startup_failure` |

<!-- markdownlint-enable MD013 -->

`reusable-sbom.yml` defaults `fail-on-severity` to `critical` (breaking as of
issue #480). The Grype gate fails the job when findings meet or exceed that
threshold. Callers that need the previous advisory-only posture must pass
`fail-on-severity: ""` (or `none`):

_Fragment: permissions omitted for brevity, not copyable as-is. See
[Permissions by mode](permissions.md#permissions-by-mode)._

```yaml
sbom:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha>
  with:
    fail-on-severity: "" # advisory-only; default is critical
```

Release-asset mode (multi-format + optional cosign, no Grype gate):

```yaml
sbom-release:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha>
  permissions:
    actions: read
    # Read since #770: the generated files leave as a workflow artifact and
    # reusable-sbom-release-upload.yml attaches them to the release.
    contents: read
    id-token: write
    # Declared by the scan job, which this mode does not run; reusable
    # permission requests are validated statically, before `if:`.
    security-events: write
    attestations: write
  with:
    mode: release-assets
    release-tag: ${{ github.ref_name }}
    formats: spdx-json,cyclonedx-json
    sign: true
```

`reusable-sbom-release-upload.yml` checks out lgtm-ci tooling only, never the
caller (#796), so its upload step passes the target repository explicitly as
`GH_REPO: ${{ github.repository }}` instead of letting `gh` read a git remote
that is not there (#935). Every `gh release` step in a publisher workflow or
composite is held to that rule by
`tests/bats/contract/test_gh_release_repo_context.bats`.

The uploader accepts a flat ZIP of release-assets files only (#1750).
`expected-files` can narrow the producer's list. It cannot authorize other
names. How each file is checked depends on `verification` (#1960):

- `keyless` and `keyless-public`: each SBOM with its Cosign bundle, checked
  with cosign against the pinned `reusable-sbom.yml` identity, GitHub OIDC
  issuer, caller repository, resolved tag commit and signing run. The default
  `sbom-upload` preset includes public Sigstore trust metadata.
- `github-attestation`: each SBOM with one shared GitHub attestation bundle,
  checked with `gh attestation verify --no-public-good` on a private `.json`
  copy against the same identity, commit and run; the verified statement's
  subject names and digests must equal the staged set. The jobs use the
  `sbom-upload-private` preset.
- `digest`: SBOM files only, each matched against the producer's same-run
  `expected-digests`; no signer identity. The jobs use `sbom-upload-private`.

The release must already exist. Optional `expected-digests` bind the same
bytes to an earlier check (`digest` requires them). All checks finish before
the first write. Different bytes require `replace-existing-assets: true` and
publication is not atomic. For recovery only a caller-side relay needs
`actions: read`. See [upload inputs](../guides/sbom-upload.md#what-the-uploader-accepts-1750)
and the [attach-only example](../guides/sbom-upload.md#attach-signed-sboms-to-an-existing-release).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
