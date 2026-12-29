# Release window and bump changes (#1870) {#release-window}

<!-- Begin guidance -->

See the [version PR workflow](../reference/reusable-release-version-pr.md).

Two opt-in inputs let a caller batch releases instead of opening a version PR
for every merge. Without them nothing changes: the defaults (`release-window:
""`, `bump-change: refuse`) keep every step, condition and output of a run as
it was.

| Input                   | Effect                                                                                                                                                                           |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `release-window`        | `scheduled`: only a `schedule` event, or an authorized urgent dispatch, opens a version PR. Any other event is a green no-op unless an own version PR is already open            |
| `urgent-release`        | Bypass the window for this `workflow_dispatch` run. Refused unless `github.triggering_actor` is listed in `urgent-release-actors`                                                |
| `urgent-release-actors` | Logins allowed to use `urgent-release`, separated by commas or spaces. Empty authorizes nobody                                                                                   |
| `bump-change`           | `supersede`: when the computed version is higher than the open version PR's, retire that PR (auto-merge off, closed with a link) and publish one replacement for the new version |

**Scheduling is the caller's.** The reusable workflow cannot add a trigger to
its caller, so the caller owns the cron line. A daily window with an urgent
override:

```yaml
name: Release Version PR

"on":
  schedule:
    # The daily window: 06:00 UTC. Without a `timezone` key, cron runs in UTC.
    - cron: "0 6 * * *"
  # Keeps an open version PR current between windows (refreshes it, or
  # retires and replaces it when the bump grew); opens none when none is open.
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      urgent:
        description: Bypass the daily window (listed actors only)
        type: boolean
        default: false

concurrency:
  group: release-version-pr-${{ github.repository }}
  cancel-in-progress: false

jobs:
  version-pr:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-release-version-pr.yml@<sha>
    permissions:
      contents: write
      pull-requests: write
      actions: read
      issues: write
    with:
      release-window: scheduled
      bump-change: supersede
      urgent-release: ${{ github.event_name == 'workflow_dispatch' && inputs.urgent }}
      urgent-release-actors: "alice bob"
    secrets: inherit
```

**What a run does with `release-window: scheduled`.** The step "Decide
release window" runs first, before the release base is read:

| Event                                                         | No own version PR open                      | An own version PR is open                                                                              |
| ------------------------------------------------------------- | ------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `schedule`                                                    | computes; opens the PR if one is due        | refreshes, supersedes or leaves it unchanged                                                           |
| `workflow_dispatch` with `urgent-release`, actor listed       | as `schedule`                               | as `schedule`                                                                                          |
| `workflow_dispatch` with `urgent-release`, actor not listed   | **red** at the window step; nothing to hold | **red** at the window step; with `auto-merge: true` the `hold-auto-merge` job turns its auto-merge off |
| any other (`push`, `workflow_run`, plain `workflow_dispatch`) | green no-op: "outside release window"       | proceeds for that PR only: refreshes or supersedes it, and stops red if it is closed or replaced since |

So several merges before the window produce no version PR and no release
branch, and the window then opens exactly one PR on the current tip of the
default branch, holding all of them. A window with no releasable commit opens
nothing ("no releasable commits found"). A run that proceeds goes through
exactly the checks of a run without a window: the window decides when a PR is
created and relaxes nothing.

A run that proceeds on another event does so for the version PR the window
step saw, and for nothing else. The step hands that PR's number, version and
head to the later steps, and both "Check existing version PR" and
"Revalidate before publishing" compare them with the open PRs again. When
that PR was closed, merged, replaced or moved in between, the run stops red
(`release-candidate-changed`) and creates nothing: opening a version PR
belongs to the window. The one exception is the run's own doing: with
`bump-change: supersede` it retires that very PR and then publishes its
replacement.

