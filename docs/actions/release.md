# Release actions

Semantic version calculation, changelog generation, tag/release
creation, and signed bot commits. See
[release-changelog.md](../release-changelog.md) for the Keep a Changelog
migration and [reusable-workflows.md](../reusable-workflows.md#release) for
the two-stage release model these actions back.

Release actions typically need `contents: write` for creating tags/releases
and uploading GitHub Release assets. `packages: write` is only needed for
GitHub Packages publishing such as GHCR.

## calculate-version

Calculate the next semantic version based on conventional commits.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/calculate-version@<sha> # vX.Y.Z
  with:
    max-bump: "minor" # optional, clamp max bump type
```

**Outputs:** `current-version`, `next-version`, `bump-type`,
`release-needed`.

## generate-changelog

Generate a changelog from conventional commits.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/generate-changelog@<sha> # vX.Y.Z
  with:
    version: "1.2.0" # optional
    format: "full" # full, simple, or with-type
```

**Outputs:** `changelog` (Markdown).

## create-release-tag

Create an annotated git tag for a release.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/create-release-tag@<sha> # vX.Y.Z
  with:
    version: "1.2.0"
    push: "true" # push tag to origin
```

**Outputs:** `tag-name`, `tag-sha`, `commit-sha`, `version`, `already-released`.

`already-released` is `true` when the tag is already on an ancestor of `HEAD` and
both that commit and `HEAD` have a `chore(release): version X.Y.Z` (or
`prepare vX.Y.Z`) subject for the requested version. Nothing is tagged or pushed,
and `commit-sha` is the tagged commit. Any other existing tag off `HEAD` fails the
step. Check out with `fetch-depth: 0` so ancestry can be determined.

## create-github-release

Create a GitHub release with changelog and optional assets.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/create-github-release@<sha> # vX.Y.Z
  with:
    tag: "v1.2.0"
    draft: "false"
    prerelease: "false"
    files: "dist/*.tar.gz dist/*.whl" # optional
    token: ${{ steps.app-token.outputs.token }} # optional, see note below
```

> By default, `token` uses the built-in `GITHUB_TOKEN`. Events created by
> `GITHUB_TOKEN` do not trigger other workflows. If downstream workflows
> need to react to `release:published`, pass a GitHub App installation
> token or PAT instead.

**Outputs:** `release-url`, `release-id`.

## create-signed-commit

Create a GitHub-signed commit from working-tree files through the GraphQL
`createCommitOnBranch` mutation, so bot commits made with a GitHub App token
satisfy `required_signatures`. `mode: append` adds one commit on top of an
existing branch and fails cleanly if its head moved past `expected-head`.
`mode: reset` makes the branch exactly `base` plus this commit: the commit is
made on a temporary branch and the target is moved to it in one step. The
default branch is never reset.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/create-signed-commit@<sha> # vX.Y.Z
  with:
    token: ${{ steps.app-token.outputs.token }}
    branch: renovate/foo
    mode: append # append or reset
    expected-head: ${{ github.event.pull_request.head.sha }} # append only
    message: "chore(deps): pin tools candidate digest"
    files: |
      Dockerfile
```

**Outputs:** `commit-sha`, `commit-url`. See the
[action README](../../.github/actions/create-signed-commit/README.md) for both
modes, the bot author email form, and `createCommitOnBranch` limits.
