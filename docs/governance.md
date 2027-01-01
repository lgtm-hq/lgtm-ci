# Governance: inclusion, tiers, pinning, deprecation and removal

How lgtm-ci changes what callers depend on, and what a caller can rely on in
return. The rules exist because a June breaking rename (#281/#282) was still
being migrated by four lgtm-hq consumers in October (#285, #1051–#1054):
nothing said who the consumers were, a floating `v0` carried the break to
everyone at once, and the deprecation window was a guess. Here the window is
a checked condition: an input, output or entry point leaves lgtm-ci when
every known consumer has stopped using it, or when an exception naming the
approving issue is recorded. **Time alone is never enough.**

- [Inclusion: what belongs in lgtm-ci](#inclusion-what-belongs-in-lgtm-ci)
- [Support tiers](#support-tiers)
- [Pinning](#pinning)
- [Deprecation lifecycle](#deprecation-lifecycle)
- [Known consumers](#known-consumers)
- [Removal gate](#removal-gate)
- [Release notes](#release-notes)
- [Commands](#commands)

## Inclusion: what belongs in lgtm-ci

lgtm-ci is where shared CI is maintained; other lgtm-hq repositories consume
it. Apply these rules to workflows, individual jobs, composite actions and
scripts:

1. **Moves to lgtm-ci.** The same logic exists in **two or more repositories**,
   and its differences can be expressed as inputs: paths, versions, flags or
   capability toggles. Maintain one shared implementation and replace the
   copies with callers. Inputs must describe capabilities, without per-repo
   control-flow branches such as `if: github.repository == 'owner/repo'`.
   For example, [#520](https://github.com/lgtm-hq/lgtm-ci/issues/520) moved
   turbo-themes and holy-grail's Node build and Playwright capabilities into
   shared reusables with configurable commands and paths.
2. **Also moves: re-implementations of shipped capabilities.** When a consumer
   duplicates something lgtm-ci already provides, adopt that reusable or
   composite even if no second consumer has the copy. If an input or behavior
   is missing, upstream it, release it, then migrate the consumer. For example,
   [#363](https://github.com/lgtm-hq/lgtm-ci/issues/363) ported py-lintro's GHCR
   referenced-digest protection and build-cache pruning into the existing
   cleanup capability instead of maintaining parallel implementations.
3. **Stays local.** Product-specific logic used by one repository, or logic
   whose unification would need per-repo branches inside the reusable, stays
   with the product. Examples include turbo-themes' theme synchronization and
   py-lintro's Docker dogfood lanes, the permanent exception recorded in
   [#520](https://github.com/lgtm-hq/lgtm-ci/issues/520). Local jobs still use
   full SHA-pinned actions, `step-security/harden-runner` on supported runners,
   and the shared runner expression
   `runs-on: ${{ vars.LGTM_CI_RUNNER || 'ubuntu-26.04' }}` for Linux jobs.
   Platform-specific jobs retain their required runner OS.
4. **Document concrete exceptions.** A copy that qualifies under rule 1 or 2
   but must remain local for a technical reason needs an entry in
   [`catalog/local-exceptions.yml`](../catalog/local-exceptions.yml), with the
   reason and a link to the decision. For example,
   [turbo-themes#647](https://github.com/lgtm-hq/turbo-themes/issues/647) defers
   release-workflow adoption because callers cannot inject the Bun/Node setup
   needed to regenerate version-stamped artifacts inside the reusable job.
   Re-check the default branch when adding or reviewing an exception, and
   remove it after the local logic is deleted or replaced with a shared call.
5. **Size does not matter.** A five-line script copied to three repositories
   qualifies just like a whole workflow. For example,
   [#1238](https://github.com/lgtm-hq/lgtm-ci/issues/1238) identifies GHCR tag
   sweeps shared by py-lintro and Rustume: a small snippet that lists tags and
   deletes those outside the retention policy belongs in lgtm-ci when its
   differences fit in inputs.

Logic that moves here is written in Python, and Bash is kept for glue. Every Bash file is tested
or listed with a reason:
[Which language new logic belongs in](source-standard.md#which-language-new-logic-belongs-in).

### Local exception allowlist

The allowlist uses `schema-version: 1` and an `exceptions` list. Every entry
has `repo` (`owner/name`), `path` (an exact repository-relative file path),
`reason` (one line) and `link` (the GitHub issue or PR recording the decision).
An optional `job` narrows a workflow exception to one job ID. Sort entries by
repository case-insensitively, then path and job; list each scope once. Do not
add job scopes for a repository/path already covered by a whole-file entry.

The future duplication scanner
([#1237](https://github.com/lgtm-hq/lgtm-ci/issues/1237)) must suppress only an
exact repository/path match, plus an exact job match when `job` is present.
Omit `job` only when the whole file needs to remain local. There are no glob
or repository-wide exemptions; an allowlisted job must not exempt its neighbors.

Product-specific logic under rule 3 needs no exception in principle. The
seeded entries also record established keep-local decisions from the consumer
adoption issues so the future scanner (#1237) will not re-flag them.

Today's only reader is the catalog validator in the CI **Support Catalog**
job. It checks shape and ordering against
[`schemas/local-exceptions.schema.json`](../schemas/local-exceptions.schema.json)
and rejects duplicate or redundant scopes. This is separate from
[`deprecation-exceptions.yml`](../catalog/deprecation-exceptions.yml), which
authorizes removals from lgtm-ci's public interface. Schema validation is
offline: maintainers re-check the linked consumer files and technical reasons
when reviewing an exception; it does not assert that every consumer already
follows the local-job conventions above.

## Support tiers

Every public reusable workflow and composite action has a tier in
[`catalog/catalog.yml`](../catalog/catalog.yml), rendered with its evidence,
permissions and limitations in [catalog.md](catalog.md) (#1079).

<!-- markdownlint-disable MD013 -- tier promise table -->

| Tier         | What callers may rely on                                                                                                                                                                       | How it changes                                                                                                                                                                                                                                                 |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `stable`     | Inputs, outputs, the permission union, check names, artifact names and the results documents stay as documented. Proven by a green run of the external consumer fixture at a commit on `main`. | Only through the [deprecation lifecycle](#deprecation-lifecycle). Removing anything that was never deprecated fails the [removal gate](#removal-gate). A caller-breaking change carries `!` in the PR title and an entry in the next `docs/migration/vX.Y.md`. |
| `preview`    | Maintained and fixed, but not proven from outside the org.                                                                                                                                     | May change without a deprecation. Prefer one anyway when a [known consumer](#known-consumers) uses the entry; the gate prints them.                                                                                                                            |
| `internal`   | Nothing; lgtm-ci's own workflows and lgtm-hq infrastructure.                                                                                                                                   | Freely.                                                                                                                                                                                                                                                        |
| `deprecated` | A shim that warns and keeps working until its consumers have migrated.                                                                                                                         | Removed only through the removal gate.                                                                                                                                                                                                                         |

<!-- markdownlint-enable MD013 -->

Promotion to `stable` needs the fixture evidence the catalog validator checks.
A tier change is caller-visible and appears in the release notes.

### Platforms

Every entry also says on which GitHub setups it runs (#2102): a `platforms`
line with `github.com`, `enterprise-cloud` and `enterprise-server`, each
`"yes"`, `"untested"` or `"no"`. [catalog.md](catalog.md#platforms) explains
the values and lists them per entry.

People state the values. The validator holds the `enterprise-server` value to
the entry's own file and to
[`catalog/enterprise-server-gaps.yml`](../catalog/enterprise-server-gaps.yml),
the one dated list of what a server lacks, with a source for each row:

- an entry that uses any gap, or calls an entry that is not `"yes"`, cannot
  say `"yes"`;
- `"no"` needs a gap marked `fails`, or a called entry marked `"no"`, so the
  reason and its source come from the list. For a need the list does not
  know, add the row with its source first;
- an entry whose every run reaches one of those must say `"no"`. A step
  counts as "every run" when neither it nor its job has `continue-on-error`
  or an `if:` other than `always()` or `!cancelled()`.

A row is `fails` only when its source shows that the run stops; a feature the
server merely lacks is `unproven` and keeps an entry at `"untested"`. Scripts
that a step runs are not read: a row names such entries under `entries`
(every run) or `some-runs`. `"no"` means that the entry cannot do its work
on a server.

**What happens on a server.** A workflow or action marked `"no"` stops there
in its first step, red, with one message: what it uses that a server lacks,
the first server version that has it, and the source. The step compares
`GITHUB_SERVER_URL`: the hosts github.com and `*.ghe.com` pass, and so does an
empty value. It needs no network, token or checkout, and takes about 20 ms
where it passes.

- Every job that waits for no other gets the step; the jobs after it are
  skipped. The aggregate jobs meant for required checks still run and fail.
  GitHub counts a skipped required check as passed, so require the first job
  or the aggregate. No pull request comment is posted.
- Reports that used to end green without their work on a server are red too.
- A job that its own `if:` skips, for a draft pull request for example, stays
  skipped.
- The message cannot appear when the server refuses the workflow file, or
  cannot download an action, before the first step.
- The step does not know the version of the server. When a row gets a `since`,
  the entry stays stopped on every server until its value is changed.
- Any other value has no such step and runs as before. An entry that does its
  work on a server with some inputs is `"untested"`, not `"no"`.
- A later job that must not start after a stop, or must, reads the stopped job's
  output `server-stop`; these conditions are written by hand.

`sync_inline_blocks.py` writes the step from the catalogue and the list, and
its `--check` fails when one is missing, stale or in the wrong place, or when
a condition on `server-stop` stays behind in an entry that no longer stops. After a
change to either file run it, then `sync-readonly-variants.sh` and
`render.py --write`. When the number of steps changes, correct `copies` of
`stop-on-enterprise-server` in `inline_block_registry.py`.

### Outside tests

Every entry also says whether the
[test project](contract/external-verification.md#the-fixture) outside the org
runs it (#2206), in one `outside-test` line:

- `outside-test: python.yml`: this workflow of the test project runs it. A
  stable entry always names one;
- `outside-test: not-yet`: no run there is recorded;
- `outside-test: {publishes: "what covers it instead"}`: it is left out.
  The word is `publishes`, `public-log`, `pull-request-only` or
  `changes-the-project`.

The catalog validator fails when the line is missing, so a new workflow or
action cannot arrive without it. The first job of the external consumer canary
reads the test project and fails when a named workflow is missing, is meant to
fail, or does not use the entry, directly or through another entry. When a
workflow there calls an entry that names none, it prints a notice.

A file does not show whether a run reaches the call: a job with an `if:` may be
skipped every time. Look at the jobs of a real run before you name a workflow.
[catalog.md](catalog.md#outside-tests) lists what is not tried yet.

A copy with entries of its own adds the line "On Enterprise Server" to each of
them; the validator and the renderer print the expected line with the entry's name. When a new server
version appears, re-read the sources and update `checked`, `server-version`
and each row's `since`.

## Pinning

Pin every `uses:` of lgtm-ci, workflows and composite actions alike, to the
**full commit SHA of a release**, with the version as a comment:

```yaml
jobs:
  test:
    permissions:
      actions: read
      contents: read
      pull-requests: write
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha> # v0.76.0
```

[onboarding.md](onboarding.md#4-resolve-the-release-commit-sha) shows how to
resolve a tag to its commit. Renovate's `github-actions` manager updates a SHA
pin and its version comment together.

- **`vX.Y.Z` tags** name a release; they are not a pin. A tag can be moved by
  anyone who can push tags, so resolve it once and pin the commit.
- **`v0`** is a floating tag that the release workflow moves to every new
  release, including releases that break callers (lgtm-ci is pre-1.0, so a
  minor release may break). It is a convenience for trying lgtm-ci out, never
  for CI that has to keep passing.
- **`@main`** is unreleased code. Never pin it.
- **`tooling-ref`** is deprecated (#995): the tooling checkout follows the
  `uses:` pin. Delete the input.

This repository's own README, docs and examples follow the same rule:
`scripts/ci/docs/validate-doc-pins.py` (CI job `📌 Doc Pins`) fails on any
lgtm-ci reference in them that is not a 40-character SHA or a `<sha>`
placeholder.

## Deprecation lifecycle

A reusable workflow rejects an unknown input with a hard `startup_failure`,
so deleting an input breaks every pinned caller at parse time, before any job
runs and before any warning can be shown. Every retirement therefore goes
through three stages; #796 introduced the pattern and this is now the rule.

1. **Announce.** In the PR that deprecates the item:
   - its `description` says it is deprecated, cites the issue and names the
     replacement (`DEPRECATED (#<issue>), ...` is the usual form); the
     catalog validator requires the word "deprecated" (or "inert") there;
   - a record in the catalog's `deprecations` list gives the `since` release,
     the tracking `issue` and a one-line `replacement` (see the header of
     [`catalog/catalog.yml`](../catalog/catalog.yml)); the validator also
     fails when a description says "deprecated" and no record covers it;
   - when callers must act, the next `docs/migration/vX.Y.md` says so.
2. **Shim.** The item keeps parsing, and warns:
   - an input stays accepted. If it no longer does anything (inert), setting
     it to a non-default value emits a `::warning` and a job-summary note
     through `scripts/ci/actions/warn-deprecated-workflow-input.sh`; if it
     still works, it keeps working;
   - an output stays declared with an empty value (`${{ '' }}`) so
     expressions that read it still parse;
   - an entry point becomes a thin wrapper that warns and calls its
     replacement, with tier `deprecated` and a `replacement`. The removed
     `reusable-publish-npm.yml` forwarded to `reusable-publish-npm-set.yml`
     this way until v0.97.0 (#1526).
3. **Remove**, through the [removal gate](#removal-gate), once the
   [registry](#known-consumers) shows that no known consumer still uses the
   item. Consumers still using it get a tracking issue each, the way #285
   tracks #1051–#1054.

The deprecation must have shipped in at least one release before the removal
does, so a caller sees the warning before the break; reviewers check this
against the record's `since`, the gate does not. There is no calendar window:
an item nobody uses can go in the next release; one still used stays.

Every current deprecation, with its replacement and the entries it applies
to, is listed in [catalog.md](catalog.md#deprecations).

## Known consumers

The [registry](../catalog/consumers.yml) records the repositories that lgtm-ci
commits to keeping working. To register a public consumer, run the scan with
`--repository owner/name --write` and submit the result in a PR.

The final row groups private repositories. It uses `private-count` in place of
`repository` and records the union of their usage, pins, findings and tracking
issues. A match means at least one member uses the item. A public scan
preserves this row and cannot make stale private evidence fresh.

To refresh the private row, a maintainer with access to those repositories
reads the default branch of each one, writes the new union of `pins`, `uses`,
`deprecated-in-use` and findings by hand, and sets `last-verified` to the
oldest reading. The maintainers keep the list of members outside this
repository. Until the row is fresh, a removal that depends on it stays blocked.

<!-- markdownlint-disable MD013 -- field table -->

| Field               | Meaning                                                                                                                                                                                                                                                                                                         |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `repository`        | `owner/name`; rows sorted case-insensitively                                                                                                                                                                                                                                                                    |
| `tracking-issues`   | Open lgtm-ci issues migrating this consumer, e.g. `[1051]`                                                                                                                                                                                                                                                      |
| `last-verified`     | Date of the scan that produced the row                                                                                                                                                                                                                                                                          |
| `pins`              | lgtm-ci refs its default branch uses; anything but a full SHA is a floating ref and the validator prints a notice                                                                                                                                                                                               |
| `uses`              | Catalog entries it calls                                                                                                                                                                                                                                                                                        |
| `deprecated-in-use` | Removal keys of deprecated (or already removed) items it still uses: `<entry>:input:<name>` for an input it passes, `<entry>:output:<name>` for an output it reads, `<entry>:secret:<name>` for a secret it passes (all of them with `secrets: inherit`), `<entry>:entry` for a deprecated entry point it calls |

<!-- markdownlint-enable MD013 -->

Before writing or reporting, `check-deprecations.sh scan --write` verifies every
named repository, even for a targeted scan. It asks GitHub without credentials,
so only a repository that anyone can read passes. A name that is not public, or
that cannot be verified, stops the scan without a write.
The Support Catalog job checks tracked text for personal home paths on every
run. It looks up only repository names added since `origin/main`, so a run
without new names makes no request. A failed lookup gets one retry. If GitHub
still gives no clear answer, re-run the check. A listed repository that turns
private later is found by the next scan, not by this check.

The scan uses `gh` to read workflows and composite `action.yml` files on each
selected public repository's default branch. It finds every
`lgtm-hq/lgtm-ci/...@<ref>` call and
rewrites the row with today's date. It needs a token that can read the
consumers; run it locally with your own `gh` login. Only `repository` and
`tracking-issues` are kept from the old row. A key stays in the row while the
consumer uses it, also after lgtm-ci has removed it: that is a consumer whose
next pin bump breaks, and the validator prints a notice for it.

The gate trusts the registry on `main`. A PR can add consumers and usage, but
the gate unions its registry with the one on `main`: rows and usage a PR
drops are kept, and a row's `last-verified` is the one on `main`. A refresh
that clears a consumer therefore lands in its own PR first.

## Removal gate

The CI job `🧭 Deprecation Gate` runs `scripts/ci/catalog/check-deprecations.sh`,
which compares the catalog and every entry point's inputs, outputs and
secrets with the commit the PR was built on (the merge commit's first parent;
`origin/main` when run locally) and lists what the PR removes. Each removal
passes only when one of these holds:

- the PR adds an entry to
  [`catalog/deprecation-exceptions.yml`](../catalog/deprecation-exceptions.yml)
  that names it, with the `issue` that approved the removal and a one-line
  `reason`. Exceptions stay in the file as the audit trail, and one already
  on `main` approves nothing new;
- it was deprecated on `main` (a `deprecations` record covered it), no
  registry row lists it under `deprecated-in-use` (for an entry point: no row
  `uses` it), and every row was verified within the last 14 days, so the
  evidence describes today's consumers;
- its entry was `preview` or `internal` on `main` and the item was never
  deprecated. Those tiers may change without a migration; the gate prints the
  known consumers of the entry so the author can decide to deprecate anyway.

Everything else fails: removing a never-deprecated item from a `stable` or
`deprecated` entry, removing a deprecated item a consumer still uses, relying
on evidence older than 14 days (or dated in the future), or deleting the
catalog. Making an existing input or secret of a `stable` or `deprecated`
entry required fails too, because every caller that does not pass it breaks;
the exception key is `<entry>:required:<name>` (input) or
`<entry>:required-secret:<name>` (secret). Changing an input's `type` is not checked;
review it as a breaking change.

A removal takes two PRs:

1. **Refresh** the registry (`scan --write`, and the private row by hand) and
   merge it, so `main` shows that no known consumer still uses the item.
2. **Remove** it within 14 days of that refresh: delete the input, output,
   secret or file; drop the entry from the record's `entries` (and the record
   when it is empty), since the validator requires every listed entry to
   still expose the item; put `!` in the PR title and add a migration-guide
   entry.

The output names each removal with the key an exception would use, for
example:

```text
ERROR: reusable-coverage:input:publish-pages: still used by known consumer(s)
  lgtm-hq/example; migrate them first, or add an exception naming the
  approving issue
```

## Release notes

lgtm-ci's own version PR sets `catalog-release-notes: true` on
`reusable-release-version-pr.yml`. `generate-changelog.sh` then merges the
catalog diff since the previous release into the new `CHANGELOG.md` section
as `**catalog**` bullets: entries added (`Added`), tier changes (`Changed`),
newly deprecated items with their replacement (`Deprecated`), and removed
entries and every removed input, output and secret, marked as deprecated
first or not (`Removed`).

## Commands

```sh
# Gate this branch the way CI does
scripts/ci/catalog/check-deprecations.sh

# Which known consumers still use each deprecation (registry only, offline)
scripts/ci/catalog/check-deprecations.sh report

# Refresh the registry from the consumers' default branches (needs gh)
scripts/ci/catalog/check-deprecations.sh scan --write
scripts/ci/catalog/check-deprecations.sh scan --write --repository owner/new-consumer

# Tracked paths and new names since origin/main (asks GitHub only for additions;
# CI in a private repository or on another server checks the paths alone)
python3 scripts/ci/catalog/consumer_privacy.py

# Catalog, deprecation records, consumer registry and local-exception schema
python3 scripts/ci/catalog/validate.py

# Pins in README, docs and examples
python3 scripts/ci/docs/validate-doc-pins.py
```

### Review authentication adoption inventory

The consumer scan also records optional `review-auth-findings` in
`catalog/consumers.yml`. It inspects literal secret **source expressions**, including
bracket syntax, rather than just reusable slot names. Generic smoke sources and
API-key `secrets: inherit` produce errors (a nonzero scan result); unresolved
Actions-variable/config selectors or dynamic sources remain explicitly unverified.
Existing released pins are not silently migrated: catalog validation surfaces
these findings as adoption notices. Review the explicit mappings and actual secret
availability before adopting the new auth interface. The reusable cannot recover
a source secret's name from its encrypted value.
