# SBOM release upload (`reusable-sbom-release-upload.yml`)

<!-- Begin guidance -->

Run the producer on the release commit, usually on a tag push, and pin both
workflows to the same full commit SHA. Use `mode: release-assets`. Report mode
artifacts cannot be published here. Pass the producer's `verification-mode`
and `expected-digests` outputs to the uploader, so it verifies with the mode
the producer used. The upload job needs only `contents: write`. The tag and
release must already exist when that job runs.

```yaml
jobs:
  sbom:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha>
    permissions:
      actions: read
      contents: read
      security-events: write
      id-token: write
      attestations: write
    with:
      mode: release-assets
      release-tag: ${{ github.ref_name }}

  sbom-release-upload:
    needs: sbom
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom-release-upload.yml@<sha>
    permissions:
      contents: write
    with:
      artifact-id: ${{ needs.sbom.outputs.artifact-id }}
      release-tag: ${{ github.ref_name }}
      verification: ${{ needs.sbom.outputs.verification-mode }}
      expected-digests: ${{ needs.sbom.outputs.expected-digests }}
      require-expected-digests: true
```

## Verification modes (#1960)

Both workflows take `verification`. The producer resolves it once, before
anything is signed, and outputs the result as `verification-mode`.

| Mode                 | Producer                                                 | Uploader checks                                                                    | Public log                                     |
| -------------------- | -------------------------------------------------------- | ---------------------------------------------------------------------------------- | ---------------------------------------------- |
| `keyless`            | Cosign keyless signature and `.bundle` per SBOM          | `cosign verify-blob`: pinned producer, commit and run                              | **Yes**, public Rekor; public repos only       |
| `keyless-public`     | Same as `keyless`                                        | Same as `keyless`                                                                  | **Yes**, explicit opt-in for a non-public repo |
| `github-attestation` | `actions/attest-build-provenance` over every SBOM digest | GitHub CLI attestation check without public good: repo, producer, SHA, commit, run | No, GitHub's private Sigstore instance         |
| `digest`             | No signature; same-run `expected-digests` output only    | Every file against `expected-digests`; integrity only, no signer                   | No                                             |

- `auto` (the default) is `keyless` for a repository whose event payload says
  `visibility: public` and `private: false`, and `github-attestation` for
  `private` or `internal`. A missing or contradictory value fails the job; it
  never falls back to public Rekor. `sign: false` makes `auto` resolve to
  `digest`.
- `keyless` writes the repository, workflow path, ref and commit to the public
  Rekor log, and those entries cannot be deleted. A non-public repository must
  pass `keyless-public` to do that on purpose.
