# Release tag protection

Who may create, move and delete release tags in the lgtm-hq publishing repositories, the
GitHub rulesets that enforce it, and what to do when a release goes wrong. Tracked in
[#1752](https://github.com/lgtm-hq/lgtm-ci/issues/1752).

**Status.** This page is the policy and the inventory it rests on. On 30 December 2026 the
rulesets below are not applied anywhere. They are first proven in a throwaway repository, then
applied one repository at a time, each time after the owner has seen that repository's exact
rules. Deployment environments and registry settings are not changed by this policy.

## Why

Anyone with write access can push, move or delete a tag today. A version tag is what callers
resolve to a commit, what [release recovery](release-recovery.md) trusts, and in most
repositories what starts publication. A tag that moves makes the same version mean two
different things.

## The policy

| Tag kind                  | Examples                   | Create      | Move        | Delete |
| ------------------------- | -------------------------- | ----------- | ----------- | ------ |
| Version tag               | `v1.2.3`                   | release App | nobody      | nobody |
| Prerelease tag            | `v1.2.3rc1`, `v1.2.3-rc.1` | release App | nobody      | nobody |
| Other version family      | `actions-v2.0.0`           | release App | nobody      | nobody |
| Moving tag (floating tag) | `v0`, `v1`                 | release App | release App | nobody |
| Any other tag             | any name not listed above  | release App | nobody      | nobody |

- "Nobody" includes the release App, administrators and the owner.
- The release App is the GitHub App the release workflows use to write tags and releases. A
  workflow run mints a short-lived token from the App's key.
- A moving tag moves only to a stable version of its own major line that is already published,
  forwards on a release and backwards only as a recorded rollback.
- A tag name that was published once is never used again for something else.

## Inventory

Read through the GitHub API and from each repository's workflow files on 30 December 2026.
The tagger name inside an annotated tag (often `github-actions[bot]`) is only a label that
git writes. The account that pushed a tag is the one the tag-triggered workflow runs name as
their actor. Where no workflow starts on a tag (lgtm-ci, ai-skills, hass-turbo-themes), the
table rests on the token the tag workflow uses for the push.

| Repository             | Tags                                            | Who pushes them                                             | A version tag push starts                         | Ready |
| ---------------------- | ----------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------------- | ----- |
| lgtm-ci                | versions, `v0`                                  | release App                                                 | nothing                                           | yes   |
| py-lintro              | versions, prereleases, `actions-v*`, `v0`, `v1` | release App; prereleases and `actions-v*` by other accounts | PyPI, npm, images, binaries, Homebrew, the mirror | no    |
| winnow                 | versions, `v0`                                  | release App                                                 | PyPI, image, GitHub Release                       | yes   |
| turbo-themes           | versions                                        | release App                                                 | npm, RubyGems, PyPI, GitHub Release               | yes   |
| Rustume                | versions, `v0`                                  | release App                                                 | image, binaries, GitHub Release                   | yes   |
| podex                  | versions, `v0`                                  | release App                                                 | images, SBOM                                      | yes   |
| ai-skills              | versions, `v0`                                  | release App                                                 | nothing; the GitHub Release starts the builds     | yes   |
| hass-turbo-themes      | versions, `v0`                                  | release App                                                 | nothing; the GitHub Release starts the builds     | yes   |
| holy-grail             | versions                                        | the job's own token                                         | nothing                                           | no    |
| One private repository | versions, `v0`                                  | release App                                                 | release assets                                    | yes   |

Three more private repositories carry one tag each and have no release workflow. Two
generated repositories, a mirror and a marketplace, receive tags from another repository's
workflow through a token of their own; they are not part of this rollout.

Only ai-skills has a tag rule today. It covers `refs/tags/v*` and lets the release App
bypass all of it, so the App can also move or delete a version tag there. The rules below
replace it.

**Not ready** means the rules would stop that repository's releases:

- **py-lintro.** Checkpoint prerelease tags are pushed by hand, and `actions-v*` tags are
  pushed from a maintainer's machine by another App. Both have to be created by the release
  App in a workflow before the rules are applied. Its publish workflow also starts on any tag
  that contains two dots, so an unknown tag reaches the publish workflow.
- **holy-grail.** The job's own token creates the tag and deletes it again when the GitHub
  Release fails. A tag pushed with the job token cannot be told apart from any other workflow
  in the repository, so it has to move to the release App, and the delete has to go.

## The rulesets

A bypass in a ruleset covers every rule in it, so one ruleset cannot let the App create a tag
and still stop it from moving that tag. Rulesets that match the same tag add up, and an actor
skips only the rulesets that list it. That gives four small rulesets, one per operation:

| Ruleset                | Matches                       | Blocks                | Bypass      |
| ---------------------- | ----------------------------- | --------------------- | ----------- |
| `tags-create`          | every tag                     | creation              | release App |
| `tags-delete`          | every tag                     | deletion              | nobody      |
| `tags-version-move`    | every tag except a moving tag | update and force push | nobody      |
| `tags-moving-tag-move` | moving tags only              | update and force push | release App |

A moving tag is matched as `refs/tags/v[0-9]` and `refs/tags/v[0-9][0-9]`: a `v` and one or
two digits. Everything else, including prereleases, `actions-v*` and names nobody has thought
of yet, falls under "every tag except a moving tag" and is locked as soon as it exists.
"Update" blocks any push to an existing tag, forced or not; "force push" is listed as well so
that neither depends on the other. The payloads are kept with the rollout record on the issue
and are read back from GitHub, not stored here ([org-rulesets.md](org-rulesets.md)).

### What rulesets cannot do

- **Check where a moving tag goes.** A ruleset sees who pushes, not whether the target is a
  published, stable version of the same major line. Today the shared tag workflow checks a part
  of it: it stays within the major line and never moves the tag back behind a newer release, also
  on a re-run. It does not wait until the registries have published, and it has no rollback step.
  Both are follow-up work.
- **Tell one workflow from another.** The bypass names the App. Any workflow in the
  repository that can read the App's key can act as the App.
- **Limit the names the App may create.** Tag name patterns are a GitHub Enterprise feature;
  the workflow has to refuse an unexpected name.
- **Try the rules without enforcing them.** Evaluate mode is also Enterprise only. The
  throwaway repository is the trial.
- **Stop an administrator.** Whoever can administer a repository, a person or an App with
  that permission, can change or switch off a ruleset. The ruleset history shows every change.

## Immutable releases

GitHub's release immutability locks a published GitHub Release: its tag cannot move or be
deleted while the release exists, its assets cannot change, and the tag name cannot be used
again even after the release is deleted. It is a repository or organisation setting,
available for these repositories, and applies only to releases published after it is turned
on. On 30 December 2026 it is on in py-lintro only.

It does not replace the rulesets:

| Question                                        | Rulesets | Immutable releases |
| ----------------------------------------------- | -------- | ------------------ |
| Who may create a tag                            | yes      | no                 |
| Tag locked between its push and its release     | yes      | no                 |
| Tags that never get a release                   | yes      | no                 |
| Assets cannot be swapped                        | no       | yes                |
| Tag name cannot be reused after a deletion      | no       | yes                |
| Still holds when someone switches a ruleset off | no       | yes                |

Use both where the release flow allows it. A moving tag must never get a GitHub Release, or
it could no longer move. A workflow that attaches files after publishing the release (SBOMs,
manifests, late binaries) fails under immutability, and so does resuming a release with
missing assets; such a repository first has to publish its release as a draft, attach
everything, then publish. Turning the setting on is a separate decision per repository.

## Recovery

The tag stays where it is in every case. Tiers are those of the
[release security policy](release-security-policy.md).

With `skip-if-unchanged: true`, an existing tag skips both the GitHub Release and the moving
tag. Re-running a job keeps the original inputs. For the first two cases below, the caller workflow
must expose the input or change its value. Start a new run on the original release commit with
`skip-if-unchanged: false` (the default). Verify the commit and version before starting it.

| Situation                                           | What to do                                                                                           | Who             |
| --------------------------------------------------- | ---------------------------------------------------------------------------------------------------- | --------------- |
| Tag pushed, job failed before the GitHub Release    | Start the recovery run above. The tag step accepts the existing tag on the same commit.              | any maintainer  |
| Tag pushed, moving tag not moved                    | Start the recovery run above. The tag moves only if no newer release exists.                         | any maintainer  |
| Some channels published, others missing             | Run [release recovery](release-recovery.md) from the default branch: dry run first, then live.       | any maintainer  |
| Published bytes differ, or artifacts expired        | Release a new patch version. The old tag stays.                                                      | release process |
| Tag on the wrong commit, something published        | Release a new patch version and mark the bad one (yank, deprecate, release note). The old tag stays. | release process |
| Tag on the wrong commit, nothing published anywhere | Prefer a new patch version. Deleting the tag needs an exception.                                     | owner           |
| Moving tag points at a bad release                  | Release a fixed version, which moves it forward. A rollback needs the release App or an exception.   | release process |
| Prerelease failed                                   | Abandon it and cut the next prerelease. Prereleases are never recovered.                             | release process |

## Exceptions

Only the owner decides on a ruleset, so only the owner grants an exception. Others may hold
the rights to change one, automation included; without the owner's approval on an issue they do
not. An exception is a short, narrow edit that is undone the same day:

1. Record it on an issue first: the owner's approval, who acts, the operation, the exact tag
   name, and when it ends.
2. The owner adds that one tag name, for example `refs/tags/v1.2.3`, to the exclude list of
   the one ruleset that blocks the operation. No pattern, no new bypass actor, no disabled
   ruleset.
3. The named person does the one operation.
4. The owner removes the exclusion and reads the ruleset back. The ruleset history and the
   issue are the audit trail.

A tag with an immutable release cannot be excepted this way, which is intended.

## Checking for drift

All read-only. Compare the output with the rollout record; any difference is drift to report.

```bash
# Tag rulesets that apply to a repository, organisation rulesets included
gh api "repos/<owner>/<repo>/rulesets?includes_parents=true" \
  --jq '.[] | select(.target == "tag") | [.id, .name, .enforcement] | @tsv'
# One ruleset in full, and who changed it
gh api "repos/<owner>/<repo>/rulesets/<id>" --jq '{conditions, rules, bypass_actors}'
gh api "repos/<owner>/<repo>/rulesets/<id>/history" \
  --jq '.[] | [.updated_at, .actor.type, .actor.id] | @tsv'
# Release immutability, and whether a moving tag has a release (it must not)
gh api "repos/<owner>/<repo>/immutable-releases"
gh api "repos/<owner>/<repo>/releases/tags/v0" --jq '.immutable'
# Who really pushed a tag: the actor of the runs it started
gh api "repos/<owner>/<repo>/actions/runs?event=push&branch=<tag>" \
  --jq '.workflow_runs[] | [.name, .actor.login] | @tsv'
# Deployment environments and the refs they accept
gh api "repos/<owner>/<repo>/environments" --jq '.environments[] | [.name, .protection_rules]'
```
