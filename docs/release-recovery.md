# Release Recovery Runbook

Recovering a partially published release without rebuilding, using the
original tag and the original attested artifacts. Tiers come from the
[release security policy](release-security-policy.md).

## Which tier applies

- **Tier 1 — transient infrastructure:** automatic; the auto-rerun reusable
  already covers the known signatures. Nothing to do here.
- **Tier 2 — resume (this runbook):** the publish stopped mid-flight on a
  real but fixable defect (workflow bug fixed on the default branch, transient
  registry outage that exhausted retries). The recovery workflow publishes
  **only the missing channels** from the **original run's attested
  artifacts**, against the **original immutable tag**. Nothing is rebuilt —
  same version, same bytes.
- **Tier 3 — new patch version:** required when any published bytes differ
  from the attested artifacts, or when the tag moved. The recovery workflow
  refuses with this guidance; do not force it. A PyPI upload that only lacks
  files is tier 2 ([below](#resuming-pypi)).
- **Prereleases are never recovered:** abandon the prerelease and cut a new
  one.

## Prerequisites

- **Release tags must be immutable by ruleset.** The resolve stage proves
  only that the tag's commit equals the source run's commit; it cannot tell
  that a tag was moved and then paired with a newer run of the publish
  workflow built from the new commit. Enforce a repository ruleset that
  forbids updating and deleting release tags (`v*`), as the
  [release security policy](release-security-policy.md) requires for
  same-bytes-same-version, before relying on recovery. The rules and their
  rollout are in [release-tag-protection.md](release-tag-protection.md).
- **Pin `tooling-ref`.** The reusable checks lgtm-ci tooling out at
  `tooling-ref` (required; the same SHA as the `uses:` line). Unlike the other
  reusables it does not default to `job.workflow_sha`, so the tooling an
  operator runs against an older release is always an explicit choice.
- **Homebrew re-dispatch** needs the `homebrew-dispatch-token` secret (a
  token with `actions: write` on the tap dispatch repository); the default
  `github.token` cannot dispatch workflows in another repository.

## Finding the inputs

```bash
# The original publish run (the one that failed):
gh run list --repo <owner>/<repo> --workflow publish-pypi-on-tag.yml --limit 5
# Its workflow, head SHA and artifacts (the resolve stage re-reads these
# from the API: the run must be a run of `source-workflow` and must have
# built the tag's commit):
gh run view <source-run-id> --repo <owner>/<repo> --json workflowName,headSha,conclusion
gh api "repos/<owner>/<repo>/actions/runs/<source-run-id>/artifacts" --jq '.artifacts[].name'
# Confirm the tag still points at that SHA (it must):
gh api "repos/<owner>/<repo>/commits/<tag>" --jq '.sha'
```

## Running a recovery

Wrap `reusable-release-recover.yml` in a `workflow_dispatch` workflow (see
[examples/release-recover.yml](../examples/release-recover.yml)). Always run
`dry-run: true` first:

- The dry run verifies the tag and the source run (this repository's publish
  workflow, same commit as the tag), verifies the downloaded artifacts
  (sha256 + attestation), probes every configured channel, and posts the
  missing set to the job summary. It changes nothing, and it leaves the
  release-failure issue open.
- The GitHub Release counts as complete only when every asset in the
  verified manifest is published with the same digest; a partial release is
  resumed (missing assets only).
- If the dry run reports a mismatch between a published asset's digest and
  the attested artifact — stop. That is tier three: cut a new patch version.
- This workflow uploads nothing to PyPI ([below](#resuming-pypi)) and cannot
  resume Docker: a missing image tag must be promoted from the original
  staging digests by hand for now. Either one, while missing, keeps the
  release-failure issue open.
- Otherwise re-run with `dry-run: false`. Only the missing channels run;
  complete channels are skipped, not re-run. npm and the GitHub Release
  resume through the same scripts the tag path uses (the #965 guard and
  `verify-artifacts` / `publish-set.sh` / `verify-published.sh` set, and
  `create-github-release.sh`), so the resume path cannot drift from the tag
  path. The npm resume is a live publish and applies the same fail-closed
  preconditions as the tag path: `npm-entry-workflows` must name the
  recovery entry workflow (registered as an npm trusted publisher),
  `signer-repo`/`signer-workflow` and the manifest must be set, and
  `npm-access` must be `public`. The Homebrew dispatch is re-sent only when
  the tap lacks the version.
- Dispatch the recovery from the **default branch**. It runs the
  default-branch workflow code (your dispatch workflow, plus lgtm-ci tooling
  at the pinned `tooling-ref`; never the tag), which is how a workflow fix
  merged after the release applies to it.

## Resuming PyPI

PyPI never accepts a filename twice, but it does accept new files for an
existing version. With `pypi-artifact-name` set, the plan stage compares every
wheel and sdist in that artifact's verified checksums manifest
(`pypi-checksums-file`) with PyPI's JSON API:

| PyPI shows                                       | Result                  |
| ------------------------------------------------ | ----------------------- |
| every attested file, same sha256                 | complete                |
| some or none of them, nothing else               | resumable, files listed |
| another digest, or a file the manifest lacks     | refused: tier three     |
| no usable answer, or a manifest it cannot assign | open, nothing uploaded  |

`pypi-package` takes several projects (`"my-package my-package-data"`). The
PyPI artifact must hold everything you upload to PyPI: every wheel must belong
to a listed project at the release version, every project needs a file, and no
filename may be listed twice, or the channel stays open. Without
`pypi-artifact-name` only the version's presence is probed, and a missing
version is not resumable; `release-artifact-name` alone changes nothing here,
because a GitHub Release may hold no Python file. A
filename that was uploaded and then deleted stays burned: the upload fails,
and that release is tier three.

Trusted Publishing must run in a caller-level job (#269), so the upload lives
in your entry workflow. [The example](../examples/release-recover.yml) runs:

1. `pypi-plan` — the plan stage, on a live run only; outputs
   `pypi-missing-files`, each file with its attested sha256.
2. `resume-pypi` — only on a live run with files missing, in the `pypi`
   environment: `prepare-pypi-upload` downloads the original run's artifact
   (`run-id`), copies those files (`only-files`) to a directory of their own,
   refuses any whose sha256 is not the planned one, and verifies their
   attestations; `pypa/gh-action-pypi-publish` uploads with
   `skip-existing: true`. Keep `|| '[]'` on `only-files`: GitHub can drop an
   output it takes for a secret, and an empty value would select all of
   `dist/`, while `[]` fails the step.
3. `recover` — the facade, which probes PyPI again (on a dry run it is the
   only job, and lists the missing files). It closes the release-failure issue
   only when nothing is missing.

`signer-workflow` must name the workflow that attested the files, the same one
in all three jobs: for `reusable-build-python-dist.yml` that is
[the reusable itself](python-release-publish.md#signer-identity), not your
publish workflow.

Register the entry workflow (environment `pypi`) as a second trusted publisher
of each PyPI project, as you do for npm.

On completion the recovery run updates the release-failure issue the notifier
(#964) opened with the outcome table, and closes it only when the run was
live and every detected-missing channel was resumed successfully.

### Stages and permissions (#1081)

`reusable-release-recover.yml` is a facade over two stages:

- `reusable-release-recover-plan.yml`, the read-only stage: tag gate,
  artifact download and verification, and channel detection. It needs
  `actions: read`, `attestations: read` (`gh attestation verify` in a private
  repository) and `contents: read`. Its outputs `missing`,
  `missing-count` and `unresumable` carry the detected sets.
- `reusable-release-recover-resume.yml`, the internal stage: the per-channel
  resume jobs and the record job, with every write scope and the Homebrew
  token.

GitHub validates the facade's whole permission union before any `if:`
runs, so a dispatch workflow calling the facade grants the resume scopes
even for `dry-run: true`. To check what a recovery would do without granting
any write scope, call the plan stage directly. It takes the same `tag`,
`source-run-id`, `source-workflow`, `tooling-ref` and channel inputs, and
writes nothing, including no issue comment. The check names gain a segment:
`<job> / Plan / Resolve tag, artifacts, and channels`, `<job> / Resume / …`
(see [migration/v0.77.md](migration/v0.77.md)).

## Retention window

Recovery needs the original artifacts. Release-artifact retention defaults to
**90 days** (`reusable-build-python-dist.yml` `artifact-retention-days`,
`reusable-build-rust-binaries.yml` `retention-days`); a recovery attempt past
the window fails at the download step — at that point the only copies are the
published ones and a tier-three release is the only option. Consumer-local
build workflows must set the same 90-day retention to keep tier 2 available.
