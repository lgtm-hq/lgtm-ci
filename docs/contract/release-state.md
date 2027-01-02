# Live release state, duplicate-PR guard and recovery (#910) {#version-pr-live-state}

<!-- Begin guidance -->

See the [version PR workflow](../reference/reusable-release-version-pr.md).

**Which commit a run computes on.** `prepare` (or `version-pr` when no
`version-update-script` is set) reads the default branch tip and every tag
from origin at the start of the run (`resolve-release-base.sh`) and computes
on that tip, not on the event commit. A re-run of an old run, or a run whose
pending slot was taken by a newer one, therefore computes on the newest tip
by itself. Tags are mirrored locally (added, moved or pruned to match origin;
nothing is written to origin) and a shallow checkout is deepened first.

**Binding.** `prepare` hands its base to the hook job, which checks out
exactly that commit, and to `version-pr`, which checks it out too
(`EXPECTED_BASE`), so the hook's diff applies to the commit it was built on.
`version-pr` never rebuilds. "Revalidate before publishing" reads the branch,
the tags and the open PRs again and publishes only when the default branch is
still the base.

**When the default branch moves.** Before or after publication, the run can
hand over to a higher-numbered instance of the same workflow on that branch
that is running, queued, or pending behind this run in a concurrency group. It
checks that the new head is the live tip and contains the move, that the
release path is unchanged, and that any open version PR has auto-merge off and
is outside the merge queue. It requests no review and publishes nothing
further. A delayed PR head gets three more reads, over 14 seconds, only for the exact
pre-update commit while Git shows the new commit.

The summary links the run that took over. This confirms a handover only.
If the linked run later fails or is cancelled, the original stays green.
Check Actions for a later run that refreshed the version PR. If none exists,
re-run all jobs of the release workflow before merging. A cancellation alone may
produce no failure issue.

Only an unchanged, single unconditional call with static inputs and the
default skip pattern qualifies; `secrets: inherit` is fine. A caller whose
release job has an `if:` or an expression in its inputs (such as
`urgent-release` in the [release window example](../guides/release-window.md)),
that has a word starting with `*` in them (a YAML alias), or that has other jobs
beside it, keeps the red result. A re-run could repeat only failed jobs, so only
a first attempt can take over. Pushes without a release window can hand over to
pushes, and scheduled runs to scheduled runs. Other cases, including an
unreadable queue or an unconfirmed successor, keep the red result below.

