# Release window and bump changes (#1870) {#version-pr-release-window}

<!-- Begin guidance -->

See the [version PR workflow](../reference/reusable-release-version-pr.md).

Opt-in through `release-window` and `bump-change`
([usage](../guides/release-window.md)). The two inputs decide whether a run
publishes. How it does so is the same for every caller (#2219): the baseline is
recorded and compared, the release branch and the commit on it are checked, and
`publish-version-pr.sh` is the only publisher. Under the default inputs "Decide
release window" never runs, the PR check and the revalidation receive
`BUMP_CHANGE=refuse` and `PUBLISH_GUARD=false`, and the baseline step receives
`ONE_TAG=false`. `tests/python/test_release_version_pr_fold.py` compares the workflow
rendered with the defaults against a frozen projection, step by step.

**Window decision.** `decide-release-window.sh` runs in `prepare` and in
`version-pr`, before the release base is resolved, and writes nothing. It
decides from `github.event_name`, the inputs, `github.triggering_actor` and,
for an event that is neither `schedule` nor an authorized urgent dispatch, the
open own version PRs (release App author, head
`<release-branch-prefix><tag-prefix><version>` in this repository, base the
default branch). `proceed=false` skips "Calculate next version"; every later
step needs a computed version, so nothing is built, no hook job starts and no
candidate exists.

**Bound to the candidate.** With `reason=open-candidate` the step also
outputs `candidates`: `<number>:<version>:<head-sha>` for each open own PR.
"Check existing version PR" (both jobs) and "Revalidate before publishing"
receive the reason and the list and require the open own PRs to be exactly
those (`rs_require_same_candidates`); otherwise the step is red
(`release-candidate-changed`, or `release-candidate-unknown` for an empty
list) and no pull request is created. A scheduled or urgent run is not
bound. The only path from an open-candidate run to a new pull request is the
revalidation's own retirement of that candidate.

**Across the hook.** `prepare` exposes its decision as job outputs
(`window-proceed`, `window-reason`, `window-candidates`), and the window
step of `version-pr` receives them with `needs.prepare.result`. That step
does not decide afresh after a hook:

- `proceed=false` from `prepare` stays a no-op, because no hook diff was
  built for the run; an own PR that appeared in between belongs to the run
  that opened it;
- `reason=open-candidate` from `prepare`: the open own PRs must still be
  exactly `window-candidates`, same number, version and head. Then the step
  outputs `prepare`'s list, so every later step of the job is bound to the
  PR `prepare` saw. A candidate that was closed, merged, replaced by another
  PR or moved while the hook ran is red (`release-candidate-changed`); the
  job never adopts another PR and never reads the loss as a no-op;
- `scheduled` or `urgent` from `prepare`: the step must reach the same
  decision, else red (`release-window-changed`);
- a hand-over that is missing after a successful `prepare`, malformed, or
  contradicts itself is red (`release-window-unreadable`) and never read as
  "prepare did not run".

**Update only.** A run with `reason=open-candidate` updates the PR it was let
through for and opens none. "Revalidate before publishing" proves that PR unmodified
and outputs `expected-head`, and "Publish version PR from the validated head" does
the write (see **Publication**). That step
reads the PR right before it writes the branch and requires it open at
`expected-head`; a PR closed since, with or without its branch, is red
(`release-candidate-changed`) with nothing written and nothing opened. The
script refuses an open-candidate run that names neither a PR to update nor
a PR it retired.

**Release baseline.** For every caller `record-release-baseline.sh` runs right
before "Calculate next version" in both jobs, with no token and no fetch in between.
It outputs `baseline`, `<tag>@<commit>` for the newest stable `<tag-prefix>X.Y.Z` tag
reachable from the release base, or `none`. With `bump: auto-from-commits` it also
outputs `calculation`, the same for the tag the version is computed from, by the
calculation's own selection (`rs_calculation_tag`: the newest stable tag named
`vX.Y.Z` or bare `X.Y.Z` among the tags merged into the base, in git's descending
version order of the names, whatever `tag-prefix` is). With either opt-in
(`ONE_TAG=true`) the two must be the same tag at the same commit, or both absent.
Any other combination is red (`release-baseline-unsupported`): a prefix
other than `v` beside `v` or bare tags, or the default prefix in a
repository whose only version tags are bare. Without an opt-in they may differ. With
`bump: explicit` no tag enters the version and only the family's tag is read.
`version-pr` refuses readings other than those `prepare` recorded
(`needs.prepare.outputs.release-baseline` and `release-calculation`), before it applies the hook's
changes. The revalidation mirrors the tags again and compares each of the two with
itself; a tag that
appeared, moved or went away in either is red (`release-baseline-changed`),
a bare tag that arrives on a fixed base included. The comparison runs after
the checks of the version's own tag and of the default-branch tip, so a tag
that releases this very version is still the green `already-tagged`.