Two things make that binding hold to the end. With a
`version-update-script`, the `prepare` job hands the PR it saw (number,
version and head) and its window decision to the `version-pr` job, which
runs after the hook: that job does not read a list of its own. If the PR was
closed while the hook ran, or another one was opened in its place, the run
stops red at the window step (`release-candidate-changed`); it never adopts
the other PR and never treats the loss as "nothing to do". And a refresh
outside the window is an update of that one PR by its number: the run
publishes through `publish-version-pr.sh` (see **Publication from the
validated state only** below), which requires the PR to be open at the
validated head right before it writes the branch and never opens a pull
request in its place. A PR that is closed in that last moment, with its
branch left behind, gets nothing written and nothing recreated.

The refusal of an unlisted actor happens in the window step, which reads and
writes nothing. The run is red all the same, and for a caller with
`auto-merge: true` every red run starts the `hold-auto-merge` job: it turns
auto-merge off on an open own version PR, and the next green run turns it on
again.

Keep the `push` trigger. Once a version PR is open, a later merge makes it
stale: merged as it is, it would ship that commit outside its changelog and
possibly under too low a version. A push run refreshes or supersedes the open
PR at once. Without the trigger the PR stays stale until the next window, and
only a rule on the caller's side ("Require branches to be up to date before
merging", or a merge queue) keeps it from merging.

**Time zone.** A schedule runs in UTC unless its entry names a zone: add
`timezone: "Europe/Berlin"` (any IANA name) under the `cron` line, and the
window keeps its local time through daylight saving changes. A time in the
hour that spring skips starts at the next valid time
([workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onschedule)).
Without the key, write the window in UTC and accept that its local time moves
by an hour twice a year. GitHub Enterprise Server documents `timezone` in
3.23; older server versions were not checked.

GitHub may start a scheduled run late, or drop it under load. A late run
still counts, because the event decides, not the clock. A dropped run opens
nothing: the commits wait for the next window, or a listed actor dispatches
the workflow with `urgent`.

**Urgent override.** `urgent-release` bypasses the timing only. The run still
resolves the live base, computes the version from the last published tag,
revalidates before publishing and verifies the PR afterwards. It is accepted
on `workflow_dispatch` only, and only for an actor in `urgent-release-actors`
(compared without case; an App is listed as `<slug>[bot]`). The actor is
`github.triggering_actor`, so re-running someone else's urgent run is
authorized again on its own. Every use is logged: a `urgent release` notice
and a summary line name the actor and the run. An unauthorized request fails
red at the window step before the release state is read, and the next
scheduled run proceeds as usual. GitHub lets anyone with write access dispatch
a workflow; keep the list in the workflow file, where a change is reviewed, or
in a repository variable, which only an administrator can change. With
`auto-merge: true`, a red run (a refused urgent dispatch included) starts the
`hold-auto-merge` job, which turns auto-merge off on an open own version PR
until the next green run enables it again.

**Bump changes (`bump-change: supersede`).** A version PR for `0.120.1` is
open and a feature lands: the next run computes `0.121.0`. With the default
`refuse` the run stops red (`other-version-pr-open`) and someone closes the
PR by hand. With `supersede` the run does it.

First it keeps the obsolete PR from merging while the replacement is built.
"Check existing version PR" reads that PR's merge queue state before
anything expensive runs (the hook job, the changelog, the updaters). A PR
that is in the queue, or whose queue state cannot be read, stops the run red
at once (`version-pr-queued`, `merge-queue-unreadable`): it can merge from
the queue whatever its auto-merge says, and the workflow never removes a PR
from the queue. In the `version-pr` job the step then turns auto-merge off,
reads it back as off and reads the queue once more.

With a `version-update-script` that first check runs in the `prepare` job,
whose token is read-only, and the hook job runs after it for as long as the
caller's hook takes. `prepare` cannot turn auto-merge off, so it stops
instead: an obsolete PR whose auto-merge is on, or whose state cannot be
read, ends the run red before the hook starts (`version-pr-armed`,
`version-pr-unreadable`). The hook therefore only ever runs beside an
obsolete PR that is neither queued nor armed. For a caller with
`auto-merge: true` the red run starts the `hold-auto-merge` job, which turns
auto-merge off with its own token; **re-run all jobs** and the run goes on.
A caller without `auto-merge: true` whose PR was armed by hand turns it off
by hand. **Merge-time protection** below says what these holds cannot
cover.