**A version PR that stays behind its branch.** GitHub can miss a push: the branch
moves, and the PR keeps its earlier commit for good (#2219). "Revalidate before
publishing" then waits 30 seconds once, before it reads the default branch, the
tags and the releases. The head of the branch must be the workflow's own signed
release commit. A PR that has caught up is refreshed as usual. One that has not is
closed with a comment, after its auto-merge was turned off and when neither it nor
its branch has moved. The run publishes a new PR from exactly the commit it has
checked, for every caller through "Publish version PR from the validated head", and
links it on the closed one. Approvals stay on the closed PR, so the new one may need
a fresh one. A title, a text, labels and reviewers that somebody set by hand are not
carried over either. A draft is not replaced: the run is red with
`version-pr-is-a-draft`.

A commit by anybody else is never overwritten: the run is red with
`release-branch-moved`, and its message says what to do with the branch. Running all
jobs again does not help there until the branch is gone. The last look and the
closing are two requests. A push between them finds its PR closed, but its commit
stays on the branch, and the run is red.

**Release commits are recognised by subject only**: `chore(release): version
X.Y.Z`, optionally followed by the PR number in parentheses, `(#n)`. Squash
merges (either squash-title setting: the version PR's title and its single
commit subject are the same) and rebase merges keep that subject.
**Repositories that merge version PRs with merge commits are not supported.**
The tip is then `Merge pull request …`, which neither this workflow nor
`reusable-release-auto-tag.yml` recognises, so no tag is created by itself.
Every later version-PR run finds the untagged release commit in its history
and stops red (`release-pending`) until someone tags that release commit by
hand. Use squash or rebase merges for version PRs.

**Green outcomes without a PR** (each states its reason in the summary):

| Outcome                            | Positive finding                                                                                                                                                                 |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `already-tagged`                   | the tag for the version is on a commit that contains the base                                                                                                                    |
| `already-released`                 | exactly one release commit for the version landed after the base and contains it                                                                                                 |
| `unchanged`                        | the workflow's own PR already has the base as parent and the same tree (as git would commit it, line-ending conversion included); it is still verified, reviewed and auto-merged |
| queued and unchanged               | as `unchanged`, and the PR is in the merge queue; it is left as it is                                                                                                            |
| `merged`                           | the workflow's own PR already merged with the commit this run published                                                                                                          |
| `closed-tagged`, `closed-released` | after publication, the version shipped in a commit that contains the base: the workflow's own PR is closed                                                                       |
| release commit at the tip          | tagged on that commit, or the only release commit for its version (the tag will include everything before it)                                                                    |

The last two rows and `already-released` rest on the tag being created for
that release commit. `reusable-release-auto-tag.yml` reports a failed tagging
run through its own failure issue (`report-failures`). If the auto-tag workflow
never runs for a merged release commit (not configured, filtered out, or its
run is cancelled), the version-PR runs report the missing tag, see
[Release commit without a tag](#release-commit-without-a-tag).

**Red outcomes and recovery.** Every failure prints an `::error` annotation
and writes a `failure-reason` step output; the summary names it and never
reads as a skip. Once the `version-pr` job has identified its own PR, a red
run turns that PR's auto-merge off and reads it back as off:

- the pre-publication and post-publication checks do so on their own red
  exits, also when the step is cancelled with INT or TERM;
- the step "Hold auto-merge off after a failure" does so after any other
  failing step up to and including Write summary. It acts on the PR known
  last (publication's number, else revalidation's, else the first check's);
  if publication failed without returning a number, it looks the own PR up by
  this run's release branch.

With `auto-merge: true`, the separate job `hold-auto-merge` ("Hold auto-merge
off after a red run", #910) covers what `version-pr`'s own hold cannot: the
final "Recheck harden-runner agent" failing (it must stay `version-pr`'s last
step, #1203), a cancelled or killed `version-pr`, a failed tooling restore, a
red or cancelled `prepare` or hook job, and a run cancelled before
`version-pr` started. It runs on `always()` whenever `version-pr` did not
succeed or an upstream job failed or was cancelled; a green run, the no-hook
path and an unneeded hook never start it, and a caller without `auto-merge`
never gets it. A `version-pr` that GitHub replaces while it waits in the
concurrency group (a newer run queued behind a running one) counts as
cancelled and starts the hold too, so on a busy repository the job also runs
after such routine cancellations.

It knows no PR number: it lists every open own version PR (release App
author, head `<release-branch-prefix><tag-prefix><version>` in this
repository, base the default branch), re-reads each one's identity right
before turning auto-merge off and reads it back as off. An own PR is never
merged, closed, converted to draft or dequeued: it stays open and ready with
auto-merge off until a later eligible green run that reaches "Enable
auto-merge" enables it again (a green run that does not reach that step, for
example a minor or major bump of an `auto-merge-patch-only` caller, leaves
it off), or someone merges it by hand under the repository's rules.

A transient GitHub failure gets one more attempt, for the PR list and for
each PR's read, write and read-back. gh's error output is classified line by
line, by the form of each line, never by the caller's context or by a word
found in a repository name, URL or local path:

- a permission refusal or authentication error (`Resource not accessible`,
  `Bad credentials`, `Requires authentication`, `Must have admin rights`) or
  a local `permission denied` (for example an unreadable gh configuration
  file), on any line, is terminal, whatever else the output says;
- GitHub's primary rate limit (`API rate limit exceeded`) is terminal: GitHub
  says not to retry before the reset, which can be an hour away;
- GitHub's secondary rate limit, a 403 or 429 (200 or 403 for GraphQL) that
  GitHub tells apart only by its message ("exceeded a secondary rate limit"),
  is retried after 60 seconds, the minimum wait GitHub documents when no
  `retry-after` header is visible. It counts only on a line in one of gh's
  API error forms (`gh: …`, `HTTP <code>: … (<url>)`, `GraphQL: …`);
- a 5xx in gh's own forms (`gh: HTTP 5xx`, `gh: … (HTTP 5xx)`,
  `HTTP 5xx: … (<url>)`) is retried after 5 seconds;
- a dropped connection or timeout is retried after 5 seconds when the line has
  Go's transport form, `<Method> "<url>": <cause>`, and the cause ends with
  `EOF` (also `unexpected EOF`), `i/o timeout`, `TLS handshake timeout`,
  `context deadline exceeded` (with or without
  `(Client.Timeout exceeded while awaiting headers)`) or
  `connection reset by peer`, or is HTTP/2's
  `http2: server sent GOAWAY and closed the connection`, or the line is exactly
  `unexpected EOF` (gh's form for a response cut off after its headers);
- anything else, a bare 403 or 429 included, cannot be told from a refusal
  and is terminal.

Every attempt re-reads queue, identity and state first, so a write whose
reply was lost is confirmed by reading. A malformed reply or a PR that is no
longer the workflow's own is never retried. The job tries every own PR and is
red when any of them was not held. Its annotations name each PR:

| Annotation                                                     | Meaning                                                                                                                                                                                                           |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `version PR queued`                                            | the PR is in the merge queue and can still merge from it. Found before the write: nothing was written. Found by the read after the write: auto-merge is off, but the PR stayed queued. Never dequeued or requeued |
| `auto-merge still on`                                          | GitHub refused the write or the read-back still shows auto-merge on; GitHub's message is quoted                                                                                                                   |
| `auto-merge state unknown`                                     | GitHub failed transiently on both attempts for that PR                                                                                                                                                            |
| `not the workflow's own PR`                                    | the fresh read no longer matches author, head repository, head branch or base; the PR was left untouched                                                                                                          |
| `merge queue unreadable`, `version PR unreadable`              | a read failed or came back malformed; never read as "not queued" or "off"                                                                                                                                         |
| `pull request lookup failed`, `pull request lookup unreadable` | the PR list could not be read, or an own PR's head is the prefix plus something that is not a version (left untouched, named after the valid PRs were held)                                                       |

The job mints its own release App token, scoped to the calling repository,
with `contents: write` and `pull-requests: write`, never `workflows`; its
workflow token has `contents: read`. GitHub refuses
`disablePullRequestAutoMerge` (as it refuses enabling) to an installation
token without `contents: write`: live runs 46597037577 and 46597652982 on #910
showed `Resource not accessible by integration (disablePullRequestAutoMerge)`
with `contents: read`, and the hold working with `contents: write`. That
grant carries branch and merge authority the job does not use; it is
acceptable because the job runs no caller code and no artifact, checks out
only the pinned lgtm-ci tooling behind the divergence guard, starts from the
`github-minimal` egress baseline (with any caller `allowed-endpoints` /
`allowed-endpoints-mode` override, #2287), mints the token only for its one
hold step, and `version-pr` already holds the same grant in the same run.
Converting the
PR to draft, converting and marking it ready again, or closing it would work
with `pull-requests: write`, and were rejected: they change what callers see,
and a push to a draft PR skips lgtm-ci's test workflows by default
(`draft-pr-skip`), so a later green run could let an untested commit merge.
The job ends with its own harden-runner recheck. It is outside `version-pr`'s
concurrency group, so a newer run's pending `version-pr` cannot cancel it; it
may therefore turn off auto-merge that a newer concurrent run just enabled,
and the PR then waits for a later eligible green run that reaches "Enable
auto-merge". A failed or
cancelled hold is reported by `report-release-failure` (when
`report-failures` is on).

This is recovery, not a guarantee. Not covered:

- a merge that happens before the hold runs: GitHub can merge an
  auto-merge PR as soon as its requirements pass, and nothing undoes a merge;
- the `hold-auto-merge` job itself failing (token mint, API, confirming
  "off"), being cancelled or being killed; its own final recheck failing after
  it turned auto-merge off leaves the hold in place;
- a PR in the merge queue: it is reported red, and can still merge from the
  queue unless someone removes it;
- a PR retargeted between a hold's read and its write;
- own PRs opened under an earlier `release-branch-prefix` or `tag-prefix`:
  the job looks only for the current prefix. When several packages in one
  repository use prefixes where one is a prefix of another, a red run of one
  can also hold or name the other's PR (fail-safe: that package's next green
  run enables it again).

Only a merge rule on the caller's side can guarantee that a red run's PR does
not merge, for example a required check that a red run never satisfies.
`prepare` holds only a read-only token, so it does not decide an own PR for
another version or several own PRs; it passes the conflict on, builds no hook,
and `version-pr` holds and fails. If confirming that auto-merge is off itself
fails, the run says so (`auto-merge-still-on` or `auto-merge state unknown`)
and nothing more is promised; the step's `failure-reason` keeps the original
reason first (for example `default-branch-moved, then auto-merge-still-on`).
A cancellation before `version-pr` starts is left to `hold-auto-merge` (with
`auto-merge: true`).

| `failure-reason`                                                                                                                                                                                             | Meaning                                                                                                                                                                                       | Recovery                                                  |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| `default-branch-moved` (before publication, from "Revalidate before publishing")                                                                                                                             | the default branch moved after the version was computed; nothing was published; auto-merge was turned off on any own version PR                                                               | Re-run all jobs                                           |
| `default-branch-moved` (after publication, from "Verify published version PR")                                                                                                                               | the default branch moved after this run published: a **stale version PR is open**, with auto-merge off and no review requested                                                                | Re-run all jobs; the next run refreshes that PR           |
| `release-pending`                                                                                                                                                                                            | an untagged release commit for the version is already in the history                                                                                                                          | Re-run all jobs once the tag exists                       |
| `version-calculation-failed`                                                                                                                                                                                 | the version could not be calculated, for example because the history could not be read; nothing was published                                                                                 | fix what the step names, then re-run all jobs             |
| `ambiguous-release`                                                                                                                                                                                          | two untagged release commits for one version                                                                                                                                                  | Re-run all jobs once the tag exists                       |
| `version-tagged-elsewhere`, `divergent-release-tag`, `default-branch-rewritten`                                                                                                                              | a tag or the branch does not contain the base                                                                                                                                                 | fix the tag or branch, then re-run all jobs               |
| `other-version-pr-open`                                                                                                                                                                                      | the workflow's own PR for another (smaller) version is open. It does not hold the commits since its base, and merging it would ship them under that version. Auto-merge was turned off on it. | **Close** that PR (do not merge it), then re-run all jobs |
| `several-version-prs-open`                                                                                                                                                                                   | more than one own version PR; auto-merge was turned off on all of them                                                                                                                        | close all but one, then re-run all jobs                   |
| `release-branch-occupied`                                                                                                                                                                                    | a PR that is not the workflow's own is open from the release branch, into any base; it was not changed                                                                                        | close it or move it, then re-run all jobs                 |
| `not-the-workflows-own-pr`                                                                                                                                                                                   | a PR the workflow had identified as its own is now someone else's or targets another base; it was left untouched                                                                              | check that PR, then re-run all jobs                       |
| `stale-version-pr-queued`                                                                                                                                                                                    | the own PR is queued but does not hold this run's changes; auto-merge was turned off on it                                                                                                    | remove it from the queue, then re-run all jobs            |
| `merge-queue-unreadable`, `pull-request-lookup-failed`, `pull-request-lookup-unreadable`, `remote-unreadable`, `history-unreadable`, `history-incomplete`, `release-tag-unreadable`, `version-pr-unreadable` | a read failed or returned malformed data; it is never read as "none"                                                                                                                          | re-run all jobs                                           |
| `git-filter-configured`                                                                                                                                                                                      | a git filter driver is configured in the repository's own `.git/config` (see Git LFS below)                                                                                                   | remove it from the runner workspace's repository config   |
| `release-branch-moved`, `release-branch-unreadable`, `version-pr-on-wrong-base`, `release-branch-missing`                                                                                                    | the version PR's branch is not what this run read or published; auto-merge was turned off on the own PR                                                                                       | re-run all jobs                                           |
| `auto-merge-still-on`                                                                                                                                                                                        | turning auto-merge off could not be confirmed: **auto-merge may still be on**                                                                                                                 | turn it off by hand on the named PR, then re-run all jobs |
| any other (`malformed-next-version`, `release-branch-mismatch`, `release-identity-unknown`, `release-base-…`, `prepared-tree-unreadable`, …)                                                                 | an input or local state is not what the workflow expects                                                                                                                                      | fix what the error names, then re-run all jobs            |

**"Re-run all jobs", not "Re-run failed jobs".** GitHub's "Re-run failed jobs"
keeps the outputs of jobs that succeeded. When `version-pr` failed and
`prepare` succeeded, it re-runs `version-pr` with the old base: the run reads
the moved branch again and fails the same way, without publishing. "Re-run
all jobs" runs `prepare` again, which computes on the current tip. Callers
without a `version-update-script` have no `prepare`; either button then
recomputes.

**Failure issues.** `report-release-failure` looks for one open issue per
branch and workflow (`fix(release): release automation failed on <branch>
(release-version-pr)`) and comments on it when found, so failures that happen
one after the other land as comments on one issue, whatever their reason.
This is best effort, not a guarantee: two runs that fail at the same time can
both find no issue and each open one. The comment does not carry the
`failure-reason`; the linked run does.

**Auto-merge.** Before the workflow changes its own PR's branch it turns
auto-merge off and reads it back as off. A red run after the PR is identified
does the same, and with `auto-merge: true` the `hold-auto-merge` job holds
every own PR after any red or cancelled run, with the exceptions listed under
"Not covered" above. "Enable
auto-merge" runs only after
the post-publication check passed and passes `--match-head-commit` with the
verified head, so GitHub refuses it if the branch changed. Each hold and each
close re-reads the PR and checks that it is still the workflow's own (author,
head, base) before writing; the read and the write are still two requests, so
a PR retargeted in between cannot be excluded.

What remains open is the **default branch**: from the moment auto-merge is
enabled until GitHub merges the PR (the whole check and review time, not only
the gap before the enable call), commits can land on the default branch. They
then ship inside that release but outside its changelog and version
computation, and nothing in this workflow reacts unless a later run reaches
the own-PR hold first. Only a rule on the caller's side closes this: "Require
branches to be up to date before merging" or a merge queue. This workflow
does not set or assume either.

**Credential boundary.** Checkout of the base and the tree comparison run in
steps with no token in their environment, with git hooks and fsmonitor off and
no global or system git config. Both refuse a filter driver configured in the
repository's config; the tree is then computed by `git add` into a temporary
index, so git's built-in conversions (`text`, `eol`, `working-tree-encoding`)
apply and no filter program can run. Network git calls get the token as a
per-process header. No step
adds or commits files with the token: the commit is made through the API from
the prepared tree.

**Git LFS.** On GitHub-hosted Ubuntu runners the `git-lfs` package's
post-install runs `git lfs install --system`, so `filter.lfs.*` is in the
**system** config; this workflow's checkouts do not set `lfs: true`, so
`actions/checkout` writes no `filter.lfs.*` into the repository config and
checks out with `GIT_LFS_SKIP_SMUDGE=1`. The token-free steps do not read
system config, so they never see that filter: LFS files stay pointer files,
as they already are after `actions/checkout`, and the PR's blobs are those
pointers. A self-hosted runner whose workspace was checked out earlier with
`lfs: true` (`git lfs install --local`) keeps `filter.lfs.*` in the
repository config; this workflow then stops red with `git-filter-configured`.

`DEFAULT_BRANCH` comes from `github.event.repository.default_branch`. On
github.com every event this workflow is started on carries the repository,
`schedule` included (scheduled run 49159145415 of this repository rendered
`github.event.repository.private`). An event that carries none leaves it
empty, and such a run fails red: `default-branch-unknown`, or
`version-pr-lookup-misconfigured` at "Decide release window" for a caller
that sets `release-window`.

## Release commit without a tag

Every caller hears about a merged release commit that has no tag. The newest ten
release commits of this tag family are checked right before a version PR is
published; a run that publishes nothing does not look.

| Where                         | Untagged release commit                                 | Result                       |
| ----------------------------- | ------------------------------------------------------- | ---------------------------- |
| the tip of the default branch | the commit of this run                                  | green, with a notice         |
| before publishing             | for the same version                                    | red, `release-pending`       |
| before publishing             | another version, `release-window` or `supersede` is set | red, `publish-in-flight`     |
| before publishing             | another version, neither is set                         | a warning and a summary line |

The last row does not stop the run: a repository can hold old release commits
that were never tagged. It leaves out a commit behind the newest release tag, so
the warning ends with the next tagged release. If GitHub does not say which pull
request a commit came from, the warning names it and says that it may belong to
another tag family.

To recover:

1. Find the auto-tag run of the named commit in Actions and re-run all its jobs.
   Do not dispatch a new run with `version`: that tags the newest commit.
2. If there is no such run, tag the commit by hand with the name from the message,
   then push that one tag:
   `git tag -a <tag> -m "Release <tag>" <commit>` and
   `git push origin refs/tags/<tag>`. A workflow that publishes on tags starts
   from this push.
3. Re-run all jobs of the version-PR run, so it computes from the new tag.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