- `github-attestation` needs `attestations: write` and `id-token: write`, and
  for a private or internal repository a plan with artifact attestations
  (GitHub Enterprise Cloud). Without that plan, `actions/attest` signs and
  then fails to store the attestation ("Failed to persist attestation:
  Feature not available for the organization"). The producer then fails with
  one more line that names the two alternatives: `digest` or
  `keyless-public`. Nothing is uploaded.
- `digest` requires `expected-digests` from the producer's output, never from
  the artifact; the uploader refuses an artifact that holds bundles.
- There is no `none`; `digest` is the minimum.
- Every archive, name, symlink, format, tag and no-clobber check below runs in
  every mode.
- `github-attestation`: one SLSA statement covers every SBOM. The uploader
  verifies each file with `gh attestation verify --no-public-good` on a
  private temporary `.json` copy of its `<sbom>.bundle` (the GitHub CLI reads
  `--bundle` only from `.json` or `.jsonl`; the release asset keeps the
  `.bundle` name). Every file must carry the same bundle, and the statement's
  subject names and SHA-256 digests must equal the staged SBOM set exactly, so
  swapped, missing or extra files fail.
- The producer generates into a new directory under `RUNNER_TEMP` and signs,
  attests, hashes and uploads only the files it generated there. A file
  already in the checkout's `sbom/` never joins the set, and a symbolic link
  or an existing destination fails.
- The producer checks out `refs/tags/<release-tag>`, never a branch of the
  same name, and fails unless the checked-out commit is the one that tag
  names on GitHub.
- Report mode (`mode: report` or an empty `mode`) accepts only
  `verification: auto`. Its optional `create-attestation` reaches public
  Sigstore only from a repository whose event payload says public in both
  fields, and fails in the validate job when `visibility` and `private` are
  missing or disagree, because `actions/attest` would choose public signing
  from `visibility` alone. Otherwise report mode uses the `sbom-private`
  preset as well.
- Egress: without public Sigstore (`github-attestation`, `digest`, or a
  report without a public attestation) the jobs use the `sbom-private` and
  `sbom-upload-private` presets, which hold no `*.sigstore.dev` host. Each
  workflow's validate job runs under that private baseline alone and checks
  `allowed-endpoints` before any other job applies it: every entry must be an
  exact DNS `host:port`, and wildcards, URLs, IP literals, other ambiguous
  forms and any host at or under `sigstore.dev` (in any case, with or without
  a trailing dot) fail. Automatic public Sigstore egress (`auto`, `keyless`)
  needs `visibility: public` and `private: false` in the event payload.

### Private-repository canary (#1994)

On 2026-12-22 a private org repository ran the v0.128.0 producer and uploader
on Blacksmith (`blacksmith-2vcpu-ubuntu-2604`) with `LGTM_CI_EGRESS_POLICY`
unset, on a plan without private-repository artifact attestations:

- `auto` resolved to `github-attestation`, then failed as that mode does.
- `github-attestation`: `actions/attest` failed to store the attestation
  ("Feature not available for the organization"), and the producer named the
  two alternatives.
- `digest`: the producer and uploader passed. The SBOMs were attached with no
  `.bundle`, and no Sigstore step ran.
- `keyless` was refused in the producer's validate job, before any signing
  job started.

The private host lists (`sbom-private`, `sbom-upload-private`, including
`tuf-repo.github.com:443`) still come from reading the source, not from a
run. No private repository in the org can observe them: on Blacksmith
harden-runner skips its agent (`TLS_NOT_ENABLED`) and the jobs only warn that
egress enforcement is not verified, and on GitHub-hosted runners the agent
needs a StepSecurity subscription to block on a private repository (#1233).

## What the uploader accepts (#1750)

The job holds `contents: write`, so it checks everything before its first
write and uploads nothing when any check fails. The job runs `python3` (3.10
or newer) on the runner; GitHub-hosted images have it.

- **Expected names only.** By default the artifact may hold only the names
  release-assets mode writes: `sbom.spdx.json`, `sbom.cyclonedx.json`,
  `sbom.cyclonedx.xml`, `sbom.spdx`, `sbom.syft.json`, and, in a signed
  mode, each one's `.bundle`. To allow fewer formats, set `expected-files` to
  a space- or newline-separated subset. A signed mode needs complete pairs,
  for example `sbom.spdx.json sbom.spdx.json.bundle`. `verification: digest`
  takes bare SBOM names, for example `sbom.spdx.json`, and refuses any
  `.bundle` name. A blank list or another name fails.
  The job checks the raw ZIP directory before extracting files. It rejects
  - a file not on the list, including hidden files;
  - a subdirectory, a symlink or another non-regular file;
  - two names that GitHub would store as the same asset (same name, or the
    same name in another letter case);
  - a name starting with `-` or `.`;
  - a name with a control character, a path separator or a character outside
    `A-Z a-z 0-9 . _ -`;
  - a name GitHub would rewrite on upload, such as a trailing `.` or `..`
    inside it (the error says what GitHub would store instead);
  - an SBOM without its bundle or a bundle without its SBOM (in `digest`
    mode: any bundle),
  - an empty artifact.
- **Every file must verify, as its mode says.** `github-attestation` and
  `digest` are covered in [Verification modes](#verification-modes-1960); the
  rest of this item and the next apply to `keyless` and `keyless-public`.
  Cosign verifies each staged blob against its
  Sigstore v0.3 bundle, including the transparency log proof, before any upload.
  The issuer must be `https://token.actions.githubusercontent.com`. The exact
  certificate identity is
  `https://github.com/<tooling-owner>/<tooling-repo>/.github/workflows/reusable-sbom.yml@<sha>`.
  The tooling repository comes from `job.workflow_repository`. The default SHA
  is `job.workflow_sha`. If the producer used a different pin, set `producer-sha`
  to that full lowercase SHA from the trusted caller workflow. Never read the
  expected pin from the artifact itself.
- **Signed source (`keyless`, `keyless-public`).** The certificate must
  identify the caller repository, the
  commit behind the release tag (including annotated tags) and the signing run.
  The verifier checks the Fulcio build signer URI and digest, source repository
  URI and digest, and run invocation URI (OIDs ending in 9, 10, 12, 13 and 21).
  Every pair must come from one attempt of the same run. A retry may use an
  earlier attempt's intact artifact. Missing evidence fails closed.
  The signed commit is the triggering run's SHA. Checking out another tag
  inside the producer cannot change that claim. Signatures establish origin and
  integrity, without proving which target was scanned or SBOM completeness.
- **Network access.** For `keyless` and `keyless-public`, the default
  `sbom-upload` preset adds only `tuf-repo-cdn.sigstore.dev:443` to
  `github-tooling` for Sigstore trust metadata. The installer uses GitHub
  release downloads. Verification uses bundled evidence and needs no live
  signing, OIDC or Rekor API access. `github-attestation` and `digest` use
  `sbom-upload-private` instead, which swaps that host for GitHub's own trust
  root, `tuf-repo.github.com:443`. A custom replacement allowlist must also
  permit the trust metadata of its mode. The private hosts are not yet
  proven by a run; see [Private-repository canary](#private-repository-canary-1994).
- **The release must exist.** `release-tag` (or `github.ref_name`) must be a
  tag name git accepts (`git check-ref-format refs/tags/<tag>`) that does not
  start with `-`, and the release must be readable. An API error fails the job,
  as does an answer for another tag or repository. The tag reaches `gh` after
  `--`.
- **Existing assets.** An asset with an expected name and the same SHA-256
  (from the API's asset digest, else downloaded and hashed) is left as it is.
  These fail the job unless `replace-existing-assets: true`:
  - an asset with different bytes;
  - an incomplete asset a failed upload left behind (state `starter` or
    `open`).

  Assets with other names are never touched. An asset list the job cannot read
  (an unknown state, a malformed ID or digest) fails the job even with
  `replace-existing-assets: true`.

- **The bytes uploaded are the bytes checked.** The files are copied and
  hashed once in the job, and those copies are uploaded.

**`replace-existing-assets: true` is destructive.** `gh release upload
--clobber` deletes the existing asset before it uploads the new one; if that
upload fails, the old asset is gone.

**Publication is not atomic.** All checks finish before the first write, but
the writes themselves can fail part-way:

- New names are uploaded in one `gh` call, then opted-in replacements in a
  second. Files the failing call had already uploaded stay on the release.
- If the first call fails, the second never runs.
- A failed replacement can leave the asset missing, or an incomplete asset in
  state `starter`.

The job fails in every case and never reports success. To recover, re-run
the failed jobs, so the same artifact is used. Identical assets are skipped
and missing ones are uploaded. An incomplete asset fails with its own message:
delete it (`gh release delete-asset <tag> <name>`) or set
`replace-existing-assets: true` for that run. Check the result with
`gh api repos/<owner>/<repo>/releases/tags/<tag> --jq '.assets[] | [.name, .state, .digest]'`.

To tie the upload to the bytes your own jobs verified, pass the artifact's ID
and the digests you computed. `reusable-sbom.yml` outputs `artifact-id` and
`artifact-name` in release-assets mode. In report mode both are the literal
`none`, because report mode uploads no artifact the uploader accepts by ID.
The uploader rejects `artifact-id: none`. `artifact-id` must be a decimal number
from 1 to 9007199254740991, the largest that `download-artifact` parses
exactly.

`expected-digests` takes one line per file in `sha256sum` text format: 64
lowercase hex digits, two spaces, the file name. Empty lines between records
are ignored. Anything else fails:

- upper-case hex;
- `*` binary markers;
- carriage returns;
- whitespace-only lines;
- a path;
- a name listed twice, or a name outside the expected list;
- a value with no digest line at all.

Only the empty default turns the check off. A workflow input cannot tell
"not passed" from an empty value, so a verify job that produces nothing would
look like the default. Set `require-expected-digests: true` to make an empty
value fail. When the job uploads without `expected-digests` or without
`artifact-id`, it says which binding is not in use in a notice and in the step
summary. When set, the artifact must hold exactly the listed files with
exactly those digests.

```yaml
jobs:
  sbom:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom.yml@<sha>
    permissions:
      actions: read
      contents: read
      security-events: write
      id-token: write
      attestations: write
    with:
      mode: release-assets
      release-tag: ${{ github.ref_name }}

  verify-sbom:
    needs: sbom
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    outputs:
      digests: ${{ steps.digests.outputs.digests }}
    steps:
      # (harden-runner step omitted for brevity)
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
        with:
          artifact-ids: ${{ needs.sbom.outputs.artifact-id }}
          path: sbom
      # ... your checks of the files here (contents, cosign verify-blob) ...
      - id: digests
        shell: bash
        working-directory: sbom
        run: |
          set -euo pipefail
          digests="$(sha256sum -- *)"
          [[ -n "$digests" ]] || { echo "::error::no SBOM files to hash"; exit 1; }
          {
            echo 'digests<<EOF'
            printf '%s\n' "$digests"
            echo 'EOF'
          } >>"$GITHUB_OUTPUT"

  sbom-release-upload:
    needs: [sbom, verify-sbom]
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom-release-upload.yml@<sha>
    permissions:
      contents: write
    with:
      release-tag: ${{ github.ref_name }}
      artifact-id: ${{ needs.sbom.outputs.artifact-id }}
      expected-digests: ${{ needs.verify-sbom.outputs.digests }}
      require-expected-digests: true
```

`artifact-id` must name an artifact of the same run. `download-artifact` looks
it up among the newest artifact of each name, so after a full re-run uploaded a
newer artifact of the same name the old ID is not found and the download
fails; it never falls back to other bytes.

## Attach signed SBOMs to an existing release

For recovery, dispatch a trusted workflow with the release tag and the
original signing run ID. Use the original producer SHA from that run's caller
workflow. Only the relay job needs `actions: read`. It copies the opaque ZIP
from this repository into the current run without unpacking or repacking it.
The writer requires the relay's `artifact-id` when `source-run-id` is set.
It verifies the same files, signatures and tag commit as a normal upload,
using that source run ID in place of the recovery run ID.

```yaml
on:
  workflow_dispatch:
    inputs:
      release-tag:
        required: true
        type: string
      source-run-id:
        required: true
        type: string

jobs:
  relay:
    runs-on: ubuntu-24.04
    permissions:
      actions: read
    outputs:
      artifact-id: ${{ steps.relay.outputs.artifact-id }}
    steps:
      - uses: actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2
        with:
          github-token: ${{ github.token }}
          run-id: ${{ inputs.source-run-id }}
          name: sbom
          path: relay
          skip-decompress: true
      - id: relay
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          path: relay/*
          archive: false
          if-no-files-found: error
          retention-days: 1

  attach:
    needs: relay
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-sbom-release-upload.yml@<sha>
    permissions:
      contents: write
    with:
      artifact-id: ${{ needs.relay.outputs.artifact-id }}
      source-run-id: ${{ inputs.source-run-id }}
      release-tag: ${{ inputs.release-tag }}
      producer-sha: <original-producer-sha>
```

Change `name` if the original producer used another artifact name. Expired
artifacts and unsigned runs cannot be recovered this way. The only release
mutation is `gh release upload`. It leaves the body, draft, prerelease and
latest state unchanged. Keep replacement disabled to attach missing files
only. A moved tag or a mismatch in any pair stops the whole upload.

**Changing a reusable workflow's permissions or inputs does not automatically
mean `examples/**` and `docs/onboarding.md` need the same change.** Those
snippets pin `uses:` to a released commit SHA, not the
workflow tip (#765) — deliberately: pinning by SHA is the right security
posture for consumers copying a snippet, so examples keep pinning rather than
tracking a floating major. A fix landing on `main` only reaches the examples
once their pin is next bumped to a release that carries it. #730 is the
cautionary case: reflexively syncing the caller snippet to a permissions fix
that hadn't shipped yet made `examples/ci-python.yml` `startup_failure` for
anyone copying it, and it took a corrective restore (`d6190c1`) to fix. Check
which release the example is pinned to before assuming a workflow change
needs a matching example edit.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-sbom`](../reference/reusable-sbom.md)
- [`reusable-sbom-release-upload`](../reference/reusable-sbom-release-upload.md)

[Back to Reusable Workflows](../reusable-workflows.md)