The retirement itself happens in "Revalidate before publishing", right
before the replacement is published and after the live state was read again:

1. it reads the replacement's branch on the server. The branch must not
   exist, or hold nothing but an earlier release commit of this workflow
   (for example from a version PR someone closed by hand). A branch with
   anything else on it, and no pull request to explain it, stops the run
   (`release-branch-occupied`) before the open PR is touched;
2. it proves the open PR unmodified: exactly one commit, the PR head, with
   the release message and nothing after it, and proven to be the release
   App's (see below);
3. it refuses a PR in the merge queue, which could still merge from there;
4. it turns auto-merge off, reads it back as off, and reads the merge queue
   once more;
5. it closes the PR with a comment that names the new version and links the
   replacement's branch, and reads it back as closed and not merged;
6. only then is one PR for the new version published, verified and (when
   configured) given auto-merge. A later step adds the replacement's number
   to the retired PR.

Any failure on the way leaves nothing published and the old PR with
auto-merge off. Only a lower stable version is superseded: a PR for a higher
version, or a prerelease on either side, is refused as before. With
`supersede` an own PR for the same version is also refreshed, or reported
unchanged, only while it is unmodified; one that holds a commit the workflow
did not write is refused (`version-pr-modified`) and its branch is never
overwritten. The retired PR's branch is left in place.

