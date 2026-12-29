# Release

<!-- Begin guidance -->

[Wire the version PR and auto-tag jobs](release-examples.md), then choose a
[release window](release-window.md) or configure a [version hook](version-hook.md).

`reusable-release-version-pr.yml` generates Keep a Changelog section headings
(`Added` / `Changed` / `Fixed`) as of v0.43.1. If your pin predates that, see
[release-changelog.md](../release-changelog.md) for the consumer migration guide
(minimum pin, heading mapping, MD024 lint note).

A repository without a `CHANGELOG.md` does not need to create one first: the
`Update CHANGELOG.md` step seeds a Keep a Changelog header with an empty
`## [Unreleased]` section and writes the first release into it, so the file
appears in the same version PR as its first entry (#1092). Under
`egress-policy: block` the default `egress-preset: release-version-pr` already
covers the registries the ecosystem bumps reach (PyPI for `ecosystems: python`
/ kind `pep621`, rustup and crates.io for `ecosystems: rust`), so selecting an
ecosystem needs no `allowed-endpoints` (#1093).

`catalog-release-notes: true` (default `false`) merges the
`catalog/catalog.yml` diff since the previous stable tag into the generated
section: entries added or removed, tier changes, and inputs, outputs and entry
points newly deprecated or removed, each as a `**catalog**` bullet under
`Added`, `Changed`, `Deprecated` or `Removed` (#1082). It is meant for
repositories that keep an lgtm-ci support catalog; lgtm-ci's own version PR
sets it. Nothing is added when either release has no catalog.

**Live release state (#910).** A run computes on the default branch tip and
tags read from origin when it starts, not on the commit that triggered it, so
a re-run of an old run recomputes on the newest tip. Before publishing it
reads the branch, tags and open PRs again and opens no duplicate: an already
tagged or released version, or the workflow's own unchanged PR, is a green
no-op. If the branch moves, the summary links the newer run taking over
when the workflow can prove a safe handover. Otherwise it fails and asks
you to **re-run all jobs**. Only the
release App's own PR counts as the version PR (author `<app-slug>[bot]`, head
`<release-branch-prefix><tag-prefix><version>` in this repository, base the
default branch): a PR from anyone else with the same title no longer
suppresses the run, and one on the release branch stops it red. An own PR for
the same version is refreshed (auto-merge is turned off first and enabled
again only after the post-publication check, bound to the verified head); an
own PR for another version gets auto-merge turned off and stops the run red,
naming it: close that PR (merging it would ship the newer commits under its
smaller version) and re-run all jobs; a caller that sets `bump-change:
supersede` has the workflow retire it instead
([Release window and bump changes](release-window.md)). Once the job has identified its own
PR, a red run turns its auto-merge off and confirms it. With `auto-merge:
true`, a separate job, `hold-auto-merge`, also runs after any red or
cancelled run (including a failed final harden-runner recheck, a killed or
cancelled `version-pr`, a `version-pr` replaced while pending in its
concurrency group, and a failure before the PR is identified) and turns
auto-merge off on every own version PR, which stays open until a later
eligible green run that reaches "Enable auto-merge" enables it again. It
uses its own release App token, scoped to the calling repository, with
`contents: write` and
`pull-requests: write` (GitHub refuses to turn auto-merge off without contents
write; the job runs no caller code). A 5xx, a dropped connection or timeout,
and GitHub's secondary rate limit get one more attempt; a refusal never does
(the classification is in the contract). A PR already in the merge queue is
reported red, never dequeued. It stays outside `version-pr`'s concurrency
group, so it may turn off auto-merge a newer concurrent run just enabled.
This is recovery, not a guarantee: a merge before the hold runs, the hold job
itself failing or being cancelled, a queued PR and a retarget between read
and write stay open (listed in the contract), and only a merge rule on the
caller's side can guarantee a red run's PR does not merge. Release commits
are recognised by subject only:
merge version PRs with squash or rebase; merge commits are not supported.
Every outcome, its `failure-reason` and its recovery are listed in
[workflow-contract.md](../contract/release-state.md). From the
moment auto-merge is enabled until GitHub merges, commits can still land on
the default branch and ship outside the release's changelog; to close that,
require branches to be up to date before merging, or use a merge queue.

`reusable-release-version-pr.yml` also covers what the removed
`reusable-release-multi-ecosystem.yml` did, through optional inputs whose
defaults keep version-pr's own behaviour (#1356). A caller that passes none
of them gets the same steps, PR and version as before:

| Input            | Effect when set                                                                 |
| ---------------- | ------------------------------------------------------------------------------- |
| `bump`           | `explicit` uses `version` instead of conventional commits                       |
| `version`        | Semver for `bump: explicit` (optional `v` prefix)                               |
| `prerelease-tag` | Appends `-<tag>` to the next version (`rc.1` → `1.2.3-rc.1`)                    |
| `changelog`      | `false` skips `Generate changelog` and `Update CHANGELOG.md`                    |
| `manifests`      | JSON `{path: kind}` (`npm`, `raw`, `gemspec`, `pep621`), run after `ecosystems` |

With the default `bump` and an empty `prerelease-tag`, the version still comes
from `calculate-version.sh` and `max-bump`. Otherwise the step runs
`resolve-multi-ecosystem-version.sh`, which wraps it. `manifests` uses the same
`_manifests_runner.sh` the removed multi-ecosystem workflow used, in the
token-free hook job and in `version-pr`, and can be combined with `ecosystems`. Before any
update, every manifest path must be relative, free of `..`, reached through no
symlink, and resolve inside the checkout but outside `.git` and
`.lgtm-ci-tooling`; otherwise the step fails with an `::error` naming the path.
An empty `manifests` skips the manifest update; with no `ecosystems` and no
`version-update-script` either, the version PR then carries only the changelog.
With `changelog: false` the PR body shows `_No changelog entries._` under
Changelog.

```yaml
jobs:
  version-pr:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-version-pr.yml@<sha>
    permissions:
      actions: read
      contents: write
      issues: write
      pull-requests: write
    with:
      manifests: '{"package.json":"npm","VERSION":"raw"}'
      prerelease-tag: rc.1
    secrets: inherit
```

`request-workflows-permission` (boolean, default `true`, on
`reusable-release-version-pr.yml`) decides whether the version-PR App token
asks for `workflows: write` next to `contents: write` and
`pull-requests: write` (#1449). The default needs the
App to hold `Workflows: Read and write`; without it the job fails at
`Create GitHub App installation token`. Set `false` for an App that does not
hold it. The `Refuse workflow file changes` step then fails the job, before
the version PR is published, if an updater or the hook diff changed anything
under `.github/workflows/`, and the error names the path. One risk with
`false` is unproven: a leftover version-PR branch that is force-moved across
workflow changes on the default branch may be refused by GitHub. See
[workflow-contract.md](../workflow-contract.md) and
[migration/v0.94.md](../migration/v0.94.md).

When release automation fails on the default branch, the follow-up
`report-release-failure` job runs two steps in order: it first writes release
trigger context to the job step summary, then creates or updates a deduplicated
GitHub issue with failed step details. Set `report-failures: false` to disable
both actions. See [workflow-contract.md](../workflow-contract.md) for inputs.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)

[Back to Reusable Workflows](../reusable-workflows.md)