**Serialization.** Unchanged: `version-pr` runs in the per-repository group
`reusable-release-version-pr-<repository>` with `cancel-in-progress: false`.
A run that waited in the group reads the live tip, the tags and the open PRs
again before it writes.

**One candidate.** A caller with `bump-change: supersede` retires an obsolete
own PR in "Revalidate before publishing", after the default branch, the tags,
the release branch and the open PRs were read again and before anything is
published. The sequence is: the replacement's branch read from the server
and required to be absent or an earlier release commit of this workflow
(`rs_require_own_release_commit`), then (`rs_retire_obsolete_pr`) commit
list read and checked, merge-queue read, auto-merge off and read back,
identity and head re-read, close, read back as closed and not merged. Two own
version PRs open at once are never resolved by the workflow: that state is red
(`several-version-prs-open`), as before.

**Early hold.** For that obsolete PR, "Check existing version PR" reads the
merge queue before anything is built. Queued or unreadable is red in both
jobs. In `version-pr` (write token) it then runs the same sequence as the
`hold-auto-merge` job (`rs_hold_one_outside_queue`): queue read, auto-merge
off and read back, queue read again. `prepare` (`contents: read`,
`pull-requests: read`) cannot hold, and the hook job runs after it, so it
stops on what a hold would have to undo: after the queue it reads the PR
and is red when auto-merge is on (`version-pr-armed`), when the PR cannot be
read or comes back without its `auto_merge` field (`version-pr-unreadable`),
or when it is no longer the workflow's own. The hook job needs a successful
`prepare`, so it never starts beside an obsolete PR that is queued or armed.
The hook job itself is unchanged and holds no token. For a caller with
`auto-merge: true` the red run starts the existing `hold-auto-merge` job,
which turns auto-merge off with its own token; "Re-run all jobs" then goes
on. No token scope and no permission was added for this.

**Ownership proof.** "Unmodified" is what GitHub reports for the pull
request's commits (`GET /repos/{owner}/{repo}/pulls/{n}/commits`): exactly
one, equal to the PR head, whose message is `chore(release): version
<version>` and nothing else, and which is proven to be the App's. It is
checked before a PR is retired, before it is refreshed, before it is
reported `unchanged`, and once more after publication before the PR is
called `ready`. The proof is `commit.verification.verified` as
the boolean true, `author.login` as the release App's bot and `committer.login` as
the bot or `web-flow`. GitHub verifies a signature against the committer, so a
person's own signed commit that names the bot as author has that person as committer
and is refused, and a commit created through the API with a custom author is not
signed at all.

There is one exception (`rs_server_signs`). On a server other than github.com and
`*.ghe.com`, a commit it reports with `verification.verified: false` and
`verification.reason: unsigned` counts when `author.id` and `committer.id` are both
the id of the bot account (`GET /users/{bot}`). This proof is weaker than a signature,
and "Verify published version PR" says so in the log and the job summary.
An id that cannot be read is red
(`release-identity-unknown`). Every other reason, a commit object without a
`verification` field and an empty event list prove nothing on any server
(`version-pr-modified`). The event list is not read.

A release branch with no open pull request is checked through
`GET /repos/{owner}/{repo}/commits/{sha}` and accepted only with that same
proof, with the release message alone and exactly one parent that is in the
history of the release base; otherwise `release-branch-occupied`.