**Whose commit it is.** A commit's author is whatever its writer typed, so
the bot's name and the release subject prove nothing. With `supersede` a
commit counts as the workflow's own only when GitHub reports its signature
as verified and both its author and its committer are the release App's bot
(or GitHub's `web-flow` as committer). GitHub signs a commit that way only
when it was created through the API with the App's token and no custom
author, which is how the workflow publishes.

That signature is the only proof, on every server. An unsigned commit that
names the bot, a commit for which GitHub reports no verification at all, and
a pull request whose event history is empty or clean prove nothing about who
wrote the head: a writer can put an unsigned commit with the bot's name and
the release subject on the branch before the pull request exists, and no
event of that pull request records it. Without the verified signature the
workflow does not refresh a version PR, does not overwrite a release branch,
does not retire an obsolete PR and does not call a PR unchanged or ready; it
stops red (`version-pr-modified`, `release-branch-occupied`) and leaves the
PR or branch to a person.

**GitHub Enterprise Server without web commit signing.** Such an instance
signs nothing an App creates, so the proof above can never be given there.
`bump-change: supersede`, and the refresh of an open version PR outside a
release window, do not work on it: the publication step refuses to write a
commit GitHub did not verify (`release-commit-not-signed`), and an existing
version PR is refused as unproven. With `release-window: scheduled` alone,
a scheduled run still publishes through the `create-pull-request` action as
a caller without the inputs does, but every other run that finds a version
PR open ends red (`version-pr-modified`) without touching it. Turn on web
commit signing for the instance, or leave both inputs unset there.

**Publication from the validated state only.** A `supersede` caller's
version PR, and the refresh of an open version PR by a run outside its
release window, are published by `publish-version-pr.sh`, not by the
`create-pull-request` action, which writes the release branch with whatever
is there at that moment and opens a pull request when it finds none. The
script makes the same signed commit through the API and:

- requires GitHub's reply to say the commit is verified before anything
  points at it. A reply that says false, or holds no verification, stops the
  step red (`release-commit-not-signed`) with the branch unwritten. There is
  no warning-and-continue and no exception for any server;
- for an update, reads the pull request right before the write: it must
  still be the workflow's own, open, at the head that was validated;
- moves the branch only if it is still in the state the revalidation saw:
  not there yet, or at exactly the head that was checked. GitHub applies
  that condition itself, under its own lock on the branch;
- takes git's own report as the proof that the branch was written, not its
  exit status. When the branch already points at the very commit being
  pushed (two publications within one second build the same commit object),
  git sends nothing, asks the server for no condition and exits 0; the
  script reads that as a branch someone else wrote and stops
  (`release-branch-moved`);
- updates that pull request by its number, or opens one when there was none
  to update. A run outside its window opens one only as the replacement of
  a PR it retired itself.

A commit that reached the branch in between is not overwritten: the run
stops red (`release-branch-moved`), and the next run sees a PR that holds
more than the workflow's commit and refuses it. The post-publication check
then reads the PR's commits from GitHub once more and hands the PR to review
and auto-merge only with the verified signature of the release App on its
one commit. A caller without `supersede` keeps the action and its behaviour
for every run inside its window, and a caller with neither input for every
run.

Both opt-ins also turn on two guards against publishing beside another
release. **Publish in flight:** when a release commit of the same tag family
is merged and its tag does not exist yet, the run stops red
(`publish-in-flight`) instead of computing a version beside it. The newest
ten release commits of the default branch are looked at, on both sides of
the newest tag: a later release that already has its tag proves nothing
about an earlier one that is still waiting for its own, so `1.1.0` merged
and untagged is found behind a tagged `1.2.0`. A release commit that no pull
request explains counts as in flight. Recovery is the tag: finish that
release, or tag its commit by hand if it was abandoned. **Release
baseline:** the run records the newest release tag and its commit right
before it computes the version, and compares them again before it publishes.
A release that was tagged in between (its version PR merged earlier, the tag
arrived while this run prepared) would otherwise appear a second time in
this run's changelog, with every other check reading the new, shorter range
as clean; the run stops red (`release-baseline-changed`) instead. Re-run all
jobs in both cases: the version is computed again from the current tag.

The baseline is also the tag the version is computed from, and that is
checked, not assumed. The automatic version (`bump: auto-from-commits`)
starts at the newest stable tag named `vX.Y.Z` or bare `X.Y.Z`, whatever
`tag-prefix` is; the changelog and the release checks start at the newest
`<tag-prefix>X.Y.Z` tag. With either opt-in the run requires both to be the
same tag at the same commit (or both absent) and stops red otherwise
(`release-baseline-unsupported`), before anything is computed. Before it
publishes it reads both again: a bare tag that arrived while the run
prepared changes what the version would be computed from and is red like
any other change (`release-baseline-changed`).

**Merge-time protection.** The holds above are the workflow's best effort,
not a guarantee. Between a merge to the
default branch and the moment a run turns auto-merge off, an open version PR
is still armed, and it is stale from that merge on. With a
`version-update-script` the `prepare` job holds a read-only token: it stops
the run before the hook when the obsolete PR is queued, armed or unreadable,
so the hook does not run beside a PR that can merge on its own. What it
cannot see is a PR that someone arms or queues after that read, while the
hook runs; the `version-pr` job holds it again before it builds anything,
but not sooner. A stale version PR for the same version (a refresh, not a
bump change) is not stopped on in `prepare` either. Only the caller's branch
rules close these gaps:

- **Require branches to be up to date before merging** on the default
  branch. A version PR built on an older tip then cannot merge, by hand or
  by auto-merge, until a run has refreshed it. Callers that use
  `auto-merge: true` with a release window or `supersede` should set it.
- **A merge queue does not replace that rule.** The queue rebuilds a PR on
  the newest tip without asking whether its version and changelog still fit,
  and a PR already in the queue merges with auto-merge off. That is why a
  queued obsolete PR stops the run instead of being retired, and why someone
  has to take it out of the queue by hand.

**Several tag families in one repository.** A caller that also releases
another family (for example `tag-prefix: actions-v`) keeps that family's
timing: own version PRs are matched by `<release-branch-prefix><tag-prefix>`,
the release baseline and the publish guard read this family's tags only, and
the guard ignores a release commit that came from another family's release
branch. The window of one family never creates, refreshes, retires or delays
the other's PR.

The automatic version (`bump: auto-from-commits`) is narrower than that: it
is computed from the newest stable `vX.Y.Z` (or bare `X.Y.Z`) tag whatever
`tag-prefix` is set, so it follows a family's own tags only for the default
`tag-prefix: v`. Tags with another prefix never enter it, which is what
keeps a `v` family's version independent of an `actions-v` family's
releases. A family with another prefix is not computed from its own tags,
and with a release window or `bump-change: supersede` that combination is
refused, not tolerated: the run stops red at "Record release baseline"
(`release-baseline-unsupported`) whenever the tag the version would be
computed from is not the family's newest tag. Give such a family its
version with `bump: explicit`. The same refusal meets the default prefix
`v` in a repository whose only version tags are bare (`1.0.0`): tag the
releases `v1.0.0`, or use `tag-prefix: ""`.

**Recovery.** Every state below is safe to leave: nothing wrong can merge or
be tagged from it.

| State                                                                                     | What is there                                                                    | Recovery                                                                                                                    |
| ----------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| A scheduled run failed before publishing (`default-branch-moved`, `publish-in-flight`, …) | nothing published                                                                | **Re-run all jobs** of that run: the event is still `schedule`                                                              |
| GitHub dropped the scheduled run                                                          | nothing; the commits wait                                                        | the next window, or an urgent dispatch                                                                                      |
| Interrupted after the old PR's auto-merge was turned off                                  | old PR open, auto-merge off                                                      | any next run: an open own PR makes every event proceed, and the retirement is repeated from a fresh read                    |
| Interrupted between retirement and replacement                                            | old PR closed, no version PR open                                                | the next window or an urgent dispatch publishes the replacement; re-running a `push` run does not, it is outside the window |
| `version-pr-modified`                                                                     | the PR untouched, auto-merge off                                                 | move its extra changes to the default branch through their own PR, close it and delete its branch, then re-run              |
| `release-baseline-changed`                                                                | nothing published                                                                | a release was tagged while the run prepared: **re-run all jobs**, the version is computed again from that tag               |
| `release-candidate-changed`                                                               | nothing published; no version PR was created, also not after a hook              | the PR the run was keeping current was closed or replaced: the next window or an urgent dispatch opens one                  |
| `version-pr-queued`                                                                       | the obsolete PR in the merge queue, untouched; nothing built                     | take it out of the queue by hand, then re-run all jobs                                                                      |
| `version-pr-armed`                                                                        | the obsolete PR with auto-merge on, untouched; the hook did not start            | with `auto-merge: true` the red run's hold job turns it off; otherwise turn it off by hand. Then re-run all jobs            |
| `release-commit-not-signed`                                                               | nothing published; the release branch was not written                            | the server did not verify the App's commit: turn on web commit signing, or use `bump-change: refuse` without the window     |
| `release-baseline-unsupported`                                                            | nothing computed or published                                                    | the version would start at another tag than the family's newest: use `bump: explicit`, or tag with the family's prefix      |
| `version-pr-not-open`                                                                     | the PR to update was closed; its branch was not written and none was opened      | rerun scheduled or authorized urgent runs. Outside-window pushes need the next window or an authorized urgent dispatch      |
| `publish-in-flight`                                                                       | nothing published; a release of this family is merged and not tagged             | finish that release or tag its commit; then re-run all jobs                                                                 |
| `release-branch-occupied`                                                                 | a release branch with no pull request that the workflow did not write; untouched | move what it holds elsewhere, delete or rename the branch, then re-run all jobs                                             |
| `release-branch-moved`                                                                    | the release branch changed after the validation; it was not overwritten          | look at what is on the branch, then re-run all jobs: the run refuses a PR that holds more than its own commit               |
| `obsolete-version-pr-merged`                                                              | the old version's release commit is on the default branch                        | let it be tagged, then re-run: the next version is computed from that tag                                                   |
| Unauthorized urgent dispatch                                                              | nothing published; auto-merge off with `auto-merge: true`                        | a listed actor dispatches, or wait for the window                                                                           |

**Rollback.** Remove `release-window` and `bump-change` (and the `schedule`
trigger and dispatch input, if nothing else uses them). The next run behaves
as before the opt-in: no state is stored anywhere, and an open version PR is
handled by the unchanged checks.

The outcomes and `failure-reason` values are in the
[contract](../contract/release-window.md).

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)

[Back to Reusable Workflows](../reusable-workflows.md)