**Publication.** Every run publishes through `publish-version-pr.sh` ("Publish
version PR from the validated head"), with its own pre-publish agent
recheck. The script uploads the prepared tree through the Git data
API (blobs, then the tree, whose SHA must equal the prepared tree) and
creates the commit through the API with no author or committer so GitHub
signs it for the App. The reply must pass the ownership proof, with the one
exception above; anything else is red (`release-commit-not-signed`) before any ref
points at the commit. It then fetches that commit, reads
the pull request it is to update (own, open, at `expected-head`), checks that no
other pull request is open from the branch, whatever its base is, and moves
the branch with `git push --porcelain
--force-with-lease=<branch>:<expected>`, where `<expected>` is the
revalidation's `expected-head`: empty (the branch must not exist) or one
commit. The server applies the condition under its lock on the ref. The
write counts only when git's status line for the ref says it was created
(`*`, for an expected absent branch) or moved (`+` or a space): for a
branch that already points at the commit being pushed, git prints `=` ("up
to date"), sends nothing, applies no condition and exits 0, which the script
reads as a branch it did not write (`release-branch-moved`). Two
publications of one tree on one base within the same second build that
identical commit. It then reads the pull request again as own and open and
updates it by number, or opens one when it had none to update, adds the
labels, and outputs `pull-request-number`, `pull-request-head-sha`,
`pull-request-url` and `pull-request-operation`.

"Verify published version PR" applies the ownership proof to the published PR before
it reports `ready`, which gates the review request and auto-merge. A failure
there is red and turns auto-merge off.

**Publish in flight.** With either opt-in, the revalidation lists the newest
ten release commits in the history of the release base whose
`<tag-prefix><version>` tag does not exist (`rs_unpublished_releases`), and
asks GitHub which pull request each came from
(`GET /repos/{owner}/{repo}/commits/{sha}/pulls`, every page). The newest
stable tag is no cutoff: a release commit behind a later tagged release is
looked at like one after it. One that came from this family's release
branch, or from no pull request at all, is a publish in flight and stops the
run red. One that came only from other branches is another tag family's
release and is ignored. A commit whose message only quotes a release subject
below its first line is not a release commit. Release commits older than the
newest ten are not looked at.

| `failure-reason`                                                                                                 | Meaning                                                                                                                                                                                                                                               | Recovery                                                                                              |
| ---------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `urgent-release-not-authorized`                                                                                  | `urgent-release` was passed by an actor who is not in `urgent-release-actors`, or the list is empty. The step read and wrote nothing; with `auto-merge: true` the red run's `hold-auto-merge` job then turns auto-merge off on an open own version PR | a listed actor dispatches, or wait for the window                                                     |
| `urgent-release-refused`                                                                                         | `urgent-release` on an event other than `workflow_dispatch`, or with no triggering actor                                                                                                                                                              | pass the caller's dispatch input only                                                                 |
| `urgent-release-misconfigured`                                                                                   | `urgent-release` without `release-window`, a value that is not a boolean, or an entry of `urgent-release-actors` that is not a login                                                                                                                  | fix the caller's inputs                                                                               |
| `release-window-unknown`, `bump-change-unknown`, `bump-mode-unknown`                                             | an input value the workflow does not support                                                                                                                                                                                                          | use `scheduled` or leave empty; use `refuse` or `supersede`; use `auto-from-commits` or `explicit`    |
| `release-window-unreadable`, `release-window-changed`                                                            | `version-pr` could not be bound to the window decision of `prepare`: it is missing, malformed or contradictory, or the two jobs decide differently. Nothing was done                                                                                  | re-run all jobs                                                                                       |
| `version-pr-modified`                                                                                            | the own version PR holds a commit that is not proven to be the workflow's (a second commit, another message, another author, or no verified signature of the App). Its branch was not changed; auto-merge was turned off                              | move those changes to the default branch through their own PR, close it and delete its branch, re-run |
| `version-pr-is-a-draft`                                                                                          | the own version PR was to be closed (it is out of date, or its version is released already), and it is a draft, or GitHub did not say whether it is. It was not closed                                                                                | mark it as ready for review, or close it, then re-run all jobs                                        |
| `version-pr-queued` (from "Check existing version PR" or "Revalidate before publishing")                         | the obsolete PR is in the merge queue and can still merge from it. It was not closed or dequeued, and nothing was built or published                                                                                                                  | remove it from the queue, then re-run all jobs                                                        |
| `version-pr-armed` (from "Check existing version PR" in `prepare`)                                               | the obsolete PR has auto-merge on and the hook job would run beside it; this job cannot turn it off. Nothing was built; the hook did not start                                                                                                        | let the red run's hold job turn it off, or turn it off by hand; then re-run all jobs                  |
| `obsolete-version-pr-merged`                                                                                     | the obsolete PR merged while it was being retired. Nothing was published                                                                                                                                                                              | re-run all jobs once its tag exists                                                                   |
| `version-pr-close-failed`                                                                                        | GitHub refused to close the obsolete PR, or it is still open after the close. Auto-merge is off on it; nothing was published                                                                                                                          | re-run all jobs                                                                                       |
| `publish-in-flight`                                                                                              | a release of this tag family is merged and not tagged yet, among the newest ten release commits. Nothing was published                                                                                                                                | re-run all jobs once the tag exists; tag an abandoned release's commit by hand                        |
| `release-lookup-failed`, `release-lookup-unreadable`                                                             | the pull requests of an untagged release commit could not be read; never read as "nothing in flight"                                                                                                                                                  | re-run all jobs                                                                                       |
| `release-baseline-changed`                                                                                       | the newest release tag of this family, the tag the automatic version is computed from, or the commit either points at, is not what it was when the version was computed. Nothing was published                                                        | re-run all jobs: the version is computed again from the current tag                                   |
| `release-baseline-unsupported`                                                                                   | with `bump: auto-from-commits`: the version would be computed from another tag than the family's newest one. Nothing was computed                                                                                                                     | use `bump: explicit`, or tag releases with the family's prefix                                        |
| `release-baseline-unreadable`                                                                                    | the publish guard is on and no baseline, or a malformed one, reached the step                                                                                                                                                                         | re-run all jobs                                                                                       |
| `release-candidate-changed`, `release-candidate-unknown`                                                         | the run is outside its window and the version PR it went on for is no longer the open one (or none was named): at the window step after a hook, at the PR check, at the revalidation, or right before the branch write. No pull request was created   | the next window, or an urgent dispatch                                                                |
| `release-branch-occupied`                                                                                        | another PR is open from the release branch, into any base, or the branch has no open version PR and its head is not provably an earlier release commit of the workflow. It was not overwritten and nothing was retired                                | close that PR, move what the branch holds elsewhere, delete or rename the branch, re-run all jobs     |
| `release-branch-moved`                                                                                           | the release branch is not in the state the revalidation saw (a commit was added, the branch was replaced, created or deleted, or it already holds the commit this run built). It was not overwritten and no pull request was opened or updated        | look at the branch, then re-run all jobs                                                              |
| `release-commit-not-signed`                                                                                      | GitHub did not report the release commit as verified, or reported no verification. The branch was not written                                                                                                                                         | re-run all jobs; on another server look at the reason in the log                                      |
| `release-identity-unknown`                                                                                       | the server does not sign and did not tell the id of the release App's bot account. The branch was not written                                                                                                                                         | re-run all jobs; if it stays, check that the App's bot account can be read                            |
| `version-pr-not-open`                                                                                            | the pull request the publication was to update is closed. Its branch was not written, or was not followed by any pull request write; none was opened                                                                                                  | rerun scheduled or authorized urgent runs. For outside-window pushes, see below                       |
| `prepared-tree-mismatch`, `release-commit-upload-failed`, `release-commit-failed`, `release-branch-write-failed` | the publication step could not store the prepared tree or the commit, or GitHub refused the branch update for another reason. The branch was not written                                                                                              | re-run all jobs                                                                                       |
| `version-pr-creation-failed`, `version-pr-update-failed`, `version-pr-label-failed`                              | the branch was written and the pull request could not be opened, updated or labelled. "Hold auto-merge off after a failure" holds an own PR on the branch                                                                                             | rerun all jobs if a candidate remains open. If creation failed, see below                             |

If an outside-window push retired the candidate and failed to open its replacement,
rerunning the push cannot create a PR. The same applies if the candidate closed before
the update. Wait for the next scheduled window or use an authorized urgent dispatch.
For a scheduled or authorized urgent run, rerun all jobs.

Green outcomes added: `outside-window` (no version PR is created), and a
publication that reports `superseded-pr` with the retired PR's number, also for a PR
that stayed [behind its branch](release-state.md#version-pr-live-state). A
failed "Link superseded version PR" is a warning (`superseded PR not
linked`), not a red run: the closing comment already links the replacement's
branch.

**Not covered.** As in the section above, the read and the write of the hold
and of the close are separate requests, so a PR retargeted in between cannot
be excluded. Between the retirement and the publication no version PR is
open; a run killed there leaves that state until the next window or an urgent
dispatch. The retired PR's branch is not deleted, and nothing stops a person
from reopening and merging a retired PR by hand.

The hold on an obsolete PR starts when a run reaches it. From the merge that
made the PR stale until then, the PR is still armed. With a
`version-update-script`, `prepare` stops before the hook on a PR that is
queued or armed at that moment; a PR that someone arms or queues after that
read is held only by `version-pr`, after the hook. A stale PR for the same
version (a refresh) is not stopped on before the hook at all. Only a rule on
the caller's default branch that requires branches to be up to date before
merging keeps a stale version PR from merging in that time; a merge queue
does not. See "Merge-time protection" in the
[usage](../guides/release-window.md).

The branch write is conditional; the pull request write after it is not part
of the same operation. A commit that reaches the branch after the write is
kept (nothing writes the branch again in that run) and shows up in the
post-publication check as a head other than the published one. A pull
request that is closed between the read before the write and the write
itself leaves its branch at the new commit with no open pull request: none
is opened for it, and the next run refuses or replaces that branch by the
ownership proof.

The publish-in-flight scan is bounded to the newest ten release commits. A
release commit from before a repository tagged its releases as
`<tag-prefix><version>` that falls inside that bound stops every run until
its tag exists; older ones are not seen. The calculation tag is read with
the pattern and order of `latest_stable_tag`; a test pins the two together,
but a runner whose global git configuration changes version ordering
(`versionsort.suffix`) could make the calculation pick another tag than the
one recorded here. The opt-in paths, and a server that does not sign, have run
against a local git remote and a stubbed API only.

Canonical preset definitions live in `scripts/ci/lib/egress/presets.sh`;
after editing them run `bash scripts/ci/egress/sync-workflow-presets.sh` so
every reusable's embedded map matches (the BATS contract test fails otherwise).

Do **not** use `.lgtm-ci-egress` sparse checkouts for the composite.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
