# Reusable Workflow Contract

All `lgtm-ci` reusable workflows share a common consumer contract.

Upgrading from v0.76.x: v0.77.0 renames the Docker multi-platform and
release-recovery check names; see the
[v0.77 migration guide](migration/v0.77.md). From v0.75.x, start with the
[v0.76 migration guide](migration/v0.76.md), which covers caller
permissions, egress enforcement, Node runner inputs and artifact names.

## Standard inputs

Where applicable, workflows accept:

<!-- markdownlint-disable MD013 -- wide input reference table; row text exceeds default line length -->

| Input                              | Purpose                                                                |
| ---------------------------------- | ---------------------------------------------------------------------- |
| `tooling-ref`                      | Optional tooling override (default: the called workflow's commit)      |
| `egress-policy`                    | `block` only (default); opt out with a variable instead (#1790)        |
| `egress-preset`                    | Named baseline allowlist (see [Egress allowlists](#egress-allowlists)) |
| `allowed-endpoints`                | `host:port` list, default empty (see `allowed-endpoints-mode`)         |
| `allowed-endpoints-mode`           | `replace` (default): non-empty list replaces the preset; `append`      |
| `job-name`                         | Check name on always-run jobs; test summary suite title                |
| `runner-image`                     | Override → `LGTM_CI_RUNNER` → `ubuntu-26.04`; default empty            |
| `runner-map`                       | JSON platform→runner map for multi-arch Docker (default `{}`)          |
| `timeout-minutes`                  | Job timeout                                                            |
| `publish-test-summary`             | Publish test/coverage summary comment on the pull request              |
| `comment-marker` / `comment-title` | Upsert identity for summary comments (marker + heading)                |
| `comment-history` / `-limit`       | Keep earlier runs in a "Previous runs" archive (default `false` / `3`) |
| `comment-fields`                   | Labelled `Label: value` lines shown under the comment heading (#1677)  |
| `draft-pr-skip`                    | Skip PR jobs on draft pull requests (default `true` on test reusables) |
| `pipeline-skip`                    | Skip test jobs on pipeline-irrelevant diffs (default `false`)          |

<!-- markdownlint-enable MD013 -->

`tooling-ref` is listed above for workflows that accept it. See
[Action-only reusables](#action-only-reusables) for workflows where the input
pins the `checkout-and-harden` composite only (not `scripts/ci/`).

In the tooling checkout, `scripts/ci/` and `schemas/` ship together: any job
that runs a script reaching `lib/testing/results.sh` lists both in
`sparse-checkout-extra`, because results validation reads its schema from
`schemas/`.

## Deprecated inputs and removal

An input, output or workflow that is being retired keeps parsing and warns:
an inert input emits `::warning title=Deprecated input::` when set to a
non-default value, an output stays declared with an empty value, and a
deprecated workflow wraps its replacement. Every such item has a record in
the `deprecations` list of `catalog/catalog.yml`, listed with its replacement
in [catalog.md](catalog.md#deprecations). It is removed only once no
[known consumer](governance.md#known-consumers) still uses it, which the
`🧭 Deprecation Gate` CI job checks; time since the deprecation does not
count. The full lifecycle and the pinning rules are in
[governance.md](governance.md).

## Egress allowlists

Every reusable job starts with a direct, SHA-pinned
`step-security/harden-runner` step. That action installs its egress agent in
its **pre hook**, before any step runs, so the allowlist it enforces must be
fully known at job start: nothing a later step computes — including anything a
composite action resolves — can reach it (#412/#420/#913).

The three egress inputs are therefore composed **inside** the harden-runner
step from job-start values only:

<!-- markdownlint-disable MD013 -->

| Inputs                                                         | Enforced allowlist                              |
| -------------------------------------------------------------- | ----------------------------------------------- |
| defaults                                                       | the workflow's default `egress-preset`          |
| `egress-preset: <name>`                                        | that preset, if the workflow embeds it (below)  |
| `allowed-endpoints: <list>` (mode `replace`, the default)      | that list **alone** — the preset is not applied |
| `allowed-endpoints: <list>` + `allowed-endpoints-mode: append` | the preset **plus** the list                    |
| `egress-policy: audit`                                         | rejected: use the opt-out variable (#1790)      |

<!-- markdownlint-enable MD013 -->

Presets are defined once in `scripts/ci/lib/egress/presets.sh`
(`egress_preset_names` lists them). Because the workflow cannot read that file
at run time, `scripts/ci/egress/render-presets.sh` renders presets into a
JSON map and `scripts/ci/egress/sync-workflow-presets.sh` writes it into each
reusable as the workflow-level literal `env.LGTM_CI_EGRESS_PRESETS` (between
`# lgtm-ci-egress-presets:begin/end` markers; `reusable-scorecards.yml` carries
it as a job-level literal instead, see #1173 below). Each harden-runner step then
selects by expression:

```yaml
- name: Harden runner
  uses: step-security/harden-runner@<pinned SHA>
  with:
    egress-policy: ${{ inputs.egress-policy }}
    allowed-endpoints: >-
      ${{ (inputs.allowed-endpoints-mode != 'append' && inputs.allowed-endpoints != '')
      && inputs.allowed-endpoints
      || format('{0} {1}',
      fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || '<workflow default>'],
      inputs.allowed-endpoints) }}
```

A workflow embeds only the presets it accepts (#1623), as declared on the
line before the begin marker:

```yaml
env:
  # lgtm-ci-egress-accepts: github-minimal,release-version-pr
  # lgtm-ci-egress-presets:begin
```

The declaration is what the sync script renders
(`sync-workflow-presets.sh --accepted <file>` prints it). The script also
derives the set from the workflow itself (`--derived <file>`): the quoted
names in its `fromJSON(env.LGTM_CI_EGRESS_PRESETS)[...]` selectors, including
ones split over several lines, and the defaults of the inputs those selectors
read and of `egress-preset`. In practice that is the documented default of
each preset input, plus the fixed presets some jobs select. When the two
differ, both modes fail for that workflow and render nothing, so a deliberate
change is one reviewed edit of the declaration and a layout change that hides
a selector or a default from the derivation is caught. The description of
`egress-preset` and of every input a selector reads must say
`Accepted presets: <a>, <b>.`, which `--check` also enforces. Any other name
finds no entry and fails the `Fail on unknown egress-preset` guard, as an
unknown name always has. A caller that needs more hosts than the default
preset passes them in `allowed-endpoints` with
`allowed-endpoints-mode: append`.

GitHub's results storage hosts (`productionresultssa<N>.blob.core.windows.net`,
140 of them, see `egress_github_results_storage_endpoints`) belong to three
presets: `github-results`, `npm-publish` and `release-recover`. They appear
once per workflow, under `env.LGTM_CI_EGRESS_RESULTS_STORAGE`, and only in a
workflow that accepts one of those presets. The map holds each preset's own
hosts; `env.LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS` lists the accepted
presets that include the storage, and the selector appends it for them:

```yaml
      || format('{0} {1} {2}',
      fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'github-results'],
      contains(fromJSON(env.LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS), inputs.egress-preset || 'github-results')
      && env.LGTM_CI_EGRESS_RESULTS_STORAGE || '',
      inputs.allowed-endpoints) }}
```

Listing the storage hosts one by one removes the storage accounts other
people own, which a `*.blob.core.windows.net` wildcard would admit; it does
not keep a job away from GitHub's own storage, which stays a reachable
destination for any job whose preset includes it, however many hosts are
listed. `tests/python/test_egress_preset_equivalence.py` evaluates every
selector for every workflow and every preset name and checks the hosts each
job may reach against `egress_preset_endpoints`.

Every other exact host on a domain where anyone can register a name (a
storage account, a bucket) carries its evidence of ownership next to it in
`presets.sh`: an upstream source file and line, GitHub's or the vendor's API,
or the fixture job that reached it (#1644). A host without evidence is
removed. `tests/bats/unit/lib/egress/test_presets.bats` pins these hosts
(`PINNED_PUBLIC_REGISTRATION_HOSTS`, plus the results storage shards): a new
exact host on such a domain fails it until it is pinned with its evidence,
and any wildcard that could match a name on such a domain fails too, whether
it sits under the domain or above it (`*.amazonaws.com`, `*.windows.net`).
`tmaproduction.blob.core.windows.net`, GitHub's attestation store in
`release-recover`, is not in `/meta`; `results-hosts-drift.yml` checks daily
that every attestation `bundle_url` the attestations API returns for a
public release is still on it, and keeps a tracking issue open while it is
not (`scripts/ci/maintenance/attestation-store-drift.sh`).

**One job-scoped exception: the version-update hook (#1753).** In
`reusable-release-version-pr.yml`, `hook-allowed-endpoints` adds hosts to the
tokenless `version-update-hook` job only. That job's harden-runner value is
the expression above followed by `${{ inputs.hook-allowed-endpoints }}`;
`prepare` and `version-pr` keep exactly the expression above, in both modes
and for every preset, `hold-auto-merge` and `report-release-failure` keep
their fixed `github-minimal` selection, and the hook hosts never select or revive a
preset. The input accepts only exact entries of a
short approved list, `egress_hook_approved_endpoints` in `presets.sh`
(today `registry.npmjs.org:443` and `release-assets.githubusercontent.com:443`),
which the sync script renders as `env.LGTM_CI_EGRESS_HOOK_APPROVED` into the
workflows that read it. **Adding a host to that list is an owner decision**:
code fetched from it runs in the hook job and can write into the release
pull request. `tests/python/test_release_hook_egress.py` evaluates every
job's allow-list per mode, preset and hook value. The rules, the path list
and the runner restriction are in
[reusable-workflows.md](reusable-workflows.md#toolchain-extra-hosts-and-path-list-1753).

Consequences of the contract:

- **Add hosts to a preset, not to a workflow.** Edit `presets.sh`, run
  `bash scripts/ci/egress/sync-workflow-presets.sh`, commit both. The BATS
  contract test (`tests/bats/integration/test_egress_presets_rendered.bats`)
  and `scripts/ci/actions/validate-harden-runner-action-ref.sh` fail on any
  embedded copy that differs from the render, on any harden-runner block that
  carries a literal host list, and on any block that reads `steps.*`,
  `needs.*` or other non-job-start context. The single exception is the
  scorecard job in `reusable-scorecards.yml`, which takes exactly
  `needs.egress-preset.outputs.allowed-endpoints` (#1173, see below).
- Every harden-runner block in a workflow honours the same caller inputs,
  coordinator jobs (`prepare`, `aggregate`, …) included. A few jobs that
  must never be widened by a caller (failure reporters, the Rust release tag
  verification / GitHub release jobs) select a fixed preset:
  `fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-minimal']`. The Homebrew
  re-dispatch and record jobs of `reusable-release-recover-resume.yml` also
  take the fixed `github-minimal` baseline instead of `egress-preset`: they
  talk to the GitHub API only and read no log or artifact, so they carry no
  results storage (#1644). They still honour `allowed-endpoints` like every
  other job, so a caller's replacement list keeps applying to them.
- `allowed-endpoints` defaults to `""` everywhere. A caller who passes a list
  without `allowed-endpoints-mode: append` opts out of the preset entirely,
  so the list must include the GitHub hosts the job needs (see the
  `github-minimal` preset for the floor).
- An unknown `egress-preset` name selects nothing from the map (the pre hook
  cannot refuse it), so the step right after harden-runner —
  `Fail on unknown egress-preset` — fails the job by name under `block`, before
  any checkout or install can die with an opaque network error. The guard is
  skipped under `audit` and in `replace` mode with a non-empty
  `allowed-endpoints` (the preset is not consulted then).
- Coordinator jobs (`prepare`, `aggregate`, `setup`, `merge`) honour the same
  inputs as the work job. On `main` some of them carried a literal that also
  listed `uploads.github.com:443`; they now select the workflow's preset, which
  omits it — none of those jobs uploads release assets.
- `checkout-and-harden` is a tooling checkout only. It takes no egress inputs
  and produces no allowlist; the former `resolve-egress-allowlist` composite
  and the bundled `.github/actions/harden-runner/` resolver were removed
  because nothing they produced could reach the pre hook.

### Egress opt-out variable

**Owner decision of 2026-12-11 (#1790).** Blocking stays the default. A caller
turns it off for its own runs with one repository or organisation variable:

<!-- markdownlint-disable MD013 -->

| Variable                | Value                           | Effect                                                                                           |
| ----------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------ |
| `LGTM_CI_EGRESS_POLICY` | `audit` (case ignored)          | Every job runs harden-runner with `egress-policy: audit` and does not fail for unenforced egress |
| `LGTM_CI_EGRESS_POLICY` | unset, empty or any other value | `block`, exactly as before                                                                       |

<!-- markdownlint-enable MD013 -->

For a caller that sets the variable, this supersedes the #1203 decision "a job
never passes without verified hardening" and the #1597 statement that nothing
in a workflow can switch egress at run time. Without the variable nothing
changes.

How it works:

- Every harden-runner step and the verify step's `EGRESS_POLICY` carry the
  same expression, so they cannot disagree:

  ```yaml
  egress-policy: ${{ vars.LGTM_CI_EGRESS_POLICY == 'audit' && 'audit' || 'block' }}
  ```

  Expression `==` ignores case, so `AUDIT` opts out too; `audit` with a
  leading or trailing space does not. A reusable workflow resolves `vars` to its caller's variables.
  Every job follows it, the Rust publishing jobs, Docker builds, AI review,
  the release failure notifier and Scorecard (`publish_results: true`)
  included. There is no second switch and no exempt job.

- The `egress-policy` input stays block-only. The verify step receives it
  separately as `EGRESS_POLICY_INPUT`; any other value fails with
  `egress-policy rejected`, and the error names the variable. The input alone
  never opts out.
- An opted-out verify step writes a `::warning` "egress not enforced", the
  same line in the job summary, and `egress=audit` to its step output. It
  still identifies the runner and still fails a public repository on a
  self-hosted runner (#1552). On GitHub-hosted Linux the agent is advisory: a
  runner without it (container job, `ubuntu-slim`, the `skip-harden-runner`
  property) gets a warning, and an installed agent passes when its
  `agent.json` carries `"egress_policy":"audit"` or `"block"`. The recheck
  steps pass when that output is exactly `audit`; an empty or unknown output
  keeps the block checks.
- The other steps that assumed block-only read the same expression:

  <!-- markdownlint-disable MD013 -->

  | Step                                                  | With `audit`                                                                                                         |
  | ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
  | `validate-runner-policy` (Rust builds and publishing) | Gets it as `effective-egress-policy`; passes every tier with a warning, `effective-policy: audit`                    |
  | Wait for hardener Docker readiness                    | An agent that never initializes is a warning; Docker must still answer                                               |
  | Summarize blocked egress (Docker)                     | Skipped: nothing is blocked, so its advice to extend `allowed-endpoints` would be wrong                              |
  | AI review provider resolution                         | Its config-only tuple check runs under `block` only, as before for any non-block policy                              |
  | Release failure notifier                              | No longer refuses hosted macOS and Windows for lacking block mode                                                    |
  | Release `hook-allowed-endpoints`                      | Warns that the host list is not enforced instead of refusing the runner; the path restriction and the diff caps stay |
  | apt mirror rewrite (`scripts/ci/lib/apt_mirrors.py`)  | Unchanged code: it rewrites only when `agent.json` carries `block`, so apt keeps the runner's own sources            |

  <!-- markdownlint-enable MD013 -->

Before opting out:

- **What audit sends to StepSecurity.** Where the agent runs (GitHub-hosted
  Linux), it runs in audit mode and may report resolved DNS names,
  connections and run metadata to StepSecurity; see
  [What audit mode sends to StepSecurity](#what-audit-mode-sends-to-stepsecurity).
- **A public repository that opts out also runs fork pull requests without
  blocking.** Code from a fork's pull request can then send whatever the job
  can read to any host.
- **An organisation variable covers every repository it is shared with.**
  Each of them runs unblocked. A repository variable of the same name takes
  precedence, so one repository can set `block` back.
- **An environment can decide for one job.** A job with `environment:` also
  reads an environment-level `LGTM_CI_EGRESS_POLICY`, which outranks the
  repository and organisation values, so one environment can opt a single job
  out or hold it at `block`. This follows GitHub's variable precedence. The
  live runs of #1790 showed the repository value reaching a job with
  `environment:`; an environment-level value overriding it was not tested.
- **An adopter who may send nothing to a third party** must not opt out with
  this variable, because the agent still runs and reports. Use a copy
  generated with the `none` profile instead
  ([Egress profiles](#egress-profiles-for-a-copy-under-another-namespace-1597)).
- **GitHub Enterprise Server.** On github.com a called workflow resolves
  `vars` to the caller's variables. On GitHub Enterprise Server this is
  unverified; where it resolves empty, jobs keep blocking.

Generated `audit` and `none` copies replace the expression with their literal
policy, so the variable has no effect on them.

### Harden-runner agent verification (#1203)

**Owner decision: a job never passes without verified hardening.** For a caller
that sets `LGTM_CI_EGRESS_POLICY=audit` this is superseded by the owner
decision of 2026-12-11 ([Egress opt-out variable](#egress-opt-out-variable));
everything below describes the default, `block`. harden-runner
(observed from v2.22.3) logs an agent startup failure, or skips the agent
outright, and its pre hook still exits 0. Enforcement is reverted and the job
used to pass unhardened (21 such jobs in fixture runs). So every
`step-security/harden-runner` step in `.github/workflows` and in the
caller-owned `examples/` is immediately followed by a
`Verify harden-runner agent` step, with one exception (Scorecards, below):

```yaml
- name: Verify harden-runner agent
  id: verify-harden-runner
  # No platform if: the step runs on every runner, even where harden-runner
  # itself is skipped (hosted macOS and Windows).
  shell: bash
  env:
    # The harden step's egress-policy: the effective policy of #1790.
    EGRESS_POLICY: ${{ vars.LGTM_CI_EGRESS_POLICY == 'audit' && 'audit' || 'block' }}
    EGRESS_POLICY_INPUT: ${{ inputs.egress-policy }} # block, or the literal block
    LGTM_CI_EGRESS_POLICY: ${{ vars.LGTM_CI_EGRESS_POLICY }} # printed only
    REPOSITORY_PRIVATE: ${{ github.event.repository.private }} # always this (#1552)
    # Opt-in for harden-runner's eBPF fallback agent (#1668); always this.
    LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT: ${{ vars.LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT }}
  run: |
    # lgtm-ci-inline:begin verify-harden-runner-agent
    ...
    # lgtm-ci-inline:end verify-harden-runner-agent
```

The body is generated from `scripts/ci/bootstrap/verify-harden-runner-agent.sh`
by `scripts/ci/bootstrap/sync_inline_blocks.py` (#1450): it runs before any
checkout, so it is workflow-owned and self-contained (no sourcing, checkout or
network). The same sync covers `examples/`, so a copied example carries the
current body. `tests/python/test_harden_runner_verify_contract.py` requires
the step right after each harden step, with the fixed `id`
`verify-harden-runner`, the harden step's
`egress-policy` expression as `EGRESS_POLICY` (the effective-policy
expression of #1790 in every step), the `egress-policy` input as
`EGRESS_POLICY_INPUT` (a literal `block` in a workflow without the input),
exactly `${{ vars.LGTM_CI_EGRESS_POLICY }}` under that name, exactly
`${{ github.event.repository.private }}` as `REPOSITORY_PRIVATE`, exactly
`${{ vars.LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT }}` under the same name, and with no
`if:` except a
non-platform one the harden step carries (the semantic PR title job's
`merge_group` skip). The harden step's
`runner.os == 'Linux' || runner.environment == 'self-hosted'` gate is
deliberately not mirrored.

**The `egress-policy` input must be `block`.** Any other value is rejected on
every runner, including hosted macOS and Windows where harden-runner does not
run, as an owner decision; the step fails with `egress-policy rejected` and
tells the caller to keep `block` and, to opt out, set the
`LGTM_CI_EGRESS_POLICY` variable
([Egress opt-out variable](#egress-opt-out-variable)). This is a **breaking
change** for callers that passed
`egress-policy: audit`. The release-recover reusables, which defaulted to
`audit`, now default to `block`, and the runner governor's dry-run no longer
switches to audit.

<!-- markdownlint-disable MD013 -->

| Runner                                                                                                   | Detected by                                                                                                                                                                                                                                                                                                                         | Result                                                                                    |
| -------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| GitHub-hosted Linux, agent running                                                                       | `systemctl is-active agent.service` and `/home/agent/agent.status` = `Initialized` within 60 s, still active 3 s later                                                                                                                                                                                                              | pass                                                                                      |
| GitHub-hosted Linux, agent failed or slow                                                                | service inactive, status not `Initialized` after 60 s, or any other status                                                                                                                                                                                                                                                          | `::error`, fail                                                                           |
| GitHub-hosted Linux, agent reverted just after `Initialized`                                             | 3 s after `Initialized`: service inactive, or the agent's own `Reverted changes` or `Error in Initialization` line in `agent.log`; an unreadable `agent.log` also fails                                                                                                                                                             | `::error`, fail                                                                           |
| GitHub-hosted Linux, eBPF fallback agent (#1668), opt-in off (default)                                   | `agent.log` names the agent `[buildInfo] name=AgentAlpha` (installed when harden-runner's TLS-status call fails or TLS inspection is enabled) and `LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT` is not exactly `true`                                                                                                                    | `::error` "harden-runner installed its eBPF fallback agent", fail                         |
| GitHub-hosted Linux, eBPF fallback agent, opt-in `true`                                                  | its build record is the first record and the only one, every `NetMode` it logs is `ebpf`, `[tracerManager] block-policy applied` within 30 s and no other policy line (read again after the last `is-active`), still active after that, and the revert, subscription and `agent.json` checks below; `resolved.conf` is not required | `::warning` "harden-runner eBPF agent accepted", pass; any piece missing: `::error`, fail |
| GitHub-hosted Linux, agent not proven standard (#1668)                                                   | `agent.log` missing, or without the standard agent's own `[buildInfo] tag=<tag> commit=<sha> branch=<branch>` line, or with another build line; `/etc/systemd/resolved.conf` without `DNS=127.0.0.1`                                                                                                                                | `::error`, fail                                                                           |
| Container job                                                                                            | `/.dockerenv` or `/run/.containerenv` (checked first, so a container without `USER` reports "container job")                                                                                                                                                                                                                        | `::error` "agent unavailable", fail                                                       |
| `ubuntu-slim`                                                                                            | `USER` unset (harden-runner skips the same way)                                                                                                                                                                                                                                                                                     | `::error` "agent unavailable", fail                                                       |
| Agent not installed: API `409` "unavailable", `skip-harden-runner` repository property, or install error | no `/etc/systemd/system/agent.service`                                                                                                                                                                                                                                                                                              | `::error` "agent unavailable", fail                                                       |
| Private repository without a StepSecurity subscription                                                   | `annotation.log` "subscription is required": the agent downgraded block to audit and still reports `Initialized`                                                                                                                                                                                                                    | `::error` "StepSecurity subscription required", fail                                      |
| Agent configuration missing or with another policy                                                       | `/home/agent/agent.json` missing, or lacking `"egress_policy":"block"`                                                                                                                                                                                                                                                              | `::error`, fail                                                                           |
| Self-hosted, public repository (#1552)                                                                   | `RUNNER_ENVIRONMENT = self-hosted` and `github.event.repository.private` = `false`                                                                                                                                                                                                                                                  | `::error` "public repository on self-hosted", fail                                        |
| Self-hosted (incl. GHES, ARC, Blacksmith): private, internal, or no repository payload                   | `RUNNER_ENVIRONMENT = self-hosted`                                                                                                                                                                                                                                                                                                  | `::warning` + step summary line, skip                                                     |
| GitHub-hosted macOS/Windows                                                                              | `RUNNER_OS != Linux` (harden-runner itself is skipped there by its `if:`; the policy check still runs)                                                                                                                                                                                                                              | `::notice` "not verified", skip                                                           |

<!-- markdownlint-enable MD013 -->

The "agent unavailable" error ends with "use a supported GitHub-hosted Linux
runner". The subscription error does not: another runner will not help, so it
tells the caller to resolve the repository's StepSecurity subscription or to
opt out with `LGTM_CI_EGRESS_POLICY=audit`, and links the
[Egress opt-out variable](#egress-opt-out-variable) section. On self-hosted
and non-Linux runners the step claims no
enforcement: hardening there is the runner owner's responsibility. A
self-hosted runner gets a `::warning` ("egress enforcement not verified; this
job may run without enforcement", with `RUNNER_ENVIRONMENT` and `RUNNER_OS`)
and the same line in the step summary; hosted macOS and Windows keep the
`::notice`.

**Public repositories never run on self-hosted runners (#1552).** A
self-hosted runner is a deliberate choice for private repositories (for
example Blacksmith through the runner variable). A public repository on one is
never intended, and fork pull requests could run code there, so the step
fails with `::error title=public repository on self-hosted runner` instead of
warning. This applies on GitHub Enterprise Server too, where every runner is
self-hosted: a public repository there must be made internal or private to
use these workflows. There is no caller input and no opt-out. The visibility comes from
`REPOSITORY_PRIVATE: ${{ github.event.repository.private }}`: the `github`
context has no visibility property, while the event payload carries the
repository for `pull_request`, `push`, `workflow_dispatch`, `schedule` and
`merge_group`, and a reusable workflow sees its caller's payload. Only `false`
is public. Private and internal repositories (`true`) keep the warning, and so
does an event without a repository payload (empty value), which is treated as
not public. A wrong runner variable or `runner-image` override on a public
repository therefore fails at job start; hosted runners are unaffected.

**Only the standard agent is trusted (#1668, owner decision).** When its
TLS-status call fails (3 s timeout), harden-runner v2.22.3 prints `[!] Unable
to check TLS_STATUS. Defaulting to TLS enabled.` (`src/tls-inspect.ts`) and
installs the eBPF agent v1.9.5 from `step-security/agent-ebpf` in place of
`step-security/agent` v0.18.0 (`src/install-agent.ts`). Both land at
`/home/agent/agent`, with the same `agent.json` and the same `agent.service`
unit, so neither the unit nor the configuration tells them apart. Their
first `agent.log` line does: v0.18.0 writes
`<timestamp>[buildInfo] tag=v0.18.0 commit=<sha> branch=HEAD`
(`buildinfo.go`), the eBPF agent
`<timestamp>[buildInfo] name=AgentAlpha branch=HEAD tag=v1.9.5 commit=<sha>`
(fixture runs 44565576621 and 44396392356, lgtm-ci run 44249154883, each
written before the verify step started). The eBPF agent enforces DNS in the
kernel and never points `resolved.conf` at a DNS proxy, so the end-of-job
recheck failed on it. After the settle period the step therefore fails with
`harden-runner installed its eBPF fallback agent; only the standard agent is
trusted` when the agent's own `name=AgentAlpha` build line is in
`agent.log`, and with a generic error when `agent.log` is missing, holds no
standard build line, or holds any other build line, or when
`/etc/systemd/resolved.conf` lacks `DNS=127.0.0.1` (the standard agent
writes it before `Initialized`). The job is never continued with the eBPF
agent. The auto re-run re-runs it once (the re-run usually gets the standard
agent) and the canary retries it once; see the auto re-run section of
[reusable-workflows.md](reusable-workflows.md) and the canary section below.
A repository whose owner has StepSecurity TLS inspection enabled always gets
the eBPF agent (harden-runner installs it whenever the TLS-status call
answers 200, too), so its jobs fail at this step until the owner opts in.

**Opting in to the eBPF agent (#1668, owner decision).** The configuration
variable `LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT`, set to exactly `true` on
the calling repository or its organization, accepts the eBPF agent. Any
other value, `True`, `1` or an unset variable included, is off. It is not
an input: every verify and recheck step passes
`${{ vars.LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT }}` in its own `env:`, so no
reusable's interface changes. GitHub resolves `vars` in a reusable workflow
to the caller's variables ("For reusable workflows, the variables from the
caller workflow's repository are used", [Variables
reference](https://docs.github.com/en/actions/reference/workflows-and-actions/variables)).
`vars` is not available in composite actions (actions/runner
`src/Runner.Worker/action_yaml.json` lists no `vars` for `step-env`), but no
composite action carries a verify or recheck step: all copies are in
`.github/workflows` and `examples/`.

With the switch on, the eBPF agent is never accepted blind. Before any job
step runs, the verify step requires its own evidence of block mode, as the
three real eBPF runs above show it:

- its build record `[buildInfo] name=AgentAlpha branch=<b> tag=v<x> commit=<40 hex>`
  is the first record of `agent.log` and the only build record, so the log
  covers one agent start (the standard agent gets the same rule);
- every line it writes with `NetMode:` says `NetMode:ebpf`
  (`Initial Feature flags: {… NetMode:ebpf …}`);
- its tracer logs `[tracerManager] block-policy applied`, and no other
  policy line: no other `<x>-policy applied`, no `deny-list applied` and no
  `failed to apply …` (messages found in the v1.9.5 binary). The block line
  can follow `Initialized` by a second (fixture run 44396392356), so the step
  waits for it up to 30 s;
- `agent.service` is still active after that wait, and the policy lines are
  read again after that last `is-active` check;
- the revert, subscription and `agent.json` checks that apply to every agent.

These replace the `resolved.conf` check for that agent only. The step then
writes one `::warning` saying the eBPF agent was accepted because of the
switch, and records `agent=ebpf` in its step output (`agent=standard` for the
standard agent). The end-of-job and pre-publish rechecks read that output as
`HARDEN_RUNNER_AGENT: ${{ steps.verify-harden-runner.outputs.agent }}`,
which no later step can change, so a step cannot switch the recheck to the
other agent's checks; a missing or unknown value fails. For the eBPF agent
the recheck requires the switch still `true`, the unit active, its build,
`NetMode:ebpf` and `block-policy applied` lines still in `agent.log`, and no
other policy line and no `Reverted changes` or `Error in Initialization` line
of its own there.

What these checks prove, plainly:

- At job start, before any job step, the agent's own log shows one start of
  the eBPF agent in `NetMode:ebpf` with the block policy applied and no
  other policy, and the unit is active.
- At job end, the recheck proves only that the unit is still active and that
  no other policy line and no revert line appeared in `agent.log`. It does
  not prove the kernel still enforces the block policy: by job end any step
  can write `agent.log` (harden-runner gives `/home/agent` to the runner
  user), so the log cannot be told apart from the agent. A step can make the
  recheck fail, but its lines cannot make a stopped agent pass, because the
  unit must still be active.
- The revert check (`Reverted changes`, `Error in Initialization`) matches
  the standard agent v0.18.0's messages (`agent.go`). For the eBPF agent
  v1.9.5 it is inferred, not observed: its source is not public
  (`step-security/agent-ebpf` holds a README and release binaries), harden-
  runner v2.22.3 has no revert handling of its own, and none of the three
  real eBPF logs shows a revert or initialization failure. The v1.9.5
  binary (the amd64 tarball harden-runner pins, SHA-256 `811c3334…`) does
  contain both strings, `Reverted changes` and `Error in Initialization %v`,
  so the check matches them only if that agent writes them through its
  timestamped log as v0.18.0 does. If it reverts some other way, the revert
  check does not cover that agent and only the unit's state and the policy
  lines remain.

The trade-off: the standard agent's recheck sees a step that points DNS
elsewhere (`resolved.conf`); the eBPF agent's recheck cannot, and its
enforcement is proven only by its own log at job start and its unit staying
active. Opt in only when the owner needs StepSecurity TLS inspection. With
the switch off, a refused eBPF agent is re-run once by the auto re-run and
retried once by the canary; with it on, an eBPF agent that lacks any piece of
evidence fails with a generic error and is not re-run.

**An inactive agent's own start-up errors are printed (#1669).** harden-runner
waits only 9 s for the agent and prints `agent.log` only when it times out
then, so an agent that fails while the step is polling was reported only in
harden-runner's post step, after the job's steps. When the step finds
`agent.service` inactive (or reverted), it prints the agent's own
timestamped `Error ...` and `Reverted changes` lines from `agent.log` before
it fails, each prefixed with `verify-harden-runner-agent: agent.log:` and a space. No
job step has run yet, so the lines are the agent's. The output is diagnostic
and capped: at most the first 1 MiB of the file (a regular, readable file
only), 20 lines of at most 512 bytes, with every byte outside letters,
digits, space and `.,:;_=/@()+-` replaced by `?`. No `#`, `[`, `]` or control
character survives, so a printed line cannot be a workflow command, and the
prefix keeps `::` from starting a line. The verdict and the annotation are
unchanged. The auto re-run accepts the agent's DNS line only from this
step's own output (reusable-workflows.md).

**Settle period.** The pinned agent (v0.18.0) writes `Initialized` before it
reads its setup error channel, so a setup error can still revert it just
after. Its unit is `Type=simple` with no `Restart=`, so a revert leaves
`agent.service` failed, while `agent.status` stays `Initialized` and
`agent.json` is unchanged; `agent.log` gets `Error in Initialization` and
`Reverted changes`. After `Initialized` the step therefore waits 3 s, then
requires the service active again and neither line in
`/home/agent/agent.log`.

Both checks match only the agent's own messages. The agent's `WriteLog`
(`log.go`) prefixes every line with a GMT timestamp, `Mon, 02 Jan 2006
15:04:05 GMT:`, and the agent also logs the arguments of root processes the
job starts (`sudo process started: ... Arguments: [...]`). A failure is
therefore a line that is exactly `<timestamp>Reverted changes`, or
`<timestamp>Error in Initialization` at the end of the line or followed by a
space and the error. `sudo printf 'Reverted changes'`, a file of that name,
and non-fatal lines such as `Error fetching GitHub meta domains: ...` or
`Error initializing global blocklist: ...` do not match. An `agent.log` (or
`annotation.log`) that exists but cannot be read fails the step: `grep` exit
status 2 is not treated as "no match".

The anchor does not stop a forged line. The agent logs root-process
arguments unescaped (v0.18.0 `eventhandler.go:119`, `%v`), so an argument
that contains a newline, e.g. `sudo printf 'x\n<timestamp>Reverted changes\n'`,
writes a line identical to the agent's own message. The startup check reads
`agent.log` anyway because it runs right after harden-runner and before any
job step: no caller-controlled argument can be in the log yet. The end-of-job
recheck runs after the job's steps, so for the standard agent it never reads
`agent.log`.

**End-of-job recheck.** Every job with the verify step ends with a second
generated step, from `scripts/ci/bootstrap/recheck-harden-runner-agent.sh`:

```yaml
- name: Recheck harden-runner agent
  # Last step (#1203): fails the job if the agent stopped enforcing mid-job.
  if: ${{ !cancelled() && steps.verify-harden-runner.outcome == 'success' }}
  timeout-minutes: 1
  working-directory: ${{ runner.temp }}
  shell: bash
  env:
    # Opt-in and the agent the verify step proved (#1668); always these.
    LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT: ${{ vars.LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT }}
    HARDEN_RUNNER_AGENT: ${{ steps.verify-harden-runner.outputs.agent }}
    # egress=audit when the caller opted out (#1790); then nothing is rechecked.
    HARDEN_RUNNER_EGRESS: ${{ steps.verify-harden-runner.outputs.egress }}
  run: |
    # lgtm-ci-inline:begin recheck-harden-runner-agent
    ...
    # lgtm-ci-inline:end recheck-harden-runner-agent
```

It is the job's last declared step, after any trailing `if: always()` upload,
summary or cleanup step, and has no `continue-on-error`. Action post hooks
(`post:` steps such as `actions/cache` saving the cache or `actions/checkout`
cleaning up credentials) run after it, so they are outside the recheck. On
GitHub-hosted Linux it fails with "harden-runner agent stopped enforcing
mid-job; steps after it ran unhardened" when `systemctl is-active
agent.service` is false, and adds the unit's `ActiveState`, `SubState`,
`Result` and `ExecMainStatus` from `systemctl show` to the message. It also
fails when `/etc/systemd/resolved.conf` no longer has the line
`DNS=127.0.0.1`: the agent points DNS at its proxy before `Initialized`, and
a revert clears the firewall, restores that file, then restarts Docker
(slow) before the process exits, so an agent still active mid-revert is
caught. For the standard agent the recheck does not read `agent.log`,
whose lines a job step can forge (see above); the opt-in eBPF agent is
checked as described under "Opting in to the eBPF agent". The unit is
`Type=simple` with no `Restart=`, so once a
revert finishes the process has exited and the unit is inactive or failed.
The only gap left is the moment between the firewall being cleared and
`resolved.conf` being restored. It does not wait and does not
reread `agent.status` or `agent.json` (a revert changes neither). On
self-hosted and non-Linux runners it exits 0 silently: the startup step
already reported. The contract test pins its position, `if:`, timeout,
working directory, `env:` and the verify step's `id`.

A failed recheck fails the job. Dependents that use the default `needs:`
condition (success) do not run; dependents whose `if:` uses `always()`,
`!cancelled()` or `failure()` still run, as for any failed job. Because the
recheck runs after the steps that set a job's outputs, the reusable workflows
that export a verdict (`passed`, `status`, a gate's `exit-code`, and
`build-passed`/`test-passed` of `reusable-site-quality.yml`) also require the
job's `result` to be `success`: when the recheck fails they export the
failure value (`false`, `failed`, `1`) even though the step that set the
output passed. Their PR test-summary comments use the same rule for
`job-result`. When the job succeeds the outputs are unchanged.
Only `status`, `passed` and `reusable-quality-lint.yml`'s gated `exit-code`
are job verdicts; the other tools' `exit-code` outputs (for example
`reusable-security-audit.yml` and `reusable-validate.yml`) report the tool's
own exit code, not the job's result.

**Pre-publish recheck (#1551).** The end recheck runs after any publish in the
job, so an agent that failed mid-job would only be noticed once the package,
image, tag or release was already out. Each step with an irreversible
external side effect is therefore also immediately preceded by a copy of the
same generated recheck body, named after the step it guards:

```yaml
- name: Recheck harden-runner agent before Publish package set
  # Pre-publish tripwire (#1551): a stopped agent skips the next step.
  if: ${{ success() && steps.verify-harden-runner.outcome == 'success' }}
  timeout-minutes: 1
  working-directory: ${{ runner.temp }}
  shell: bash
  env: # the same two variables as the end-of-job recheck
    LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT: ${{ vars.LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT }}
    HARDEN_RUNNER_AGENT: ${{ steps.verify-harden-runner.outputs.agent }}
  run: |
    # lgtm-ci-inline:begin recheck-harden-runner-agent
    ...
    # lgtm-ci-inline:end recheck-harden-runner-agent
- name: Publish package set
```

Its `if:` is the publish step's own condition, wrapped as
`success() && steps.verify-harden-runner.outcome == 'success' && (<condition>)`,
so it runs exactly when the publish step would and the startup check passed.
It has no `continue-on-error`: when it fails, the publish step's implicit
`success()` is false and the publish is skipped, and the job fails. The
end-of-job recheck stays as well.

A publish step whose own `if:` uses a status function (`always()`,
`failure()`, `cancelled()`, `!cancelled()`, `success()`) does not get the
implicit `success()`, so a failed recheck would not stop it, and with
`cancelled()` the recheck (which then carries `!cancelled()`) never runs. The
contract rejects that pairing unless the recheck has an `id` and the publish
step's `if:` requires `steps.<recheck id>.outcome == 'success'` as a top-level
`&&` operand (not inside an `||` or parentheses); the recheck's `if:` then
mirrors the publish condition without that operand. No current publish step
uses a status function.

The guarded steps are every irreversible write outside the run: package
publishes (PyPI in the `publish-python-release.yml` example, npm, RubyGems),
container image and manifest pushes, GitHub release creation and release
asset uploads, tag and branch pushes (including the version-PR branch and the
signed commit and branch `check-vuln-suppressions.sh` makes through the API
before opening its PR), enabling auto-merge on the version PR (`gh pr merge
--auto` merges at once when the requirements are already met), GHCR package
version deletes (`reusable-ghcr-cleanup.yml`,
`reusable-prune-build-staging-tags.yml`), the Homebrew re-dispatch in
`reusable-release-recover-resume.yml` (it starts the tap's publishing
workflow), Pages deploys, signatures and attestations (`actions/attest*`,
`cosign sign`/`sign-blob`), which are public transparency log entries, and
the external consumer canary run (`external-canary.sh` creates a tree, commit
and branch in the fixture repository and dispatches workflows there).
`PRE_PUBLISH` in `tests/helpers/harden_runner_publishers.py` pins the list as
`(workflow, job, publish step)`; `tests/python/test_harden_runner_verify_contract.py`
fails when a listed step is not immediately preceded by the recheck with the
exact keys, and when a pre-publish recheck sits anywhere else.

A detector in the same helper (tested by
`tests/python/test_harden_runner_publishers.py`) scans every step of every job
with the verify step, however the job gets its credentials (job or workflow
`permissions`, `write-all`, or a token passed through `secrets`/`env`). A step
is a publisher when:

- it uses a publishing action (`actions/deploy-pages`, `actions/attest*`,
  `docker/build-push-action` unless `push: false`, `anchore/sbom-action`
  unless `upload-release-assets: false`, ...);
- its `run:` or env values contain a publish primitive: `docker push`,
  `--push`, `buildx --output type=registry`, `imagetools create`,
  `skopeo copy|delete|sync`, `oras push`, `helm push`,
  `aws s3 cp|sync|mv|rm`, `gsutil cp|rsync|mv|rm`, `az storage blob upload`,
  `rsync`/`scp` to a `[user@]host:` operand,
  `npx|bunx|pnpm dlx semantic-release|release-it|changeset publish`,
  `gh release create|upload|edit|delete`, `gh pr create|merge`,
  `gh repo create|delete`, `gh workflow run`, `git push`,
  `npm|cargo|uv|poetry|hatch publish`, `gem push`, `twine upload`,
  `cosign sign|attest`, `create-signed-commit.sh`, or a write API call. A
  write API call is an explicit `-X`/`--method` POST, PUT, PATCH or DELETE, or
  an implicit POST: `gh api` with `-f`/`-F`/`--field`/`--raw-field`/`--input`
  and no explicit method, or `curl` with `-d`/`--data*`/`-F`/`--form`/`-T`/
  `--upload-file` and neither a method nor `-G`/`--get`. A `gh api graphql`
  call whose query text is visible (inline, or a variable assigned in the same
  file) and starts with `query` or `{` without `mutation` is a read; a body
  from `--input` or an unresolved variable is a write. Python argument lists
  (`gh("api", ..., "-f", ...)`) are read the same way;
- a repo script under `scripts/ci` that it calls or sources contains one. The
  detector follows called and sourced repo scripts transitively (a visited
  set, no depth limit; each file is read once per test session) and reads the
  steps of a local composite action;
- the job's or workflow's `env:` holds a command and the `run:` step reads
  that variable or calls a repo script (which may read it);
- it executes a variable or `${{ inputs.X }}` that comes from an input with no
  default (and no literal fallback): the executable is unknown, so the step
  must be listed explicitly.

A command held in a variable (`"$GH" workflow run`, `"$NPM" publish`) counts.
Scripts with a publishing mode follow the step's env: `build-docker.sh` is
resolved through its `STEP`, and `docker/build.sh` and `update-changelog.sh`
publish only when `PUSH` is `true` or an expression. Every flagged step must
be in `PRE_PUBLISH` or in `ALLOWED_UNGUARDED` with a reason, and every entry
of either list must be flagged, so neither list goes stale.
`ALLOWED_UNGUARDED` holds writes judged reversible or internal: PR comments
(`post-pr-comment.sh`, the AI review), the duplication scan's own tracking
issues, the all-checks gate re-run, the external canary's cleanup step (it
cancels fixture runs and deletes the canary's own temporary branch, and must
still run after a failure), the deletion of the run's own stale Pages
artifact, and a notifier whose issue text mentions `gh pr merge
--disable-auto`. Not treated as publishers at all: artifact uploads within the
run, labels, SARIF uploads, Actions cache saves, App token mints and registry
logins. A step that only `uses:` an action is fine; the recheck is a separate
`run:` step before it. The Scorecards job stays exempt (uses-only).

The detector is static, and has a boundary. It does not see commands
assembled at run time (`eval`, `bash -c "$CMD"`, a command built from pieces,
a `gh api` argument array expanded from `"${args[@]}"`), so a new step of that
shape needs a reviewer to list it. A remote action or reusable workflow pinned
at another ref (`lgtm-hq/lgtm-ci/.github/actions/X@<sha>`) is judged from the
local copy, which may differ from the pinned one. A third-party action is a
publisher only when it is in the detector's list of publishing actions: a new
one that writes must be classified explicitly.

The guard runs once, before the step starts. A step that writes several
things (an npm package set, a multi-tag push, a release plus its assets, a
signed commit followed by a PR) is not rechecked between them: an agent that
stops partway through that step is caught by the end-of-job recheck only.

Like the end recheck, this is a tripwire for an agent that stopped by
accident, not a defence against a malicious step: anything with root or
`sudo` earlier in the job can stop the agent and forge what the recheck reads.
It narrows the window to the step boundary; it does not cover the publish
step itself.

**Limits.**

- **Snapshots, not monitoring.** The agent is checked at job start, right
  before each irreversible publish step, and at job end, not continuously. An
  agent that fails before a publish skips that publish; one that fails
  elsewhere is caught at the next recheck: the job fails, so `needs:`
  dependents with the default success condition do not run (`always()` and
  `failure()` dependents still do). Action post hooks run after the end
  recheck and are not covered. What steps did unhardened before a recheck
  (uploads, network calls, or a publish step that was already running when
  the agent stopped) is not undone.
- **Accidents, not attacks.** The checks detect an agent that failed by
  accident. A malicious step with root or `sudo` can stop the agent and fake
  the service state and files both checks read; they do not resist that.
- **Scorecards exception.** The `scorecards` job of `reusable-scorecards.yml`
  has no verify or recheck step: the Scorecard API rejects published results from a job
  with any non-`uses:` step. That job's own agent startup is therefore not
  verified. Its `egress-preset` job, which it needs, runs the verify step and
  rejects a non-`block` `egress-policy` input before the scorecards job
  starts, so audit is still refused there.

The 60 s deadline matches the Docker readiness barrier below. An agent that
needs longer fails the job; that is deliberate. Docker setup jobs keep their
own `wait-for-harden-runner.sh` barrier as well: it adds the `docker info`
check after the agent restarts Docker, while this step adds the policy,
subscription and configuration checks the barrier lacks and covers the jobs of
the Docker reusables that set up no Docker. Once the agent is `Initialized`,
the barrier's own wait returns at once, so the overlap costs nothing.

### Egress profiles for a copy under another namespace (#1597)

This repository, and everything released from it, blocks by default; a caller
may opt out at run time with the `LGTM_CI_EGRESS_POLICY` variable
([Egress opt-out variable](#egress-opt-out-variable), owner decision of
2026-12-11, which supersedes the block-only statement here). Some
adopters copy these workflows and actions into their own namespace and run
them on private repositories without a StepSecurity subscription. There the
agent turns `block` into audit, so the verify step above fails every job, as
intended. For that case a copy can be generated with another **egress
profile**.

The profile is chosen once, when the copy is generated. It is not a workflow
input, variable, secret or environment value: no workflow, action or script of
this repository runs the generator or the notice script. A generated `audit`
or `none` copy replaces the effective-policy expression of #1790 with its
literal policy, so `LGTM_CI_EGRESS_POLICY` has no effect on it.
`tests/python/test_egress_profile_contract.py` pins that, and that this
repository's own tree is the `block` profile, byte for byte.

| Profile | What runs in each hardened job                                                        | Egress enforced                       | Sent to a third party                                                                        | For                                                                                    |
| ------- | ------------------------------------------------------------------------------------- | ------------------------------------- | -------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| `block` | harden-runner with `egress-policy: block`, the verify step and the rechecks           | Yes, on GitHub-hosted Linux, verified | Whatever harden-runner reports for an enforced job (not covered here)                        | This repository, and any copy where StepSecurity enforcement is available              |
| `none`  | No harden-runner; a notice step                                                       | No                                    | Nothing from this tooling                                                                    | **Recommended** for a copy on private repositories without a StepSecurity subscription |
| `audit` | harden-runner with `egress-policy: audit`; a notice step; no verify step, no rechecks | No                                    | DNS names, connections and run metadata, see [below](#what-audit-mode-sends-to-stepsecurity) | Only an adopter who accepts that reporting                                             |

#### What audit mode sends to StepSecurity

**An adopter who may not send the data below to a third party must not use
the `audit` profile, and should use `none`.** This is the attempted
transmission as read from the source of harden-runner v2.22.3 and agent
v0.18.0, for a private repository without a subscription; it was not
measured on a live run.

- For each DNS name the agent resolves for the job (cache misses that
  resolve), it sends the name, the resolved IP address and a timestamp
  ([dnsproxy.go#L183](https://github.com/step-security/agent/blob/v0.18.0/dnsproxy.go#L183),
  [apiclient.go#L59](https://github.com/step-security/agent/blob/v0.18.0/apiclient.go#L59)).
- For outbound connections it can send the public IPv4 destination, port,
  reverse-resolved domain, timestamp, status, and information about the
  executable or container tool that made the connection, including hashes
  ([eventhandler.go#L165](https://github.com/step-security/agent/blob/v0.18.0/eventhandler.go#L165)).
- At start-up it sends the repository owner and name, run identifiers and
  the job name
  ([setup.ts#L443](https://github.com/step-security/harden-runner/blob/v2.22.3/src/setup.ts#L443)).
- Reports go to `prod.app-api.stepsecurity.io`. Audit mode sends them even
  when telemetry is disabled (`!DisableTelemetry || EgressPolicy ==
EgressPolicyAudit`,
  [apiclient.go#L61](https://github.com/step-security/agent/blob/v0.18.0/apiclient.go#L61)),
  and no harden-runner input turns this off while the agent runs.
- In return the adopter gets a per-job log of resolved names (printed in the
  `Post Harden runner` step) and StepSecurity's global block-list of known
  malicious hosts. No enforcement.

The generator prints a short version of this on stderr whenever it writes an
`audit` copy.

#### Generate a copy

From a checkout of the release you want to copy:

```bash
uv run python scripts/ci/bootstrap/render-egress-profile.py \
  --profile none --out ../copy
# later, to check the copy is still what that release generates:
uv run python scripts/ci/bootstrap/render-egress-profile.py \
  --profile none --out ../copy --check
```

Then rename the namespace in the copy (as you do today) and commit it.
`--check` applies to the generated tree **before** any such renaming; run it
against an unrenamed copy (for example in a scratch directory) to see whether
a release changes anything.

For each new release:

1. Check out the release tag.
2. Generate into a new, empty directory with the same `--profile`.
3. Rename the namespace in that directory.
4. Replace the copy's files with the result and commit.

Generating into an empty directory each time is the simplest safe route. If
you regenerate over an existing copy instead, leave the marker file
(`.lgtm-ci-egress-profile.json`) out of the namespace renaming: the generator
reads it to recognise its own output, and refuses a directory whose marker it
does not recognise.

- `--out` must be outside the checkout (the source is only read), and either
  empty or a copy this generator wrote. The output holds every file a copy
  runs from: `.github/workflows/`, `.github/actionlint.yaml`,
  `.github/actions/`, `examples/`, `schemas/` and `scripts/`, plus a marker
  file, `.lgtm-ci-egress-profile.json`, naming the profile, the source commit
  and the generator (no timestamp, so the output is deterministic). Copy the
  rest of the repository as you do today. The generator needs no network
  and only the Python standard library.
- Every rewritten workflow and example starts with one comment line naming
  its profile.
- Generating again over a copy removes files of that surface that the
  release no longer produces; nothing outside the surface is touched.
  `--check` reports files that differ, are missing or are no longer
  generated, and a missing or different marker.
- Before writing anything, every destination is checked: a symlink at or
  above it (below `--out`), a path resolving outside `--out` or inside the
  source tree stops the run, and nothing is written.
- The generator refuses a source tree whose marker names a profile other
  than `block`: a copy cannot be regenerated from another copy.
- `--profile block` (the default) writes the same files unchanged.
- `scripts/ci/bootstrap/sync_inline_blocks.py --check` is a check of this
  repository's block tree and is not meant to run in an `audit` or `none`
  copy (it counts verify and recheck blocks the copy no longer has). In a
  copy, the generator's `--check` is the drift check.

How an adopter uses each profile:

- **`none`**: generate with `--profile none`, rename the namespace, commit.
  Callers keep passing `egress-policy`, `egress-preset` and
  `allowed-endpoints` if they like; the inputs are accepted and ignored.
- **`audit`**: read [what audit mode sends](#what-audit-mode-sends-to-stepsecurity),
  generate with `--profile audit`, rename and commit. Callers must pass
  `egress-policy: audit` or nothing (the default is `audit`); `block` fails
  the notice step.
- **`block`**: use this repository's releases directly, or generate with
  `--profile block` (an identical copy) where StepSecurity enforcement is
  available.

#### What the non-block profiles change

In `.github/workflows/` and `examples/` (at any depth), in every hardened
job:

- The `Verify harden-runner agent` step becomes `Report egress not enforced`,
  generated from `scripts/ci/bootstrap/egress-profile-notice.sh` with the
  same `id` (`verify-harden-runner`) and `if:`, so conditions that read it
  keep working. It checks nothing about the agent. It keeps the verify
  step's checks that are not about egress: `RUNNER_ENVIRONMENT` and
  `RUNNER_OS` must be known, and a public repository on a self-hosted runner
  fails (#1552), so `REPOSITORY_PRIVATE` stays in its environment. It then
  writes a `::notice::` annotation and a job-summary line:
  - `audit`: "Egress is not enforced in this job (audit egress profile): any
    step can send data to any host. Where harden-runner runs, it only logs,
    and reports resolved DNS names and connections to StepSecurity." Any
    `egress-policy` other than `audit` fails the step, so an audit copy
    cannot be called as if it enforced `block`.
  - `none`: "harden-runner is not run in this copy (egress profile none):
    there is no egress control and no egress monitoring; any step can send
    data to any host."
- The end-of-job and pre-publish `Recheck harden-runner agent` steps are
  removed. The publish steps keep their own `if:`, so they run exactly when
  they did, minus the recheck.
- The Docker `Summarize blocked egress` steps are removed: their advice ("add
  … to allowed-endpoints") assumes egress was blocked.
- Input descriptions no longer say the allow-list is enforced.

`audit` also:

- runs harden-runner with `egress-policy: audit`: a literal `block` becomes
  `audit`, `${{ inputs.egress-policy }}` stays, and every `egress-policy`
  input defaults to `audit`;
- gives `validate-runner-policy` steps `tier: permissive`, the only tier
  that accepts `audit` (it then adds its own warning).

`none` also:

- removes every `step-security/harden-runner` step;
- removes each step whose only purpose is to configure or check
  harden-runner: `Fail on unknown egress-preset`, `validate-runner-policy`,
  the Docker `Wait for hardener Docker readiness` barrier (it waits for an
  agent that is not installed) and the release failure notifier's `Refuse
block egress on runners that cannot enforce it`;
- sets every `egress-policy` value and input default to `none`, so no step
  sees a caller's `block` (for example the AI review provider check that
  applies only under `block`). The `egress-policy`, `egress-preset` and
  `allowed-endpoints` inputs (and their variants) stay declared, so callers
  do not break, and their descriptions start with "Ignored in this copy".
- rewrites the description of `.github/actions/checkout-and-harden`, which
  otherwise says harden-runner runs first in the job. The generator fails
  when that sentence is not found exactly once, so a reworded source cannot
  keep the claim. Other composite actions are copied unchanged.

The copy's own validators accept the notice step (#1688). The tooling App
check (`validate-tooling-token.sh`) allows it before the tooling App mint
only with the notice's exact body and its `env:` keys `EGRESS_PROFILE`,
`EGRESS_POLICY` and `REPOSITORY_PRIVATE` (`PRE_MINT_BLOCKS` in
`scripts/ci/quality/tooling_app_ambient.py`). The inline-shell check accepts
it as a generated copy of its source. The step checks the runner and
prints; it holds no token. `tests/python/test_egress_profile_validators.py`
writes each profile and runs both checks on the result.

Allow-lists and presets stay in the files, so going back to `block` is a
matter of generating the copy again with `--profile block`.

The generator fails, naming the file and the line in the generated file,
when a policy value it does not recognise survives the rewrite: a quoted
`'block'` or `"block"`, `block # comment`, an expression such as
`${{ 'block' }}`, or `egress-policy` in a flow mapping
(`with: {egress-policy: block}`). Write such values in the plain forms this
repository uses.

**What the non-block profiles do not protect against.** No egress is
enforced in either. A compromised dependency, action or script can send
source code, tokens and secrets to any host, and the allow-list is not
applied. The pre-publish and end-of-job checks are gone, so nothing stops a
publish step after a mid-job compromise. Under `audit`, without a
subscription, the agent also leaves sudo enabled and file monitoring off,
whatever the workflow asks for. Under `none` there is no monitoring at all:
nothing records which hosts a job contacted.

**Nothing replaces egress control in a `none` copy.** The generator removes
harden-runner and puts nothing in its place. If the copy's jobs need network
limits, the adopter has to supply them outside these workflows, for example
with runner or network-level controls of their own.

**Exception.** The Scorecards job (`reusable-scorecards.yml`, job
`scorecards`) runs harden-runner but may contain only `uses:` steps, a
constraint of `ossf/scorecard-action` when it publishes results, so it gets
no notice step. Under `none` its harden-runner step is removed; under
`audit` it runs in audit mode without a notice. Its `egress-preset` job gets
the notice. The contract test holds this as the only exception.

**Not covered.** Text outside the workflows (this page, `examples/README.md`,
`.github/actions/README.md`, comments) still describes block mode. Scripts
copied verbatim that only `block` workflows run, such as
`scripts/ci/actions/docker/summarize-blocked-egress.sh` (it skips its scan
under `audit`; no generated non-block workflow calls it) and
`scripts/ci/actions/validate-harden-runner-action-ref.sh` (a repository lint
that expects harden-runner steps), are in the copy but are not run by it.
`scripts/ci/actions/resolve-ai-review-provider.sh` skips its block-only
check under any other policy.

## Action-only reusables

Some reusables wrap a third-party GitHub Action for a single check. They do
**not** run the full lgtm-ci script suite — only the `checkout-and-harden`
tooling checkout from a sparse lgtm-ci checkout, where they need
`scripts/ci/actions`.

<!-- markdownlint-disable MD013 -->

| Reusable                         | Third-party action                    |
| -------------------------------- | ------------------------------------- |
| `reusable-pr-labeler.yml`        | `actions/labeler`                     |
| `reusable-dependency-review.yml` | `actions/dependency-review`           |
| `reusable-semantic-pr-title.yml` | `amannn/action-semantic-pull-request` |
| `reusable-codeql.yml`            | `github/codeql-action/*`              |
| `reusable-scorecards.yml`        | OpenSSF Scorecard action              |

<!-- markdownlint-enable MD013 -->

For these workflows:

- Pin the reusable `uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-*.yml@<sha>`
  ref in production.
- `tooling-ref` is **optional** on the action-only wrappers that still expose it
  (labeler, dependency-review, semantic-pr-title, codeql) and pins the
  tooling composite only — not CI scripts. When omitted, those reusables
  resolve their own source through `job.workflow_sha` (the called workflow's
  commit). Setting it emits a deprecation warning; use it only when testing
  unreleased composite changes on a branch.
- `reusable-scorecards.yml` does **not** accept `tooling-ref`: the scorecard
  publish allowlist forbids lgtm-ci composites (#540). Its egress inputs
  (`egress-preset` default `scorecard`, `allowed-endpoints`,
  `allowed-endpoints-mode`) still work because the preset map is a YAML
  literal in the workflow file, not a composite. The Scorecard API re-verifies the workflow before
  it accepts published results and rejects a workflow-level `env` and any
  non-`uses:` step in the scorecard job (#1173), so the map and the
  unknown-preset guard live in a separate `egress-preset` job (check name
  `Scorecard egress preset`); the scorecard job's harden-runner reads that
  job's composed `allowed-endpoints` output. An unknown preset therefore fails
  `Scorecard egress preset` and the workflow run, and the `OpenSSF Scorecard`
  check reports skipped; a caller that requires the scorecard check on a
  ruleset should require both names.
- Do **not** assume `tooling-ref` pins the third-party action inside the
  reusable; those actions are pinned by SHA inside the workflow YAML.

`reusable-semantic-pr-title.yml` also sparse-checkouts `scripts/ci/` for small
helper scripts (`prepare-semantic-pr-lists.sh`, `validate-pr-title-length.sh`).
Pass `tooling-ref` when testing unreleased fixes to those helpers.

Script-backed reusables (quality, `test-*`, `validate-*`, pr-auto-assign,
`release-*`, `publish-*`, etc.) resolve `scripts/ci/` and composites from their own
commit (`job.workflow_sha`), so `tooling-ref` is only needed on GHES or when
testing unreleased tooling from a branch; passing it otherwise emits a
deprecation warning.

## Runner selection

Runner-pinnable reusables resolve their runner in this order:

1. A non-empty `runner-image` input supplied by the caller.
2. `vars.LGTM_CI_RUNNER`, visible to the caller repository.
3. The standard GitHub-hosted label, `ubuntu-26.04`.

The input defaults to `""`. In a called workflow, `vars` comes from the
caller repository and organization. An unset or invisible variable therefore
uses `ubuntu-26.04`. The catalog lists this resolved default rather than the
empty input. Existing explicit overrides keep taking precedence.

The generic control-plane workflows `reusable-semantic-pr-title.yml`,
`reusable-pr-labeler.yml`, and `reusable-dependency-review.yml` follow this
same contract. Their job IDs, check names, permissions, event guards and
steps are unchanged. Older immutable workflow pins still use their original
runner; consumers must upgrade to a release containing this repair. See the
[control-plane consumer inventory](control-plane-runner-inventory.md) for
verified pins and the remaining rollout acceptance.

Org administrators can switch consumers by changing `LGTM_CI_RUNNER` or its
selected-repositories access list. A consumer removed from that list falls
back to GitHub-hosted runners when it has no repository variable or explicit
input overriding the selection.

This switch also selects the runner for release, signing, attestation and
write-enabled jobs. The selected runner receives those jobs' credentials and
can request OIDC tokens where permitted. Administrators must trust the runner
provider for those operations before changing the variable or expanding its
access. Callers requiring GitHub-hosted infrastructure should pin
`runner-image`; live npm trusted publishing enforces that requirement.

Consumer-owned jobs can use the same org switch:

```yaml
runs-on: ${{ vars.LGTM_CI_RUNNER || 'ubuntu-26.04' }}
```

The [runner governor runbook](runner-governor.md) describes automatic free-pool
selection, opt-in readiness, manual overrides, and activation evidence. The
governor changes only the org variable value; administrators own repository
selection and visibility. Live scheduling remains disabled until usage
accounting and dry-run acceptance have been verified.

### Runner pinning

Pin `runner-image` only when a job needs a specific runner (for example an
ARM label, a larger image, or an npm trusted-publishing job that requires
GitHub-hosted runners). Otherwise leave it empty so the org switch applies.
Matrix runner selections, macOS/Windows/ARM jobs, the action-only exceptions,
and fixed Docker coordinator jobs keep their existing runner rules.

Renovate tracks the expression fallbacks (including the consumer snippet above),
`STANDARD_RUNNER`, and the final reusable runner labels in `catalog/catalog.yml`
and `docs/catalog.md` with the `github-runners` datasource. They share the
`ubuntu` dependency and one update PR with literal `runs-on:` labels. Earlier
Docker runner-map fallbacks and composite-action evidence stay fixed. The runner
contract requires every `runner-image` default to be empty and fixed Docker
coordinators to match `STANDARD_RUNNER`.

Before enabling Blacksmith for a consumer, run a small reusable pinned to the
candidate lgtm-ci commit, such as `reusable-test-shell-run.yml`, in block mode
(the `egress-policy: audit` input is rejected, #1203; leave
`LGTM_CI_EGRESS_POLICY` unset). The pinned harden-runner supports Blacksmith
(supported since v2.19.0), but Blacksmith runners are self-hosted, so
`Verify harden-runner agent` only warns that hardening is not verified there.
Read blocked endpoints from the harden-runner summary; add any required hosts
to the relevant presets in `scripts/ci/lib/egress/presets.sh`, then run
`bash scripts/ci/egress/sync-workflow-presets.sh`.

The auto-rerun matcher already recognizes
`The runner has received a shutdown signal` and
`lost communication with the server`, independent of the runner provider. It
also checks acquisition-failure annotations for jobs that ran no steps. A
Blacksmith loss matches if it emits one of those exact log strings. Empty or
late logs remain inconclusive (#794); provider-specific annotations or a mid-job
disappearance without a matching log are not covered by the current matcher.
Capture that evidence before adding another signature.

Multi-arch Docker builds use `runner-map` instead of `runner-image`. Pass a JSON
object mapping platform to runner label (for example
`{"linux/arm64":"ubuntu-24.04-arm"}`). On the per-platform (split) path,
platforms not in the map build on the fixed standard `ubuntu-26.04`, with QEMU
for non-amd64 platforms. The shared shell value in
`scripts/ci/lib/standard-runner.sh` is tracked by Renovate and used by both
`classify.sh` (via jq `--arg`) and `validate-runner-contract.sh`. The classifier's
fallback does not use `LGTM_CI_RUNNER`. Explicit mappings, including ARM labels, are
unchanged. The Docker family's fixed jobs run on `ubuntu-26.04` and are not
caller-pinnable (#1183; `ubuntu-24.04` before): the coordinators (`classify`,
`merge`, summaries, scan) and the `build` job of `reusable-docker-build.yml`,
which builds a single platform that has no `runner-map` entry, and builds
QEMU multi-platform when neither `push` nor `validate-on-pr` is set.

#### Docker workflow family and migration path

Since #381 `reusable-docker.yml` is a thin orchestrator: its `classify` job
resolves the build strategy from `platforms`/`push`/`validate-on-pr` and
`runner-map`, then delegates to the focused reusables. See the runner fallback
rename below when upgrading across #1241.

<!-- markdownlint-disable MD013 -->

| Workflow                                     | Responsibility                                                                                                       | `runner-map`?                      |
| -------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `reusable-docker.yml`                        | Orchestrator: classify + delegate (supported entry point)                                                            | Yes (resolved by `classify`)       |
| `reusable-docker-build.yml`                  | Single-platform or QEMU multi-platform build + scan (non-split path)                                                 | No (fixed `ubuntu-26.04` + QEMU)   |
| `reusable-docker-multiplatform.yml`          | Per-platform matrix build + smoke/health gates + manifest merge + sign. Since #1081 a facade over the two rows below | No (takes classify `matrix` input) |
| `reusable-docker-multiplatform-validate.yml` | `push: false` path only: per-platform build, local smoke/health/scan, summary. Read-only (`contents: read`)          | No (takes classify `matrix` input) |
| `reusable-docker-multiplatform-publish.yml`  | Internal `push: true` path: staging pushes, gates, merge, attestation, signing, scan                                 | No (called by the facade)          |
| `reusable-docker-smoke-test.yml`             | Standalone validation of a published image by immutable digest                                                       | No (`runner-image` input)          |

<!-- markdownlint-enable MD013 -->

Migration: callers that only ever hit one path can pin the focused reusable
directly and skip the classify hop — single-platform (or QEMU) consumers call
`reusable-docker-build.yml`; multi-arch consumers that already know their
platform split call `reusable-docker-multiplatform.yml` and pass the matrix
JSON themselves (an array of
`{"platform": ..., "slug": ..., "runner": ..., "qemu": ...}` entries, the
same shape `classify` emits). Post-publish image validation is available
standalone via `reusable-docker-smoke-test.yml`. The staging-tag scheme
(`build-<run_id>-<slug>` children of the release index) is part of the
contract and must not change; the GHCR staging pruner depends on it.

Nested job names: when called through the orchestrator, GitHub prefixes check
names with the delegating job (for example
`<caller-job> / Docker build / Build and Push` or
`<caller-job> / Docker multi-platform / Publish / Merge Manifests`). Update branch
protection / merge-queue required checks accordingly when upgrading across
the #381 split. Since #1081 the multi-platform facade nests its jobs one
level deeper: `Docker multi-platform / Validate / …` on `push: false`,
`Docker multi-platform / Publish / …` on `push: true`, plus
`Docker multi-platform / Upload Trivy scan results (<platform>, <runner>, <slug>, <qemu>)`
for the validate-path SARIF. A direct caller of the facade sees
`<job> / Validate / Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)`
where it used to see
`<job> / Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)`
(all four matrix values are appended).

#### Docker Trivy suppressions

With `scan: true`, both scan paths in `reusable-docker-build.yml`, each
multi-platform validation leg and the published manifest scan use the
caller repository's root `.trivyignore` at the triggering commit
(`github.sha`). Neither `source-ref` nor `tooling-ref` selects exceptions.
Each scan checks out only that file in a fresh `.lgtm-ci-trivy.*` directory
with credential persistence disabled. The directory remains until workspace
cleanup. Self-hosted runners that retain workspaces may accumulate these
directories across jobs. Later scans never reuse them.
Scans require Git 2.28 or newer to avoid
a full archive download on runners without sparse checkout support.
Build jobs still check out their build context separately.

The workflows pass a regular file to Trivy through `trivyignores`. A missing
file leaves the scan unsuppressed, even if a different build ref supplies a
file. Nested files have no effect. A symlink, directory or other non-regular
entry fails the job. The pinned action prints the file, so the gate rejects
the workflow command markers `::` and `##[` anywhere in the file, including
comments. The action writes to `trivyignores` in the workspace. The gate
also rejects an occupied output path.

Keep each exception specific and record the reason in a comment.
`ignore-unfixed` stays false and has no workflow input. Coordinate rollout
with #651 so that the audit flags entries that become fixable or stop
matching. The image scan alone cannot detect those stale exceptions.

#### Docker runner fallback rename (#1241)

Upgrading to #1241 changes each unmapped split leg from `ubuntu-24.04` to
`ubuntu-26.04`. The emitted tuple order is `(platform, runner, slug, qemu)`.
For the observed Rustume publish check, the prefix stays
`🐳 Docker Build & Publish / Docker multi-platform / Publish /`. Its leaf
changes exactly from:

```text
Docker build per platform (linux/amd64, ubuntu-24.04, linux-amd64, false)
```

to:

```text
Docker build per platform (linux/amd64, ubuntu-26.04, linux-amd64, false)
```

Winnow's observed equivalent has the prefix `🐳 Docker Image` and the same
tuple replacement. Publish verify checks also rename; health checks and
validate-path SARIF matrix checks rename when emitted. The orchestrator
nests `<caller> / Docker multi-platform / Validate|Publish / <leaf>`; direct
facade callers omit `Docker multi-platform`, and direct leaf callers omit
both intermediate levels. A release wrapper adds its own outer prefix.
Coordinators, summaries, merge, scan and non-split build names stay stable.

The 2026-10-31 prerequisite inventory found eleven caller job definitions
across four public repositories that can use the old AMD64 fallback:
py-lintro (seven), Rustume (one), podex (two), and winnow (one). All explicitly
map ARM to `ubuntu-24.04-arm`; that mapping stays unchanged. Podex reaches
the split fallback only on version tags; its single-platform PR,
merge-group and ordinary main checks stay unchanged. Empty-map multi-platform
callers also move unmapped ARM legs to the standard with QEMU. Single
unmapped platforms still use the non-split path, and split builds still
require `push` or `validate-on-pr`.

That snapshot found zero affected required contexts among 101 definitions
across 22 repositories, so it indicated no required-check edits. The operator
must repeat the protection and consumer-pin inventory immediately before
merge and coordinate any newly affected required context before the rename.
Live canary validation of emitted contexts is still required. Immutable
consumer pins retain their old behavior until adoption; upgrade `uses` and
explicit `tooling-ref` together. No protection or consumer change is part of
this implementation.

#### Opt-in runner disk and resource observability

Two boolean inputs (default `false`, so existing callers are unchanged) on
`reusable-docker.yml`, `reusable-docker-build.yml`, and
`reusable-docker-multiplatform.yml`:

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input              | Default | Behavior                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------ | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `free-disk-space`  | `false` | Before the build, run `scripts/ci/docker/free-disk-space.sh` on `github-hosted` runners only: print `df -h /` before/after and remove unused ubuntu-24.04 amd64 toolchains (`/usr/share/dotnet`, `/usr/local/lib/android`, `/opt/ghc`, `/usr/local/share/powershell`, and unused `$AGENT_TOOLSDIRECTORY` entries: CodeQL, go, Java_Temurin-Hotspot_jdk, PyPy, Python, Ruby, node). Existence-guarded; no-op on lean/ARM images.                                                     |
| `resource-monitor` | `false` | Before the build, start `scripts/ci/actions/resource-monitor.sh start` (30s loop of `date` + `free -m` + `df -h /`, each line prefixed `[resource-monitor]` and teed to stdout plus `$RUNNER_TEMP/resource-monitor.log`). Start is best-effort (`continue-on-error`) so a sampler fault does not skip the image build. Stdout is the kill-case signal: a VM shutdown cancels remaining steps, so the `if: always()` dump of the last ~100 lines only runs when the runner survives. |

<!-- markdownlint-enable MD013 MD060 -->

Scripts resolve from the `.lgtm-ci-tooling` checkout — callers do not vendor
them. Example consumer opt-in:

```yaml
with:
  free-disk-space: true
  resource-monitor: true
```

#### Runner pinning exceptions

These reusables intentionally omit `runner-image`:

<!-- markdownlint-disable MD013 -->

| Reusable                   | Rationale                                         |
| -------------------------- | ------------------------------------------------- |
| `reusable-codeql.yml`      | Action-only wrapper (`github/codeql-action/*`)    |
| `reusable-scorecards.yml`  | Action-only wrapper                               |
| `reusable-publish-gem.yml` | OIDC publish; runner pin under attestation review |

<!-- markdownlint-enable MD013 -->

Contract enforcement: `scripts/ci/quality/validate-runner-contract.sh` (covered
by BATS). See [reusable-workflows.md](reusable-workflows.md#runner-pinning) for
caller examples including `runner-map`.

### Job timeouts

Every reusable exposes a `timeout-minutes` input (type: number) wired to
`timeout-minutes:` on its primary job so callers can bound runtime. Defaults
are sized per workflow (small API wrappers 5–10, builds/tests 15–60;
scan-style workflows such as CodeQL and Scorecard get larger defaults). Jobs
that compose another reusable via `uses:` rely on the called workflow's own
`timeout-minutes` default instead.

Beyond the caller-facing input, **every job with `runs-on` must declare a
`timeout-minutes`** — either wired to `${{ inputs.timeout-minutes }}` (the
main workload) or a literal cap. Lightweight coordinator legs (matrix
`prepare`/`setup`, result `aggregate`/`merge`/`publish`, and pages-status
jobs) and the failure-reporter legs keep an **independent literal cap**
(`timeout-minutes: 10`): the caller's `timeout-minutes` bounds the main test
job, and lowering it must not silently uncap — or, for reporters, cancel —
these short-running legs. Only jobs that hand off to another reusable via
`uses:` are exempt, because they carry no `runs-on` of their own.

The one file-level exception is `reusable-release-recover-resume.yml`, the
internal resume stage of `reusable-release-recover.yml` (#1081). Its jobs keep
the fixed caps they had before the split (35 minutes for the npm resume with
its propagation wait, 15, 5 and 10 for the others). The facade's
`timeout-minutes` bounds the plan stage, as it bounded the `resolve` job
before.

`scripts/ci/quality/validate-runner-contract.sh` enforces both the input's
presence and the per-job cap. It maintains two exception mechanisms mirroring
the runner-image exceptions: `TIMEOUT_MINUTES_EXCEPTIONS` (file-level, exempt
from exposing the input) and `TIMEOUT_PER_JOB_EXCEPTIONS` (job-level, keyed by
`<file>.yml:<job-id>`, exempt from the per-job cap).
`TIMEOUT_MINUTES_EXCEPTIONS` holds one entry,
`reusable-release-recover-resume.yml` (see above); `TIMEOUT_PER_JOB_EXCEPTIONS`
is empty. Add an entry here with justification before adding one to the script.

#### Egress policy exceptions

`reusable-publish-rust-release.yml` exposes `egress-policy` with default
`block` and forwards it to `reusable-build-rust-binaries.yml`. Every job of
both, the tag verification and GitHub release jobs included, runs
harden-runner with the effective policy of #1790: `block` unless the caller
opted out with `LGTM_CI_EGRESS_POLICY=audit`
([Egress opt-out variable](#egress-opt-out-variable)). The tag verification
and GitHub release jobs check the block-only input in their verify steps and
validate the runner policy at tier `strict`, passing the effective policy as
`effective-egress-policy`; with the opt-out the tier passes with a warning.
Callers can extend the allowlist for the binary build job through `allowed-endpoints`
and `allowed-endpoints-mode`; the tag verification and GitHub release jobs
keep their fixed presets (`github-minimal` and `github-tooling`) and do not
accept caller endpoints.

See [reusable-workflows.md](reusable-workflows.md) (CodeQL build-mode) for
interpreted-language scanning guidance.

## Python on the runner

Some lgtm-ci shell scripts need **Python 3.11 or newer** (#1428). They
call Python through one helper, `run_python` in `scripts/ci/lib/python.sh`,
which checks the version before anything runs. These scripts are covered:

- the release ecosystem updaters `python`, `rust` and the `pep621` manifest
  kind (`scripts/ci/release/ecosystems/python.sh`, `rust.sh`, `pep621.sh`),
  which run in the version-PR job;
- `scripts/ci/release/generate-changelog.sh`, when `CATALOG_RELEASE_NOTES` is
  on;
- the notification actions `scripts/ci/actions/notify-slack.sh` and
  `scripts/ci/actions/notify-discord.sh`, including dry runs (#638);
- the maintenance checks `egress-dns-check.sh`, `results-hosts-drift.sh` and
  `attestation-store-drift.sh`;
- the repository checks `check-deprecations.sh` and
  `validate-tooling-token.sh`;
- the security checks `scripts/ci/security/check-vuln-suppressions.sh`
  (`reusable-vuln-suppression-check.yml`) and `run-lintro-audit.sh`
  (`reusable-security-audit.yml`) (#1591).

Other jobs are not held to it. A job where `setup-python` installs the
version the caller chose, such as the matrix of `reusable-test-python.yml`,
the Python dist build or the PyPI upload, runs that version as before. No
script that such a job runs after the install may call the helper; the test
`tests/python/test_caller_python_rule.py` enforces this.

**Behaviour change.** The `python` release ecosystem and the `pep621`
manifest kind used to work on a runner whose `python3` was 3.10 with `tomli`
installed. They now stop with the error below on such a runner. The `rust`
ecosystem already needed 3.11; on an older Python it now exits 69 with this
error, where it used to exit 1 with its own message. The default runner
images are not affected.

The Slack and Discord actions used to need Bash, jq and curl. They now
exit 69 before building or delivering a notification if Python 3.11 or
newer is unavailable. On `ubuntu-22.04` or a self-hosted runner with an
older Python, set up Python 3.11 or newer before either action.

The two security checks changed the same way (#1591). The vulnerability
suppression check already needed 3.11 (`tomllib`); on an older Python it
now exits 69 before the scan, where it used to fail with a Python
traceback. The security audit used to run on any Python 3, but on 3.10 it
silently ignored the suppressions in `.osv-scanner.toml`; it now exits 69
before the image pull, with the step outputs `audit-failed` 1 and
`exit-code` 69.

The covered scripts use `python3` on the runner's `PATH`:

- The default runner images meet it: `ubuntu-26.04` and `ubuntu-24.04` ship
  Python 3.12 or newer.
- `ubuntu-22.04` ships Python 3.10 and does not. Neither does any other image
  or self-hosted runner whose `python3` is older than 3.11. Check with
  `python3 --version` before pointing `runner-image` or `LGTM_CI_RUNNER` at it.
- `python3` is looked up in the absolute `PATH` entries only. An empty or
  relative entry is skipped, so a file named `python3` in the working
  directory is not picked up through one. The lookup trusts the absolute
  directories on `PATH`: it pins a path, not a file's contents, so a job
  that lets untrusted code write to a `PATH` directory is not protected.
- On an older Python the step stops before running any Python script, with
  exit status 69 (2 in the two maintenance checks, which keep their 0, 1, 2
  statuses) and one annotation line that names the version found, the
  interpreter path and the requirement:

  <!-- markdownlint-disable MD013 -- one annotation line, quoted verbatim -->

  ```text
  ::error::Python 3.10.12 at /usr/bin/python3 is too old; lgtm-ci scripts need Python 3.11 or newer (see "Python on the runner" in docs/workflow-contract.md)
  ```

  <!-- markdownlint-enable MD013 -->

  With no `python3` at all the line says `python3 not found on PATH`.
  Exit status 69 is never one of the results a script reports itself, so an
  unsupported Python is never read as, for example, failing hosts in the
  allow-list DNS check. The two security checks also pass through the
  status of the scanner and of `docker pull`; if one of those tools ever
  exits 69, the annotation line above is what tells a refused Python
  apart. When the version cannot be read at all, the line
  also quotes the first line the interpreter wrote to stderr.

- `PYTHON`, where a script documents it, picks another interpreter and is
  held to the same requirement. There is no fallback from a `PYTHON` that
  does not exist to `python3`. The release ecosystem updaters and the two
  security checks ignore `PYTHON`: the version-PR job and the suppression
  check hold write tokens, and neither security check ever read `PYTHON`.
  They always run `python3` from `PATH`, resolved once to an absolute path.
  The two security checks also run every Python call isolated (`-I`), so
  `PYTHONPATH` is ignored and neither the working directory nor the
  script's own directory is importable. A custom `FORMAT_SCRIPT` for the
  audit must therefore be a single file that imports only the standard
  library. If the audit ends early for any reason, it still writes the
  step outputs of a failed audit.
- The maintenance checks report only 0 (clean), 1 (hosts fail or drift
  found) and 2 (error). A refused interpreter is an error there: exit 2,
  with the annotation above and the original status 69 in the log.

Composite actions that install their own Python (`setup-python`) are not
affected. The helper checks the version only: it does not change the
working directory, the interpreter flags or the environment of the call.
Other shell scripts and `run:` lines still call `python3` directly (#1591
tracks them). Where their Python needs 3.11, an older interpreter fails
with Python's own error until they move onto the helper. Where it runs on
older versions too, they stay as they are, so a runner with an older
`python3` keeps working there.

## Migration: test summary publishing (#281)

Breaking renames unify test/coverage PR comments behind **`publish-test-summary`**
and dedicated publish reusables. Transport (marker upsert) stays on
`post-pr-comment` action/script.

### Caller inputs and jobs

- `post-pr-comment: true` → `publish-test-summary: true`
- `post-pr-comment: false` → `publish-test-summary: false`
- `coverage-pr-comment: true` (with or without `post-pr-comment`) →
  `publish-test-summary: true` only
- `coverage-pr-comment: false` and `post-pr-comment: true` →
  `publish-test-summary: true`
- Caller job `quality-pr-comment` → `publish-quality-summary`
- `comment-on-failure` on `reusable-validate` → `publish-validation-report`
- `comment-on-pr` on `reusable-link-check` → `publish-link-check-report`

### Reusable workflows and scripts

- `reusable-test-pr-comment.yml` → `reusable-publish-test-summary.yml`
- `reusable-coverage-pr-comment.yml` → `reusable-publish-test-summary.yml`
- `reusable-quality-pr-comment.yml` → `reusable-publish-quality-summary.yml`
- `reusable-artifact-pr-comment.yml` → `reusable-publish-artifact-report.yml`
- `generate-coverage-pr-comment.sh` and `generate-test-comment.sh` →
  `generate-test-summary.sh` with `generate-coverage-comment` for rich tables
- Input `prebuilt-comment-file` → `prebuilt-test-summary-file`
- Input `comment-file` on artifact report reusable → `report-file`
- Validation artifact `validation-comment` → `validation-report`

### Comment body selection

When `publish-test-summary: true` on a language test reusable or
`reusable-coverage`:

- Coverage not requested (`coverage: false` / `coverage-enabled: false`):
  `generate-test-summary.sh` posts pass/fail totals only — **no** Coverage /
  Code Coverage / Coverage Details sections and **no** “Unable to retrieve
  coverage…” warning (disabled coverage must not look like a broken run)
- Coverage collected with a downloadable artifact (Rust LCOV, Python JSON when
  `upload-coverage: true`): `generate-coverage-comment` (rich table). The
  artifact is downloaded into a new, empty directory under `runner.temp`
  (`make-results-download-dir.sh`), never into the checkout: the download
  action extracts over existing files, so a report the checkout already held
  could pass for the downloaded one. The download is tolerated, so a
  `Check coverage report` step (`check-rich-coverage-report.sh`) goes by its
  outcome, not its conclusion, and by whether that directory holds the report
  (#1775): when the artifact did not arrive, or arrived without the report,
  the publisher posts the totals summary below instead of a rich table with
  nothing in it. The renderer reads the path that step resolved
- Coverage collected without an artifact (e.g. Python with `upload-coverage: false`):
  `generate-test-summary.sh` (pass/fail totals with coverage percent; requires
  `coverage-enabled: true`)
- Coverage requested but the report/percent is missing: totals summary keeps the
  warning-flavored “Unable to retrieve coverage…” UX
- Shell/kcov: totals only (rich table not yet supported); with `coverage: false`
  the coverage block is omitted like other languages

Callers thread `inputs.coverage` (or `true` for `reusable-coverage`) into
`reusable-publish-test-summary.yml` as `coverage-enabled`, which sets
`COVERAGE_ENABLED` for `generate-test-summary.sh`.

Both comments state the thresholds the run's coverage gate enforced, from the
inputs the gate took (#1775): `coverage-threshold` and the per-metric
`coverage-threshold-lines`, `-branches`, `-functions` and `-statements`. The
rich comment resolves and judges them with the gate's own code
(`enforced-thresholds: "true"`), so a metric without a threshold shows `-`,
never `0%`, and a threshold on a metric the report does not measure shows as
unavailable, never as met. The totals summary carries line coverage only: it
states the line threshold and lists the others as checked by the gate. Rules
and precedence:
[Coverage thresholds](actions/coverage.md#coverage-thresholds).

Rich coverage comments use `generate-coverage-comment` with an optional
`test-suite-name` input. When set, the visible heading becomes
`## 📊 Code Coverage Report — {test-suite-name}`; `comment-marker` remains the
upsert identity.

### Coverage format integrity (#1078)

`reusable-coverage.yml` keeps the merged report in its input format unless
`output-format` requests another one; LCOV is preserved end-to-end (merge,
threshold, badge, comment). `collect-coverage` checks a detected format
against the file's content before merging and fails by name on a mismatch,
and exits 2 with `unsupported coverage conversion: <src> -> <dst>` when the
requested output has no converter — it never falls through to an empty
report. Line-only LCOV (no `BRF`/`BRH`/`FNF`/`FNH` records) is a supported
input: branch and function coverage are reported as `n/a`, not `0%`, and the
rich comment skips those two thresholds. Coverage stays single-runtime; this
does not reintroduce matrix merging (#756). Artifact names and the
`merged-coverage.json` path for JSON inputs are unchanged; LCOV inputs now
produce `merged-coverage.lcov`.

Node test reusables upload the coverage payload from
`{working-directory}/{coverage-summary-file}` under `coverage-artifact-name`.
Since #1091 that input defaults to empty and resolves to
`<artifact-prefix>-coverage` at both the upload and the publisher, so the
effective defaults are `node-coverage` on `reusable-test-node` and
`node_custom-coverage` on `reusable-test-node-custom` (the prefixes default
to `node` and `node_custom`), and the two cannot collide in one run (see
[reusable-workflows.md](reusable-workflows.md#calling-a-language-test-reusable-twice-in-one-run-1091)).
`publish-test-summary` must pass the same path (including the `working-directory`
prefix when it is not `.`) as `coverage-file` to
`reusable-publish-test-summary.yml` so `download-artifact` resolves the summary
inside `coverage-test-summary/`.

### Compat vs coverage contract (#340)

Rust, Node, and Python test reusables share a **two-mode contract**:

<!-- markdownlint-disable MD013 -- compat/coverage table; column text exceeds default line length -->

| Mode         | Multi-runtime input                   | `coverage` | `publish-test-summary` | PR comment |
| ------------ | ------------------------------------- | ---------- | ---------------------- | ---------- |
| **Compat**   | `*-versions` / `rust-toolchains`      | `false`    | `false`                | none       |
| **Coverage** | single `*-version` / `rust-toolchain` | `true`     | `true` (optional)      | one        |

<!-- markdownlint-enable MD013 -->

Multi-runtime matrix inputs:

- Python: `python-versions` (comma-separated)
- Node: `node-versions` (comma-separated)
- Rust: `rust-toolchains` (comma-separated)

Single-runtime inputs (`python-version`, `node-version`, `rust-toolchain`, or
deprecated Rust `toolchain`) allow `coverage: true` and
`publish-test-summary: true`.

**Enforcement:** `validate-test-compat-coverage-contract.sh` runs in each
reusable `prepare` job and fails when a non-empty multi-version matrix is
combined with `coverage: true` or `publish-test-summary: true`.

**Permissions split:** test/matrix jobs use `contents: read` only; PR comments
run in a separate `publish-test-summary` job (`pull-requests: write`) that
delegates to `reusable-publish-test-summary.yml`.

### `draft-pr-skip`

All language test reusables (`reusable-rust-test`, `reusable-test-python`,
`reusable-test-node`, `reusable-test-node-custom`, `reusable-test-shell`) default
`draft-pr-skip: true` so draft PRs skip test and summary jobs unless callers set
`draft-pr-skip: false`.

A caller that keeps the default must list `ready_for_review` in its
`pull_request` types:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, ready_for_review]
```

The default types are `opened`, `synchronize` and `reopened`. Marking a
draft ready then starts no new run, the test jobs stay `skipped`, and a gate
that accepts skipped checks passes with no tests run (#1471).

### `pipeline-skip`

`reusable-test-python` accepts `pipeline-skip` (default `false`). Callers that
classify a pull request diff as pipeline-irrelevant (docs-only, verified
version-bump PRs) set `pipeline-skip: true` so prepare/test/aggregate/summary
jobs skip **inside** the running reusable. Those jobs still report their
required nested check contexts as skipped — unlike skipping the reusable caller
at the workflow level, which collapses nested contexts and deadlocks merges
(py-lintro#1359). Pair with an always-green `reusable-required-check` gate in
the caller when the org ruleset requires both nested and gate contexts.

### Frozen installs and private git dependencies (#1021)

`reusable-test-python` (and the `setup-python` composite) install with
`uv sync --frozen`. A plain `uv sync` first validates `uv.lock` against
`pyproject.toml`; when the lock is out of date (a version bump that skipped
`uv lock` is the usual cause) it re-resolves the project, and re-resolution
fetches **every** locked git source, including dependency groups the job never
installs. On a cold cache a private host with no credentials fails the install
with `could not read Username for 'https://github.com'`. `--frozen` installs
the committed lock verbatim: only the groups being installed are fetched, and
nothing is re-resolved.

Consequences for callers:

- **Commit `uv.lock` and keep it current.** The workflow does not refresh it;
  run `uv lock --check` in your own CI. A project with `pyproject.toml` but no
  `uv.lock` gets one `uv lock` in the job (with a warning) and then the frozen
  install.
- **Private git dependencies in groups you install** still need credentials.
  Pass the named optional secret `GIT_DEPS_TOKEN`; the workflow configures a
  host-scoped `url.https://<user>:<token>@<host>/.insteadOf https://<host>/`
  rewrite in a dedicated step immediately before the install and removes it
  right after. Both steps are skipped when the secret is empty.
  `git-deps-host` (default `github.com`, lower-cased) scopes the rewrite to
  one host; `git-deps-username` (default `x-access-token`, the username
  GitHub App installation tokens and fine-grained PATs expect) pairs with
  the token. Cleanup removes only entries for that user@host. The token
  must match `[A-Za-z0-9._~-]+`. Between the two steps the rewrite sits in
  the runner's global git config, so a build backend of a dependency being
  built during the install could read it; scope the token to the
  repositories the dependency lives in.
- **The `setup-python` composite** runs the same frozen install but has no
  `GIT_DEPS_TOKEN` path of its own; callers of the composite configure git
  auth in their own step when an installed extra is private.
- **Egress.** The host must be reachable under the job's allowlist.
  `github.com:443` is in the `pypi` preset; any other host goes through
  `allowed-endpoints` with `allowed-endpoints-mode: append`.
- **Never `secrets: inherit`.** The workflow declares exactly one optional
  secret for this purpose and no generic pre-sync hook; a caller forwards the
  token explicitly, scoped to the repositories the dependency lives in.

The workflow selects optional dependencies through `extras`, which maps to
`uv sync --extra`, so a private git dependency the job must install has to
live in a `[project.optional-dependencies]` extra (not a
`[dependency-groups]` group, which `extras` cannot select):

```toml
[project.optional-dependencies]
engine = ["trading @ git+https://github.com/acme/trading@<sha>"]
```

```yaml
jobs:
  test:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      extras: "engine" # the extra that pulls the private git dependency
      git-deps-host: github.com
    secrets:
      GIT_DEPS_TOKEN: ${{ secrets.ENGINE_REPO_TOKEN }}
```

The same frozen discipline applies to every `uv` invocation after the
install: `run-pytest.sh` uses `uv run --frozen`, because a plain `uv run`
re-locks and re-syncs the project on every call and would reintroduce the
cold-cache fetch the install step just avoided.

### PR comment fields (#1677)

- **2026-11-20 — new input** (additive, no migration): `comment-fields`
  (string, default empty) on the `post-pr-comment` action and on every
  reusable workflow that posts a comment: the test summary publisher and its
  facades, the quality, security, file breakdown, artifact preview and
  artifact report publishers, `reusable-link-check.yml`,
  `reusable-validate.yml` and `reusable-semantic-pr-title.yml`. The values
  show under the comment's heading
  ([rules](comment-fields.md)). Callers that do not set it see no change: the
  comment is posted byte for byte as before.
- **Downgrading** after the input was used with `comment-history: true`: an
  older release does not recognise the `fields=` stamp, so its next run nests
  the whole previous comment, archive included, inside one "earlier run
  (unstamped)" entry, where the neutralised history lines show as visible text.
  Nothing is lost.
- **Shared sanitiser** (every comment): a link's visible text now shows a port
  other than 443 (`[example.com:8443](…)`); a URL whose host a browser reads as
  an IPv4 address other than a plain dotted quad (`0x08080808`,
  `010.010.010.010`, `134744072`) is no longer linked; and `/issues/N`-style
  GitHub paths in plain text are broken so they create no cross-reference.

### PR comment run history (#1346)

- **2026-11-05 — new inputs** (additive, no migration):
  `comment-history` (boolean, default `false`) and `comment-history-limit`
  (number, default `3`) on `reusable-publish-test-summary.yml` and its eight
  facades (`reusable-coverage`, `reusable-rust-test`, `reusable-site-quality`,
  `reusable-test-e2e-playwright`, `reusable-test-node`,
  `reusable-test-node-custom`, `reusable-test-python`, `reusable-test-shell`),
  `reusable-publish-quality-summary.yml`,
  `reusable-publish-security-audit-comment.yml`,
  `reusable-publish-file-breakdown.yml`,
  `reusable-publish-artifact-report.yml` and
  `reusable-publish-artifact-preview.yml`; `history`, `history-limit` and
  `history-summary` on the `post-pr-comment` action. With history on, the
  comment keeps earlier runs in a collapsible "Previous runs" archive under the
  latest result
  ([format](actions/pr-comments.md#run-history-history-1346)). Callers that do
  not set them see no change: the comment is overwritten exactly as before. The
  read-only `*-run.yml` variants do not declare the inputs, since they publish
  no comment.

## Permissions by mode

GitHub validates **all** jobs in a called reusable workflow at parse time,
regardless of job `if:` conditions. Workflows that bundle lint/test/coverage with
optional PR summaries and reports therefore split comment posting into dedicated reusables
(for example `reusable-quality-lint.yml` + `reusable-publish-quality-summary.yml`).
Callers that disable comments or run on tag/release events should invoke the
lint/test/coverage reusable only and omit the publish reusable entirely.

### Direct caller pattern (no orchestrator)

Callers invoke `reusable-quality-lint.yml` and `reusable-publish-quality-summary.yml`
directly — there is no intermediate orchestrator workflow. This produces a single
nesting hop (`ci.yml` → `reusable-quality-lint.yml`) so check names read
`quality / Lintro Quality Checks` instead of
`quality / quality / Lintro Quality Checks`. The pattern matches
`reusable-test-python.yml` + `reusable-publish-test-summary.yml`.

All language test reusables route PR summaries through a single
`publish-test-summary` job → `reusable-publish-test-summary.yml` (no skipped
sibling when `coverage: true`). Node no longer uses inline matrix publish jobs
(#292).

<!-- markdownlint-disable MD013 -- permissions matrix; workflow column lists exceed default line length -->

| Mode                  | Caller permissions                                   | Workflow                                      |
| --------------------- | ---------------------------------------------------- | --------------------------------------------- |
| Quality / lint only   | `contents: read`, `packages: read`                   | `reusable-quality-lint.yml`                   |
| Quality summary       | `contents: read`, `pull-requests: write`             | `reusable-publish-quality-summary.yml`        |
| Test / coverage only  | `contents: read`                                     | Reusables with `publish-test-summary: false`  |
| Test / report publish | `contents: read`, `pull-requests: write`             | `reusable-publish-test-summary.yml`,          |
|                       |                                                      | `reusable-publish-artifact-report.yml`        |
| Publish to Pages      | `contents: read`, `pages: write`, `id-token: write`, | Separate publish job; `actions: write`        |
|                       | `actions: write`                                     | clears stale Pages artifacts (#415)           |
| Release version       | `contents: write`, `pull-requests: write`,           | `reusable-release-version-pr.yml`             |
|                       | `actions: read`, `issues: write`                     |                                               |
| Release auto-tag      | `contents: write`, `actions: read`, `issues: write`  | `reusable-release-auto-tag.yml`               |
| Release failure issue | `actions: read`, `contents: read`, `issues: write`   | `report-release-failure` follow-up job        |
| PyPI upload (OIDC)    | `contents: read`, `id-token: write`                  | `prepare-pypi-upload` + pypa step             |
| PyPI build            | `contents: read`, `id-token: write`,                 | `reusable-build-python-dist.yml`              |
|                       | `attestations: write`                                | (attests `dist/*`; policy section 2)          |
| Build artifact        | `contents: read`                                     | `reusable-build-artifact.yml`                 |
| GitHub Release assets | `contents: write`                                    | `reusable-github-release.yml`                 |
| SBOM (any mode)       | `contents: read`, `security-events: write`,          | `reusable-sbom.yml`; no job in it requests    |
|                       | `id-token: write`, `attestations: write`             | contents write since #770                     |
| SBOM release upload   | `contents: write`                                    | `reusable-sbom-release-upload.yml`, called    |
|                       |                                                      | by the caller when it attaches assets (#770)  |
| Pages report publish  | `contents: read`, `pages: write`,                    | `reusable-publish-test-results-pages.yml`,    |
|                       | `id-token: write`, `actions: write`                  | called by the caller when it publishes (#770) |
| Coverage              | `contents: read`, `pull-requests: write`             | `reusable-coverage.yml` (#770)                |
| E2E matrix            | `contents: read`                                     | `reusable-test-e2e-matrix.yml` (#770)         |

<!-- markdownlint-enable MD013 -->

`reusable-test-node.yml` does not include a publish job. Use
`reusable-test-node-publish.yml` in a separate caller job for Pages publishing.

Contract enforcement: `scripts/ci/docs/validate-caller-permissions.py` (CI job
`caller-permissions`, covered by
`tests/bats/integration/test_validate_caller_permissions.bats`) checks every
`uses: lgtm-hq/lgtm-ci/.github/workflows/<file>.yml` call in `examples/**`,
`docs/**` and `README.md`: the governing `permissions:` block must be a
superset of the called workflow's declared union — its workflow-level block
plus every job-level block, nested calls included, `write` outranking `read`.
A call with no block fails unless the snippet is a fragment marked
`permissions omitted for brevity`; the rule is in
[docs/README.md](README.md#caller-snippets-and-permissions). Print a union
with `--union reusable-test-python.yml`.

### Isolated publish jobs (Pages / coverage badge)

`reusable-test-python-publish.yml` and `reusable-test-node-publish.yml` run in a
**fresh workspace** (separate reusable-workflow job from the test matrix). The
caller repository checkout must initialize `.git` before tooling is added:

1. Harden runner (`uses: step-security/harden-runner@<pinned SHA>` — first step;
   allowlist composed from inputs and the workflow's preset map, see
   [Egress allowlists](#egress-allowlists))
2. Checkout repository (caller repo at workspace root)
3. Checkout lgtm-ci tooling (`.lgtm-ci-tooling/` — sparse-checkout must include
   `checkout-and-harden` and any scripts/actions the job needs)
4. checkout-and-harden (scripts-dir only; it plays no part in egress)
5. Download artifacts, badge generation, GitHub Pages publish (local tooling actions)

Deploy uses official `actions/deploy-pages` (not gh-pages branch push). See
[pages-publishing.md](pages-publishing.md) for permissions, egress, and
multi-publisher limits.

`clean: false` on the repository checkout does **not** help here: without an
existing `.git`, `actions/checkout` wipes the workspace and deletes
`.lgtm-ci-tooling/` if tooling was checked out first. Match
`reusable-build-python-dist.yml` and `reusable-pr-auto-assign.yml`.

## Low-noise Rust and Node checks

Prefer split workflows to avoid skipped checks in PR UI:

| Use case            | Workflow                                                    |
| ------------------- | ----------------------------------------------------------- |
| Rust build only     | `reusable-rust-build.yml` or `reusable-test-rust-build.yml` |
| Rust test (fast)    | `reusable-rust-test.yml` with `coverage: false`             |
| Rust test + cov     | `reusable-rust-test.yml` with `coverage: true`              |
| Node Vitest tests   | `reusable-test-node.yml` (Vitest)                           |
| Node custom command | `reusable-test-node-custom.yml` (required `test-command`)   |

Use separate caller jobs (different `name:` and/or `job-name`) when rulesets
require distinct required checks; the reusable never runs nextest and llvm-cov in
one job.

**Concurrency (#1076).** `reusable-test-rust-build` and `reusable-rust-test`
key their job-level concurrency group on the callee name, the caller
repository, the caller workflow (`github.workflow`) and the ref, so two caller
workflows on one ref (a CI wrapper and a release wrapper, say) no longer cancel
each other. One caller workflow that invokes the same reusable twice on one ref
should give each call a distinct `concurrency-scope` string. Without it, the
second call cancels the first call's in-progress run when it starts.

`reusable-build-rust-binaries` declares no concurrency group (#1352). Its old
per-ref group could not be overridden and kept only one pending run, so a
quick second push to a branch cancelled the queued build of the first. Its
`concurrency-scope` input is a deprecated no-op; set supersession on the
caller ([Caller concurrency](workflows/testing.md#caller-concurrency)). The
release mutex is on the jobs of `reusable-publish-rust-release`.

**Prerequisite — nextest `ci` profile (#1086).** Both paths run
`cargo nextest run --profile ci` and then parse `target/nextest/ci/junit.xml`,
so the consumer repository must carry `.config/nextest.toml` (under
`working-directory`) with a `ci` profile that emits JUnit. Copy
[`examples/nextest-ci.toml`](../examples/nextest-ci.toml) verbatim. nextest
resolves `junit.path` relative to the profile's store directory
(`target/nextest/ci/`), so the path must be the bare file name `junit.xml`;
a directory-qualified value writes the report under
`target/nextest/ci/target/nextest/ci/` and the parser fails with
`JUnit file not found` after a green test run. Without the file at all the run
fails earlier with `profile 'ci' not found`.

## Node package-manager contract (#1077)

The Node family (`reusable-test-node`, `reusable-test-node-custom`,
`reusable-test-e2e`, `reusable-test-e2e-matrix`, `reusable-test-e2e-playwright`)
takes one `package-manager` input: `npm` (default), `bun`, or `pnpm`. The
value is **never inferred from lockfiles** (#181) and Yarn is not in the
contract. It drives three things in one job:

1. **Toolchain setup** — `actions/setup-node` always; `oven-sh/setup-bun` only
   for `bun`; `pnpm/action-setup` only for `pnpm` (reads the pnpm version from
   the project's `package.json` `packageManager` field). An npm consumer never
   gets Bun on the runner.
2. **Install** — `scripts/ci/actions/setup-package-manager.sh` with
   `FROZEN_LOCKFILE=true`: `bun install --frozen-lockfile`, `npm ci`, or
   `pnpm install --frozen-lockfile`, failing when the matching lockfile is
   absent. No manager touches another manager's lockfile.
3. **Execution** — the runner scripts `run-vitest.sh`, `run-playwright.sh`,
   and `run-lighthouse.sh` dispatch through `scripts/ci/lib/node/pm.sh`
   (`pm_run`, `pm_exec`, `pm_add_dev`, `pm_has`). `pm_exec` only runs
   binaries already in the project tree (`bun x --no-install <bin>`,
   `npx --no-install <bin>`, `pnpm exec <bin>`) and never installs a missing
   one (npx may still query the registry to resolve the name before it
   refuses, so under an egress block a missing binary can surface as a
   network error); an empty `PACKAGE_MANAGER` fails with
   `package-manager is required for execution actions`.

**Test tooling is a consumer prerequisite.** The runners never install into
the project: `vitest` (plus `@vitest/coverage-v8` or
`@vitest/coverage-istanbul` when `coverage: true`), `@playwright/test`, and
`@lhci/cli` (unless `lhci` is already on `PATH`) must be devDependencies in
the committed lockfile, or the setup step fails naming the package to add.

The same inputs exist on the direct composites `run-vitest`, `run-playwright`,
and `run-lighthouse`, where `package-manager` is **required** and
`install-dependencies` (default `true`) runs the frozen install before the
tests. The generic `run-tests` composite forwards an optional
`package-manager` to its Vitest/Playwright branches.

The direct composites do **not** cache dependencies: the Bun/`node_modules`
cache that the former `setup-node` nesting restored is gone, deliberately —
one composite cannot key a cache correctly for three managers, and npm/pnpm
never had one there. Callers that want install caching should either call
`reusable-test-node.yml` / `reusable-test-node-custom.yml` (which keep their
Bun cache; the e2e reusables go through `run-playwright` and only cache
Playwright browsers) or add their own `actions/cache` step in front and pass
`install-dependencies: "false"`.

### Node test cache mode

`reusable-test-node.yml`, `reusable-test-node-custom.yml` and
`reusable-test-node-run.yml` accept three literal values for `cache-mode`.
The prepare job rejects any other value before tool setup. Every mode still
runs the frozen install, including on a cache hit.

- `read-write` (default) keeps the existing restores and post-job saves.
  Bun caches its executable separately from its install cache and
  `<working-directory>/node_modules`. The dependency key includes runner OS,
  matrix Node version and the hash of all `bun.lock` and `bun.lockb` files.
  On a miss it tries the OS and Node version prefix, then the OS prefix.
- `restore-only` requests only the exact Bun dependency and eligible npm keys.
  A miss proceeds to installation without a fallback or a save. Bun executable
  caching is disabled because its setup action would save on a miss.
- `"off"` skips all shared cache restores and saves by these workflows.
  Quote the value so YAML readers treat it as a string.

`setup-node` detects npm from the workspace root's `packageManager` or
`devEngines.packageManager`, independently of the selected install manager.
`restore-only` uses that same detection and the npm cache directory, runner OS,
architecture and hash of the first root lockfile in order (`package-lock.json`,
`npm-shrinkwrap.json`, `yarn.lock`). No npm declaration or no lockfile means
no npm restore. The workflows do not cache pnpm or Yarn stores.

Uploading Pages coverage leaves the default unchanged. A shared cache can
contain files written by another run, possibly on another branch. An exact
key does not establish who wrote those files. For published HTML that must
be independent of shared caches, set `cache-mode: "off"` on the test call.
The setting does not control caller commands or clean persistent runner disks.

### Migration (#1077)

- `reusable-test-e2e.yml` and `reusable-test-e2e-matrix.yml` now honour
  `package-manager` (default `npm`). Before #1077 the e2e path always ran
  Bun regardless of the input, so a Bun project that never set it must now
  pass `package-manager: bun` or the frozen `npm ci` fails for want of a
  `package-lock.json`.
- The direct `run-vitest`, `run-playwright`, `run-lighthouse` composites
  require `package-manager`; `run-tests` needs it whenever the vitest or
  playwright runner is selected.
- Test tooling (`vitest`, a coverage provider, `@playwright/test`,
  `@lhci/cli`) must be a committed devDependency; nothing is installed.

### Tested runtime matrix

<!-- markdownlint-disable MD013 -- matrix table -->

| Runtime | Default                                                           | Tested                                           | Source of truth                                                                          |
| ------- | ----------------------------------------------------------------- | ------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| Node    | `node-version: "22"` (active LTS)                                 | 22, 24                                           | `actions/setup-node`; override per call or via `node-versions` for a compat matrix       |
| Bun     | exact pin (`# renovate: datasource=npm depName=bun`), no `latest` | the pinned release                               | `bun-version` default in the e2e reusables and the three composites; grouped by Renovate |
| npm     | bundled with the Node release                                     | npm 10 (Node 22), npm 11 (Node 24)               | `actions/setup-node`                                                                     |
| pnpm    | `packageManager` field in the consumer's `package.json`           | pnpm 9 and 10 (via `pnpm/action-setup`/Corepack) | `pnpm/action-setup`                                                                      |

<!-- markdownlint-enable MD013 -->

The external fixture `TurboCoder13/lgtm-ci-consumer-fixture` runs
`node-npm.yml`, `node-bun.yml`, and `node-pnpm.yml` against one project that
carries all three lockfiles, and each ends with
`test -z "$(git status --porcelain)"` so a runner that writes another
manager's lockfile fails the fixture.

## Job display names

GitHub can render unevaluated `job.name` expressions in the checks UI when a job
is skipped by `if:`. lgtm-ci uses a **hybrid** policy (issue #168 §12):

<!-- markdownlint-disable MD013 -->

| Pattern                | When                                                      | Check name behavior                                                   |
| ---------------------- | --------------------------------------------------------- | --------------------------------------------------------------------- |
| **Split reusables**    | Consumer-facing modes (Vitest vs custom Node)             | Matching workflow only; `job-name` drives test check name.            |
| **`job-name` input**   | Always-run jobs (quality, publish, Rust test, split Node) | Caller passes the visible check label.                                |
| **Static inner names** | Internal matrix legs (Python, Docker, E2E)                | Fixed labels; GitHub appends matrix suffix. Brand via caller `name:`. |

<!-- markdownlint-enable MD013 -->

Contract enforcement: `scripts/ci/quality/validate-static-job-names.sh` (also
covered by BATS). Do not use `matrix.`, `format(`, or ternary `&& … ||`
expressions in `job.name` on jobs that have `if:`. Documented exceptions live
in that script; `reusable-test-shell.yml` `test-sharded` and `aggregate` are
excepted so coverage shards can use derived names while the fan-in job keeps
the caller `job-name` required-check context (#874). Sharded TAP/coverage
artifacts include `inputs.comment-marker` so two workflow calls in one run
cannot mix load-bearing fan-in inputs.

### Tooling sparse-checkout

When a reusable workflow job invokes a script-backed composite from
`.lgtm-ci-tooling/.github/actions/`, the job's `Checkout lgtm-ci tooling` step
must sparse-checkout `scripts/ci/` alongside `.github/actions/` (cone mode).

Contract enforcement: `scripts/ci/quality/validate-tooling-sparse-checkout.sh`
(covered by BATS).

**Node testing:** Vitest callers use `reusable-test-node.yml` with `job-name`.
Custom package scripts use `reusable-test-node-custom.yml` with required
`test-command` and `job-name`.

### Reserved tooling path

`.lgtm-ci-tooling` at the root of a repository is reserved: every reusable
workflow checks lgtm-ci's tooling out there, and that checkout empties the
directory first, through a tracked symbolic link the directory it points at.
A repository must not track anything at or under that path, neither files,
a symbolic link nor a gitlink (the single entry a job records when it stages
everything after the tooling checkout). A top-level name that differs only
in ASCII case counts too: on the case-insensitive file systems of macOS and
Windows runners it is the same directory.

Since #1830 such a commit fails, with one
`::error title=reserved tooling path::` that names every tracked path, in
two places only:

- on pull requests, in the `quality` job of `reusable-quality-lint.yml`,
  right after the caller checkout and before the tooling checkout (on a pull
  request that is the merge commit, so a pull request that adds such a file
  fails);
- at release, in `reusable-release-version-pr.yml`: in the `prepare` and
  `version-pr` jobs right after the caller checkout, in the
  `version-update-hook` job before the tooling is extracted, and for the
  resolved release base inside `checkout-release-base.sh` before the base is
  checked out (the base can differ from the triggering commit). Before #1830
  the version pull request deleted such files without a word.

A repository that does not use the shared lint workflow is told at release
time. Other reusable workflows do not check: on them the tooling checkout
replaces what is tracked there, as it always has.

No step moves, deletes or restores a file. The fix is one commit: move the
files out of the path (`git mv`; `git rm --cached .lgtm-ci-tooling` for a
gitlink), then ignore it:

```gitignore
/.lgtm-ci-tooling/
```

Ignoring the path does not untrack a file already tracked there; remove it
from the index first. The check is
`.github/actions/checkout-and-harden/refuse-reserved-tooling-path.sh`; the
workflow steps carry a generated copy, because no tooling is on disk yet
([inline-shell.md](inline-shell.md#exception-1-generated-copies)). It prints
nothing when nothing is tracked there.

### Tooling token (#1451)

A reusable workflow checks out its own tooling into `.lgtm-ci-tooling` with the
job's `github.token`. That token can read the tooling repository when it is
public, or when it is the caller's own repository. When the tooling repository
is a private mirror, the caller's token cannot read it and the checkout fails.

The optional secret `LGTM_CI_TOOLING_TOKEN` is the credential for that
checkout, and for nothing else:

<!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

```yaml
jobs:
  semantic-title:
    uses: <owner>/<mirror>/.github/workflows/reusable-semantic-pr-title.yml@<sha>
    secrets:
      LGTM_CI_TOOLING_TOKEN: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}
```

<!-- markdownlint-enable MD013 -->

A caller that does not pass it sees no change: every tooling checkout uses
`token: ${{ secrets.LGTM_CI_TOOLING_TOKEN || github.token }}`.

- **Every reusable workflow accepts it.** Each reusable that checks out
  tooling declares `LGTM_CI_TOOLING_TOKEN` under `on.workflow_call.secrets`
  with `required: false`; that is all of them except
  `reusable-scorecards.yml`, which checks out no tooling. In
  `reusable-release-version-pr.yml` the `version-update-hook` job runs
  caller code, so it does not check out the tooling: it receives it as a
  digest-checked artifact from the `prepare` job and still holds no secret
  and no token. Passing a secret to a reusable that does not declare it is a
  workflow error, so pass it only where it is declared.
- **Scope of the token.** Contents read on the tooling repository only, with
  no other permission and no other repository, and the shortest expiry you
  can operate. Store it as a repository or organisation secret.
- **It does not isolate anything.** The checkout leaves the tooling in the
  workspace, and the caller's own code (tests, builds, hooks) runs later in
  the same job. That code can read the private tooling, and with effort the
  token. Treat the secret as readable by every job that receives it, and pass
  it only from trusted callers on trusted runners. The checkout never
  persists the credential (`persist-credentials: false`), which keeps it out
  of the git config and does nothing more.
- **It has to be a stored secret.** A token minted in an earlier job cannot
  be handed to a reusable workflow's secret: the runner drops a job output
  that contains a secret. So this secret cannot hold a token minted for each
  run, and has to be rotated instead. To use short-lived tokens, pass a
  GitHub App instead (next section).
- **Fork pull requests get no secret.** The checkout falls back to
  `github.token` and fails against a private mirror, as it does today.
- **Not accepted:** `secrets: inherit`. A wrapper reusable forwards the
  secret to a nested reusable by name.

- **`persist-credentials` on `checkout-and-harden` is ignored.** An external
  caller that passed `persist-credentials: true` to the composite no longer
  gets persisted credentials on the tooling checkout. The input still loads,
  and does nothing.

### Tooling App credential (#1622)

A caller can give the tooling checkout a GitHub App instead of a stored
token. Each job then mints its own installation token just before its first
tooling consumer: the tooling checkout or the `checkout-and-harden` call.
**Rollout:** every reusable with a tooling consumer accepts the App secrets,
and so do the two that have no tooling checkout of their own and only forward
them, `reusable-release-recover.yml` and `reusable-rust-build.yml`.
`tests/python/test_tooling_app_rollout.py` holds the workflows to this rule.

A reusable that calls another reusable of this repository forwards the pair
on every such call, so the secrets reach each nested tooling consumer; for
example the Docker, Rust release and release recovery reusables forward it to
the reusables they call. In the Docker build and smoke-test jobs, the
workflow readiness helper checkout reads the tooling repository too, so it
takes the same token as the tooling checkout. A release job that also mints
the release App token keeps the two apart: the tooling token goes only to
the tooling consumers, and the release token never goes to them.

<!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

```yaml
jobs:
  semantic-title:
    uses: <owner>/<mirror>/.github/workflows/reusable-semantic-pr-title.yml@<sha>
    secrets:
      LGTM_CI_TOOLING_APP_CLIENT_ID: ${{ secrets.LGTM_CI_TOOLING_APP_CLIENT_ID }}
      LGTM_CI_TOOLING_APP_PRIVATE_KEY: ${{ secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY }}
```

<!-- markdownlint-enable MD013 -->

- **The registration is the limit, so it must be exact.** The App's
  registration and installation bound everything a token can hold; the
  `permission-contents: read` the mint asks for only narrows a token inside
  them. Register the App under the account that owns the tooling repository,
  and:
  - it **must** have the repository permission **Contents: Read-only** and no
    other permission (GitHub adds Metadata: Read-only), and no organisation or
    account permissions;
  - it **must** be installed on **only the tooling repository** ("Only select
    repositories");
  - it needs no webhook and no events;
  - store its client ID and a private key as the two secrets above, as
    repository or organisation secrets of the callers.
- **Prefer the App where you can register one.** Its tokens last at most an
  hour and cover one repository with one permission; a stored token lives
  until someone rotates it.
- **The private key is the long-lived secret.** Every job that takes the pair
  holds the key, not only a one-hour token, and code that can read what the
  runner holds can read the key. Pass the pair only from trusted callers to
  trusted runners. To rotate it, generate a new private key in the App's
  settings, update the secret, then delete the old key there. GitHub accepts
  either key until the old one is deleted, so nothing breaks in between.
- **When the App is requested, the consumers get the App token or nothing.**
  If either App secret is set, the tooling checkout and `checkout-and-harden`
  receive the minted token or the sentinel `no-tooling-app-token`, which
  cannot authenticate, so the checkout fails at git's authentication step. They
  never fall back to `LGTM_CI_TOOLING_TOKEN` or `github.token`, not even when
  the mint failed and a consumer runs anyway (for example under `always()`).
  If neither is set, the order is as before: `LGTM_CI_TOOLING_TOKEN`, then
  `github.token` (`checkout-and-harden` falls back to `github.token` itself):

  <!-- markdownlint-disable MD013 -- expression lines exceed the limit -->

  ```yaml
  token: ${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' || secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '') && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token') || secrets.LGTM_CI_TOOLING_TOKEN || github.token }}
  tooling-token: ${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' || secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '') && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token') || secrets.LGTM_CI_TOOLING_TOKEN }}
  ```

  <!-- markdownlint-enable MD013 -->

- **A caller that passes neither secret runs neither App step.** Both are
  skipped, no API is called, and the checkout behaves as before.
- **Every caller must be able to download the minting action.** A job that
  names an action has it resolved and downloaded while the job is set up,
  before any step's `if:` is evaluated, so this holds whether or not the App
  steps run. That is how the runner is written: `JobExtension.cs` prepares the
  actions of all the job's steps, and `ActionManager.cs` reports a failure as
  "Failed to resolve action download info" (both in `src/Runner.Worker/` of
  `actions/runner`, read at commit `7afce9ed`; not observed here). So an
  organisation that allows only listed actions must allow
  `actions/create-github-app-token` at the pinned commit, and a GitHub
  Enterprise Server instance must have that action available, or every job
  that takes the pair fails at "Set up job", including for callers that pass
  nothing.
- **One secret without the other fails the job** at "Check tooling App
  credential", before the tooling checkout, with the error "incomplete
  tooling App credential".
- **The mint runs only when a consumer will.** When every tooling consumer of
  a job has an `if:`, the job `env:` sets `LGTM_CI_TOOLING_APP_NEEDED` to a
  Boolean of those conditions: each in parentheses, joined by `||`, then
  `&& 'true' || 'false'`, so the value is always the string `true` or
  `false` and a condition whose value is `'false'` or `''` decides the mint
  as it decides the consumer. The two App steps run only when it is not
  `false`. In `reusable-semantic-pr-title.yml` it is
  `${{ (github.event_name != 'merge_group') && 'true' || 'false' }}`, so a
  merge-queue run mints nothing and does not depend on the App. When any
  consumer is unconditional, the variable is absent and the steps run whenever
  the job does. The validator holds the variable to the consumers' current
  conditions, compares string literals as written, and refuses a condition
  that reads the `steps`, `runner`, `env` or `job` context in any form, or a
  status function, because a job `env:` cannot evaluate it.
- **What the mint asks for.** The owner and name come from the same value the
  tooling checkout reads, `job.workflow_repository`, so a copy under another
  namespace mints for its own tooling repository. Where that value is empty
  (a GitHub Enterprise Server, for example), the fallback names the upstream
  repository; the mint then succeeds only if the App happens to be installed
  there, so do not rely on the App path there. The minting action is
  `actions/create-github-app-token`, pinned to the same commit as in the
  release workflows. It signs with the App key and needs no `permissions:` on
  the job. It runs on Node 24, so a self-hosted runner needs runner version
  2.327.0 or newer.
- **A token lasts at most an hour.** A job that runs longer than that and has
  a tooling consumer late in the job fails that checkout on an expired token.
  No reusable has one: the `version-pr` job of
  `reusable-release-version-pr.yml`, which used to check the tooling out
  again under `always()` after "Create or update version PR", now moves it
  out of the workspace into a tarball under `runner.temp` before that step
  (`scripts/ci/release/stash-tooling-checkout.sh`, which records the
  tarball's SHA-256 as a step output) and puts it back afterwards with the
  workflow-owned `verify-extract-hook-tooling` block. That block copies the
  tarball once into a private directory, checks the digest of the copy and
  extracts only from it, refuses a non-regular file and any absolute, `..`
  or link member, and never runs code from it. If the restore fails, no
  later step in the job runs anything from `.lgtm-ci-tooling`. The digest
  catches changes between steps and accidental changes, not a hostile action
  in the same job, which could already alter `PATH` or `BASH_ENV` through
  `GITHUB_ENV`; the old second checkout had the same exposure. The job checks
  out and mints once. Digests use `sha256sum` when present, else
  `shasum -a 256`.
- **What may reach the mint.** The action reads every `INPUT_PERMISSION-*`
  variable in its environment as a requested permission, and the check step
  before it is a bash script. The validator refuses the known ways in, and an
  allow-list bounds the rest:
  - The workflow `env:` and the `env:` of every job that mints may set only
    the names on a reviewed list in the validator (`ENV_KEYS` in
    `scripts/ci/quality/tooling_app_ambient.py`), each with its reason; any
    other name is refused, so a new one is one reviewed edit. Today the list
    is `LGTM_CI_EGRESS_PRESETS`, the two `LGTM_CI_EGRESS_RESULTS_STORAGE*`
    values beside it, the three `LGTM_CI_TOOLING_APP_*` variables,
    `GIT_DEPS_TOKEN_PRESENT`, the four `AI_REVIEW_*` choices and
    `LINTRO_IMAGE`. A deny-list cannot keep up: git reads its configuration
    from the environment (`GIT_CONFIG_*`, `GIT_CONFIG_GLOBAL`) and runs
    filters and hooks during the caller checkout, OpenSSL loads modules into
    the mint's Node process (`OPENSSL_CONF`, `OPENSSL_MODULES`), and bash, the
    dynamic loader, proxies and `HARDEN_RUNNER_*` all read their own
    variables. A job that does not mint keeps the narrower rule: plain
    upper-case names off a loader list. `GITHUB_*` and `RUNNER_*` defaults
    cannot be overridden at all: GitHub documents that such an assignment is
    ignored ("Variables" reference, "Default environment variables").
  - No `defaults.run` in the file, and no `container:` in a job that mints: a
    containerised job cannot take the App pair until its environment has a
    contract. Services are allowed.
  - Every step before the mint is a reviewed shape: an action on a short list,
    at its exact pin, with no `env:` (harden-runner, the caller checkout, the
    release App mint); a generated block on a short list with its reviewed
    body (the harden-runner verification, the release App credential
    selection); or one of four hand-written scripts that only print a message
    and exit, exactly as written. Only `shell: bash` or no `shell:`, and no
    `working-directory`, `continue-on-error` or other key. Anything else is
    refused, whatever its text says.
- **Who can read the token.** Only the tooling checkout's `token:` and
  `checkout-and-harden`'s `tooling-token:` read it; the validator rejects any
  other reference. The checkout does not persist it: with
  `persist-credentials: false` it removes the auth config when the step ends.
  The runner masks the token in logs. Code that runs later in the job, on the
  same runner, can with effort read what the runner holds.
- **Revocation.** The token is revoked at job end on a best-effort basis: the
  action's post step tries, and a failure there is only a warning. A runner
  that is killed never runs it. Otherwise the token expires within the hour.
  It is not revoked straight after the checkout: that would need one more step
  holding the token, and `checkout-and-harden` reads it again a few steps
  later.
- **Egress.** The mint and the revocation call `api.github.com`, which every
  egress preset already allows. If you replace the allow-list with
  `allowed-endpoints-mode: replace`, keep `api.github.com:443` in it.
- **Fork pull requests and Dependabot runs get no secret.** Neither App
  secret is set, nothing is minted, and the checkout falls back as described
  above.
- **The steps are generated.** The job's presence flags and the two steps
  come from `scripts/ci/bootstrap/tooling-app-flags.yml` and
  `scripts/ci/bootstrap/tooling-app-mint.yml`, copied into each job by
  `scripts/ci/bootstrap/sync_inline_blocks.py`. A step `if:` cannot read
  secrets, so the job `env:` says whether each secret is set (`true` or
  `false`, never the value). Rewriting those variables, or
  `LGTM_CI_TOOLING_APP_NEEDED`, through `$GITHUB_ENV` can only skip the mint,
  and the consumers then get the sentinel.

#### Pin scope (#1829)

**The default is unchanged.** Every workflow in the checked directory must use
one commit per action for `actions/create-github-app-token`,
`actions/checkout` and `step-security/harden-runner`, and a step before the
tooling App mint must use that commit. That is the `global` scope: it applies
when `LGTM_CI_TOOLING_PIN_SCOPE` is unset, empty or `global`, with the same
messages and exit codes as before.

**The `tooling` scope is an opt-in** for a repository that keeps its own
workflows beside generated copies of these reusables, so that its own
workflows can follow its own dependency updates. No reusable workflow or
action runs this validator. To opt in, set the repository or organisation
variable `LGTM_CI_TOOLING_PIN_SCOPE` to `tooling` and call the script directly.
This step assumes the repository to check is in the workspace, the tooling
is checked out at `.lgtm-ci-tooling`, and Python 3.11 or newer has PyYAML.

```yaml
- name: Check tooling token and action pins
  env:
    REPO_ROOT: ${{ github.workspace }}
    LGTM_CI_TOOLING_PIN_SCOPE: ${{ vars.LGTM_CI_TOOLING_PIN_SCOPE || 'global' }}
  run: bash .lgtm-ci-tooling/scripts/ci/quality/validate-tooling-token.sh
```

Any value other than `global`, `tooling` or empty fails with exit 2. The
validator also exits 2 if either directory in the `tooling` scope resolves
to the tooling checkout's own workflows or actions, even through a symlink.
There is no command-line flag and no setting in the checked tree.
While it is on, the check prints one `::notice::` per run saying so.

In the `tooling` scope:

- **The accepted commits come from the tooling's own files**, never from the
  workflows being checked:

  | Action                            | Accepted commit read from                                                 |
  | --------------------------------- | ------------------------------------------------------------------------- |
  | `actions/create-github-app-token` | `scripts/ci/bootstrap/tooling-app-mint.yml` (the mint source)             |
  | `actions/checkout`                | `.github/actions/checkout-and-harden/action.yml`                          |
  | `step-security/harden-runner`     | `HARDEN_SHA` in `scripts/ci/actions/validate-harden-runner-action-ref.sh` |

  In the YAML sources every parsed `uses:` value that names the action must
  be exactly `<action>@<40 hex>`, all the same commit; in the shell source
  exactly one line `HARDEN_SHA='<40 hex>'`, optionally with a comment.
  Anything else, or a missing file, is an error naming that file.

- **Held jobs.** When a workflow step in a held job calls one of the three
  actions directly, its `uses:` must pin the accepted commit, before or
  after the mint. Steps before the tooling App mint keep their reviewed
  shapes and the generated mint step keeps its exact text.
  A file is tainted, and every job in it held, when it
  is callable (`on.workflow_call`) and reads the `secrets` context in any way
  or passes `secrets: inherit`, or when it is not callable and names either
  tooling App secret or reads the `secrets` context in a way no name
  resolves (a computed index, `toJSON(secrets)`, the bare context). In an
  untainted file a job is held when it contains a mint (a step using
  `actions/create-github-app-token`, or any action other than checkout and
  harden-runner whose inputs or environment receive anything from
  `secrets`), unless every mint takes `client-id` or `app-id` and
  `private-key` each as exactly one literal `${{ secrets.NAME }}` naming
  another App's secret.
- **Free, and only reported.** A workflow that cannot be called and does
  not touch the tooling App secrets, and a callable workflow that uses no
  secrets. Each of their uses of the three actions that is not the accepted
  commit is printed as a `::notice::` and a job-summary line naming the
  file, the job and both refs, escaped so a value cannot start another
  workflow command. It says "different", never "older" or "newer", and never
  fails the check.
- **A hand-written workflow that cannot be called** and takes the App
  credential other than by forwarding it is checked by every rule of the App
  credential, except the secret declarations and the presence flags, which
  exist because of `workflow_call`.

**What it does not cover.** The following cases pass the pin check in
both scopes, including the `global` default.

- A local composite action such as `./.github/actions/wrap` can run
  `actions/checkout` or lgtm-ci code at another commit.
- After the mint, a step can call another lgtm-ci action such as
  `post-pr-comment` at another commit.
- The tooling checkout can set its `ref:` input to a different literal
  commit even when the checkout action itself uses the accepted pin.
- A remote wrapper action can run code at another commit because the
  validator does not inspect its steps.

The check also cannot follow a key that a workflow author deliberately
encodes in a job output and passes to another workflow, carries through an
artifact, or stores under another secret name.

Migration: nothing changes unless a maintainer sets the variable to
`tooling`. With it set, a held job whose `actions/checkout` or harden-runner
is pinned by tag (for example `@v4`) fails, because the `global` count reads
only full commits; and a hand-written workflow that names the tooling App
secrets outside the generated block fails the `leak` rule even at the
accepted commits. In the `tooling` scope the workflows that stay free can
follow the repository's own updates, and the notice reports their
differences.

#### Registering the tooling App, step by step

Do this as an owner of the account that owns the tooling repository.

1. Open the settings of that account (for an organisation: **Settings**;
   for a user: your profile's **Settings**), then **Developer settings** →
   **GitHub Apps** → **New GitHub App**.
2. Give it a name and any homepage URL. Under **Webhook**, clear **Active**.
3. Under **Permissions** → **Repository permissions**, set **Contents** to
   **Read-only**. Leave every other repository, organisation and account
   permission at **No access**; GitHub adds **Metadata: Read-only** itself.
4. Under **Where can this GitHub App be installed?**, choose **Only on this
   account**, then **Create GitHub App**.
5. On the App's page, copy the **Client ID**. Under **Private keys**, choose
   **Generate a private key**; the browser downloads a `.pem` file. Keep it
   as it is (the `BEGIN RSA PRIVATE KEY` format GitHub produces is accepted).
6. Choose **Install App**, pick the account, select **Only select
   repositories**, choose the tooling repository and nothing else, and
   **Install**.
7. In each caller repository (or once in the organisation, with access for
   the callers), under **Settings** → **Secrets and variables** → **Actions**,
   add `LGTM_CI_TOOLING_APP_CLIENT_ID` with the client ID and
   `LGTM_CI_TOOLING_APP_PRIVATE_KEY` with the whole content of the `.pem`
   file, then pass both in the calling job's `secrets:` as shown above.

#### When the App path fails

Errors from the minting action appear on the step **Mint tooling App token**
of the failing job; a message from GitHub's API is quoted as GitHub returns
it, followed by a link to the API documentation.

| Symptom                                                                                                                                                              | Cause                                                                                                                                                                                                   | Fix                                                                                                                   |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Check tooling App credential** fails: `incomplete tooling App credential::pass both LGTM_CI_TOOLING_APP_CLIENT_ID and LGTM_CI_TOOLING_APP_PRIVATE_KEY, or neither` | Only one of the two secrets reaches the reusable: a missing or misspelt secret, or one not passed in `secrets:`                                                                                         | Pass both, or neither                                                                                                 |
| **Mint tooling App token** fails with `Not Found - https://docs.github.com/rest/apps/apps#…`                                                                         | The App is not installed on the tooling repository (installed elsewhere, or under another account)                                                                                                      | Install it on the tooling repository (step 6 above)                                                                   |
| **Mint tooling App token** fails with `The permissions requested are not granted to this installation.` (GitHub's API message)                                       | The App does not hold **Contents: Read-only**, or the installation has not accepted it after a permission change                                                                                        | Set the permission (step 3) and accept the change on the installation                                                 |
| **Mint tooling App token** fails with `[universal-github-app-jwt] Private Key is in OpenSSH format, but only PKCS#8 is supported.`                                   | The secret holds an SSH key, not the App's private key                                                                                                                                                  | Store the `.pem` the App generated (step 5)                                                                           |
| **Mint tooling App token** fails with an OpenSSL decoder error, or GitHub's API answers 401                                                                          | The private key is cut short or reformatted, or it belongs to another App or does not match the client ID                                                                                               | Store the whole `.pem` content again, and the client ID of the same App                                               |
| **Checkout lgtm-ci tooling** fails with a git authentication error while the App secrets are set                                                                     | The consumer received the placeholder `no-tooling-app-token`: the mint did not produce a token. It failed or was skipped earlier in the job, and the checkout ran anyway (for example under `always()`) | Look at **Check tooling App credential** and **Mint tooling App token** above it in the same job; fix the error there |
| Every job fails at **Set up job** with `Failed to resolve action download info`                                                                                      | The organisation or GitHub Enterprise Server does not allow `actions/create-github-app-token` at the pinned commit                                                                                      | Allow that action at that commit (see above)                                                                          |

Contract enforcement: `scripts/ci/quality/validate-tooling-token.sh` (rules in
`validate_tooling_token.py`, `tooling_app_credential.py` and
`tooling_app_ambient.py` beside it; covered by pytest and BATS). It needs
PyYAML, as the catalog validator does.

The check allows a value only when it is exactly a permitted text at a
permitted place, and denies everything else. It does not parse expressions: a
scalar is compared, or searched, as a whole.

- **What it reads.** Every `*.yml` and `*.yaml` workflow, parsed as YAML with
  aliases expanded, so block style, flow style, anchors, quoted and folded
  scalars all read the same. A workflow that does not parse is an error
  whatever its name. The rules below apply to a workflow named `reusable-*`
  or with `on.workflow_call` (in the opt-in `tooling` [pin
  scope](#pin-scope-1829), also any other workflow that takes the tooling App
  credential other than by forwarding it); an empty file named `reusable-*`
  is an error.
  Every `action.yml` and `action.yaml` under `.github/actions` is read too.
- **Every reusable.** Each tooling checkout
  carries the exact `token:` expression and `persist-credentials: false`. Each
  `checkout-and-harden` call passes
  `tooling-token: ${{ secrets.LGTM_CI_TOOLING_TOKEN }}`. The secret is
  declared with `required: false`, and forwarded by name to each nested
  reusable that declares it.
- **Targets are known by identity, not by name.** A `checkout-and-harden`
  call is `./.lgtm-ci-tooling/.github/actions/checkout-and-harden`, with or
  without a trailing slash: the copy the tooling checkout staged, which is the
  file this check reads. Every other spelling is an error, and so is
  handing it the secret. That includes
  `<owner>/<repo>/.github/actions/checkout-and-harden@<ref>` for any owner: a
  remote reference runs what that repository holds at that ref, and the check
  cannot know this repository's own name without breaking mirrors. A nested
  reusable takes the secret only as `./.github/workflows/<file>`, where the
  file exists and declares it. Forwarding the secret to a remote workflow is a
  leak. In a reusable that names the secret, a nested call that is remote, or
  whose file does not exist, is an error because it cannot be read.
- **What it cannot classify fails.** A checkout whose `path` holds an
  expression is an error unless the last path component is a literal other
  than `.lgtm-ci-tooling` (`${{ runner.temp }}/report` passes,
  `${{ matrix.dir }}` does not). `.lgtm-ci-tooling` as the `path` of a step
  that is not `actions/checkout` is an error. A workflow that is nested more than 64
  levels deep, repeats a key or uses a merge key is an error.
- **Leaks, in every reusable that names the secret.** A value that names
  the secret, in any letter case, must be one of the three exact values above
  at its own place. Every value that holds `${{`, and every `if:`, is
  searched for the word `secrets`, and each one must be followed by `.NAME`.
  So `secrets.GIT_DEPS_TOKEN` passes, and `toJSON(secrets)`, `secrets[...]`,
  `secrets.*` and a bare `secrets` fail, wherever they sit in the value. The
  word inside a string literal fails too (`format('{0}', 'secrets')`), since
  telling a literal from code would need the parsing the check refuses to
  do. `secrets: inherit` fails.
- **Composites.** In `checkout-and-harden` the tooling checkout carries
  `token: ${{ inputs.tooling-token || github.token }}` and
  `persist-credentials: false`. In every value that holds `${{` and in every
  `if:`, `tooling-token` may appear only as that exact `token:` value, and
  each `inputs` must be followed by `.name` or `['name']`. No other composite
  may check out the tooling: a step with `path: .lgtm-ci-tooling` is an
  error, and so is a checkout whose `path` cannot be told apart from it. The
  one exception is the pass-through `path: ${{ inputs.path }}` of an input
  whose default is not the tooling directory (`secure-checkout`); the path is
  then the calling step's `with.path`. A step that uses `secure-checkout`
  is therefore held to the checkout rules: a `path` that is, or cannot be
  told apart from, `.lgtm-ci-tooling` is an error in every reusable.
- **Where a tooling checkout may point.** It may set only `path`,
  `persist-credentials`, `ref`, `repository`, `sparse-checkout`,
  `sparse-checkout-cone-mode` and `token`, in lower case. Any other input
  fails, `github-server-url` and `ssh-key` included, because the token goes
  wherever the checkout goes. `repository`, when set, must be exactly
  `${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}` in a reusable and
  `${{ inputs.tooling-repository }}` in `checkout-and-harden`. A call to
  `checkout-and-harden` may pass `tooling-repository` only as that same
  workflow repository expression.
- **The App credential.** A reusable that names either App secret, in any
  letter case, takes the App credential. It declares both secrets with
  `required: false`. Every job with a tooling consumer carries both
  presence flags in its `env:` and the check and mint steps exactly as
  generated, as the two steps right before its first consumer, a tooling
  checkout or a `checkout-and-harden` call. `LGTM_CI_TOOLING_APP_NEEDED` is
  exactly the Boolean of the consumers' conditions when all are conditional
  and absent otherwise; a consumer condition that a job `env:` cannot
  evaluate is an error, and when the harden-runner verification is
  conditional every consumer carries its condition. The tooling checkout and
  the `checkout-and-harden` call carry the fail-closed App expressions above,
  on every consumer, a status-overriding one included. The workflow `env:`
  and every minting job's `env:` set only names on the reviewed list, there
  is no `defaults.run` and no container in a minting job, and every step before
  the mint is one of the reviewed shapes listed above. A mint step that
  differs in any way fails: another action or pin, other permissions,
  another owner or repository,
  `skip-token-revoke`, `github-api-url`, or another `if:`. So does a mint in
  a job without a tooling checkout, and a second mint. The secret names, the
  flag names and the step ids `tooling-app-target` and `tooling-app-token`
  may appear nowhere else. In such a reusable every `steps` of an expression
  must be `steps.NAME`, so `toJSON(steps)` and `steps[...]` fail. A wrapper
  forwards both secrets by name to a local reusable that declares them. In a
  reusable without the App credential, any of those names fails.
- **No exemptions.** Every rule applies to every checked file. A new
  reusable that checks out tooling without the token fails the check.
- **What it does not see.**
  - A checkout into another directory is a tooling checkout only when its
    `repository` is exactly `${{ job.workflow_repository }}` or
    `${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}`; then it must
    carry the token like any other. One that names the tooling repository
    any other way, such as the literal `lgtm-hq/lgtm-ci`, is an ordinary
    checkout to this check.
  - A reusable that never names the secret is not searched for reads of the
    whole `secrets` context. It can still be called with
    `secrets: inherit`, and then holds the secret.
  - A `run:` script that clones the tooling by hand, in a workflow or in a
    composite.
  - Anything a called action does with the values it is given.
  - Which value the tooling checkout really used. lgtm-ci's own self-test
    (`semantic-pr-title.yml`) passes `github.token` as the secret, the same
    value the fallback gives, so a green run shows the secret is accepted
    and does not show it is the credential used.

## Org ruleset check names

Reusable workflows report checks as **`caller_job_id / inner_job_name`**. Org
rulesets **must require that exact prefixed path** for every `uses:` gate —
the inner `job-name` alone is never sufficient. Inline `runs-on` jobs are the
only unprefixed contexts: the ruleset matches their `name:` directly (for
example `🔐 Security Audit`). A ruleset that requires an unprefixed name for a
`uses:` gate leaves the PR stuck on **Expected** while Actions shows the green
prefixed check.

The registry of org rulesets, their GitHub ids, and the exact required
contexts lives in [org-rulesets.md](org-rulesets.md), together with the
export/sync tooling under `scripts/ci/org/`. When a check name must change,
update the org ruleset to the new `{caller_job_id} / {job-name}` path in the
same change.

**Aggregate gate:** The matrix test reusables (`reusable-test-python.yml`,
`reusable-rust-test.yml`, `reusable-test-node.yml`,
`reusable-test-node-custom.yml`) fail their `Aggregate … Results` job whenever
the tests did not pass, so that context (for example
`test / Aggregate Python Results`) is a valid required check on its own (#1058).
It fails closed rather than skipping, because a ruleset treats a skipped
required check as passing:

- a failed or cancelled matrix leg, or missing / empty matrix summaries;
- a failed or cancelled `prepare` job (the matrix never ran);
- single-version calls (`python-version` / `rust-toolchain` with an empty
  `python-versions` / `rust-toolchains`) are gated too, on the test job result
  alone. The summary download is matrix-only, because a second call in the
  same run can upload summaries under the same artifact names.

The job is skipped only on the explicit skip paths: a draft PR with
`draft-pr-skip`, and `pipeline-skip` (Python). The job still exposes the
`passed` output for callers that combine it with other jobs.

### Matrix legs and check-run names

The context a ruleset sees is `{caller_job_id} / {inner job name}`, and the
inner name is the called job's `name:` rendered verbatim. GitHub appends the
matrix values as a `(…)` suffix only when a matrix job's `name:` contains no
`${{ }}` expression (or is absent). The test and build reusables name their
work jobs `${{ inputs.job-name }}`, an expression, so a matrix call
(`python-versions`, `node-versions`, `rust-toolchains`,
`reusable-build-artifact.yml`'s `matrix`) produces **one check run per leg
under one shared name**, with no per-leg suffix: `python-versions: "3.12,3.13"`
under caller job `compat` reports two check runs both named
`compat / Python Compat` (observed on the external fixture, #1074; the same
shape #623 recorded for `build / 🏗️ Build & Quality Checks` on
turbo-themes#598). The only way a leg value reaches such a context is the caller
putting it in `job-name` itself. The Docker per-platform jobs in
`reusable-docker-multiplatform-validate.yml` and
`reusable-docker-multiplatform-publish.yml` use literal names
(`Docker build per platform`, `Docker verify per platform`,
`Docker health check per platform`), so their legs **do** carry the platform
values as a suffix.

When several check runs on the head commit share a required name, GitHub
evaluates the most recently created one (see
[Troubleshooting required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks)):
a failing leg can be masked by a later passing leg, and re-running one leg
replaces the verdict. Require a matrix work context directly only when every
leg is green by construction; otherwise require the gate that fails closed —
the `Aggregate … Results` job of the matrix test reusables (#1058), or a
`reusable-required-check.yml` caller job fed by `needs.<job>.result` for
`reusable-build-artifact.yml`, whose only jobs are `prepare` and `build`.
Callers migrating from bespoke suffixed contexts (`… (20)` / `… (22)`) must
require the unsuffixed name; the suffixed form never appears. Check names are
deployment interfaces (#461, #796): nothing here renames a check, and the
reusables will not add per-leg names without a migration.

When a single ruleset context should summarize **multiple** work jobs, add a
thin caller job that calls `reusable-required-check.yml` instead of
hand-rolled `runs-on` shims. The gate itself is a `uses:` job, so
the ruleset must require its prefixed path too (below:
`test-suite-coverage / 🧪 Test Suite & Coverage`). Pass `upstream-result` and
optional `passed-output` / `status-output` from the work job. Use `always()`
on the caller job so the gate still runs when the upstream job fails.

_Fragment: permissions omitted for brevity, not copyable as-is. See
[Permissions by mode](#permissions-by-mode)._

```yaml
test:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
  with:
    job-name: Python Compatibility

test-suite-coverage:
  needs: test
  if: always()
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-required-check.yml@<sha>
  with:
    job-name: "🧪 Test Suite & Coverage"
    upstream-result: ${{ needs.test.result }}
    passed-output: ${{ needs.test.outputs.passed }}
```

Do not add per-consumer `job-name` aliases inside work reusables.

## Harden-runner distribution

<!-- markdownlint-disable MD013 -->

Egress **enforcement** requires a **direct** remote
`step-security/harden-runner@<pinned SHA>` workflow step. GitHub skips `pre`/`post`
hooks for workspace-local actions and for actions nested inside composites, and
step-security installs its monitoring agent only in `pre` (v2.20.0).

`allowed-endpoints` is composed from workflow **inputs** and the workflow's
literal preset map (`env.LGTM_CI_EGRESS_PRESETS`) — never `steps.*.outputs`,
which are empty when `pre` runs. See [Egress allowlists](#egress-allowlists)
for the expression and the generator. No lgtm-ci composite takes part in
enforcement; hardening is always the remote step-security action.

Do **not** use `lgtm-hq/lgtm-ci/.github/actions/...@\${{ }}` in `steps[*].uses` —
GitHub does not allow expressions in action `@ref` segments
([runner#895](https://github.com/actions/runner/issues/895)).

Most reusable workflows call step-security directly as the first step, then use
the shared `checkout-and-harden` composite (#379) to check out tooling:

```yaml
- name: Checkout repository
  uses: actions/checkout@<pin> # v7.0.0
  with:
    persist-credentials: false

- name: Checkout lgtm-ci tooling
  uses: actions/checkout@<pin> # v7.0.0
  with:
    # job.workflow_* identify the repository and commit of the workflow file
    # that defines this job — the reusable itself, not the caller (#995).
    # The final 'tooling-ref-required' fallback makes checkout fail loudly on
    # GHES (no job context) when the caller omits tooling-ref, instead of
    # fetching the tooling default branch.
    repository: ${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}
    path: .lgtm-ci-tooling
    # The bootstrap of checkout-and-harden always follows the workflow's own
    # commit (#1368) so the composite and its divergence guard are never an
    # older copy; tooling-ref steers only the scripts tree inside the composite.
    ref: ${{ job.workflow_sha || inputs.tooling-ref || 'tooling-ref-required' }}
    sparse-checkout: |
      .github/actions/checkout-and-harden
    sparse-checkout-cone-mode: true
    persist-credentials: false

- name: Harden runner
  uses: step-security/harden-runner@a0aec960f8e7f7f2a0335a089fb53d28a4bedeab # v2.24.0
  with:
    egress-policy: ${{ inputs.egress-policy }}
    # Composed from inputs and the literal map in env only: harden-runner's
    # pre hook runs before any step, so nothing computed later can reach it.
    allowed-endpoints: >-
      ${{ (inputs.allowed-endpoints-mode != 'append' && inputs.allowed-endpoints != '')
      && inputs.allowed-endpoints
      || format('{0} {1}',
      fromJSON(env.LGTM_CI_EGRESS_PRESETS)[inputs.egress-preset || 'github-tooling'],
      inputs.allowed-endpoints) }}

- name: Checkout and harden
  id: egress
  uses: ./.lgtm-ci-tooling/.github/actions/checkout-and-harden
  with:
    # The composite never infers its source; pass the resolved ref, the
    # repository (with the GHES fallback) and the raw override for the warning.
    tooling-ref: ${{ inputs.tooling-ref != '' && inputs.tooling-ref || job.workflow_sha }}
    tooling-repository: ${{ job.workflow_repository || 'lgtm-hq/lgtm-ci' }}
    tooling-ref-override: ${{ inputs.tooling-ref }}
    tooling-ref-allow-divergence: ${{ inputs.tooling-ref-allow-divergence }}
    workflow-sha: ${{ job.workflow_sha }}
    sparse-checkout-extra: |
      scripts/ci/
```

Workflows that cannot use the composite (the release workflows
`reusable-release-auto-tag`, `reusable-release-version-pr`; the tiered Rust
workflows
`reusable-build-rust-binaries`, `reusable-publish-rust-release`; the
bootstrap/fallback flow in `reusable-validate-lintro-version`) use the same
harden-runner block — the allowlist never depends on the tooling checkout.

Pin the reusable workflow `uses:` line to a commit SHA in production. Reusables
locate their own tooling through `job.workflow_repository` / `job.workflow_sha`,
so `tooling-ref` is no longer needed; passing it emits a deprecation warning, and
a value that resolves to a commit other than `job.workflow_sha` fails the job
unless `tooling-ref-allow-divergence: true` is set (see the divergence guard
below). Never derive the tooling
ref from the `github` context: inside a called workflow it belongs to the caller
(#995). The `job.workflow_*` properties are GitHub.com only; on GHES the
repository falls back to `lgtm-hq/lgtm-ci` and callers must pass `tooling-ref`
explicitly.

**Divergence guard (#1368).** When `tooling-ref` is set, the checked-out tooling
`HEAD` must equal `job.workflow_sha`; otherwise the job fails before any tooling
script runs, with an `::error::` naming both SHAs, the deprecation (#995) and
the fix (remove `tooling-ref`). `checkout-and-harden` runs
`.github/actions/checkout-and-harden/check-tooling-ref-divergence.sh` for this, fed by its
`tooling-ref-override`, `workflow-sha` and `tooling-ref-allow-divergence`
inputs; reusables that check tooling out inline run the same logic in a step
after every inline tooling checkout. That inline step is workflow-owned: its
body is a copy of the script's marked body, generated and drift-checked by
`scripts/ci/bootstrap/sync_inline_blocks.py` (#1450), so the override tree it
judges never supplies its own verdict. The composite path stages the script
from the workflow's own commit before the override checkout, for the same
reason. Every reusable that exposes `tooling-ref` also exposes
`tooling-ref-allow-divergence` (boolean, default `false`), a GHES/mirror escape
hatch only: `true` downgrades the failure to a `::warning::`. The bootstrap
checkout that fetches the composite resolves `ref:` as
`job.workflow_sha || inputs.tooling-ref || 'tooling-ref-required'`, so the
composite and the guard always come from the workflow's own commit even when
`tooling-ref` is stale. An empty
`tooling-ref` skips the guard, as does an empty `job.workflow_sha` (GHES).
`reusable-release-recover*` (an explicit, deliberately different pin) and the
bootstrap-fallback flow in `reusable-validate-lintro-version` are exempt.

**Minimum `tooling-ref` for `reusable-release-version-pr.yml` (#1622).** Its
`version-pr` job runs `scripts/ci/release/stash-tooling-checkout.sh` from the
tooling tree before PR creation. A tooling ref older than the release that
added that script lacks it, so a caller that pins an older `tooling-ref`
(with `tooling-ref-allow-divergence: true`, or on GHES where `tooling-ref` is
required) fails before the PR is created, at the step "Refuse a tooling-ref
without the tooling stash script". Pin a `tooling-ref` at or after the
release that ships the reusable you call.

The mandatory Docker readiness helper is a separate checkout of the workflow's
own immutable revision. Its identity guard, checkout and barrier run only on
GitHub-hosted Linux and fail closed if that identity is missing. All three skip
on self-hosted/GHES and non-Linux runners, so this scoped checkout needs no GHES
fallback. Ordinary tooling checkouts still require the fallback above.

Callers may still pin **other** lgtm-ci composites with
`lgtm-hq/lgtm-ci/.github/actions/foo@<static-sha>` from their own workflow files;
that pattern does not apply inside reusable workflow steps that need dynamic refs.

### Release workflows (`reusable-release-auto-tag`, `reusable-release-version-pr`)

`reusable-release-auto-tag` uses **two** lgtm-ci checkouts:

1. **Bootstrap tooling** (before the GitHub App token) — sparse-checkout
   `scripts/ci/` for the tooling-ref resolution and deprecation-warning
   scripts.
2. **Scripts tooling** (after `create-github-app-token` and the full repository
   checkout) — sparse-checkout `scripts/ci/` again with the app installation
   token.

`reusable-release-version-pr` needs no tooling before the App token and
checks out `scripts/ci/` once, after it. (Its former pre-token checkout only
fed the removed egress resolver.)

The version-PR reusable splits on privilege (#849): `prepare` and
`version-pr` mint the App token and run lgtm-ci code only; the caller's
`version-update-script` runs in `version-update-hook` (`contents: read`, no
secrets, no token) and its edits reach `version-pr` as a scope-checked diff
artifact. `version-pr` carries `needs: [prepare, version-update-hook]` with
an `if:` that only propagates dependency failure; its name is static, so a
skipped job still reports `Create Version PR`. Contract:
`tests/bats/integration/test_reusable_release_hook_isolation.bats`. See
[reusable-workflows.md](reusable-workflows.md#version-update-hook-version-update-script).

The hook job alone may get a Bun or Node toolchain (`hook-bun-version`,
`hook-bun-version-file`, `hook-node-version`: the setup actions pinned in
`reusable-test-node.yml`, cache off, `token: ""`) and approved extra hosts
(`hook-allowed-endpoints`, see [Egress allowlists](#egress-allowlists)). Those
hosts need `hook-allowed-paths`, the exact files the hook may change, which
`version-pr` enforces with the existing scope check before `git apply`,
together with `hook-max-diff-bytes` and `hook-max-diff-files` and a refusal
of binary hunks and copies; a caller that sets none of these inputs keeps the uncapped
check it had (#1753). The
inputs are validated by a generated inline step in `prepare`, before the App
token, and again in the hook job before its checkout; `version-pr` refuses
them, before its token, when no `version-update-script` is set. Contract:
`tests/python/test_release_hook_egress.py`. See
[reusable-workflows.md](reusable-workflows.md#toolchain-extra-hosts-and-path-list-1753).

**Built-in updaters run no caller code (#1545).** `version-pr` runs
`scripts/ci/release/ecosystems/` (`ecosystems`, `manifests`) with the token
minted and the caller's checkout as the working directory, so no updater may
hand that checkout to an interpreter or package tool:

- `python3 -c` / `python3 -m` (the `tomlkit` probe and `pip install`) run from
  an empty temporary directory, because both put the working directory first
  on `sys.path`, where a committed `tomlkit.py` or `pip.py` would be imported.
  `python3 <lgtm-ci script>` puts the script's own directory first instead.
- `uv.lock`: `ecosystems: python` rewrites only the project's own `version`
  entry with tomlkit and never runs `uv lock`. In the checkout, `uv lock`
  runs a committed `.venv/bin/python` and imports the build backend
  (`backend-path` may point into the checkout) of any member with `dynamic`
  metadata; `--no-build` does not prevent the latter. The entry is chosen by
  source, not name: the one whose `editable`, `virtual`, `directory` or `path`
  source is the project's directory relative to the lock (`"."`, or the
  member path in a workspace). A same-name entry from another source (a lock
  with platform-dependent sources can hold several) is left alone, and
  dependency references that pin the project's entry by version follow it.
  When the entry or such a reference is ambiguous, the job fails and the
  lock is not written. A lock that is stale for other reasons stays stale;
  keep it current with `uv lock --check` in your CI.
- `Gemfile.lock`: `ecosystems: ruby` never runs `bundle lock`, which
  evaluates the `Gemfile` and gemspecs as Ruby. It rewrites only the gem's
  spec under the `PATH` section whose `remote:` is the gem's own directory
  relative to `Gemfile.lock` (`remote: .` for `gemspec` at the root,
  `remote: gems/demo` for `gemspec path: "gems/demo"`; the directory is the
  nearest one above `version-rb` holding `<gem>.gemspec`, else the part of
  `version-rb` before `lib/`), keeping any platform suffix
  (`demo (1.0.0-x86_64-linux)`), plus the checksum-less `CHECKSUMS` line
  Bundler writes for a path gem. Versions use RubyGems syntax
  (`1.0.0.pre.1`); a semver prerelease `NEXT_VERSION` such as `1.2.0-rc.1`
  is locked as `1.2.0.pre.rc.1`, as RubyGems spells it. A same-name spec
  under `GEM` or `GIT` and `DEPENDENCIES` stay untouched; a gem locked only
  from `GEM`, `GIT` or any other `PATH` remote fails the job. Transitive
  dependencies are not re-resolved.
- `Cargo.lock`: `ecosystems: rust` still runs `cargo generate-lockfile`.
  It runs no build script, but whenever the crate has a dependency cargo
  runs `rustc -vV`, and a `.cargo/config.toml` in the checkout can turn that
  into caller code: `build.rustc`, `build.rustc-wrapper` and
  `build.rustc-workspace-wrapper` replace or wrap the compiler, and `[env]`,
  which applies to every process cargo spawns, not only builds, can force
  `PATH` to a checkout directory or set `LD_PRELOAD` /
  `DYLD_INSERT_LIBRARIES` to a library in the checkout. cargo reads
  `.cargo/config.toml` from its working directory and each parent, plus
  `$CARGO_HOME/config.toml`, never from the `--manifest-path` directory. So
  the step runs cargo from an empty temporary directory with
  `--manifest-path`, `CARGO_HOME` set to a fresh empty directory (the
  registry cache is not shared; the sparse index is fetched cold, only the
  entries the lock needs), `RUSTC` set to the toolchain's `rustc` by
  absolute path (`rustup which rustc`), and `RUSTC_WRAPPER=` /
  `RUSTC_WORKSPACE_WRAPPER=`. **Trade-off:** the caller's cargo
  configuration (source replacement, private registries, `[env]`,
  `[resolver]`, registry credentials) is not applied when the release
  regenerates `Cargo.lock`. No registered consumer (Rustume) uses one; a
  crate that needs one can regenerate `Cargo.lock` in a
  `version-update-script` hook instead, which runs without the token. For a
  crate without such a config the lock is the one cargo writes in the
  checkout.
  Which lock: the one cargo uses for `cargo-toml`, at its workspace root
  (#1554). The step always asks cargo for the workspace root with
  `cargo metadata --no-deps --format-version 1 --manifest-path <abs>`,
  isolated exactly like the regeneration (it only parses manifests and runs
  no code from the checkout). For a standalone crate or a workspace root
  manifest that is the manifest's own directory; for a member such as
  `crates/app/Cargo.toml` it is the root above it; for a member whose
  `package.workspace` names a sibling such as `../ws` it is that sibling.
  cargo is given lexical paths (symlinks kept: `cargo-toml`'s directory as
  the job sees it, then the `workspace_root` cargo reports), since cargo
  checks workspace membership on them: a member listed as `alias` where
  `alias -> real`, or `package.workspace = "../alias"` with `alias -> ws`,
  only resolves that way. The physical path (following symlinks) serves only
  the containment checks: the root must be inside the checkout, and a
  `Cargo.lock` there that is a symlink must also resolve inside it. The
  step then runs `cargo generate-lockfile` on the lexical root manifest when
  the root holds a `Cargo.lock`, and skips the lock otherwise. If cargo
  cannot determine the workspace (for example a member the root does not
  list, or a root listing a missing member), the lock it would have used
  could be anywhere, a sibling workspace included, so the job fails with an
  `::error` when the checkout holds any `Cargo.lock` (outside `.git`,
  `./target` and the release tooling's own checkout), and only warns and
  skips the lock when it holds none. If the root or its lock is outside the
  checkout, the job fails with an `::error` and no lock is touched. A
  `cargo-toml` or a reported workspace root holding a newline or other
  control character also fails the job with an `::error`, since shell
  command substitution would strip a trailing newline and point the step at
  another path. These checks do not pin the lock against a symlink swapped
  in after them; that needs a writer already running in the job, which the
  isolated step, working from static repository content, does not provide.
  Without cargo installed, the step fails only when such a
  `Cargo.lock` exists (searched up to the checkout root, never above it)
  and otherwise skips the lock. Afterwards the step checks that the lock
  records the new version for the package `cargo-toml` declares (for a
  virtual root manifest, each member whose version is now the new one), and
  fails with an `::error` if not. Other local packages with the same name,
  such as a path dependency outside the workspace, may keep other versions.
  Behaviour change: when another member requires the released package with
  a version, such as `lib = { path = "../lib", version = "0.1.0" }`,
  bumping `lib` past that requirement makes cargo refuse the lock and the
  job fails (`cargo generate-lockfile failed`). Before #1554 the member's
  lock was not regenerated and the release shipped it stale. Relax the
  requirement (drop `version`, or widen it) or bump it in the same change.
  Inherited versions (#1558): when `cargo-toml` is a member whose
  `[package]` sets `version.workspace = true` (or
  `version = { workspace = true }`, or any other spelling of that key:
  quoted, dotted, `[package.version]`, an inline `package = { ... }`), it
  has no version of its own, so the step leaves it untouched and bumps the
  `[workspace.package] version` of the workspace root instead, which
  releases every member that inherits it. The decision is always made on
  the parsed manifest, never on how its lines look: `cargo-toml` is read by
  `read-cargo-manifest.py` with `python3 -I` (stdlib `tomllib`, from an
  empty directory), so **python3 >= 3.11 is required** and the step fails
  closed without it (see [Python on the runner](#python-on-the-runner)). A manifest `tomllib` cannot parse fails the job; there
  is no regex fallback. TOML 1.1 syntax, such as an inline table written
  over several lines (`version = {` / `workspace = true,` / `}`), only parses
  on Python >= 3.15 (newer macOS images ship it; the Ubuntu and Windows
  images do not), and elsewhere it fails with an error naming the syntax and
  that requirement: write such a table on one line so it works on every
  runner.
  The root is the one the isolated `cargo metadata` above reports, with the
  same containment checks; its `Cargo.toml` must also resolve inside the
  checkout. Then cargo is asked again (isolated), every package whose
  manifest inherits the version must resolve to the new one, and the root
  lock is regenerated and must record all of them at it. It fails closed,
  with no manifest changed, when cargo is not installed or cannot determine
  the workspace (even with no `Cargo.lock` in the checkout), when the root
  is outside the checkout, and when the root has no
  `[workspace.package] version`. A member with its own `version`, and a
  virtual root manifest given as `cargo-toml` (such as Rustume's), are
  bumped in `cargo-toml` itself, in every one of `[package]` and
  `[workspace.package]` that sets a string `version`, as before.
  Every version edit (literal or the inherited root) is made the same way:
  the manifest is scanned as TOML, strings included, so a
  `version = "..."` line inside a multiline `description` is never taken
  for the key; only the value is replaced (spacing, a trailing comment,
  CRLF line endings and every other byte kept); the result is parsed again
  and must differ from the original in that value only; and it is written
  to a copy beside the manifest (same mode), renamed over it once checked
  and removed on any failure. A plain `version = "x"` line comes out byte
  for byte as the old line rewrite left it.
  The toolchain checks below now run whenever cargo is installed, with or
  without a `Cargo.lock`: a `path` or custom toolchain fails the release
  even when there is no lock to regenerate, and an official pinned channel
  is installed.
  Toolchain: a committed `rust-toolchain.toml` with `path = ...` would make
  rustup run the checkout's own `cargo`, so the toolchain is always passed as
  `RUSTUP_TOOLCHAIN`. A `channel` in `rust-toolchain.toml` or
  `rust-toolchain` is honoured, since it drives MSRV-aware resolution, when
  it is an official name in rustup's `<channel>[-YYYY-MM-DD][-<host>]`
  form: channel `stable`, `beta`, `nightly` or a version such as `1.94` /
  `1.94.0` / `1.95.0-beta.2`, and host a target triple such as
  `x86_64-unknown-linux-gnu` (rustup refuses to link a custom toolchain
  under such a name); the step installs it with
  `rustup toolchain install --profile minimal` from `static.rust-lang.org`,
  which the `release-version-pr` preset allows. A
  `path` toolchain, any other channel, an unreadable file, or both files at
  once fail the job with an `::error`. No toolchain file means `stable`. A
  `RUSTUP_TOOLCHAIN` set by the job itself wins over the file.
- `node` / `npm`, `raw`, `gemspec`, `swift`, `dart` and `kotlin` edit files
  with `jq`, `sed` and `awk` only; nothing runs `npm`, so no lifecycle script
  can run.

Contract: `tests/bats/unit/release/test_ecosystem_updater_isolation.bats` and
the hostile-caller tests in
`tests/bats/unit/release/test_manifest_kind_updaters.bats`, which share the
fixtures in `tests/fixtures/release/hostile-caller/` (stored as `*.fixture`
so nothing in this repository resolves them). The shell-tests job has no
`tomlkit`, so the bats tests that need it skip there;
`tests/python/test_update_uv_lock_version.py` (the `test` extra installs
`tomlkit`) carries the uv.lock selection cases and an end-to-end `python.sh`
run in a hostile checkout.

Keep `Create GitHub App installation token` before any step that uses
`steps.app-token.outputs` (actionlint enforces step order). Every mint passes
`repositories: ${{ github.event.repository.name }}`.

The version-PR write tokens (#1449) request `contents: write`,
`pull-requests: write` and, by default, `workflows: write`. Signed commits and
branch updates use contents. PR creation, labels, assignment and review
requests use pull requests; auto-merge uses pull requests and contents.
GitHub refuses a push that changes a file under `.github/workflows/` without
`workflows: write`, and a built-in updater can edit such a file (a
`manifests` key or an ecosystem path that points there). An App without
`Workflows: Read and write` fails at `Create GitHub App installation token`.

`request-workflows-permission` (boolean, default `true`) on both reusables
controls the third scope. The mint passes
`permission-workflows: ${{ inputs.request-workflows-permission && 'write' || '' }}`;
`actions/create-github-app-token` skips an empty permission value. Contents
and pull-requests stay literal on purpose: with every `permission-*` value
empty the token would inherit all of the App's permissions. With `false`, the
`Refuse workflow file changes` step runs
`scripts/ci/release/check_workflow_file_changes.py` after the updaters and the
hook diff are applied and before the version PR is published. It fails when
any changed path (modified, staged, untracked, deleted, or either side of a
rename) is under `.github/workflows/`, and names the path. The step does not
run when the input is `true`.

Open risk with `false`, not yet proven either way: a version PR that was
closed without merging leaves its branch behind. If workflow files then change
on the default branch and the next run computes the same version, the branch
is force-moved across that workflow diff, and GitHub may refuse the update for
a token without `workflows: write` even though the version PR itself changes
no workflow file (#698). A live canary run will settle this.

The prepare tokens keep read access, with optional `packages: read` for
container metadata. Auto-tag requests `contents: write` and `workflows: write`
because moving the floating tag can span changes to workflow files (#698).

`runner-governor.yml` is the one mint without `permission-*` keys: the action
has no input for the organisation Variables permission, so that token keeps
the App's own narrow set. `tests/python/test_release_app_token_permissions.py`
pins the permissions of every mint and lists that exception by name.

**Egress (#1093):** both version-PR reusables default to
`egress-preset: release-version-pr` — `github-tooling` plus the registries the
ecosystem bump scripts reach under `block`: `pypi.org` /
`files.pythonhosted.org` (`ecosystems: python` and kind `pep621` run
`pip install tomlkit` when the runner lacks it) and `static.rust-lang.org` +
the crates.io hosts (`ecosystems: rust` installs the toolchain and regenerates
`Cargo.lock`). Selecting an ecosystem is therefore enough; the pre-#913 advice
to paste the PyPI hosts into `allowed-endpoints` is obsolete. The workflow
accepts only `release-version-pr` and `github-minimal` as `egress-preset`
(#1623): a caller that still passes `egress-preset: github-tooling` (the
previous starter example) now fails the unknown-preset guard and must drop
the input. Callers
that still pass `allowed-endpoints` in the default `replace` mode substitute
their list for the preset and must carry those registry hosts themselves;
`append`-mode callers merge their list onto `release-version-pr`. A caller
that wants a narrower baseline than `release-version-pr` passes the exact
hosts in `allowed-endpoints` in `replace` mode.

**First release without a `CHANGELOG.md` (#1092):**
`scripts/ci/release/update-changelog.sh` no longer fails when the file is
absent. It seeds a Keep a Changelog header with an empty `## [Unreleased]`
section, registers the file with `git add --intent-to-add` (so
`check-version-files-changed.sh` sees an added path rather than an ignored
`??` entry), and writes the first release section into it; the file lands in
the same version PR as its first entry. Contract:
`tests/bats/integration/test_update_changelog.bats`.

#### Live release state, duplicate-PR guard and recovery (#910) {#version-pr-live-state}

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
run through its own failure issue (`report-failures`). **Known gap:** if the
auto-tag workflow never runs for a merged release commit (not configured,
filtered out, or its run is cancelled), nothing reports the missing tag.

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
only the pinned lgtm-ci tooling behind the divergence guard, uses the fixed
`github-minimal` egress preset, mints the token only for its one hold step,
and `version-pr` already holds the same grant in the same run. Converting the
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
| `ambiguous-release`                                                                                                                                                                                          | two untagged release commits for one version                                                                                                                                                  | Re-run all jobs once the tag exists                       |
| `version-tagged-elsewhere`, `divergent-release-tag`, `default-branch-rewritten`                                                                                                                              | a tag or the branch does not contain the base                                                                                                                                                 | fix the tag or branch, then re-run all jobs               |
| `other-version-pr-open`                                                                                                                                                                                      | the workflow's own PR for another (smaller) version is open. It does not hold the commits since its base, and merging it would ship them under that version. Auto-merge was turned off on it. | **Close** that PR (do not merge it), then re-run all jobs |
| `several-version-prs-open`                                                                                                                                                                                   | more than one own version PR; auto-merge was turned off on all of them                                                                                                                        | close all but one, then re-run all jobs                   |
| `release-branch-occupied`                                                                                                                                                                                    | a PR that is not the workflow's own is open from the release branch into the default branch; it was not changed                                                                               | close it or move it, then re-run all jobs                 |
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
per-process header. The pinned `create-pull-request` action runs its own git
commands (`add`, `commit`, `checkout`, cherry-pick) with the token: repository
content can select a filter through `.gitattributes` but cannot define one,
so this relies on the runner's own git config defining no untrusted filter or
hook.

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

#### Release window and bump changes (#1870) {#version-pr-release-window}

Opt-in through `release-window` and `bump-change`
([usage](reusable-workflows.md#release-window)). Under the default inputs the
added steps ("Decide release window", "Record release baseline", "Publish
version PR from the validated head" with its agent recheck, "Link superseded
version PR") can never run, and what the existing steps gained is neutral:
the version step's extra clause is true for an empty output, the PR check
and the revalidation receive `BUMP_CHANGE=refuse`, `PUBLISH_GUARD=false`,
the unchanged `bump` input and an empty baseline and candidate list, the
publication action's extra clauses are true, the post-publication check
receives `REQUIRE_SIGNED=false`, and the summary receives empty values.
`tests/python/test_release_version_pr_fold.py` compares the workflow rendered
with the defaults against the frozen pre-change projection, step by step.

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

**Update only.** A run with `reason=open-candidate` never reaches the
`create-pull-request` action, which opens a pull request when it finds none.
For it, and for a `supersede` caller, "Revalidate before publishing" proves
the own PR unmodified and outputs `expected-head`, and "Publish version PR
from the validated head" does the write (see **Publication**). That step
reads the PR right before it writes the branch and requires it open at
`expected-head`; a PR closed since, with or without its branch, is red
(`release-candidate-changed`) with nothing written and nothing opened. The
script refuses an open-candidate run that names neither a PR to update nor
a PR it retired.

**Release baseline.** With either opt-in, `record-release-baseline.sh` runs
right before "Calculate next version" in both jobs, with no token and no
fetch in between, and outputs `baseline`: `<tag>@<commit>` for the newest
stable `<tag-prefix>X.Y.Z` tag reachable from the release base, or `none`.
With `bump: auto-from-commits` it also reads the tag the version is computed
from, by the calculation's own selection (`rs_calculation_tag`: the newest
stable tag named `vX.Y.Z` or bare `X.Y.Z` among the tags merged into the
base, in git's descending version order of the names, whatever `tag-prefix`
is), and requires it to be the same tag at the same commit, or both absent.
Any other combination is red (`release-baseline-unsupported`): a prefix
other than `v` beside `v` or bare tags, or the default prefix in a
repository whose only version tags are bare. With `bump: explicit` no tag
enters the version and only the family's tag is read. `version-pr` refuses a
baseline other than the one `prepare` recorded
(`needs.prepare.outputs.release-baseline`), before it applies the hook's
changes. The revalidation requires the baseline whenever `PUBLISH_GUARD` is
on, mirrors the tags again and compares both readings with it; a tag that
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
called `ready`. The proof is one thing only: `commit.verification.verified`
is the boolean true, `author.login` is the release App's bot and
`committer.login` is the bot or `web-flow`. GitHub verifies a signature
against the committer, so a person's own signed commit that names the bot as
author has that person as committer and is refused, and a commit created
through the API with a custom author is not signed at all.

Nothing else counts, on any server (`GITHUB_SERVER_URL` is not consulted):
a commit with `verification.reason: unsigned`, a commit object without a
`verification` field, a signature GitHub did not verify, and a pull request
whose event list is empty or shows only the App are all refused
(`version-pr-modified`). The event list is not read. An instance that does
not sign the commits an App creates therefore has no version PR that this
workflow will refresh, overwrite or retire.

A release branch with no open pull request is checked through
`GET /repos/{owner}/{repo}/commits/{sha}` and accepted only with that same
proof, with the release message alone and exactly one parent that is in the
history of the release base; otherwise `release-branch-occupied`.

**Publication.** A `supersede` caller, and a run with
`reason=open-candidate`, publish through `publish-version-pr.sh` ("Publish
version PR from the validated head"), with its own pre-publish agent
recheck; the `create-pull-request` step and the tooling stash before it are
skipped for them. The script uploads the prepared tree through the Git data
API (blobs, then the tree, whose SHA must equal the prepared tree) and
creates the commit through the API with no author or committer so GitHub
signs it for the App. The reply must carry a `verification` object whose
`verified` is the boolean true; anything else is red
(`release-commit-not-signed`) before any ref points at the commit, with no
warning path and no exception by host. It then fetches that commit, reads
the pull request it is to update (own, open, at `expected-head`), and moves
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
labels, and outputs what the action outputs (`pull-request-number`,
`pull-request-head-sha`, `pull-request-url`, `pull-request-operation`). It
uses the endpoints, the token and the hosts the action uses with
`sign-commits: true`, plus a `git push` to the repository itself.

"Verify published version PR" receives `REQUIRE_SIGNED=true` for the same
runs: before it reports `ready`, which gates the review request and
auto-merge, it applies the ownership proof to the published PR. A failure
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
| `version-pr-modified`                                                                                            | the own version PR holds a commit that is not proven to be the workflow's (a second commit, another message, another author, or no verified signature of the App, on any server). Its branch was not changed; auto-merge was turned off               | move those changes to the default branch through their own PR, close it and delete its branch, re-run |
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
| `release-branch-occupied`                                                                                        | the release branch exists with no open version PR and its head is not provably an earlier release commit of the workflow. It was not overwritten and nothing was retired                                                                              | move what it holds elsewhere, delete or rename the branch, re-run all jobs                            |
| `release-branch-moved`                                                                                           | the release branch is not in the state the revalidation saw (a commit was added, the branch was replaced, created or deleted, or it already holds the commit this run built). It was not overwritten and no pull request was opened or updated        | look at the branch, then re-run all jobs                                                              |
| `release-commit-not-signed`                                                                                      | GitHub did not report the release commit as verified, or reported no verification. The branch was not written                                                                                                                                         | turn on web commit signing on the instance, or do not use the opt-in inputs there                     |
| `version-pr-not-open`                                                                                            | the pull request the publication was to update is closed. Its branch was not written, or was not followed by any pull request write; none was opened                                                                                                  | rerun scheduled or authorized urgent runs. For outside-window pushes, see below                       |
| `prepared-tree-mismatch`, `release-commit-upload-failed`, `release-commit-failed`, `release-branch-write-failed` | the publication step could not store the prepared tree or the commit, or GitHub refused the branch update for another reason. The branch was not written                                                                                              | re-run all jobs                                                                                       |
| `version-pr-creation-failed`, `version-pr-update-failed`, `version-pr-label-failed`                              | the branch was written and the pull request could not be opened, updated or labelled. "Hold auto-merge off after a failure" holds an own PR on the branch                                                                                             | rerun all jobs if a candidate remains open. If creation failed, see below                             |

If an outside-window push retired the candidate and failed to open its replacement,
rerunning the push cannot create a PR. The same applies if the candidate closed before
the update. Wait for the next scheduled window or use an authorized urgent dispatch.
For a scheduled or authorized urgent run, rerun all jobs.

Green outcomes added: `outside-window` (no version PR is created), and a
publication that reports `superseded-pr` with the retired PR's number. A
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
[usage](reusable-workflows.md#release-window).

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
one recorded here. The opt-in paths have run against a local git remote and
a stubbed API only, not against GitHub or an external consumer.

<!-- markdownlint-enable MD013 -->

Canonical preset definitions live in `scripts/ci/lib/egress/presets.sh`;
after editing them run `bash scripts/ci/egress/sync-workflow-presets.sh` so
every reusable's embedded map matches (the BATS contract test fails otherwise).

Do **not** use `.lgtm-ci-egress` sparse checkouts for the composite.

### Runner policy tiers {#runner-policy-tiers}

Reusable workflows that support multi-platform or release builds declare a **tier**
via `validate-runner-policy` after the job-start `harden-runner` step.
Consumers cannot override the tier — it is baked into the reusable contract.

<!-- markdownlint-disable MD013 MD060 -->

| Tier         | `block` on GH Linux | `block` on GH Win/macOS | `block` on self-hosted | `audit` (any) |
| ------------ | ------------------- | ----------------------- | ---------------------- | ------------- |
| `strict`     | Enforce             | Hard fail               | Enforce                | Hard fail     |
| `hardened`   | Enforce             | Skip + warn             | Enforce                | Hard fail     |
| `permissive` | Enforce (advisory)  | Skip + log              | Skip + log             | Skip          |

**Egress capabilities** ([StepSecurity harden-runner](https://github.com/step-security/harden-runner)):

| Runner type                  | `egress-policy: block` |
| ---------------------------- | ---------------------- |
| GitHub-hosted Linux          | Supported              |
| GitHub-hosted Windows/macOS  | Audit only today       |
| Self-hosted (agent in image) | Supported on any OS    |

<!-- markdownlint-enable MD013 MD060 -->

The `audit` column applies to the permissive tier only: `Verify harden-runner
agent`, right after the harden step, rejects an `audit` input on every tier and
runner (#1203), before `validate-runner-policy` runs. The reusables pass
`validate-runner-policy` the effective policy of #1790 as both
`egress-policy` and `effective-egress-policy`. A requested `audit` passes the
strict and hardened tiers only when `effective-egress-policy` is `audit`, on
every runner, with a warning, `effective-policy: audit` and
`enforce-egress: false`. `effective-egress-policy` defaults to `block`, so a
direct caller that passes only `egress-policy: audit` still fails, and the
error names `LGTM_CI_EGRESS_POLICY`.

New reusables start with the direct `step-security/harden-runner@<pinned SHA>`
step (its `if:` gates the platforms the tier supports), then call
`validate-runner-policy` to hard-fail or warn per the table above.

**Usage guidance:**

- `strict` — Rust CLI releases, Node/Python CI, Docker builds (Linux-only matrices)
- `hardened` — Native desktop verification (Tauri, Electron), weekly native test legs
- `permissive` — Exotic builds (iOS/Xcode, Android signing); document justification
  in the workflow YAML

```yaml
- name: Validate runner policy
  id: policy
  uses: ./.lgtm-ci-tooling/.github/actions/validate-runner-policy
  with:
    tier: hardened
    egress-policy: block
    runner-environment: ${{ runner.environment }}
    runner-os: ${{ runner.os }}

- name: Harden runner
  if: steps.policy.outputs['enforce-egress'] == 'true'
  uses: step-security/harden-runner@a0aec960f8e7f7f2a0335a089fb53d28a4bedeab # v2.24.0
  with:
    egress-policy: block
    allowed-endpoints: ${{ inputs.allowed-endpoints }}
```

### Rust release contract

`reusable-build-rust-binaries.yml` (tier `strict`) cross-compiles from Linux
runners under block mode. `reusable-publish-rust-release.yml` orchestrates
tag verification → binary build → GitHub release.

**Default target matrix (v1):** `x86_64-unknown-linux-musl` (`builder: native`),
`aarch64-unknown-linux-gnu` (`builder: cross`), `x86_64-pc-windows-msvc`
(`builder: xwin`). Darwin targets are excluded from the default matrix; pass a
JSON `targets` override for unsigned macOS binaries.

#### Windows targets and runner tiers

Every `targets` entry names its builder:
`{"target": ..., "builder": "native|cross|xwin", "archive": ...}`. The legacy
`"cross": true` key still selects `cross`.
`scripts/ci/release/build-rust-binary.sh` validates the pair before cargo runs
and exits 2 with
`cross cannot build MSVC targets; use builder=xwin or a native Windows runner`
for `cross` + `*-msvc`; `xwin` is accepted only for `*-pc-windows-msvc`. The
previous default paired `x86_64-pc-windows-msvc` with `cross`, which ships no
MSVC toolchain and never compiled (#1076).

<!-- markdownlint-disable MD013 MD060 -- wide tier table -->

| Tier (strict Linux unless noted)                 | Target / builder                                                         | What it proves                                                                                                                                                                          |
| ------------------------------------------------ | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Default                                          | `x86_64-pc-windows-msvc` / `xwin` on `ubuntu-26.04`                      | Block-mode egress, digest-verified `cargo-xwin`, attested archive; the consumer fixture's `rust-release-build.yml` executes the `.exe` on `windows-latest` on every lgtm-ci pin (#1076) |
| Alternative, strict                              | `x86_64-pc-windows-gnu` / `cross`                                        | MinGW binary from the `cross` Docker image; no Microsoft SDK download                                                                                                                   |
| Opt-in, hardened (`reusable-build-artifact.yml`) | `x86_64-pc-windows-msvc` / `native` on `windows-latest` via `runner-map` | Native MSVC link; `harden-runner` cannot block egress on Windows, so the leg runs without block-mode egress and is never the silent default (#313)                                      |

<!-- markdownlint-enable MD013 MD060 -->

`xwin` builds run under the `rust-release` preset, which allows `aka.ms:443`
and `download.visualstudio.microsoft.com:443` for the Windows SDK and CRT
manifest and payloads. The SDK cache (`~/.cache/cargo-xwin`) is restored from
the Actions cache keyed on the `cargo-xwin` pin, and the build restricts the
download to the target's architecture (`XWIN_ARCH` derived from the target
triple; export it to override). `cargo-xwin` itself is pinned in
`scripts/ci/versions.env` and installed from a release archive whose sha256 is
committed there (`scripts/ci/release/install-cargo-xwin.sh`).

`reusable-build-rust-binaries.yml` is strict-only: its tier is baked in and
`validate-runner-policy` hard-fails on a GitHub-hosted Windows runner, so it
cannot run a native Windows leg at all. The native tier is a deliberate,
separate call to `reusable-build-artifact.yml` (tier `hardened`) with
`toolchain: rust`, a `matrix` entry for `x86_64-pc-windows-msvc` and a
`runner-map` that sends it to `windows-latest`; see the Rustume example in
[reusable-workflows.md](reusable-workflows.md). Switching this reusable's
default to a native leg needs an owner decision recorded in the PR that makes
it.

Caller `build-script` overrides should read `BUILDER` (`native`, `cross` or
`xwin`); `USE_CROSS` is still exported, and is `true` whenever the effective
builder is `cross`, whichever key selected it.

**Artifact naming:** `{artifact-prefix}-{target}` per matrix leg. Each artifact
contains `{package}-{version}-{target}.tar.gz` or `.zip` with the binary at the
archive root (`cargo-binstall` compatible) plus a `SHA256SUMS` manifest.

_Fragment: permissions omitted for brevity, not copyable as-is. See
[Permissions by mode](#permissions-by-mode)._

```yaml
release:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-rust-release.yml@<sha>
  with:
    tooling-ref: "<sha>"
    packages: "my-cli,my-server"
```

### Release failure reporting

What a release must guarantee before and after its first irreversible publish,
and how a partial release is recovered, is defined by the
[release security policy](release-security-policy.md); this section covers how
a failure is reported.

Both release reusables include an optional `report-release-failure` follow-up job
that runs when the primary job fails (`needs.<job>.result == 'failure'`). The
job uses `egress-preset: github-minimal` (GitHub API only) and declares its own
`actions: read`, `contents: read`, and `issues: write` permissions. Callers
must grant at least `actions: read` and `issues: write` on the reusable-workflow
call job (in addition to the primary release permissions above) or GitHub rejects
the workflow at startup.

<!-- markdownlint-disable MD013 -->

| Input                   | Default                                    | Purpose                                       |
| ----------------------- | ------------------------------------------ | --------------------------------------------- |
| `report-failures`       | `true`                                     | Opt out when the repo handles alerting itself |
| `failure-issue-labels`  | `bug,ci,release,automation,infrastructure` | Labels on auto-opened failure issues          |
| `failure-target-branch` | _(empty → repository default branch)_      | Branch filter for issue notifications         |

<!-- markdownlint-enable MD013 -->

Failure issues deduplicate by deterministic issue title
(`fix(release): release automation failed on <branch> (<workflow-key>)`), then
fall back to a visible tracking key footer
(`release-automation-failure:<workflow-key>:<branch>`). A hidden HTML comment
marker is retained for backward compatibility. Recurring failures add comments
to the same open issue.

### Tag publish failure reporting (release mode)

Every workflow performing an irreversible publish from a tag MUST end with the
release-mode notifier, `reusable-release-failure-notifier.yml`
(`## Closes #964`). The branch-keyed reporting above is silent on tag runs:
`GITHUB_REF_NAME` is the tag, so the branch gate never matches. The
release-mode notifier bypasses the gate and deduplicates by tag instead. Wire
one call with `needs` covering every publish job and `if: always()` (see
`examples/publish-python-release.yml`); the job grants itself only
`actions: read`, `contents: read`, and `issues: write` — publish jobs keep
their least-privilege sets.

<!-- markdownlint-disable MD013 -->

| Input                  | Default                                    | Purpose                                                       |
| ---------------------- | ------------------------------------------ | ------------------------------------------------------------- |
| `workflow-key`         | _(required)_                               | Stable key namespacing the dedup marker and issue title       |
| `tag`                  | _(required)_                               | Tag whose publish is reported (usually `github.ref_name`)     |
| `channels`             | `[]`                                       | JSON of publish-job results; `toJson(needs)` works directly   |
| `max-reruns`           | `0`                                        | Opt-in; match the auto-rerun input only when it is wired      |
| `signatures`           | _(empty)_                                  | Extra infra signatures; pass the auto-rerun reusable's value  |
| `failure-issue-labels` | `bug,ci,release,automation,infrastructure` | Labels on auto-opened failure issues (missing labels skipped) |

<!-- markdownlint-enable MD013 -->

Behavior: every channel `success`/`skipped` comments on and closes the tag's
issue; a failed channel files or updates, at once, one issue titled
`fix(release): tag publish failed: <tag> (<workflow-key>)` with tracking key
`release-failure:<workflow-key>:<tag>` and a channel/result/job-link/probe
table (a channel without a job URL links to the run). A failure on an
attempt within `max-reruns` whose failed-job logs match an infra signature
(the same classifier as the auto-rerun reusable) files too, saying an
automatic re-run may follow (#1710): the key has no attempt in it, so the
re-run's notifier closes the issue when every channel publishes and updates it
when the re-run fails. With the default `max-reruns: 0` that sentence never
appears. The log fetch behind the classification is bounded
(`GH_CMD_TIMEOUT`, `LOG_FETCH_DEADLINE`, as in the auto-rerun script) and an
unclassifiable failure files with a `reason` that the issue summary states.
The issue body names the recovery tier per the
[release security policy](release-security-policy.md); a later successful
attempt or recovery run closes it.

### Cargo auto-tag contract

`reusable-release-auto-tag.yml` supports Rust monorepos that tag from
`Cargo.toml` workspace versions instead of parsing `chore(release): version`
from the commit subject.

<!-- markdownlint-disable MD013 MD060 -->

| Input               | Default      | Purpose                                               |
| ------------------- | ------------ | ----------------------------------------------------- |
| `version-source`    | `commit`     | `commit` (default) or `cargo`                         |
| `version-file`      | `Cargo.toml` | Manifest path for workspace/package version           |
| `skip-if-unchanged` | `false`      | Skip when version matches the latest `tag-prefix` tag |

<!-- markdownlint-enable MD013 MD060 -->

Flow when `version-source: cargo`:

1. `guard-release-commit` — common; proceed only on `chore(release):` commits
2. `read-cargo-version.sh` — cargo-specific; read semver from `version-file`
3. `detect-previous-tag-version.sh` — conditional (`skip-if-unchanged: true`);
   read latest `tag-prefix` version
4. `check-version-unchanged.sh` — conditional (`skip-if-unchanged: true`);
   skip tagging when versions match
5. `create-tag.sh` — common; create and push the annotated tag

Callers should filter `on.push.paths` to the manifest (for example `Cargo.toml`)
and set `create-release: false` when release assets are published separately.

### Multi-ecosystem release contract

`reusable-release-version-pr.yml` bumps **explicit file paths** across
ecosystems in one version PR through the optional inputs below, next to its
`ecosystems` updaters, with a file→kind manifests runner under
`scripts/ci/release/ecosystems/`. They came from
`reusable-release-multi-ecosystem.yml`, a sibling workflow that was removed in
v0.100.0 (#1356); its callers migrate as described in
[migration/v0.100.md](migration/v0.100.md). The defaults keep version-pr's own
behaviour (#1546); see [reusable-workflows.md](reusable-workflows.md#release).

<!-- markdownlint-disable MD013 MD060 -->

| Input            | Default             | Purpose                                                           |
| ---------------- | ------------------- | ----------------------------------------------------------------- |
| `manifests`      | _(empty)_           | JSON object: file path → kind (`npm`, `raw`, `gemspec`, `pep621`) |
| `bump`           | `auto-from-commits` | Or `explicit` with `version`                                      |
| `version`        | _(empty)_           | Semver when `bump=explicit` (optional `v` prefix)                 |
| `prerelease-tag` | _(empty)_           | Appended as `-<tag>` (e.g. `rc.1` → `1.2.3-rc.1`)                 |
| `changelog`      | `true`              | Generate/update `CHANGELOG.md` via existing release scripts       |

<!-- markdownlint-enable MD013 MD060 -->

An empty `manifests` skips the manifest update. With no `ecosystems` and no
`version-update-script` either, the job expects no version file to change and
opens a changelog-only version PR; a caller that relies on the manifest update
must therefore never pass an empty value.

**Runner policy:** GitHub-hosted Linux under `egress-policy: block` with
`egress-preset: release-version-pr` by default. Failure reporting uses
workflow key `release-version-pr` and the shared `report-release-failure` job
(see [Release failure reporting](#release-failure-reporting)). Artifact names
and the `version-pr` concurrency group are version-pr's; two calls in one
workflow run need different `tag-prefix` values so their artifacts stay
apart.

Kinds update only the listed path: `npm` → `package.json` `.version`; `raw` →
plain-text `VERSION`; `gemspec` → literal `.version = "..."` in a `.gemspec`
(constant-backed gemspecs need `version-update-script` / `version.rb`);
`pep621` → `[project].version` only (no `__init__.py` / `uv.lock`).
`pep621` installs `tomlkit` from PyPI when the runner lacks it; the default
`release-version-pr` preset already allows `pypi.org:443` and
`files.pythonhosted.org:443`, so no caller allowlist is needed (#1093).
Callers that pass their own `allowed-endpoints` in `replace` mode must include
those two hosts themselves.

## Egress presets

Reusable workflows default to `egress-policy: block` and
`allowed-endpoints-mode: replace`. Presets are defined in
`scripts/ci/lib/egress/presets.sh` and reach harden-runner's pre hook as the
literal map described in [Egress allowlists](#egress-allowlists); since #913
`egress-preset` and `allowed-endpoints-mode` are **enforced**, not advisory.

### Pre-enforcement history (v0.50.0 → #913)

From [#467](https://github.com/lgtm-hq/lgtm-ci/issues/467) (v0.50.0) until
issue #913, reusables fed the caller's `allowed-endpoints` **verbatim** to the
job-start `step-security/harden-runner` step and resolved presets in a later,
non-enforcing step. A non-empty caller list therefore replaced the baseline
even under `append`, and `egress-preset` changed nothing (upgrade incidents
during org-wide v0.52.3 adoption,
[#510](https://github.com/lgtm-hq/lgtm-ci/issues/510):
[homebrew-tap#126](https://github.com/lgtm-hq/homebrew-tap/pull/126),
[podex#152](https://github.com/lgtm-hq/podex/pull/152),
[Rustume#385](https://github.com/lgtm-hq/Rustume/pull/385),
[turbo-themes#526](https://github.com/lgtm-hq/turbo-themes/pull/526),
[py-lintro#1281](https://github.com/lgtm-hq/py-lintro/pull/1281)). The
composition now happens inside the harden-runner step, so the table below is
what the agent enforces.

`step-security/harden-runner` splits `allowed-endpoints` on **spaces**. A
newline-separated `|` literal block (the common multiline YAML style) was
observed to be treated as one unrecognised token, blocking **all** egress
including the checkout (#510 incidents above). Use a folded scalar (`>-`) with
space-separated `host:port` tokens. The generated preset map is space-separated
for the same reason.

| Mode      | Enforced allowlist                                                                 |
| --------- | ---------------------------------------------------------------------------------- |
| `replace` | Non-empty `allowed-endpoints` is used alone; empty `allowed-endpoints` uses preset |
| `append`  | Preset + `allowed-endpoints`                                                       |

Use `append` to keep lgtm-ci defaults and add project-specific hosts. Empty
`allowed-endpoints` under either mode means preset-only. `audit` mode logs the
same list without blocking.

<!-- markdownlint-disable MD013 -->

| Preset               | Use case                                                                         |
| -------------------- | -------------------------------------------------------------------------------- |
| `github-minimal`     | PR summaries and reports (API, tooling checkout, workflow artifacts)             |
| `github-results`     | `github-minimal` + results blob storage (`reusable-auto-rerun-on-infra-failure`) |
| `github-packages`    | `github-minimal` + `ghcr.io` (default of `reusable-semantic-pr-title`)           |
| `github-tooling`     | Validate action pinning + GitHub raw/codeload/release-assets                     |
| `dependency-review`  | `github-tooling` + Scorecard/deps.dev APIs (`reusable-dependency-review.yml`)    |
| `github-pages`       | GitHub Pages deploy/publish (OIDC)                                               |
| `docker`             | Docker build/pull/push (`reusable-docker.yml`)                                   |
| `playwright`         | Playwright E2E + browser CDN downloads (`reusable-test-e2e*.yml`)                |
| `pypi`               | PyPI/TestPyPI publish and availability checks                                    |
| `python-dist`        | `pypi` + OIDC + Sigstore attestation (`reusable-build-python-dist.yml`)          |
| `rubygems`           | RubyGems publish                                                                 |
| `npm-publish`        | npm OIDC trusted publish + Sigstore + artifact download                          |
| `quality`            | Docker `lintro chk` (default on quality lint, Node/Rust tests)                   |
| `build-artifact`     | Every vetted toolchain's registry (`reusable-build-artifact.yml`)                |
| `shell-test`         | `github-tooling` + Ubuntu apt mirrors (`reusable-test-shell.yml`)                |
| `sbom`               | SBOM, Grype scan and Sigstore attestation/signing                                |
| `sbom-upload`        | `github-tooling` + `tuf-repo-cdn.sigstore.dev:443` for cosign verification       |
| `scorecard`          | OpenSSF Scorecard (`reusable-scorecards.yml`)                                    |
| `osv-scanner`        | GitHub tooling + release assets + OSV APIs                                       |
| `ai-review`          | GitHub tooling + PyPI/uv (`reusable-ai-review.yml`; provider hosts appended)     |
| `ghcr-cleanup`       | `github-tooling` + `ghcr.io` registry API (`reusable-ghcr-cleanup.yml`)          |
| `rust-release`       | Rust cross-compile releases (`reusable-build-rust-binaries.yml`)                 |
| `release-recover`    | Registry probes + npm resume (`reusable-release-recover.yml`)                    |
| `release-version-pr` | `github-tooling` + PyPI + rustup/crates.io (version-PR reusables, #1093)         |

<!-- markdownlint-enable MD013 -->

The presets of the workflows that attest (`docker`, `python-dist`, `sbom`,
`rust-release`) also carry `fulcio.githubapp.com` and `timestamp.githubapp.com`,
GitHub's own Sigstore instance, which `actions/attest` signs with when the
repository is not public. `npm-publish` and `release-recover` carry GitHub's
attestation store (`tmaproduction.blob.core.windows.net`), where
`gh attestation verify` fetches each bundle. Each host's evidence is in
`scripts/ci/lib/egress/presets.sh` (#1824).

```yaml
egress-policy: block
egress-preset: quality
```

`reusable-quality-lint.yml` defaults `egress-preset: quality` and
`timeout-minutes: 45`.

### Allow-list DNS check (#1548)

Under `egress-policy: block` the harden-runner agent resolves every
non-wildcard allowed host when it starts. If one does not resolve, it reverts
and the job runs unhardened (#1203; #1547 removed
`actions.githubusercontent.com`, which has no A record, from four presets).
The agent (step-security/agent v0.18.0, installed by harden-runner v2.22.3)
queries `https://dns.google/resolve?name=<host>.&type=a` and takes the first
A record after any CNAME chain; Cloudflare's `cloudflare-dns.com/dns-query` is
only its fallback when the Google request fails at the transport level, and
this check does not use it.
Entries with a `*` are not resolved at start-up. The agent also resolves
hosts it adds itself (GitHub's own endpoints and StepSecurity's API); those
are outside this repository's allow-lists and are not checked here.

`.github/workflows/egress-dns-check.yml` runs daily (and on
`workflow_dispatch`) and resolves the same way, through
`scripts/ci/maintenance/egress-dns-check.sh` and `check-egress-dns.py`:

- **Hosts:** every host of every preset in `egress_preset_names`, of
  `egress_github_results_storage_endpoints` and of
  `egress_ai_review_provider_endpoints` for every AI review matrix row, plus
  the hosts that documents tell users to allow-list. Duplicates are merged;
  each host keeps every place it is listed, so the report says what to
  edit. Wildcards are listed as skipped.
- **Documents:** the reader (`egress_allow_list_documents.py`) reads units:
  each whole `.yml` or `.yaml` file under `docs/` and `examples/`, and each
  fenced code block of a `.md` file there (any language tag, backtick or
  tilde fences, also inside list items and blockquotes nested in any order).
  A unit is read only if it contains `allowed-endpoints` anywhere: in a key,
  a comment, a command. From such a unit every `host:port` is checked,
  wherever it stands: any YAML shape, a comment, a shell or `yq` line, a
  `diff` line, JSON, a quoted string, a URL (`https://github.com:443/x`
  gives `github.com:443`). The host needs a dot and a last label starting
  with a letter, and the port is 1 to 65535; `${{ ... }}` expressions are
  removed first. An image reference such as `ghcr.io/o/img:1.2.3` or a
  version such as `0.99.0:1` is not a host. Markdown text outside fenced
  blocks (sentences, tables, indented code, inline code) and HTML blocks
  (`<pre>`, `<details>`) are not read. Nothing in a document's shape or
  content can fail the run; only a file that cannot be read or decoded as
  UTF-8 is an error. An entry that is not `host:port` is not seen: always
  write the port. The agent would take `github.com` without one (it defaults
  to 443), but the check does not collect bare names, which would sweep in
  file names. A `host:port` that is not an allow-list entry (for example
  `check.py:42` in a block that mentions the key) is checked like any other;
  if it is reported as failing, reword it or use a reserved name.
- **Hosts not meant to resolve:** in examples, use reserved names, which
  never resolve and are set aside with their reason: a name ending in
  `.invalid`, `.example`, `.test` or `.localhost`, or `example.com`,
  `example.org`, `example.net` and their subdomains (RFC 2606, RFC 6761),
  for example `registry.example.com:443`. Any other host in a read unit is
  checked. A real host that must stay in a document without resolving (a
  documented outage, say) needs an entry in `IGNORED_HOSTS` in
  `check-egress-dns.py`, with a reason naming the document. Reserved names
  and that list apply to documents only: a preset or an `extra-hosts` entry
  is always checked.
- **Verdict:** Google decides, as in the agent. A host fails only after three
  DNS-level negative answers (with backoff): NXDOMAIN, NOERROR without an A
  record, or another DNS status such as SERVFAIL. A resolver error (transport,
  HTTP, malformed answer, a body over 64 KiB) is not an answer and is
  retried, up to three times per host. Failing hosts are resolved again
  after 60 s and fail only if they fail again, so a short DNS outage does
  not open the issue. Answers are
  decoded as the agent's Go decoder does (`egress_dns_answer.py`): field
  names match without regard to ASCII case, integers must fit in 64 bits,
  and an answer the agent would reject is a resolver error. Where Go's
  behaviour is unclear the checker is stricter: an object key with a
  non-ASCII character, a key given twice (in any case), nesting deeper than
  64 or an integer over 4,300 digits makes the answer a resolver error.
- **Fail closed:** a host the resolver never answered, a run in which no host
  resolves, or the 240 s deadline is an error (exit 2) and touches no tracking
  issue. The deadline bounds every request, backoff and the recheck pause,
  and a watchdog ends the process with exit 2 fifteen seconds after it.
  Such a run, like one whose start-up hardening check fails or one that
  could not write the tracking issue, opens the main failure notifier's
  issue (`workflow-key: egress-dns-check`) instead. A document under
  `docs/` or `examples/` that cannot be read or decoded is such an error
  too.
- **Tracking issue:** a failing host opens, or updates, one issue opened by
  the Actions bot with the marker `<!-- lgtm-ci:egress-dns-check -->` and
  fails the run; a clean run closes it. The mechanics are shared with
  `results-hosts-drift.yml` in `scripts/ci/lib/github/tracking_issue.sh`.
- **Resolver address:** requests go to `dns.google` by address
  (`egress_dns_transport.py`), with the certificate still verified against
  that name. Under block mode the agent's DNS proxy always answers
  `dns.google` with 8.8.8.8, while its firewall opens only the address the
  agent itself resolved at start-up (8.8.8.8 or 8.8.4.4), so a request by
  name is often refused (#1585). Both addresses are tried and the one that
  works is remembered. If neither is open, the run fails closed.
- **Own egress:** the dedicated `egress-dns-check` preset allows only
  `github.com`, `api.github.com` and `dns.google`, never a host under test,
  which could unharden the check itself.
- **Live proof:** dispatch with `extra-hosts` (space-separated lower-case
  `host:port`, for example `dns-check-proof.invalid:443`). The input reaches
  the script through `env:` and is validated there. Such a run only reports:
  it exits 1 on a failing host but never opens, edits or closes the tracking
  issue.

## Egress block examples

A preset named below works only on the reusables that accept it: each
reusable embeds its declared presets (`# lgtm-ci-egress-accepts:`), lists them
in its `egress-preset` input description, and fails the unknown-preset guard
on any other name (#1623).
[migration/v0.111.md](migration/v0.111.md#accepted-presets-per-reusable) has
the list for each reusable as of v0.111.0.

### Allowlist formatting

**Wrong** — `|` block becomes one token; harden-runner blocks all egress:

```yaml
allowed-endpoints: |
  github.com:443
  api.github.com:443
```

**Right** — folded scalar (`>-`) yields space-separated hosts:

```yaml
allowed-endpoints: >-
  github.com:443
  api.github.com:443
```

**Right** — rely on the reusable's default preset (recommended; every
reusable ships one) and pass no `egress-preset` at all:

```yaml
egress-policy: block
```

**Careful** — a non-empty list in the default `replace` mode is the _whole_
allowlist; the preset is not applied, so the list must carry the GitHub hosts
the job needs (`github-minimal` is the floor):

```yaml
allowed-endpoints: >-
  github.com:443
  api.github.com:443
  codeload.github.com:443
  objects.githubusercontent.com:443
  pipelines.actions.githubusercontent.com:443
  ghcr.io:443
```

Or add project-specific hosts without replacing the default preset:

```yaml
allowed-endpoints-mode: append
allowed-endpoints: >-
  ghcr.io:443
```

### Node / Bun (web)

```yaml
egress-policy: block
allowed-endpoints: >
  github.com:443
  api.github.com:443
  codeload.github.com:443
  objects.githubusercontent.com:443
  registry.npmjs.org:443
```

### Rust

For release builds, `reusable-build-rust-binaries.yml` (and
`reusable-publish-rust-release.yml`, which calls it) applies the
`rust-release` preset by default; no `egress-preset` is needed. No other
reusable accepts `rust-release`: `reusable-build-artifact.yml` takes the
extra hosts as `allowed-endpoints` in `append` mode instead (see
[reusable-workflows.md](reusable-workflows.md)).

For workspace build/test only:

```yaml
egress-policy: block
allowed-endpoints: >
  github.com:443
  api.github.com:443
  codeload.github.com:443
  release-assets.githubusercontent.com:443
  static.rust-lang.org:443
  sh.rustup.rs:443
  crates.io:443
  static.crates.io:443
  index.crates.io:443
```

### Quality / Lintro (Docker `lintro chk`)

Prefer the preset (canonical list in `scripts/ci/lib/egress/presets.sh`):

```yaml
egress-policy: block
egress-preset: quality
```

Expanded allowlist includes GitHub, GHCR, Docker Hub, PyPI, npm/crates, semgrep,
OSV, bun/rust/uv hosts, and `api.deps.dev` (py-lintro dogfooding lint).

### GitHub Pages publish (OIDC)

Prefer the preset (used by `reusable-deploy-pages.yml`,
`reusable-deploy-site-with-reports.yml` (`egress-deploy-preset`), and the
`publish` job of `reusable-publish-test-results-pages.yml` via `egress-preset`;
`reusable-test-e2e-matrix.yml`'s `publish-egress-preset` is deprecated and inert
since #770):

```yaml
egress-policy: block
egress-preset: github-pages
```

`reusable-deploy-site-with-reports.yml` uses `egress-build-preset` (default
`playwright`) on the build job and `egress-deploy-preset` (default `github-pages`)
on deploy. Use `allowed-endpoints-build` or `allowed-endpoints-deploy` for
per-job overrides; shared `allowed-endpoints` / `allowed-endpoints-mode` apply to both jobs
when the per-job inputs are empty.

### PyPI build

Used by `reusable-build-python-dist.yml` (`allowed-endpoints` on the reusable
`with:` block). Does not upload to PyPI.

```yaml
egress-policy: block
allowed-endpoints: >
  github.com:443
  api.github.com:443
  codeload.github.com:443
  release-assets.githubusercontent.com:443
  objects.githubusercontent.com:443
  github-releases.githubusercontent.com:443
  raw.githubusercontent.com:443
  astral.sh:443
  releases.astral.sh:443
```

### PyPI upload (OIDC + attestation)

Used on the **caller** upload job. Run `prepare-pypi-upload`, then
`pypa/gh-action-pypi-publish` and optional `attest-build-provenance` as
**top-level workflow steps** — do not nest pypa inside lgtm-ci composites.
Set `environment: pypi` on that job. `prepare-pypi-upload` downloads workflow
artifacts and stages its tooling from the runner's own download of the action
(no clone, #1451) — include artifact and GitHub hosts below. `pypa/gh-action-pypi-publish` pulls `ghcr.io/pypa/gh-action-pypi-publish`
— include `ghcr.io:443` and `pkg-containers.githubusercontent.com:443`.
Artifact downloads land on GitHub's results storage accounts. List them by
exact host, as below: anyone can create a storage account under
`blob.core.windows.net`, so a wildcard there would let a compromised step
send the OIDC token to an attacker's account (#1495). The hosts are the
`productionresultssa<N>` entries of `GET https://api.github.com/meta`
(`.domains.actions`): 0-19, 30-49 and 100-199 as of 2026-11-12, the same list
as `egress_github_results_storage_endpoints` in
`scripts/ci/lib/egress/presets.sh`. When GitHub adds a shard, a download
routed to it is blocked and the job fails; add the new host.
`.github/workflows/results-hosts-drift.yml` compares the list with `/meta`
daily and keeps one tracking issue open while they differ (#1498). Every host in
these lists must also resolve, or harden-runner reverts: see
[Allow-list DNS check](#allow-list-dns-check-1548).

```yaml
egress-policy: block
allowed-endpoints: >
  github.com:443
  api.github.com:443
  codeload.github.com:443
  objects.githubusercontent.com:443
  pipelines.actions.githubusercontent.com:443
  productionresultssa0.blob.core.windows.net:443
  productionresultssa1.blob.core.windows.net:443
  productionresultssa2.blob.core.windows.net:443
  productionresultssa3.blob.core.windows.net:443
  productionresultssa4.blob.core.windows.net:443
  productionresultssa5.blob.core.windows.net:443
  productionresultssa6.blob.core.windows.net:443
  productionresultssa7.blob.core.windows.net:443
  productionresultssa8.blob.core.windows.net:443
  productionresultssa9.blob.core.windows.net:443
  productionresultssa10.blob.core.windows.net:443
  productionresultssa11.blob.core.windows.net:443
  productionresultssa12.blob.core.windows.net:443
  productionresultssa13.blob.core.windows.net:443
  productionresultssa14.blob.core.windows.net:443
  productionresultssa15.blob.core.windows.net:443
  productionresultssa16.blob.core.windows.net:443
  productionresultssa17.blob.core.windows.net:443
  productionresultssa18.blob.core.windows.net:443
  productionresultssa19.blob.core.windows.net:443
  productionresultssa30.blob.core.windows.net:443
  productionresultssa31.blob.core.windows.net:443
  productionresultssa32.blob.core.windows.net:443
  productionresultssa33.blob.core.windows.net:443
  productionresultssa34.blob.core.windows.net:443
  productionresultssa35.blob.core.windows.net:443
  productionresultssa36.blob.core.windows.net:443
  productionresultssa37.blob.core.windows.net:443
  productionresultssa38.blob.core.windows.net:443
  productionresultssa39.blob.core.windows.net:443
  productionresultssa40.blob.core.windows.net:443
  productionresultssa41.blob.core.windows.net:443
  productionresultssa42.blob.core.windows.net:443
  productionresultssa43.blob.core.windows.net:443
  productionresultssa44.blob.core.windows.net:443
  productionresultssa45.blob.core.windows.net:443
  productionresultssa46.blob.core.windows.net:443
  productionresultssa47.blob.core.windows.net:443
  productionresultssa48.blob.core.windows.net:443
  productionresultssa49.blob.core.windows.net:443
  productionresultssa100.blob.core.windows.net:443
  productionresultssa101.blob.core.windows.net:443
  productionresultssa102.blob.core.windows.net:443
  productionresultssa103.blob.core.windows.net:443
  productionresultssa104.blob.core.windows.net:443
  productionresultssa105.blob.core.windows.net:443
  productionresultssa106.blob.core.windows.net:443
  productionresultssa107.blob.core.windows.net:443
  productionresultssa108.blob.core.windows.net:443
  productionresultssa109.blob.core.windows.net:443
  productionresultssa110.blob.core.windows.net:443
  productionresultssa111.blob.core.windows.net:443
  productionresultssa112.blob.core.windows.net:443
  productionresultssa113.blob.core.windows.net:443
  productionresultssa114.blob.core.windows.net:443
  productionresultssa115.blob.core.windows.net:443
  productionresultssa116.blob.core.windows.net:443
  productionresultssa117.blob.core.windows.net:443
  productionresultssa118.blob.core.windows.net:443
  productionresultssa119.blob.core.windows.net:443
  productionresultssa120.blob.core.windows.net:443
  productionresultssa121.blob.core.windows.net:443
  productionresultssa122.blob.core.windows.net:443
  productionresultssa123.blob.core.windows.net:443
  productionresultssa124.blob.core.windows.net:443
  productionresultssa125.blob.core.windows.net:443
  productionresultssa126.blob.core.windows.net:443
  productionresultssa127.blob.core.windows.net:443
  productionresultssa128.blob.core.windows.net:443
  productionresultssa129.blob.core.windows.net:443
  productionresultssa130.blob.core.windows.net:443
  productionresultssa131.blob.core.windows.net:443
  productionresultssa132.blob.core.windows.net:443
  productionresultssa133.blob.core.windows.net:443
  productionresultssa134.blob.core.windows.net:443
  productionresultssa135.blob.core.windows.net:443
  productionresultssa136.blob.core.windows.net:443
  productionresultssa137.blob.core.windows.net:443
  productionresultssa138.blob.core.windows.net:443
  productionresultssa139.blob.core.windows.net:443
  productionresultssa140.blob.core.windows.net:443
  productionresultssa141.blob.core.windows.net:443
  productionresultssa142.blob.core.windows.net:443
  productionresultssa143.blob.core.windows.net:443
  productionresultssa144.blob.core.windows.net:443
  productionresultssa145.blob.core.windows.net:443
  productionresultssa146.blob.core.windows.net:443
  productionresultssa147.blob.core.windows.net:443
  productionresultssa148.blob.core.windows.net:443
  productionresultssa149.blob.core.windows.net:443
  productionresultssa150.blob.core.windows.net:443
  productionresultssa151.blob.core.windows.net:443
  productionresultssa152.blob.core.windows.net:443
  productionresultssa153.blob.core.windows.net:443
  productionresultssa154.blob.core.windows.net:443
  productionresultssa155.blob.core.windows.net:443
  productionresultssa156.blob.core.windows.net:443
  productionresultssa157.blob.core.windows.net:443
  productionresultssa158.blob.core.windows.net:443
  productionresultssa159.blob.core.windows.net:443
  productionresultssa160.blob.core.windows.net:443
  productionresultssa161.blob.core.windows.net:443
  productionresultssa162.blob.core.windows.net:443
  productionresultssa163.blob.core.windows.net:443
  productionresultssa164.blob.core.windows.net:443
  productionresultssa165.blob.core.windows.net:443
  productionresultssa166.blob.core.windows.net:443
  productionresultssa167.blob.core.windows.net:443
  productionresultssa168.blob.core.windows.net:443
  productionresultssa169.blob.core.windows.net:443
  productionresultssa170.blob.core.windows.net:443
  productionresultssa171.blob.core.windows.net:443
  productionresultssa172.blob.core.windows.net:443
  productionresultssa173.blob.core.windows.net:443
  productionresultssa174.blob.core.windows.net:443
  productionresultssa175.blob.core.windows.net:443
  productionresultssa176.blob.core.windows.net:443
  productionresultssa177.blob.core.windows.net:443
  productionresultssa178.blob.core.windows.net:443
  productionresultssa179.blob.core.windows.net:443
  productionresultssa180.blob.core.windows.net:443
  productionresultssa181.blob.core.windows.net:443
  productionresultssa182.blob.core.windows.net:443
  productionresultssa183.blob.core.windows.net:443
  productionresultssa184.blob.core.windows.net:443
  productionresultssa185.blob.core.windows.net:443
  productionresultssa186.blob.core.windows.net:443
  productionresultssa187.blob.core.windows.net:443
  productionresultssa188.blob.core.windows.net:443
  productionresultssa189.blob.core.windows.net:443
  productionresultssa190.blob.core.windows.net:443
  productionresultssa191.blob.core.windows.net:443
  productionresultssa192.blob.core.windows.net:443
  productionresultssa193.blob.core.windows.net:443
  productionresultssa194.blob.core.windows.net:443
  productionresultssa195.blob.core.windows.net:443
  productionresultssa196.blob.core.windows.net:443
  productionresultssa197.blob.core.windows.net:443
  productionresultssa198.blob.core.windows.net:443
  productionresultssa199.blob.core.windows.net:443
  ghcr.io:443
  pkg-containers.githubusercontent.com:443
  pypi.org:443
  upload.pypi.org:443
  files.pythonhosted.org:443
  tmaproduction.blob.core.windows.net:443
  releases.astral.sh:443
  release-assets.githubusercontent.com:443
  raw.githubusercontent.com:443
  test.pypi.org:443
  fulcio.sigstore.dev:443
  rekor.sigstore.dev:443
  tuf-repo-cdn.sigstore.dev:443
  oauth2.sigstore.dev:443
```

See [python-release-publish.md](python-release-publish.md) for trusted
publishing requirements.

### npm publish (OIDC trusted publishing)

Prefer the preset (canonical list in `scripts/ci/lib/egress/presets.sh`):

```yaml
egress-policy: block
egress-preset: npm-publish
```

Includes `registry.npmjs.org:443`, Sigstore hosts, and
`oauth2.sigstore.dev:443` for OIDC trusted publishing. Use Node 24 via
`setup-node`; never `npm install -g npm`. See
[workflows/publishing.md](workflows/publishing.md#reusable-publish-npm-setyml).

#### npm package set contract

`reusable-publish-npm-set.yml` publishes a set of packages with a fixed step
order that callers must not reorder around (asserted by
`tests/bats/integration/test_reusable_publish_npm_set.bats`):

1. `verify-artifacts` — required for live publishes, optional for dry-runs
   (`checksums-file` set): for every package, the files `npm pack --dry-run`
   reports (plus `files-to-verify`) get sha256 plus `gh attestation verify`
   against `signer-repo`/`signer-workflow`, before the real `npm pack`. A
   packed file the manifest does not list, and any tampered, missing, or
   unattested artifact, fails the job with nothing published.
2. `publish-set` — the only writer. Ordered (`order`, meta package last),
   idempotent on re-runs (`npm view` pre-check skip, `EPUBLISHCONFLICT`
   conflict-as-success, read-before-write dist-tag reconcile), bounded
   exponential backoff on transient Sigstore/5xx/429 errors only, auth
   failures never retried. Outputs `published` (JSON array of
   `{name, version, status: published|skipped|dry-run, integrity}`) and
   `dist-tag-drift`; dist-tag drift (an OIDC-scoped token cannot write
   `npm dist-tag`, npm/cli#8547) is deferred: remaining packages publish first,
   then the job fails.
3. `verify-published` — read-only and last. First a propagation wait
   over the whole set on one shared clock: every package is polled together
   with exponential backoff (`propagation-attempts` × up to
   `propagation-delay` seconds, default 30 × 30 s, about fifteen minutes) until
   it is visible, carries `dist.integrity` (and `dist.attestations` when
   `provenance` is on), and
   `dist-tags.<dist-tag>` points at the published version; the log records
   when each package appeared. Only then `npm audit signatures` on a scratch
   install of the meta package (its optional dependencies are the platform
   packages, which lag the registry by minutes) and the optional
   `smoke-command`. Callers can opt out with `post-publish-verify: false`
   (default `true`); not recommended for live releases.

The publish job is bound to the optional `environment` input (string,
default empty = no environment): a `uses:` caller cannot set the key on its
own job, so this is where an approval gate and the OIDC environment claim
live. `publish-set` restores `+x` on every regular file under each
package's `bin/` and on every package.json `bin` target before `npm pack`:
workflow artifacts (`artifact-name`) land every file as 0644, and npm records
on-disk modes into the tarball.

npm trusted publishing validates the entry workflow file, so consumers must
pass their top-level publish workflow via `entry-workflows` (a live publish
fails before publishing when it is empty; a dry-run only warns) and keep
their trusted-publisher registration pointed at that same file. The live
preconditions (hosted runner, `checksums-file`, `signer-repo`,
`signer-workflow`, and `access: public` while `provenance` or
`post-publish-verify` is on) are asserted by
`scripts/ci/actions/npm/assert-live-publish-inputs.sh` before any download
or pack. The access rule exists because npm issues automatic provenance only
for public packages from public repositories and the post-publish step reads
the registry unauthenticated (trusted publishing authenticates publish
commands only): a restricted package would publish irreversibly and then
always fail verification.

### Release recovery contract

`reusable-release-recover.yml` resumes a partially published release against
the original immutable tag and the original attested artifacts (#966). The
stages are fixed:

1. `resolve` — refuses prerelease tags; reads the source run from the API
   and refuses it unless it belongs to this repository, is a run of
   `source-workflow` (the publish workflow), and built the tag's commit;
   verifies the downloaded artifacts against their checksums manifest and
   provenance attestations; probes every configured channel (PyPI, npm,
   GitHub Release, Docker, Homebrew) and emits the missing set plus the
   unresumable set. The GitHub Release is complete only when every manifest
   asset is published with the same digest (a different digest is tier
   three); the Homebrew formula's `version` string must equal the release
   version exactly. `dry-run: true` (the default) stops here; nothing has
   been written.
   The release artifacts are also compared with any asset already published
   under the tag: a different digest is tier three, refused here.
2. `resume-*` — one job per channel, gated on membership in the missing set.
   npm resumes through the same scripts and guards as
   `reusable-publish-npm-set.yml` (#965): the entry-workflow guard
   (`npm-entry-workflows`, fail-closed), the live preconditions (hosted
   runner, manifest, signer inputs, `npm-access: public`), `verify-artifacts`
   over every file npm would pack, the idempotent `publish-set` loop, and
   `verify-published`. The GitHub Release resumes through
   `create-github-release.sh` with `IMMUTABLE_ASSETS: true` (already-published
   assets are skipped, never overwritten); the Homebrew dispatch is re-sent
   only when the tap lacks the version. Complete channels are skipped, not
   re-run; PyPI is never resumed (a version is burned on first upload — its
   missing state is tier three).
3. `record` — `if: always()`: posts the outcome table to the release-failure
   issue the notifier (#964) opened, closing it only when the run was live,
   the resolve stage succeeded, every detected-missing channel has a
   successful resume, and nothing unresumable (PyPI, Docker) is missing; a
   dry run leaves it open.

The recovery runs the default-branch workflow code: the consumer dispatches
its entry workflow from the default branch, and every tooling checkout in
the reusable pins the required `tooling-ref` (the caller's `uses:` SHA),
never `inputs.tag` and never `github.workflow_sha` (which names the caller's
commit inside a called workflow); the wiring test asserts it. Release tags
must be protected by a ruleset (runbook, "Prerequisites"). All jobs run on
`runner-image` (GitHub-hosted) under the runner contract; in block mode
`allowed-endpoints` must be complete on its own (harden-runner installs it
at job start; there is no preset fallback). The cross-repository Homebrew
re-dispatch uses the `homebrew-dispatch-token` secret.

Release-artifact retention defaults to the 90-day recovery window
(`reusable-build-python-dist.yml` `artifact-retention-days`,
`reusable-build-rust-binaries.yml` `retention-days`); consumers with local
build workflows must match it. Runbook:
[release-recovery.md](release-recovery.md).

### GitHub Release (artifact upload)

```yaml
egress-policy: block
allowed-endpoints: >
  github.com:443
  api.github.com:443
  uploads.github.com:443
  codeload.github.com:443
  release-assets.githubusercontent.com:443
  objects.githubusercontent.com:443
```

### SBOM + attestation

```yaml
egress-policy: block
egress-preset: sbom
```

Covers GitHub, Anchore (Syft/Grype), Sigstore attestation/cosign hosts
(`fulcio.sigstore.dev`, `rekor.sigstore.dev`, `oauth2.sigstore.dev`), and
`uploads.github.com` for release-asset upload. Canonical list:
`scripts/ci/lib/egress/presets.sh` (preset name `sbom`). With
`allowed-endpoints-mode: replace`, a non-empty `allowed-endpoints` input
overrides the preset — callers that pass a custom allowlist must include the
full baseline (see #512).

#### Permissions by mode (`reusable-sbom.yml`)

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
[Permissions by mode](#permissions-by-mode)._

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

The uploader accepts a flat ZIP of signed release-assets pairs only (#1750).
`expected-files` can narrow the producer's list. It cannot authorize other
names. The uploader checks each staged pair with cosign against the pinned
`reusable-sbom.yml` identity, GitHub OIDC issuer, caller repository, resolved
tag commit and signing run. The release must already exist. Optional
`expected-digests` bind the same bytes to an earlier check. All checks finish
before the first write. Different bytes require `replace-existing-assets: true`
and publication is not atomic. The default `sbom-upload` preset includes
Sigstore trust metadata. For recovery only a caller-side relay needs
`actions: read`. See [upload inputs](reusable-workflows.md#what-the-uploader-accepts-1750)
and the [attach-only example](reusable-workflows.md#attach-signed-sboms-to-an-existing-release).

## Supplier tool pins and digests

Every tool that a script under `scripts/ci` installs (osv-scanner, syft,
cargo-nextest, cargo-llvm-cov, cross, cargo-xwin, cargo-binstall, bats-core and
its helper libraries, kcov, the Claude Code / Codex / Cursor review CLIs,
lintro) is
pinned in exactly one place, `scripts/ci/versions.env`, and every direct
download or clone is verified against a value committed next to that pin
(#1096). Block-mode egress constrains where bytes come from; the committed
digest decides what they are.

<!-- markdownlint-disable MD013 MD060 -- wide pin reference table -->

| Tool                                                                                | Pin                            | Content check at install time                                                       |
| ----------------------------------------------------------------------------------- | ------------------------------ | ----------------------------------------------------------------------------------- |
| osv-scanner, syft, cargo-nextest, cargo-llvm-cov, cross, cargo-xwin, cargo-binstall | `DEFAULT_<TOOL>_VERSION`       | release asset sha256 equals `DEFAULT_<TOOL>_SHA256_<PLATFORM>`                      |
| bats-core, bats-support, bats-assert, bats-file, kcov                               | `DEFAULT_<TOOL>_VERSION`       | clone `HEAD` equals `DEFAULT_<TOOL>_COMMIT`                                         |
| Claude Code, Codex                                                                  | `DEFAULT_<TOOL>_VERSION`       | `npm ci` from `scripts/ci/ai-review-cli/<cli>/package-lock.json` (integrity-pinned) |
| Cursor agent                                                                        | `DEFAULT_CURSOR_AGENT_VERSION` | tarball sha256 equals `DEFAULT_CURSOR_AGENT_SHA256_<ARCH>`                          |
| lintro                                                                              | `DEFAULT_LINTRO_VERSION`       | PyPI version pin; registry-side hashes (allowlisted, see below)                     |

<!-- markdownlint-enable MD013 MD060 -->

Verification is implemented once, in `scripts/ci/lib/supply_chain.sh`, and
fails closed:

- A digest or commit **mismatch** always fails the job. It is never retried
  and never downgraded.
- A **missing** committed digest, a missing `sha256sum`/`shasum`, or a
  version override that was not paired with the matching
  `<TOOL>_SHA256_<PLATFORM>` / `<TOOL>_COMMIT` value is also an error, unless
  the caller sets `LGTM_CI_ALLOW_UNVERIFIED=1`. With that escape set the gap
  is reported as a `::warning` and the install continues unverified.
  lgtm-ci's own workflows never set it; it exists for callers that
  deliberately pin a version lgtm-ci has no digest for and accept the risk.
- A cached build is not re-cloned or re-checked against the pin: the kcov
  build cache in `reusable-test-shell` (#886) keys on `DEFAULT_KCOV_COMMIT`
  (or the `KCOV_COMMIT` override), the patch digest and the build recipe
  digest, so a pin change misses the cache and the next build checks the
  clone again. A restore checks only for staleness and breakage, not
  tampering. The cache steps save only on a push to the default branch
  (compared case-sensitively by `default-branch-push.sh`, #1659); that does
  not stop other code in a default-branch job holding the Actions runtime
  token, such as a compromised dependency, from writing a cache entry, a
  residual threat this does not resolve.
- Version overrides therefore need the matching digest: `bats-version` on
  `reusable-test-shell` takes it through the companion `bats-commit` input;
  `osv-version` on `reusable-vuln-suppression-check` through a caller
  `install-script` that exports `OSV_SCANNER_SHA256_<PLATFORM>`;
  `CARGO_NEXTEST_VERSION` / `CARGO_LLVM_COV_VERSION` through a caller
  `setup-script` that exports `CARGO_<TOOL>_SHA256_<TARGET>`. Caller `env:`
  does not cross the `workflow_call` boundary, so those are the only routes.
- Hosts with no committed archive digest (cargo-nextest, cargo-llvm-cov,
  cross and cargo-xwin outside the targets listed in `versions.env`) fall back to
  `cargo install --locked`, where crates.io is the trust root: registry-side
  checksums and the crate's own lockfile. Each such line carries an
  `# unverified-fallback: <reason>` marker so the contract test can see it;
  it is not an escape-hatch path.
- A binary already on `PATH` at the pinned version is reused without a digest
  check. The setup-rust action restores `~/.cargo/bin` from the Actions
  cache, which is scoped to the consumer repository and ref, so that shortcut
  trusts the consumer's own prior job rather than a fresh download. Accepted.

Upstream signatures are checked when a pin is created or refreshed, not on
every run: `scripts/ci/maintenance/refresh-tool-digests.sh --check` downloads
every pinned asset, verifies osv-scanner's SLSA provenance with
`slsa-verifier` and syft's checksum manifest with `cosign`, cross-checks the
nextest and cargo-xwin `.sha256` files, resolves every clone tag to its commit, and compares
all of it with `versions.env` (`--write` rewrites the values). Both verifiers
are hard prerequisites of that script; the same `LGTM_CI_ALLOW_UNVERIFIED=1`
escape downgrades a missing verifier, never a failed verification. The old
install-time `cosign` and `git verify-tag` paths that logged a warning and
continued are gone.

Renovate reads `versions.env` through one regex manager. A version line bumps
the version; each digest line is its own dependency on the
`github-release-attachments` (asset sha256) or `github-tags` (tag commit)
datasource, carrying the release tag as a trailing comment so Renovate can map
the asset into the next release. The version line and its digest lines share a
branch, so one PR carries both. A digest-only update means an upstream asset
or tag was replaced in place; `renovate.json` never automerges those.
`tests/bats/unit/renovate/test_tool_pins.bats` proves every line is
regex-visible, every digest-line tag matches its version, the npm lockfiles
equal `versions.env`, and every YAML copy that cannot read a file (`uv`, `bun`,
`grype`) equals its annotated source.

`tests/bats/unit/renovate/test_installer_verification.bats` enumerates every
installer-shaped command line under `scripts/ci` (`git clone`,
`cargo install`/`binstall`, `npm install`/`ci`, `bun add`, `pip install`,
`uv tool install`, `go install`, `pipx`/`gem install`, `download_with_retries`,
`curl -o`/`-O`, `wget`; image pulls are pinned by their `@sha256` reference and
`npx`/`bunx` only run consumer-installed packages). Each line must be followed
within a few lines by a `supply_chain_verify_sha256` /
`supply_chain_verify_commit` / `sha256sum -c` call that is not a comment, or
carry an explicit `# unverified-fallback: <reason>` or `# verified-by: <reason>`
marker, or live in a file listed in
`scripts/ci/maintenance/unverified-installers.allowlist` with a reason. The test
pins the exact set of paths the allowlist may contain, so the list can only
shrink; a new installer fails the test by default, and the test proves that with
planted fixtures.

Catalog note (#1079): until the catalog lands, treat every reusable listed in
the table above as "installs `<tool> <version>`, digest-verified". Rows for
tools delegated to a SHA-pinned action (`uv`, `bun`, `grype`) should read
"version-pinned, verified inside the action", and anything in the allowlist
should read "version-pinned, not digest-verified" rather than imply parity
with the SHA-pinned `uses:` lines.

## Action pinning policy

Org repos must pin GitHub Actions to **commit SHAs only** and add a trailing
Renovate version comment on the same line. Tag refs (for example `@v4`) fail
`reusable-validate-action-pinning.yml` unless the action is listed in the narrow
`allow-tag-exceptions` input.

| Pin                                                       | Result                     |
| --------------------------------------------------------- | -------------------------- |
| `uses: org/action@sha`                                    | Fail — missing `# vX.Y.Z`  |
| `uses: org/action@v1.2.3`                                 | Fail — tag pin             |
| `uses: org/action@sha # v1.2.3`                           | Pass                       |
| `tooling-ref: 'sha'`                                      | Fail — missing `# vX.Y.Z`  |
| `tooling-ref: 'sha' # v0.18.4`                            | Pass                       |
| `ref: 'sha'` under `repository: lgtm-hq/lgtm-ci` checkout | Same rule as `tooling-ref` |

Use the **release commit SHA** for `tooling-ref` and lgtm-ci checkout `ref` pins, not the
annotated tag object SHA. For example, `v0.18.4` resolves to release commit
`d3736367191ddaf56c41804d2dd5174732ed2d2b`, not tag object `95e202ae…`.

Canonical examples:

```yaml
uses: actions/checkout@a5ac7e51b41094c92402da3b24376905380afc29 # v4
tooling-ref: "5d9a24564b57557c47b030562d49eb300c2c9894" # v0.124.0
```

Template expressions (for example `${{ inputs.tooling-ref }}`) are ignored.
Bare SHA pins without version comments are invisible to Renovate and are blocked
by design.

### Tag verification (`verify-tags`)

`verify-tags` defaults to **true**: each `sha # vX.Y.Z` pin is checked by
resolving the commented tag through the GitHub API and comparing it to the
pinned SHA. A comment that resolves to a different SHA (a lying pin) fails
validation; a tag that cannot be resolved is reported as a warning, not a hard
failure. This requires a `GH_TOKEN` for API access — the action falls back
through the explicit `gh-token` input, a caller-set `GH_TOKEN` env var, then the
workflow token.

Offline/air-gapped runners, or environments where the GitHub API is
unreachable, opt out with `verify-tags: false`.

### Composite actions calling sibling lgtm-ci actions

Composite `action.yml` files must not call sibling lgtm-ci actions with a remote
template ref:

```yaml
uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@${{ inputs.tooling-ref }}
```

GitHub validates nested composite `uses:` values before composite inputs are
available, so this pattern fails during workflow template validation. Workflows
and reusable workflows may still pass `${{ inputs.tooling-ref }}` to checkout
`ref:` values or reusable workflow inputs; this restriction is only for
composite action `uses:` fields.

A workspace-relative path is equally wrong:

```yaml
uses: ./.github/actions/setup-python
```

GitHub resolves `./` against `github.workspace`, which is the **caller's**
checkout. The reference only works when the caller happens to have lgtm-ci
checked out at the workspace root (lgtm-ci's own CI); from any other
repository it fails with
`Can't find 'action.yml' … under <workspace>/.github/actions/setup-python`
(#1075).

The GitHub.com **self-repository reference** `$/<path>` (resolves to the
repository and SHA of the file that contains it) is **not** used either, and
`tests/bats/contract/test_composite_references.bats` fails if any
`.github/actions/**/action.yml` contains `$/` (#1469). lgtm-ci must run on
GitHub Enterprise Server and on self-hosted runners older than 2.336.0, and
neither supports `$/` (see the
[self-repository references announcement](https://github.com/orgs/community/discussions/26245)).

Composite actions therefore pin the third-party actions their sibling would
have run and call the sibling's script through their own
`GITHUB_ACTION_PATH`, so `uses: lgtm-hq/lgtm-ci/.github/actions/<name>@<sha>`
works from a consumer workflow that checks out only its own source, on every
platform:

- `run-pytest` carries `setup-python`'s steps at its defaults (#1469):
  `astral-sh/setup-uv` with the same uv pin (asserted equal by
  `tests/bats/unit/renovate/test_tool_pins.bats`), the same `actions/cache`
  paths and key, and `scripts/ci/actions/setup-python.sh` for the uv, Python
  and `uv sync --frozen` steps. It writes nothing into the caller's workspace
  beyond what `setup-python` did.
- The Node runners `run-vitest`, `run-playwright`, and `run-lighthouse` pin
  `actions/setup-node`, `oven-sh/setup-bun`, and `pnpm/action-setup` directly
  and gate the last two on `package-manager` (#1077).

`validate-action-pinning` still exempts a plain `$/<path>` ref (a value
carrying `@ref` or a `..` segment is checked like any other ref) because such a
ref is pinned by construction; the contract test above is what keeps `$/` out
of lgtm-ci's own actions.

A composite action that needs a whole sibling action stages its own
repository's tooling into the workspace and calls the sibling by that local
path. The runner has already downloaded the action's whole repository for the
`uses:` pin, so `scripts/ci/actions/stage-action-tooling.sh` copies
`.github/actions`, `scripts` and (when the repository has it) `schemas` from
there into `.lgtm-ci-tooling` and exports `SCRIPTS_DIR`. `prepare-pypi-upload`
does this: it names no owner or repository, clones nothing, a fork or mirror
serves its own copy, and it carries no `$/` ref, so it runs on GitHub
Enterprise Server and on self-hosted runners older than 2.336.0 (#1451).
`pytest-results` stages the same way and runs the staged scripts directly,
with no sibling action; the staged `schemas/results.v1.json` is what its
results.v1 document is validated against (#1834).
`scripts/ci/quality/validate-results-schema-sparse-checkout.sh` fails when an
action that reaches `lib/testing/results.sh` stages its tooling and the
staging script does not copy `schemas`. `prepare-pypi-upload`'s
`tooling-ref` input is deprecated and ignored:

```yaml
- name: Stage tooling from the action's own repository
  shell: bash
  env:
    TOOLING_REF: ${{ inputs.tooling-ref }}
  run: bash "${GITHUB_ACTION_PATH}/../../../scripts/ci/actions/stage-action-tooling.sh"

- name: Setup Python
  uses: ./.lgtm-ci-tooling/.github/actions/setup-python
```

The staging step has to be invoked through `GITHUB_ACTION_PATH`, because the
staged copy does not exist yet. It derives the repository root from that path
alone, never from `git rev-parse`, which on a self-hosted runner can report an
unrelated repository that encloses the runner's `_actions` directory. An
existing `.lgtm-ci-tooling` is replaced as a whole (with a warning when the
action did not stage it), so the staged tree never mixes two commits; a
checkout the action itself was loaded from at that path is used in place. A
composite that checks tooling out into `.lgtm-ci-tooling` instead may likewise
call sibling actions by that local path, after the checkout.

`tests/bats/integration/test_composite_action_refs.bats` guards this contract
and fails if any `.github/actions/**/action.yml` uses
`lgtm-hq/lgtm-ci/...@${{ ... }}`;
`tests/bats/contract/test_composite_references.bats` additionally forbids
`uses: ./.github/actions/...` and requires every nested `uses:` in a composite
to be a SHA-pinned remote, `docker://`, or `./.lgtm-ci-tooling/` ref, the
last only after a staging step or a tooling checkout in the same action; it
rejects `$/` (#1469).
The external fixture `TurboCoder13/lgtm-ci-consumer-fixture`
(`actions-direct.yml`) exercises the direct path at a pinned lgtm-ci SHA with
no lgtm-ci checkout. Hardened caller jobs that run composites with
tooling checkout need egress for `codeload.github.com`, `astral.sh`, and
`releases.astral.sh`; see the PyPI egress examples above.

## Dependency review

`reusable-dependency-review.yml` runs on `pull_request` and `merge_group`
events. Do not invoke it from plain `push` workflows unless you accept the job
being skipped.

### Licensing: "Unknown License" on lgtm-ci composite actions

Consumers pinning `lgtm-hq/lgtm-ci/.github/actions/*@<sha>` may see
**License: Null / Unknown** for those rows in GitHub Dependency Review and
OpenSSF Scorecard's license check, even though this repository is **MIT**
(`LICENSE` at the repo root). This is a known GitHub platform limitation, not
a missing license:

- The `action.yml` metadata schema (`name`, `author`, `description`, `inputs`,
  `outputs`, `runs`, `branding`) has **no license/SPDX field**. There is
  nothing for a composite action to declare that GitHub's dependency graph
  will read.
- GitHub's `actions` ecosystem in the dependency graph does not currently
  inherit the referencing repository's `LICENSE` for cross-repo composite
  action paths (`owner/repo/path@ref`), so `dependency-review-action` and
  Scorecard report the license as unknown regardless of the upstream repo's
  actual license.

Every `action.yml` under `.github/actions/` carries an
`SPDX-License-Identifier: MIT` header comment for humans and license-scanning
tools that read files directly; it does not change what GitHub's dependency
graph reports, since the field isn't part of the schema GitHub parses.

**Consumer workaround:** pass `allow-dependencies-licenses` through
`reusable-dependency-review.yml` with the PURLs of the lgtm-ci composites you
consume, pinned to the tag/SHA you use. The dependency-review-action matches
`allow-dependencies-licenses` entries on namespace/name only (version is
ignored), so a single PURL per action covers every ref you pin to it. Slashes
in the composite subpath are percent-encoded (`%2F`):

<!-- markdownlint-disable MD013 -- long PURL examples -->

```yaml
jobs:
  dependency-review:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-dependency-review.yml@<sha> # vX.Y.Z
    permissions:
      contents: read
      pull-requests: read
    with:
      allow-dependencies-licenses: >-
        pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fharden-runner,
        pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fcheckout-and-harden,
        pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsecure-checkout,
        pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsetup-rust,
        pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fcreate-github-release
```

<!-- markdownlint-enable MD013 -->

Canonical PURLs for common composites (swap the trailing action name for any
other directory under `.github/actions/`):

<!-- markdownlint-disable MD013 -- wide PURL reference table -->

| Composite               | PURL (namespace/name)                                                           |
| ----------------------- | ------------------------------------------------------------------------------- |
| `harden-runner`         | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fharden-runner`         |
| `checkout-and-harden`   | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fcheckout-and-harden`   |
| `secure-checkout`       | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsecure-checkout`       |
| `setup-rust`            | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsetup-rust`            |
| `setup-python`          | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsetup-python`          |
| `setup-node`            | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fsetup-node`            |
| `create-github-release` | `pkg:githubactions/lgtm-hq/lgtm-ci%2F.github%2Factions%2Fcreate-github-release` |

<!-- markdownlint-enable MD013 -->

For OpenSSF Scorecard, there is no equivalent per-dependency allowlist for the
license check today; document the expected "Unknown" result for lgtm-ci
composite rows rather than treating it as a regression. Re-check this section
if GitHub ships license enrichment for the `actions` ecosystem or adds a
`license` field to the action metadata schema — at that point the
`allow-dependencies-licenses` workaround and this note can be retired.

## Lintro version and source

`reusable-quality-lint.yml`, the `run-quality` action, `reusable-security-audit.yml`
and `reusable-ai-review.yml` expose `lintro-version` and `lintro-source`. The
install or pull step records both in the job summary and outputs before the
check starts. A later failure or timeout leaves them intact. Skipped or
rejected requests and failed pulls leave both outputs empty. PR comments
omit this information.

Quality and security default to the `ghcr.io/lgtm-hq/py-lintro` digest pinned
in `lintro-image`. An explicit identical pin also reports `workflow default`.
A different image reports `caller override`. Blank image references fail
before the pull. The summary includes the validated digest. If the image
reference or release cannot be verified, `lintro-version` is `unknown` and
the step warns without changing the check result.

AI review reports the installed PyPI release. An empty `lintro-version` input
uses `DEFAULT_LINTRO_VERSION` and reports `workflow default`. A supplied
version reports `caller override` and the summary includes the default.
An older supported release triggers a notice.

## Security audit (osv-scanner)

`reusable-security-audit.yml` centralizes the lintro Docker + osv-scanner audit
pattern used by Rust monorepos. The audit job runs
`scripts/ci/security/run-lintro-audit.sh` (override with `audit-script`), uploads
a PR comment artifact on `pull_request`, and uses `continue-on-error` plus an
explicit fail step so comment generation still runs when vulnerabilities are
found.

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                     | Default                                                    | Notes                                     |
| ------------------------- | ---------------------------------------------------------- | ----------------------------------------- |
| `lintro-image`            | pinned `ghcr.io/lgtm-hq/py-lintro` digest                  | Same contract as `reusable-quality-lint`  |
| `audit-script`            | `.lgtm-ci-tooling/scripts/ci/security/run-lintro-audit.sh` | Repo-local override supported             |
| `upload-comment-artifact` | `true`                                                     | Set `false` for push/schedule check-only  |
| `comment-marker`          | `security-audit-report`                                    | Input on publish reusable                 |
| `egress-preset`           | `quality`                                                  | Includes `api.osv.dev` and `api.deps.dev` |

<!-- markdownlint-enable MD013 MD060 -->

Caller `on:` triggers are consumer-owned. Add `merge_group:` alongside
`pull_request:` when using merge queue — the audit job runs on both; PR comments
upload/post only on `pull_request`. Scheduled or push callers should set
`upload-comment-artifact: false` and omit the publish reusable caller job.

Grant `packages: read` on the audit job (Docker pull from ghcr.io). Call
`reusable-publish-security-audit-comment.yml` from the caller when PR comments
are required; that publish reusable declares `pull-requests: write`. The audit
reusable itself requires only `contents: read` and `packages: read`.

The audit exposes `exit-code`, `has-vulns`, `audit-failed`, `status`,
`lintro-version` and `lintro-source`. A custom `audit-script` must emit the
last two outputs itself to provide [Lintro provenance](#lintro-version-and-source).

Suppression status in the comment comes from the per-tool `metadata.suppressions`
list lintro attaches after its probe scan (py-lintro >= 0.94; the pre-0.95.0
`ai_metadata` alias is still read with a deprecation warning and will be removed,
see #825). lintro omits the key when the probe did not run. If the key is missing
while `.osv-scanner.toml` declares entries with a plain-date `ignoreUntil` (not a
datetime) and the scan itself succeeded, the formatter exits non-zero instead of
listing static TOML entries as status: `run-lintro-audit.sh` then replaces the
whole comment body with its formatter-failure placeholder (no vulnerability
table), reports "FORMAT FAILED" / `status=failed`, and the audit job exits 1 until
probe metadata appears (there is no opt-out input; the stderr diagnostic in the
job log names the entries and next steps). When the scan failed, the
scanner-error section is kept and the status line is marked unavailable.
Malformed probe entries also fail the formatter.

Entries without a plain-date `ignoreUntil` (none, or a date-time) are not
classified by the probe. The comment lists them with their expiry decided by
the suppression check's own rules: `scripts/ci/lib/suppression_rules.py`, the
module `classify-suppressions.py` is built on, is called in-process on the same
file at one instant (`CHECK_NOW` when set, else the clock read once), so
`effectiveUntil`, duplicate IDs and dates or date-times without an offset are
read exactly as that check reads them. An expired entry is shown as expired, an
entry that check does not understand is labelled so, and any other says only
that its staleness is unknown, because only the probe can tell active from
stale. An ID listed both with a plain date and without one gets a note saying
the probe's status covers only its plain-date copy, and whether the suppression
check expired the ID.

If that expiry cannot be decided (the module cannot be loaded, the file cannot
be read or is malformed, `CHECK_NOW` is not one instant, or the rules fail,
whatever they raise), the comment keeps everything else it renders and lists
those entries under a one-line notice. The notice names one fixed cause for
each of those four, and each row shows the entry's `effectiveUntil` if that is
a date, else its `ignoreUntil`, in ISO form (`?` if neither is). When the file
is malformed TOML, the formatter has no entries to list, so the notice says
so and stands alone below what the section shows without the file. The detail
goes to the formatter's stderr, which the audit shows only when the formatter
itself fails; the formatter's exit status is
what it would be without these entries. It is never a new reason for the audit
to fail or lose its comment.

Entries with a plain-date `ignoreUntil` follow lintro's probe, not the
suppression check, and the two can differ at the boundary: for an entry that
expires today, lintro 0.184.2 reports `active` while the suppression check
treats the date as expired from midnight.

## Vulnerability suppression check (osv-scanner)

`reusable-vuln-suppression-check.yml` installs `osv-scanner` directly and
runs `scripts/ci/security/check-vuln-suppressions.sh`. Only schedules and
`push` or `workflow_dispatch` runs on the exact default branch can open a
cleanup PR. Schedules need no repository payload. Pushes and dispatches
require a nonempty default branch and a case-sensitive match against
`refs/heads/<default_branch>` before any cleanup credential check.

PR-only callers (`pull_request` and `pull_request_target`), merge queues,
feature-branch dispatches, tags and all other ineligible runs only report.
The bundled script warns and lists up to 50 stale IDs in the summary, leaves
the file untouched and makes no `gh` calls. Stale entries alone pass in
report mode. Expired entries always fail the check and stay in the file
for manual review, even alongside stale entries.

Cleanup runs share the repository concurrency group. Both PR events group
by PR number (run ID if absent), and other reports group by run ID. Actions
compares refs case-insensitively, so a case-only variant shares the cleanup
queue but cannot write. A nonempty `concurrency-scope` replaces the group
suffix on any event without changing cleanup eligibility. Running jobs are
never cancelled by this group. Keep cleanup runs together to avoid duplicate PRs.

The probe ignores the caller's config. It runs with `ScanGoModVersion = true`,
so on osv-scanner 2.4.0 and later Go toolchain advisories from the `go`
directive in `go.mod` stay visible and their suppressions are not removed as
stale. Older releases reject that key as unknown; on that error the probe runs
again with an empty config, which already scans the `go` directive there.

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                    | Default                                                           | Notes                                                 |
| ------------------------ | ----------------------------------------------------------------- | ----------------------------------------------------- |
| `osv-version`            | empty                                                             | Empty uses install-osv-scanner.sh pin                 |
| `config-path`            | `.osv-scanner.toml`                                               | Suppression TOML relative to repo root                |
| `check-script`           | `.lgtm-ci-tooling/scripts/ci/security/check-vuln-suppressions.sh` | Repo-local override supported                         |
| `cleanup-pr-labels`      | `security,dependencies,automation`                                | Labels on auto-created cleanup PR                     |
| `egress-preset`          | `osv-scanner`                                                     | `github-tooling` + release assets + OSV APIs          |
| `allowed-endpoints-mode` | `append`                                                          | Merge preset with caller-specific endpoints           |
| `workflow-file`          | empty                                                             | Caller workflow filename for auto-PR footer           |
| `runner-image`           | `ubuntu-26.04`                                                    | Linux runners only (`install-osv-scanner.sh`)         |
| `concurrency-scope`      | empty                                                             | Override the automatic group suffix                   |
| `cleanup-app-token`      | `false`                                                           | `true`: open the cleanup PR with an App token (below) |

<!-- markdownlint-enable MD013 MD060 -->

The cleanup commit is created through the GitHub API
(`scripts/ci/git/create-signed-commit.sh`, reset mode on the default branch
head), so GitHub signs it and the PR can merge where `required_signatures` is
enforced; nothing is committed or pushed with the git CLI. The run stops before
any write if the suppression file on the default branch differs from the
checked-out copy. The PR is opened without labels and `cleanup-pr-labels` are
added afterwards one at a time; a label missing in the repository only logs a
warning. An empty `cleanup-pr-labels` opts out of labelling. If the PR cannot
be created, the new
`chore/remove-stale-vulns-<timestamp>-<run_id>-<attempt>-<random>` branch is deleted
(or, when deletion fails or it cannot be verified that no PR exists, left in
place with its compare URL in the job summary) and the job fails.

The caller chooses triggers and must still grant `contents: write` and
`pull-requests: write` on the caller job, including for reports, until the
write job is separated (#1696). Use a Linux `runner-image` for the installer.

Reports skip cleanup credential validation and App minting, even with
`cleanup-app-token: true` and no secrets on a fork PR. The checkout uses
`github.token` with `persist-credentials: false`. The workflow passes
`CLEANUP_MODE=report` and an empty `GH_TOKEN` to the check step. Custom
`check-script` implementations must honour that mode. The job token is
still available to actions in the job.

Cleanup runs pass `CLEANUP_MODE=pull-request` to the check step. The
`cleanup-app-token` input chooses the cleanup credential (#1687, #1691).

- `cleanup-app-token: false` (fallback mode): `GH_TOKEN`, used exactly as
  before; the `RELEASE_APP_*` secrets are ignored even when present or
  incomplete, so `secrets: inherit` callers change nothing. Without
  `GH_TOKEN` the job fails before any write. A PR made with `GITHUB_TOKEN`
  starts no workflows, so its checks wait for approval, and the repository
  needs "Allow GitHub Actions to create and approve pull requests".
- `cleanup-app-token: true` (App mode): `RELEASE_APP_CLIENT_ID` or
  `RELEASE_APP_ID` (the client ID wins when both are set) with
  `RELEASE_APP_PRIVATE_KEY`, all required; `GH_TOKEN` is never used. The
  cleanup job mints an installation token in the job itself, scoped to the
  calling repository (the action's default when neither `owner` nor
  `repositories` is given) with `permission-contents: write` and
  `permission-pull-requests: write` only, and uses it for the checkout, the
  cleanup commit, the branch and the PR. Checks on that PR start without
  approval. An incomplete credential fails the job in "Check cleanup token
  credential", before any write, whether or not `GH_TOKEN` is passed; if
  minting gives no token, the consumers get a placeholder that cannot
  authenticate.

Trust in App mode. The App token starts workflows with its pushes and pull
requests, is bounded only by the two permissions requested at mint and the
App's installation (not by the job's `permissions:`), keeps any ruleset bypass
the App has, and can approve pull requests if the App may. It reaches the
repository checkout (`persist-credentials: false`) and the "Check suppression
staleness" step, which runs the `check-script` input with the token in
`GH_TOKEN`; the `install-script` input runs earlier on the same runner. Neither
`persist-credentials: false` nor the job's `permissions:` sandbox a script
handed the token, so the check script, the install script and the checked-out
ref must be trusted. Use an App that is not a ruleset bypass actor, enable the
input only for trusted refs and keep the App credentials restricted to the
calling repository.

## GHCR cleanup

`reusable-ghcr-cleanup.yml` prunes aged untagged container versions and ephemeral
build-cache tags. Referenced-digest protection walks tagged manifest indexes and
OCI Referrers before untagged deletion; the job skips pruning when registry auth
or manifest collection is incomplete. Opt in to `prune-tagged` to also age out
`main`/`sha-*` and pre-release tagged versions — a version is deleted only when
every tag on it is deletable, so release manifests (`latest` + semver + `sha-*`)
are kept forever. See
[reusable-workflows.md](reusable-workflows.md#tagged-retention-prune-tagged).

| Input                       | Default          | Notes                                                         |
| --------------------------- | ---------------- | ------------------------------------------------------------- |
| `package-name`              | required         | GHCR package name                                             |
| `min-age-days`              | `7`              | Min age before deletion                                       |
| `keep-latest`               | `0`              | Keep N most recent                                            |
| `build-cache-pr-age-days`   | `14`             | Min cache age                                                 |
| `protect-referenced`        | `true`           | Skip when incomplete                                          |
| `prune-buildcache`          | `true`           | Delete ephemeral tags                                         |
| `prune-tagged`              | `false`          | Opt in to tagged retention                                    |
| `main-retention-days`       | `30`             | `main` / `sha-*` retention                                    |
| `prerelease-retention-days` | `90`             | Pre-release retention                                         |
| `dry-run`                   | `false`          | Log only                                                      |
| `egress-policy`             | `block`          | `audit` or `block`                                            |
| `egress-preset`             | `github-tooling` | Preset host list                                              |
| `allowed-endpoints`         | `""`             | Custom endpoints                                              |
| `allowed-endpoints-mode`    | `replace`        | `replace` / `append`                                          |
| `tooling-ref`               | `""`             | lgtm-ci git ref                                               |
| `runner-image`              | `""`             | Explicit override, else `LGTM_CI_RUNNER`, else `ubuntu-26.04` |

Grant `contents: read` and `packages: write` on the caller job. Forward
`secrets.token` with `packages:write` scope (or `secrets: inherit`).

## Documentation site quality

`reusable-site-quality.yml` centralizes the docs-site pattern used by Rust
monorepos: Astro (or similar) build, lychee link check on built HTML, and
caller-provided check/test commands. Repo scripts such as `scripts/ci/site/build.sh`
remain consumer-owned and are passed as `build-command`, `check-command`, and
`test-command` inputs.

The reusable runs two parallel jobs (`site-build-link`, `site-test`). Lychee uses
`build-lychee-args.sh` plus `prepare-lychee-action-args.sh` to strip duplicate
`--format`/`--output` flags and add `--root-dir` for built dist output. Set
`lychee-root-dir` when the default (first `lychee-paths` value) is insufficient.

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                    | Default                       | Notes                                          |
| ------------------------ | ----------------------------- | ---------------------------------------------- |
| `build-command`          | required                      | e.g. `./scripts/ci/site/build.sh`              |
| `test-command`           | required                      | e.g. `./scripts/ci/site/test-all.sh`           |
| `check-command`          | empty                         | Optional type-check before tests               |
| `build-env`              | empty                         | Multiline `KEY=VALUE` (`apply-build-env.sh`)   |
| `site-working-directory` | `.`                           | Node/Bun install path (e.g. `apps/site`)       |
| `lychee-paths`           | `.`                           | Built dist path for link check                 |
| `lychee-root-dir`        | first `lychee-paths` entry    | `--root-dir` for built HTML link resolution    |
| `upload-site-artifact`   | `false`                       | Set `true` with explicit artifact path         |
| `python-version`         | empty                         | When set, enables optional Python setup        |
| `python-test-command`    | empty                         | Hook before `test-command` when Python enabled |
| `vitest-json-path`       | empty                         | Optional non-default Vitest JSON for summaries |
| `test-egress-preset`     | falls back to `egress-preset` | Override egress for Python+Node test job       |

<!-- markdownlint-enable MD013 MD060 -->

Work jobs require only `contents: read`. Optional `publish-test-summary` delegates
to `reusable-publish-test-summary.yml` (requires `pull-requests: write` on the
caller publish job path). Outputs: `passed`, `build-passed`, `test-passed`.

## Playwright E2E (`reusable-test-e2e-playwright`)

`reusable-test-e2e-playwright.yml` is the consumer-facing Playwright E2E reusable
for smoke / a11y / full suites as thin callers with distinct `job-name` values
(turbo-themes 🎭/🔥/♿, holy-grail 🎭 E2E). Prefer this over hand-rolled
Playwright jobs; do not migrate consumers until org rulesets are updated in
lockstep (#514).

Single always-run job uses `name: ${{ inputs.job-name }}`. Browser binaries are
cached in Playwright's browser directory under one exact key (#1433):
`playwright-browsers-<os>-<arch>-<version>-<mode>-<browsers>`, where `<os>`
carries the Linux distribution release (Playwright ships a build per release),
`<version>` is the installed `@playwright/test` version (a `package.json` range
keys nothing) and `<mode>` is `browser-install-mode`. There is no
`restore-keys` prefix, so a cache never restores another version's browsers;
when any part is unknown the cache is skipped.

Browser cache writes (#1659). The cache is split into `actions/cache/restore`
and `actions/cache/save` (same pinned SHA). Every event restores; these steps
save only on a push to the default branch. That stops pull requests and
other events (`pull_request_target`, `merge_group`, schedules, dispatches) in
workflows that use these steps from writing the key through them. It does
not stop other code that runs in a default-branch job holding the Actions
runtime token, such as a compromised dependency, from writing a cache entry
under the same key: the runtime token carries the cache-write right whether
or not these steps run. That threat is residual and unresolved here. The
completeness check below (`INSTALLATION_COMPLETE` markers, the dry-run
artifact list) catches staleness and breakage, not tampering.

"Save Playwright browsers" runs only when all of these hold:

- "Check for a default-branch push" (`scripts/ci/actions/default-branch-push.sh`)
  output `default-branch-push=true`: `GITHUB_EVENT_NAME` is exactly `push`
  and `GITHUB_REF` is exactly `refs/heads/<default branch>`, compared
  case-sensitively in the script, because expression `==` ignores case and
  would let a push to a branch `Main` pass for a default branch `main`. The
  default branch comes from `github.event.repository.default_branch` through
  `env:`, never interpolated into `run:`; an empty value, a control
  character or any other doubt gives `false`.
- The key is non-empty, the restore step's `outcome` is `success` and it
  missed (`cache-hit` is not `true`).
- The install step output `browsers-ready=true`: immediately before the
  install, in the same step, the browser directory was absent or empty, and
  after the install the same completeness check a hit relies on passed,
  inside the install budget.

A failed or timed-out restore does not fail the job: the restore has
`continue-on-error: true`, and the save never runs after it. Nothing in this
path removes a browser or cache directory. The clean-state check reads the
absolute path `playwright_browsers.py cache-path` resolves in the install
step's own working directory (the path the install uses; a relative
`INIT_CWD` resolves against that directory too), requires it to equal the
key step's `cache-path`, and is taken in the same step just before the
install. Files a failed or partial restore left, a directory filled earlier
(by the runner image, a cache step of the caller or a background process), a
symlink, a relative or different path, or no Python all give
`browsers-ready=false`: the install proceeds as before, and nothing is saved.

Known limit: Playwright's own installer, like the completeness check, takes
an artifact directory that holds its `INSTALLATION_COMPLETE` marker as
installed. A partial restore that extracted the marker but not every file
is therefore neither repaired nor detected, and can make that one run fail;
such a run never saves, so it cannot spread through the cache. Anything a
process of the caller writes into the directory while the install runs is
not detected either; that is code the caller's own job runs.

The save comes right after the install, before the tests, so a failing test
still saves good browsers. It is a main step rather than a `post:` hook, so
it runs inside the harden-runner window, and it has `continue-on-error:
true` because a lost race with another job saving the same key must not fail
the run. The reusable gives the restore and save `timeout-minutes: 5`. The
`run-playwright` action follows the same rules, but a composite step cannot
carry `timeout-minutes`; the caller's step that `uses:` the action can, and
that (or the job's timeout) is the only bound on a hung restore or save
inside it. For adopters: pull request runs restore what the default branch
saved, and GitHub scopes caches per branch, so a pull request opened before
any default-branch push with the same key runs cold and leaves nothing
behind.

`scripts/ci/lib/playwright_browsers.py` composes the key and the path for this
workflow and the `run-playwright` action alike; the path is resolved in the
install's working directory, as Playwright resolves a relative
`PLAYWRIGHT_BROWSERS_PATH` (against `INIT_CWD`, else the current directory).
A missing or failing Python skips the cache; the step still succeeds. On an
exact hit the download is skipped only when every artifact that
`playwright install --dry-run <same arguments>` lists (the browser, chromium's
headless shell, FFmpeg, at the revisions this Playwright expects for the
host) holds Playwright's `INSTALLATION_COMPLETE` marker and sits directly in
that browser directory. `scripts/ci/lib/playwright_dry_run.py` reads the dry
run's stdout in both released formats (`browser: <name> ...` up to Playwright
1.57, `<Title> ... (playwright <name> v<revision>)` from 1.58) and all or
nothing: one line it does not recognise, a record without a location, an
orphan location or a directory that does not belong to its artifact makes the
whole list unknown, which counts as not present and, for the probe, as
"cannot decide". With
`system-deps: if-missing` the browsers are downloaded first when needed and
`ldd` checks every ELF file of every listed artifact
(`scripts/ci/lib/playwright_ldd.py`); the system packages below install only
when a library is missing or the check cannot decide (WebKit, which loads
system libraries with `dlopen`; no `ldd`; an artifact missing; an `ldd` error
or timeout; no time left). Chromium and Firefox are checked with `ldd`
alone, as Playwright's own host check does. `ldd` does not see fonts or
`xvfb`; `system-deps: always` (default) installs the packages on every run.
When the browsers are already on disk, an unrecognised dependency dry run
falls back to one bounded `playwright install-deps`, never a second download.
`browser-install-mode: headless-shell` adds `--only-shell`. On Linux, when
the system packages install, the packages that
`npx playwright install-deps --dry-run <browsers>` reports are installed
through the shared apt helper (`scripts/ci/lib/apt_helper.py`: apt timeouts,
retries, third-party sources left out, #1432; Ubuntu archive sources pointed
at archive hosts egress allows instead of the image's mirror list, #1661), then
`npx playwright install <browsers>` runs without `--with-deps`. An
unrecognised dry run falls back to `install --with-deps` with a warning.
Each browser download attempt is bounded: TERM after 300s by default
(`PLAYWRIGHT_INSTALL_TIMEOUT_SECONDS`), then KILL 10s later
(`PLAYWRIGHT_INSTALL_KILL_GRACE_SECONDS`). Where a coreutils `timeout` is on
`PATH` (the Ubuntu images) it enforces the deadline; elsewhere (the hosted
macOS images ship no coreutils `timeout`) a watchdog in bash does, running
the attempt in its own process group (perl `setpgrp`, or bash job control
without perl) and signalling the whole group. A failed or timed-out attempt
is retried once; when both fail the step ends with one `::error::`:
`Playwright browser install timed out twice (<N>s per attempt)` only when
both attempts really ran into the deadline (an attempt that exits 124 by
itself, or is killed early, counts as an error), otherwise `Playwright
browser install failed twice (timeout or error)`. Two attempts take at most
about 620s, so a hung download no longer uses up the job budget (#1563). In
the `install --with-deps` fallback (dry run not recognised) apt runs inside
the same per-attempt deadline; a TERM in the middle of dpkg makes
the second attempt fail with the generic message, which is not retried.

Every `apt-get` call the helper makes (`update` and `install`, on this path
and for every other caller) also has a wall-clock deadline, and every helper
run a wall-clock budget (#1571). apt's connection timeouts
(`LGTM_CI_APT_TIMEOUT_SECONDS`) never fire when a mirror stalls
mid-transfer: in fixture run 43581374963 `apt-get update` printed nothing
for 24 minutes until the job was cancelled. Each attempt is stopped after
`LGTM_CI_APT_CALL_TIMEOUT_SECONDS` (default 100, 1 to 3600): its process
group gets SIGTERM, then SIGKILL 10s later, so stopping takes up to 20s, and
the echoed output gets 1s more to drain (21s in all). The expiry counts as a
failed attempt and is retried like a DNS or network failure
(`LGTM_CI_APT_ATTEMPTS`, default 3, with backoff
`LGTM_CI_APT_BACKOFF_SECONDS`), but only within the run's budget
`LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS` (default 300, 30 to 3600): an attempt's
deadline is cut to the budget left after reserving those 21s, and no attempt
starts with less than 5s. Real apt calls take at most about 45s (`update`
43s, the Playwright system packages 34s), so with the defaults a call that
keeps stalling gets two full 100s attempts and a 22s third
(100 + 21 + 5 + 100 + 21 + 10 + 22 + 21 = 300s), and when `install` runs its
own `update` first, a stalled `update` still leaves the `install` a full
attempt. When the call's last attempt timed out, or no
attempt fit, the helper exits 124 with one
`::error::apt-get <update|install> timed out (<call>s per attempt, <total>s per helper run)`.
When earlier calls of the same run used up the budget before a call could
start, the message begins
`apt-get <update|install> did not start: the run timed out`.
One helper run therefore ends, with that message, within its budget (plus
interpreter start-up, and at most 2s for the message itself when stdout is
not being read). The Playwright path runs the helper twice (`update`,
then `install --no-update`) with a 300s budget each
(`PLAYWRIGHT_APT_TIMEOUT_DEFAULT` in `scripts/ci/lib/testing/playwright_runner.sh`;
a caller's `LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS` wins). Every bounded stage of
the install (both apt runs, the two download attempts, the dry runs, the
`ldd` probe and the `install-deps` fallback) shares one budget,
`PLAYWRIGHT_INSTALL_BUDGET_DEFAULT` (1380s; `PLAYWRIGHT_INSTALL_BUDGET_SECONDS`
overrides it), and is cut to what is left of it (#1433); a stage with less
than 30s left fails with one `::error::` instead of starting. The longest
paths (`if-missing` on a cold cache when the probe fails: up to 1400s
configured) are cut to 1380s, and the `timeout-minutes: 25` backstop (1500s)
leaves 120s for start-up. `tests/python/test_playwright_install_bound.py`
pins the configured worst case of every path against both.
A stalled `install` killed in the middle of dpkg can leave dpkg interrupted,
so its retry may fail with a plain (non-network) error instead.

An Ubuntu archive host can list a new package version in its index before
it serves the `.deb` (#1801): the install fails with
`E: Failed to fetch http://security.ubuntu.com/ubuntu/pool/.../<package>.deb  404  Not Found`,
and the same URL answers 200 a little later. apt's own `Acquire::Retries`
never retries a 404, so the helper treats this as its own class, mirror lag
(`scripts/ci/lib/apt_lag.py`). It counts only for a failed `apt-get install`
attempt that was not stopped by a signal or at its deadline, whose every
`E:` line other than apt's `E: Unable to fetch some archives, ...` trailer
(either exact wording: `maybe run apt-get update or try with --fix-missing?`,
or `maybe run apt update or try with --fix-missing?` from Ubuntu 26.04's apt)
is exactly `E: Failed to fetch <URI>  404  Not Found` (with apt's optional
`[IP: ...]`) for an `http` or `https` URI on an Ubuntu archive host
(`archive.ubuntu.com`, `security.ubuntu.com` or a `*.archive.ubuntu.com`
mirror) with a `/pool/` path ending in `.deb`. Any other `E:` line (other
hosts, status codes and paths, a `mirror+file:` URI, `Hash Sum mismatch`,
`Unable to locate package`) keeps the failure final, and a DNS or network
signature in the same output wins. This version does not treat
`ports.ubuntu.com` (the arm64 runners' archive) or `mirror+file:` sources
as mirror lag. Output longer than the helper's 8 MiB capture is never
mirror lag either. On mirror lag
the helper waits 15s, refreshes the package lists with a real `apt-get
update` (the update record is forgotten first, so `install --no-update`
cannot skip it) and installs again; a second recovery waits 30s. There are
at most two recoveries (one with `LGTM_CI_APT_ATTEMPTS=2`, none with 1),
and each one starts only when the run's budget still has room after its
wait for both an update and an install attempt. With the default 300s
budget and the longest real call times the first recovery fits with room
to spare and the second still gets a shortened install attempt. An update
that fails during a recovery, including one that exits 0 with indexes left
stale (which also fails `apt_helper.py update`), ends the run with that
update's own annotation. A recovery call with an attempt that ran for the
full per-call deadline (`LGTM_CI_APT_CALL_TIMEOUT_SECONDS`) and hit it is a
real stall: it keeps the timeout annotation and exit 124, even when no
budget is left. When the last install attempt is still mirror lag, or the
budget runs out during a recovery (its update or install never started, or
timed out only on deadlines the budget had shortened), the helper prints
exactly one `::error::` with the fixed text of `MIRROR_LAG_ERROR_MESSAGE`
(`scripts/ci/lib/apt_lag.py`; it begins `apt could not fetch a package that the
Ubuntu archive index lists`) and exits with the last mirror-lag install's
exit code. That message is not a canary signature.

The helper also points its private copy of the Ubuntu archive sources at
hosts egress allows (#1661, #1664; `scripts/ci/lib/apt_mirrors.py` and
`scripts/ci/lib/apt_failover.py`). GitHub's Ubuntu images read the archive
through `mirror+file:/etc/apt/apt-mirrors.txt`, which can name a regional
mirror no egress preset lists (`us-east-2.ec2.archive.ubuntu.com` in fixture
run 44503491578). It rewrites only when harden-runner's agent configuration
(`/home/agent/agent.json`) proves `egress_policy: block` with exact
`host:port` endpoints, and only to the Canonical archive hosts every
apt-using preset carries that this list also allows.

Every Ubuntu archive or security source on amd64 goes behind a mirror list
(#1664): the image's mirror list, a regional host egress does not allow, and
also a Canonical host egress does allow. In fixture run 44523617881,
`security.ubuntu.com:80` was allowed, named directly, and timed out. The
archive suites use `mirror+file:<tmp>/lgtm-ci-apt-mirrors-<euid>/archive-ubuntu.txt`
and the `*-security` suites use `.../security-ubuntu.txt`, so apt keeps its
own failover, but only across allowed hosts:

- **Archive list.** `https://archive.ubuntu.com`, `http://azure.archive.ubuntu.com`
  and `http://archive.ubuntu.com`, in that order, where allowed.
- **Security list.** `https://security.ubuntu.com` and
  `http://security.ubuntu.com`, then only the first allowed archive host. On
  2026-11-19, `dists/noble-security/InRelease` and
  `dists/resolute-security/InRelease` were byte-identical on
  `security.ubuntu.com`, `archive.ubuntu.com` and `azure.archive.ubuntu.com`,
  so they had the same signature and the same `Date`. Canonical publishes to
  `security.ubuntu.com` first, so the archive copy can lag for a short time.
  A lagging pocket is still signed and verified, and apt only uses it when
  both security ports have failed.
- **One list per group.** A mirror list has a single order, and the two
  groups want different first hosts. Only the standard `/ubuntu` path gets a
  list; an archive URI on any other path names its first allowed host
  directly, so two paths can never share a list.

**A stable path.** apt names the indexes it keeps in `/var/lib/apt/lists`
after the source URI (`URItoFileName`), and a mirror redirect does not
change that name. The lists therefore live at a fixed path, outside the
helper's per-call temporary directory:

- **Same indexes.** Every helper call in a job names the same URI, so the
  Playwright runner's `install --no-update` finds the indexes that its
  earlier `update` fetched.
- **Downgrade check.** apt keeps checking that a new `InRelease` is not
  older than the last one (`LastMetaIndexParser->GetDate() >
MetaIndexParser->GetDate()` in `apt-pkg/acquire-item.cc`, line 1789 in
  apt 2.8.4 and line 1872 in 3.2.1). Ubuntu's `InRelease` has no
  `Valid-Until`, so that check is the only guard against an older, validly
  signed one.
- **Fixed names.** The names are fixed per group, not hashed from the
  content, so the identity also survives a change in the allowed set; only
  the content follows the set.
- **Where.** The path is `<tmp>/lgtm-ci-apt-mirrors-<euid>/`, under the
  helper's temporary root (`/tmp` on GitHub's runners), because `_apt` must
  be able to search every directory above the lists. `$RUNNER_TEMP` lies
  under the runner's home directory, which other users need not be able to
  search, and `/run` needs root.
- **Checks.** On each call the helper opens the directory without following
  a symlink. It refuses a directory that is not a real directory, is owned
  by another user, or is writable by group or others, and then sets it to
  `0711`. It rewrites a list whose bytes differ from what this call would
  write, atomically: a temporary file in the same directory, `fsync`, then
  `os.replace`. It refuses an existing list that is a symlink, not a regular
  file, owned by another user, or writable by others.
- **Refusal.** On any refusal or write error the helper falls back to the
  #1661 rewrite: allowed hosts stay, other sources name their first allowed
  host directly, and the log line says why.
- **Cleanup.** Nothing removes the lists. The per-call cleanup deletes only
  the private `Dir::Etc::SourceParts` copy, and the lists stay for the rest
  of the job. A GitHub-hosted runner is discarded after its job. On a
  persistent runner they stay too, and the next call rewrites their content.
- **First update of a job.** On a fresh runner, the first `update` has no
  earlier `InRelease` under this URI to compare with. That is no weaker than
  #1661, whose URIs also differed from the image's.

The private `Dir::Etc::SourceParts` copy stays per call, `0700`.
`/etc/apt/sources.list` gets the same rewrite in a private copy inside it,
`main/sources.list`, passed as `Dir::Etc::SourceList`, but only when one of
its URIs changes. On ubuntu-22.04 that file holds the image's `mirror+file:`
entry. On ubuntu-24.04 and ubuntu-26.04 it holds only a comment, and their
Ubuntu sources are in `/etc/apt/sources.list.d/ubuntu.sources`, as the
image's `configure-apt-sources.sh` sets up. The real file is never written.

**The update record.** The Playwright runner runs `update`, then
`install --no-update`, in two helper calls. A list can be usable in one call
and refused in the other. The two calls then read different source URIs, and
the install would look for indexes that were never fetched. So
`install --no-update` skips its update only on a record:

- **Identity.** Each call computes a sha256 (`apt_record.source_identity`)
  over two inputs. The first is every sources file apt reads in that call:
  the private `.list` and `.sources` copies by name and bytes, plus the main
  list, either its private copy or `/etc/apt/sources.list`. The second is
  apt's effective index configuration: `apt-config dump` of `Dir` (which
  holds `Dir::State` and `Dir::State::lists`), `APT::Architecture`,
  `APT::Architectures`, `Acquire::IndexTargets` and `Acquire::Languages`.
  `apt-config` runs with the same `sudo` prefix and `-o` options as the
  call's apt command, and with a 10s deadline cut to the run's budget. The
  per-call `Dir::Etc::SourceParts` and `Dir::Etc::SourceList` paths are
  left out; their files are hashed instead.
- **apt-get's own overrides.** The dump also covers the whole `Binary` tree.
  apt-get applies `Binary::apt-get::*` overrides, such as
  `Binary::apt-get::Dir::State::lists`, and apt-config cannot apply them
  for it. apt sets `Binary` from `argv[0]` and moves `Binary::<name>` into
  the root before it reads `-o` options (`ParseCommandLine` in
  `apt-private/private-cmndline.cc`, apt 2.4.13, 2.8.4 and 3.2.1), so
  `-o Binary=apt-get` comes too late. apt-config leaves `Binary::apt-get`
  as configured, so its dump shows each such override, and changing one
  changes the identity. apt-config's own `Binary::apt-config` tree is
  different: apt moves it into apt-config's root, where it could shadow a
  value apt-get reads. `MoveSubTree` leaves the empty `Binary::apt-config`
  item behind, and the dump prints it, so its presence makes the identity
  unknown. If `apt-config` fails, times
  out or has no time left, the identity is unknown: no record is written,
  and an install updates first.
- **Record.** An update is recorded only when it exited 0, carries no
  network signature, and printed no `W:`, `E:` or `Err:` line. apt reports
  a partly failed update with exit 0 and such a line (`W: Failed to fetch`,
  `W: Some index files failed to download`) under its default
  `APT::Update::Error-Mode=persistent`. Any such line counts, recognised or
  not, because it cannot be told from a harmless one. A harmless warning,
  such as `W: Target ... is configured multiple times`, costs one more
  update. Those lines are matched as the output arrives, so the capture cap
  cannot drop them. The helper writes the identity to `update-identity` in
  the stable directory, with the same ownership, mode and atomic-replace
  checks as the lists. Every update removes the record before it starts, so
  a failed update leaves none behind.
- **Skip.** `install --no-update` keeps `--no-update` only when a trusted
  record holds exactly this call's identity. A missing record, a different
  identity, an untrusted directory or record, or an unknown identity makes
  the install update first, in the same call, and the log line says why
  (`install --no-update: updating first, because ...`). When in doubt, it
  updates.
- **Not a lock.** The record is not a transaction lock. Two helper calls
  that overlap can interleave, so a record may come from an update other
  than the one that finished last. It still records an update that
  completed with the same identity.
- **Budget.** The safety update is the same update that `install` without
  `--no-update` always runs. It spends from the same helper-run budget
  (`LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS`, 300s by default, which the Playwright
  runner cuts to its stage budget), and every attempt gets the same
  per-attempt deadline (#1571), cut to what is left. A run therefore still
  ends within its budget plus start-up. Real calls take about 43s for
  `update` and 34s for the install, together well inside 300s. A stalled
  update (100s plus 21s to stop it) still leaves the install a full attempt.
- **TMPDIR.** The stable path follows the helper's `TMPDIR`. None of the
  callers sets it (`playwright_runner.sh`, `run-bats-tests.sh` and
  `reusable-build-rust-binaries.yml`), so on GitHub's runners every call
  uses `/tmp`. If two calls did differ, they would name different list URIs
  and keep their records in different directories. The install would then
  find no record and update first, so it never skips against indexes
  fetched for other URIs.
- **Not covered.** A plain `apt-get update` run outside the helper with the
  default `APT::Get::List-Cleanup` can delete the indexes of the helper's
  sources without touching the record. Run the helper's `update` again
  after such a call.

How apt reads the lists (`methods/mirror.cc`, which differs between apt
2.8.4 on ubuntu-24.04 and apt 3.2.1 on ubuntu-26.04 only in trailing-slash
handling, and `apt-transport-mirror(1)`):

- **Format.** One URI per line. Empty lines and `#` lines are skipped. A tab
  starts space- or tab-separated `key:value` tags.
- **Order.** Mirrors are sorted by `priority`, lowest first. Equal
  priorities, including mirrors with no tag, are ordered at random, so every
  line carries `priority:N`.
- **Failover.** The first mirror becomes the request's URI and the rest its
  alternates (`103 Redirect`, `Alternate-URIs`). `pkgAcquire::Worker::HandleFailure`
  in `apt-pkg/acquire-worker.cc` moves a failed request to the next
  alternate. It does so at once for a non-transient error, such as an HTTP
  404 or a hash mismatch, and after `Acquire::Retries` retries of the same
  mirror for a transient one: a connect timeout, a refused connection, a
  resolve failure, or HTTP 408, 429, 500, 502, 503, 504 or 599.
- **Timing.**
  - **One connect** waits at most `Acquire::http(s)::Timeout`: 15s, plus
    250ms for each extra address. apt starts a connect to every address of
    the host 250ms apart and waits once for all of them (`ConnectToHostname`
    in `methods/connect.cc`). After a timeout those addresses are marked bad
    for the life of the method process (`bad_addr`), so later connects to
    that host fail at once. The 15–30s seen in a run is one or two such
    waits.
  - **Retries.** With mirror lists the helper passes `Acquire::Retries=1`
    (`LGTM_CI_APT_MIRROR_ACQUIRE_RETRIES`, never above
    `LGTM_CI_APT_ACQUIRE_RETRIES`). That matches the value the image itself
    sets for its own mirror list. `Acquire::Retries` is global, so the lower
    count applies to every source in the call, including a non-Canonical
    source the helper keeps (a corporate mirror, an adopter's repository).
    Such a source has no list to fail over to, so it gets one retry instead
    of three. The helper's own attempts (`LGTM_CI_APT_ATTEMPTS`) still retry
    the whole call. An adopter that needs more can set
    `LGTM_CI_APT_MIRROR_ACQUIRE_RETRIES`, at the cost of slower failover on
    the Canonical lists.
  - **One dead host** costs at most 31s: two tries of 15s and a 1s delay.
    Usually it costs about 16s, because the retry fails at once.
  - **Worst case.** Every list holds at most three hosts, so the third
    starts by about 62s of the 100s attempt (#1571) even when the first two
    are dead. For the security list that third host is the first allowed
    archive host. Listing more archive hosts there would start the fourth
    entry at about 93s, so the list stops at three.
  - **Old default.** With 3 retries, one request could spend up to 67s on
    the first host alone.
- **Sandbox.** apt's `file` and `mirror` methods drop to `_apt` before they
  read a list (`DropPrivsOrDie`), and the list is fetched after
  `pkgAcquire::Run` has checked its items. So the lists' directory is `0711`
  (searchable but not listable) and the lists are `0644`. apt skips `main/`
  in the private copy when it reads its sources, because a directory
  without an extension is ignored silently.
- **Fallback.** If a directory above the lists is not searchable by other
  users, the helper falls back to the #1661 rewrite, and the log line says
  why.

If `/home/agent/agent.json` is absent, the helper keeps the default apt
mirrors and prints one short `[apt]` note per invocation. Jobs that intentionally
run without harden-runner can set `LGTM_CI_APT_KEEP_MIRRORS=true` to silence
it. This skips the helper's config check and disables mirror rewrites even
in block mode. It does not change the job's egress policy or agent verification.

An unreadable, non-regular, oversized or malformed config, another policy,
or a list with no target host leaves the sources unchanged. The helper logs
the specific reason, including for a dangling symbolic link.

Mirror lists that cannot be used are a different case. That covers a stable directory or list
the helper refuses, an error writing a list, and a directory `_apt` cannot
search. Then the sources are not left unchanged: allowed hosts stay as they
are, other Ubuntu URIs name their first allowed host directly (#1661), and
the `[apt]` log line names the reason, even when no URI changes. Only the
URIs (and, when a stanza is split by host, the suites) change; `Signed-By`
and every other field stay. `LGTM_CI_APT_EGRESS_CONFIG` and `LGTM_CI_APT_MACHINE` are test
hooks only; never set them in a workflow.

The helper reads apt's output on its main thread (`scripts/ci/lib/apt_stream.py`):
no reader thread can outlive a call, write to stdout at exit or after a
signal, or hide a call's output from the classification. Output is echoed as
raw bytes, so an undecodable byte or an ASCII-only stdout cannot turn a
failed `update` into a success (lone `\r` progress output is echoed as
`\n`, as before). Echoing never blocks, whatever stdout is: a pipe is
written only while it takes a write, a terminal or other device through a
private non-blocking descriptor, and a stdout that allows neither (closed,
or a socket on macOS) is not echoed to, with a note on stderr. Output waits
in a 1 MiB buffer; while stdout is draining but slower than apt, apt's
output is read only as fast as stdout takes it, so nothing is lost. A log
consumer that stops reading for 2s cannot hold a call past its deadline or
delay a signal: what does not fit is dropped and counted in one
`[apt] N bytes of apt output not echoed (stdout not draining)` line on
stderr. Network signatures are matched as the output arrives, across reads
and lines, so a DNS warning followed by megabytes of output is still
classified (only the newest 8 MiB are kept for messages). When apt itself
exits but a process it started (such as a daemon from a maintainer script)
keeps its output open, the helper reads for 3s more, then returns apt's own
exit code and leaves that process running; only an apt that outlives its
deadline has its process group stopped.
Reporters are passed as
**exactly one** `--reporter=` flag (`reporters`, default
`list,json,junit,html`); Playwright keeps only the last flag, so repeating it
used to drop the HTML report while the job stayed green (#804). The flag
replaces the consumer's `playwright.config` reporters, so add custom ones to
`reporters` rather than to the config. Output locations are pinned:
`playwright-results.json` (parsed for the summary), `playwright-results.xml`,
`playwright-report/`. A missing `playwright-report/` after the run **fails the
job**, even when every test passed. HTML/JUnit/blob reports upload when
`upload-report: true`, on failure by default (`upload-report-when: failure`) or
on every run (`always`). Default `egress-preset: playwright` (CDN + apt
mirrors); the workflow default `allowed-endpoints` mirrors that full baseline
under replace semantics (#512).

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                | Default                | Notes                                                  |
| -------------------- | ---------------------- | ------------------------------------------------------ |
| `job-name`           | required               | Check name / summary suite title                       |
| `test-command`       | `npx playwright test`  | Base CLI; `project` / `grep` append                    |
| `project`            | empty                  | `--project=` filter                                    |
| `grep`               | empty                  | `--grep=` filter (e.g. `@smoke`)                       |
| `node-version`       | `22`                   | setup-node                                             |
| `browsers`           | `chromium`             | install-deps and install list or `all`                 |
| `reporters`          | `list,json,junit,html` | One `--reporter=` flag; must include `json` and `html` |
| `upload-report`      | `true`                 | HTML/JUnit/blob artifact                               |
| `upload-report-when` | `failure`              | `failure` (non-zero exit only) or `always`             |
| `base-url`           | empty                  | `BASE_URL` + `PLAYWRIGHT_BASE_URL`                     |
| `web-server`         | empty                  | `PLAYWRIGHT_WEB_SERVER` for consumer config            |
| `package-manager`    | `npm`                  | `npm` / `bun` / `pnpm`                                 |

<!-- markdownlint-enable MD013 MD060 -->

Plus standard contract inputs (`tooling-ref`, egress, `runner-image`,
`timeout-minutes`, `draft-pr-skip`, `publish-test-summary`, `comment-marker`).
Caller permissions: `contents: read` (add `pull-requests: write` when publishing
summaries). merge_group-safe: tests run; PR summary gated to `pull_request`.

## Build artifact

`reusable-build-artifact.yml` runs a caller-provided `build-command`, optionally a
`post-build-test-command`, then uploads `artifact-path` for cross-job handoff
(turbo-themes Build & Quality → Validate Examples; holy-grail Build & Test).

`toolchain` (`node` | `rust` | `python` | `none`, default `node`) selects the
setup action installed before the build. It is an enum, not a free-form action
ref, so every toolchain stays digest-pinned inside lgtm-ci and covered by
`validate-action-pinning`; new ecosystems arrive by PR here. `toolchain-version`
sets the version (`stable` for rust, `3.12` for python; alias of `node-version`
for node). Neither the Rust nor the Python setup installs project dependencies.

`matrix` takes an arbitrary JSON matrix (array of objects, or an object with an
`include` array) and generalises `node-version-matrix`, which is **deprecated**
and warns when set. `runner-map` maps a matrix value to a runner label, the same
pair `reusable-docker` uses for `platforms`; values with no mapping fall back to
`runner-image` with a `::notice::`. Set `runner-map-key` when entries have more
than one field — an entry missing that field is rejected. The resolved runner is
injected as a `runner` matrix field (and only when `runner-map` is non-empty), so
legacy Node callers keep their existing job names and check contexts.

Each matrix field is exported to `build-command` and `post-build-test-command`
as `MATRIX_<FIELD>` (`target` → `$MATRIX_TARGET`), so a cross-compile leg can
read its own target without a per-repo wrapper.

Legacy Node callers pass **exactly one** of `node-version` (single) or
`node-version-matrix` (JSON array such as `'["20","22"]'`); both are rejected
alongside `matrix`, which is the general form every non-Node caller uses. Matrix
legs keep a static inner `name: ${{ inputs.job-name }}`, so every leg reports
under the **same** check-run name, `{caller_job_id} / {job-name}` (for example
`build / 🏗️ Build & Quality Checks`, one check run per leg). There is no
`({node-version})` or `(x86_64-apple-darwin, stable)` suffix: GitHub appends
matrix values only when a matrix job's `name:` carries no expression (#623).
What a ruleset sees and how to require it is in
[Matrix legs and check-run names](#matrix-legs-and-check-run-names). Plan org
ruleset updates in lockstep with consumer migration.

Single-version uploads use `artifact-name` verbatim. Matrix mode appends the
leg's matrix values so parallel legs do not collide (`js-dist-20`,
`js-dist-22`; `rustume-x86_64-apple-darwin-stable`). The injected `runner` field
is excluded from the suffix, so adding `runner-map` never renames an artifact.
Workflow outputs expose `artifact-name`, `artifact-id`, and `artifact-url` from
the build job (matrix runs surface one completed leg — prefer the naming
convention when downloading from multi-leg matrices).

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                     | Default  | Notes                                               |
| ------------------------- | -------- | --------------------------------------------------- |
| `build-command`           | required | e.g. `./scripts/build.sh --quick`, `bun run build`  |
| `artifact-name`           | required | Base upload name; matrix appends `-<version>`       |
| `artifact-path`           | required | Relative to `working-directory`                     |
| `toolchain`               | `node`   | `node` \| `rust` \| `python` \| `none`              |
| `toolchain-version`       | empty    | Toolchain version; alias of `node-version` (node)   |
| `matrix`                  | empty    | Arbitrary JSON matrix; XOR with the node inputs     |
| `runner-map`              | `{}`     | Matrix value → runner; unmapped uses `runner-image` |
| `runner-map-key`          | empty    | Lookup field; auto for single-field entries         |
| `node-version`            | empty    | XOR with `node-version-matrix`                      |
| `node-version-matrix`     | empty    | Deprecated (use `matrix`); XOR with `node-version`  |
| `post-build-test-command` | empty    | Optional post-build test gate                       |
| `retention-days`          | `7`      | Artifact retention                                  |
| `working-directory`       | `.`      | Build / post-test cwd                               |
| `job-name`                | `Build`  | Static inner check label                            |

<!-- markdownlint-enable MD013 MD060 -->

Plus standard contract inputs (`tooling-ref`, egress, `runner-image`,
`timeout-minutes`). Caller permissions: `contents: read` only. merge_group-safe
(no PR-context requirements; no draft-PR job skip).

## Merge queue (`merge_group`)

Callers using GitHub merge queue must add `merge_group:` triggers to every
caller workflow that produces a required check, alongside `pull_request:` —
otherwise queued PRs time out waiting for checks that never report. The
starter examples (`examples/ci-*.yml`) include `merge_group:` by default.

### App-level code-scanning checks

Never require the github-advanced-security app's code-scanning **summary** context
(`CodeQL` alone, without a caller-job prefix) in a ruleset when the repo uses a
merge queue. The app produces that check only on `pull_request` commits, never on
`merge_group` commits, so every queue entry times out and is silently ejected
([holy-grail#143](https://github.com/lgtm-hq/holy-grail/pull/143), twice during
v0.52.3 adoption). Require the workflow-job contexts instead — for example
`codeql / 🔬 CodeQL Analysis` (the `{caller_job_id} / {job-name}` path your caller
passes to `reusable-codeql.yml`). See [org-rulesets.md](org-rulesets.md)
(Check-name contract).

| Workflow                               | `merge_group` behavior                         |
| -------------------------------------- | ---------------------------------------------- |
| `reusable-quality-lint.yml`            | Safe to run — no PR context required           |
| `reusable-codeql.yml`                  | Safe to run — no PR context required           |
| `reusable-validate-action-pinning.yml` | Safe to run — no PR context required           |
| `reusable-dependency-review.yml`       | Runs on `merge_group` (same as PR)             |
| `reusable-security-audit.yml`          | Audit on `merge_group`; PR comment on PR only  |
| `reusable-site-quality.yml`            | Safe to run — no PR context required           |
| `reusable-build-artifact.yml`          | Safe to run — no PR context required           |
| `reusable-docker.yml`                  | Safe to run — no PR context required           |
| `reusable-test-shell.yml`              | Tests run; PR summary comment on PR only       |
| `reusable-test-python.yml`             | Tests run; PR summary comment on PR only       |
| `reusable-test-node.yml`               | Tests run; PR summary comment on PR only       |
| `reusable-test-node-custom.yml`        | Tests run; PR summary comment on PR only       |
| `reusable-test-e2e-playwright.yml`     | Tests run; PR summary comment on PR only       |
| `reusable-test-rust-build.yml`         | Safe to run — no PR context required           |
| `reusable-coverage.yml`                | Coverage runs; PR comment on PR only           |
| `reusable-semantic-pr-title.yml`       | No-op on `merge_group` — title validated on PR |

Test reusables gate their draft-PR skip on
`github.event_name == 'pull_request'`, so work jobs always run in the merge
queue; PR summary comments are gated on `pull_request` events in workflow
conditions and in `post-pr-comment.sh`, so they skip cleanly. Caller-side
summary jobs (e.g. the split `publish-quality-summary` pattern) already carry a
`github.event_name == 'pull_request'` guard and skip in the queue.

Semantic title validation is intentionally a no-op in the merge queue because
`amannn/action-semantic-pull-request` requires pull request context. The job
itself still runs (finishing in seconds with every step skipped): a job with a
dynamic `name:` that is skipped at job level reports its check under the raw
expression text (`semantic-title / inputs.job-name`), so the required context
would never arrive and queue entries would time out. Required checks produced
by reusables with configurable job names must therefore never carry job-level
event skips — skip at step level instead.

## Required-check-safe conditional workflows

`on.<event>.paths` filters must not be used on workflows that produce
**required checks**: when the paths don't match, the workflow never runs,
the check never reports, and the PR deadlocks (docs-only PRs block forever;
merge-queue entries time out). Paired no-op shim workflows are also
discouraged — duplicated job names and path filters drift apart silently.

Instead, drop the `paths:` filter, always run the workflow (including on
`merge_group`), and early-exit green via the `detect-changes` action:

1. A `changes` job runs `lgtm-hq/lgtm-ci/.github/actions/detect-changes`
   (checkout with `fetch-depth: 0` first) and exposes its `changes` output.
   The job must grant `contents: read` **and** `pull-requests: read`:
   `dorny/paths-filter` reads the PR files API on `pull_request` events even
   with full history, and fails with `Resource not accessible by integration`
   on a job that has only `contents: read` (#669).
2. Downstream jobs keep their **static job name** (the required check's
   identity) and gate their steps on
   `fromJSON(needs.changes.outputs.changes).<filter>`, running a cheap
   "skipped" step (~seconds) when the filter didn't match.

Minimal `changes` job:

```yaml
changes:
  runs-on: ubuntu-24.04
  permissions:
    contents: read
    pull-requests: read # dorny/paths-filter reads the PR files API (#669)
  outputs:
    changes: ${{ steps.detect.outputs.changes }}
  steps:
    - uses: actions/checkout@<sha> # vX.Y.Z
      with:
        fetch-depth: 0
    - uses: lgtm-hq/lgtm-ci/.github/actions/detect-changes@<sha> # vX.Y.Z
      id: detect
      with:
        filters: |
          docs:
            - 'docs/**'
```

`detect-changes` is a thin SHA-pinned wrapper around `dorny/paths-filter`
(v4.0.2+), which supports `merge_group` natively. The wrapper resolves the
diff base from `pull_request` (`event.pull_request.base.sha`), `merge_group`
(`event.merge_group.base_sha`), and `push` (`event.before`); when no base is
resolvable it **fails open** and reports every filter as changed, so a
required check runs its full job rather than silently early-exiting. Filters
are dorny YAML (see [detect-changes](actions/testing.md#detect-changes)).
Prior art for the caller pattern: homebrew-tap's
`validate-homebrew-formula.yml`.

Callers need `pull-requests: write` when `post-failure-comment` is enabled
(default). With `post-failure-comment: false`, `pull-requests: read` suffices.
Tooling is loaded from `lgtm-ci` via `prepare-semantic-pr-lists.sh` (supports
`tooling-ref` for unreleased fixes). The workflow passes newline-delimited
`types`/`scopes` to amannn (empty `types` uses the built-in default;
comma-separated overrides are normalized). On failure, `error_message` from
amannn (or the optional `max-length` check) is posted via `post-pr-comment`;
stale failure comments are cleared on success.

## Results contract (`schemas/results.v1.json`, #1080)

Every test, coverage and audit runner emits one normalized document per leg,
and every publisher reads only those documents. Nothing about test counts
travels through `needs.*.outputs` any more; the public workflow outputs are
derived from the same documents, so existing callers see identical values.

### The document

`schemas/results.v1.json` (JSON Schema 2020-12) describes `results.json`:

```json
{
  "tool": "pytest",
  "status": "passed",
  "counts": { "passed": 10, "failed": 0, "skipped": 1, "total": 11 },
  "duration_ms": 5250,
  "coverage": { "lines": 85.5, "branches": 70.25 },
  "artifacts": [{ "kind": "report", "path": "python/pytest-results.json" }],
  "source": { "runner": "run-pytest", "version": "<lgtm-ci sha>" },
  "matrix": { "key": "python-version", "value": "3.12" },
  "exit_code": 0
}
```

- `tool`, `status`, `counts`, `duration_ms`, `artifacts`, `source` are required;
  `coverage`, `matrix`, `exit_code`, `incomplete`, `tap_plan`,
  `expected_failures`, `unexpected_passes` are optional. Unknown properties
  are rejected.
- `counts.xfailed` and `counts.xpassed` (#1685) are optional non-negative
  integers: expected failures (tests marked to fail that failed) and
  unexpected passes (tests marked to fail that passed without a strict
  marker). Neither is part of `passed`, `failed` or `skipped`; `counts.total`
  includes both. A strict unexpected pass is a failure and counts under
  `failed`. A reader treats a missing field as 0; the aggregate sums them
  across legs and writes each only when some leg has it. A parser writes them
  only when its format states them (below).
- `expected_failures` (#1685) lists the first expected failures with their
  reasons, for the PR comment: `{"tests": [{"id": ..., "reason": ...}],
"omitted": N}`. At most 50 entries in report order; `id` (non-empty) and
  `reason` (empty when the report gives none) are each cut to 500
  characters, a cut one ending in `…`; `omitted` counts the entries left
  out. The builder (`RESULTS_EXPECTED_FAILURES_FILE`) applies those bounds,
  the schema states them (`maxItems`, `maxLength`) and the renderer applies
  them again, showing at most 200 characters of each and staying within a
  20,000-byte block in the comment. The list reaches `jq` and other
  processes only as a file or a pipe, never as a command-line argument
  (one argument is limited to 128 KiB on Linux, #1702). The aggregate joins
  the legs' lists in leg order, drops an entry equal to one already listed
  (the same test on each matrix leg), cuts at 50 again and adds the legs'
  `omitted` to what it cut. Ids and reasons
  are untrusted text: the document keeps them raw and the comment shows them
  only through the sanitiser (`code` and `text` modes,
  [comment-sanitize.md](comment-sanitize.md)). It is an object, not a bare
  array, so the count of what was left out travels with the list and a later
  optional field can join it without retyping it.
- `unexpected_passes` (#1831) names the first unexpected passes
  (`counts.xpassed`) by test id, for the PR comment's warning:
  `{"tests": [{"id": ...}], "omitted": N}`. The bounds are those of
  `expected_failures`: at most 50 entries in report order, each `id`
  non-empty and at most 500 characters, `omitted` counting the rest. The
  aggregate joins the legs' lists in leg order, drops an id already listed,
  cuts at 50 again and adds the legs' `omitted` to what it cut; it writes
  the property only when some leg has it and never makes one up from
  `counts.xpassed`. The property arrived in two releases, because the schema
  rejects unknown properties and a reader pinned older than the producer
  would refuse the document: from v0.123.0 every reader and validator
  accepts it; from v0.124.0 the pytest parser writes it and the PR comment
  lists the ids under its unexpected-pass warning. Only the pytest JSON
  report names unexpected passes (its tests with outcome `xpassed`), and the
  parser writes the property only when `summary.xpassed` is above 0 and the
  report lists at least one such test; a summary-only report, a count with
  no listed test, and every other parser stay count-only. JUnit never fills
  it: pytest writes a non-strict unexpected pass to JUnit as a plain passing
  test case, so no id is taken from JUnit and none is guessed from a pass.
  Ids are untrusted text, sanitised as `expected_failures` ids are.
- `status` is one of `passed`, `failed`, `no-tests`, `error`. `error` means the
  native report was missing or unparseable, a count was not a whole number of
  at most nine digits (checked as text before any arithmetic, so a 2^64 count
  cannot wrap to 0, #1702), or a sharded run lost a shard
  (`incomplete`); `failed` means a failed count or a non-zero runner exit;
  `no-tests` means a clean run with nothing counted. An audit leg reports its
  findings under `counts.failed` and a clean scan as `passed`.
- `coverage` is present only when coverage was collected. A metric the format
  does not measure (branches in line-only LCOV, functions in Cobertura) is
  omitted, never written as `0`. A report that is unreadable as a whole
  (any metric it holds absent where its format requires it, or not a
  percentage from 0 to 100, #1692) records no `coverage` at all and makes
  the status `error`, so a gate reading `coverage.lines` never passes on the
  metrics that are left. `results-update.sh` makes that change to a saved
  document in one rewrite, and replaces the document only once the new one
  is valid against the schema. Istanbul's blank metric (`"pct": "Unknown"`
  with a total and covered count of 0, an empty coverage map) is not
  measured, as before: no `coverage`, status unchanged.
- `incomplete` (#1531) is a reason string, present only when a sharded shell
  run has a shard with no completion manifest (`shard-complete.json`). Its
  status is `error`, no coverage is merged, and the PR summary reports the
  run as incomplete instead of showing totals or a percentage. The gate is
  GitHub's step state: each shard's "Record shard completion" step runs only
  when the run was not cancelled, the coverage step wrote an `exit-code`
  output other than `124`, and it did not write `interrupted=true`.
  `exit-code` is written only at the end of the coverage step, after kcov
  returns (failing tests included), so a cancel or a job timeout leaves it
  unset; `timeout(1)` reports 124. A step timeout signals the script while
  kcov may still return, so an INT/TERM trap writes `interrupted=true`. The
  writer also refuses an exit of 124 or above and a shard whose Cobertura
  report is missing or has no line counts (an empty shard's `EMPTY_SHARD`
  marker counts).
- `tap_plan` is informational only: present when the counted result lines
  differ from the summed `1..N` plans, as `{planned, reported}`. It never
  changes the status; the bats step summary labels those totals approximate.
  Under kcov the console stream (`bats-output.tap`) also carries xtrace
  output, so no TAP-based rule can prove a run finished.
- Bats counts come from bats' own report file, `bats-report.tap`
  (`--report-formatter tap --output`, #1539), when the installed bats
  supports it. It is free of the kcov console output. Without it, or for an
  artifact that lacks it, `bats-output.tap` is counted as before. A shard is
  counted from one file only.
- The shard manifest records `GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT` and
  `GITHUB_SHA`. The aggregate treats a manifest from another run ID or commit
  as missing, but accepts one from an earlier attempt of the same run.
  **Accepted residual:** that manifest proves the shard once finished at this
  commit, so its coverage is genuine. If a later rerun of the same shard is
  cancelled or times out, the earlier manifest may still be found, but that
  attempt's shard job fails and so does the required check. Rejecting
  earlier attempts would mark coverage incomplete on every "Re-run failed
  jobs", because passing shards keep their earlier artifacts.
- **Versioning:** v1 may gain optional properties; it never removes or
  retypes one. A breaking change is a new `results.v2.json` next to v1.

### Layout and artifact names

Each runner writes `results/<runner>/<matrix-key>/results.json` in its job
workspace and uploads that file under the artifact names the typed-name
convention already assigned (#752 / #1091). No existing name changed; the
file replaces the untyped `summary.json` that `<prefix>-results-<version>`
used to carry.

<!-- markdownlint-disable MD013 MD060 -- wide reference table -->

| Reusable                           | Runner / `tool`                       | Document on disk                                     | Artifact                                                             |
| ---------------------------------- | ------------------------------------- | ---------------------------------------------------- | -------------------------------------------------------------------- |
| `reusable-test-python.yml`         | `run-pytest` / `pytest`               | `results/pytest/<python-version>/results.json`       | `<prefix>-results-<python-version>`                                  |
| `reusable-test-node.yml`           | `run-vitest` / `vitest`               | `results/vitest/<node-version>/results.json`         | `<prefix>-results-<node-version>`                                    |
| `reusable-rust-test.yml`           | `run-rust-nextest` / `cargo-nextest`  | `<wd>/results/nextest/<rust-toolchain>/results.json` | `<prefix>-results-<rust-toolchain>`                                  |
| `reusable-test-shell.yml`          | `run-bats-tests` / `bats`             | `<wd>/results/bats/default/results.json`             | `<prefix>-results` (new; single and sharded path)                    |
| `reusable-test-e2e-playwright.yml` | `run-playwright-tests` / `playwright` | `results/playwright/default/results.json`            | `results-artifact-name` (new; default `playwright-results-<run_id>`) |
| `reusable-security-audit.yml`      | `run-lintro-audit` / `osv-scanner`    | `<wd>/results/security-audit/default/results.json`   | `results-artifact-name` (new; default `security-audit-results`)      |
| `reusable-coverage.yml`            | `collect-coverage` / `coverage`       | `results/coverage/default/results.json`              | `<coverage-artifact-name>-results` (new)                             |

<!-- markdownlint-enable MD013 MD060 -->

Inside the artifact the file is `results.json` at the root (upload-artifact
strips the common parent). Downloading `<prefix>-results-*` with
`merge-multiple: false` therefore yields `<name>/results.json` per leg, which is
what the aggregate and the publishers glob with `**/results.json`.

### Parsers and renderers

- `scripts/ci/lib/testing/parse/*.sh` stay the native parsers; each gains a
  pure `*_results_v1` wrapper (native file → document on stdout):
  `pytest_results_v1`, `vitest_results_v1`, `playwright_results_v1`,
  `junit_results_v1` (nextest), `tap_results_v1` (bats), `osv_results_v1`.
  `scripts/ci/lib/testing/results.sh` holds the builder (`results_v1_build`),
  the validator (`results_v1_validate`), `results_v1_github_outputs` (the
  `tests-*` / `coverage-percent` / `status` step outputs, read back from the
  document) and `results_v1_set_status` / `results_v1_set_coverage` for gates
  that run after the parser (`scripts/ci/actions/results-update.sh`).
- `scripts/ci/actions/render-test-summary.sh` (document(s) → PR comment),
  `render-step-summary.sh` (document → job step summary) and
  `render-pages-results.sh` (document(s) → `index.html` + `results.json` for a
  Pages site) read nothing but documents. The comment body still comes from
  `generate-test-summary.sh`, so a comment rendered from `results.json` is
  byte-identical to one rendered from the old job outputs for the same counts
  (`tests/bats/unit/actions/test_results_renderers.bats` asserts this). The
  one visible difference is the **Skipped** row: it now reports the real
  count where the old output chain hard-coded `0`. The step summary and the
  Pages page add **Expected failures** and **Unexpected passes** rows when
  `counts.xfailed` or `counts.xpassed` is above 0 (#1702), so their rows
  add up to the total; documents without them render as before.
- `aggregate-results.sh` validates every leg before summing, fails on a leg
  count that disagrees with the matrix, reports `status` in the precedence
  order `error`, `failed`, `no-tests`, `passed` (one empty leg is not a
  passing matrix; `passed` means every leg passed), and can write the merged
  document (`AGGREGATE_OUTPUT`) for the publishers. A single leg's coverage
  literal is passed through verbatim; several legs are averaged to two
  decimals, as before.
- A gate that fails after the parser ran (coverage threshold, Node's
  `post-test-command`) is recorded into the document by
  `results-update.sh` before the upload, so the artifact never carries a
  `passed` the job did not earn.
- `passed` (aggregate output, `reusable-required-check` document gate) keeps
  its pre-contract meaning: no leg failed. A `no-tests` leg (vitest
  `passWithNoTests`, nextest `--no-tests=pass`) is not a failure, while the
  aggregate `status` still reports `no-tests`.
- The shell reusable's `tests-passed` no longer counts `# skip` directives
  (bats prints them as `ok`); they are reported under `tests-skipped`.
- Expected failures and unexpected passes (#1685), per parser:
  - **pytest** (pytest-json-report): `summary.xfailed` and `summary.xpassed`,
    always written (0 included). The list and its reasons come from the
    per-test entries, with the marker reasons of a JUnit report of the same
    run when there is one; the sources and their order are in
    [Expected-failure reasons from pytest](#expected-failure-reasons-from-pytest).
    The unexpected passes are named in `unexpected_passes` (#1831) from the
    per-test entries with outcome `xpassed`, from the JSON report only.
    A summary-only report (`--json-report-summary`) gives counts and no list.
  - **JUnit**: pytest's `<skipped type="pytest.xfail">` elements move from
    skipped to `xfailed`. Only real elements count: CDATA sections (captured
    `<system-out>`) and comments are removed before counting, so a test log
    that quotes the tag does not turn a real skip into an expected failure
    (#1702). A non-strict unexpected pass is written as a plain passing test
    case, so JUnit gives no `xpassed` and no `unexpected_passes`. Other producers (cargo-nextest) write
    neither, and their documents are unchanged. pytest writes an expected
    failure raised in teardown (`pytest.xfail()` after a fixture's `yield`)
    as one more `<skipped type="pytest.xfail">`, the last child of the
    test's own `<testcase>`, and counts it as a test of its own in the
    suite's `tests`. The JUnit reader (`junit_cases.py`) accepts a `tests`
    that exceeds the test cases by at most the number of such test cases
    and at least the number where that child follows another outcome, in
    a suite whose `failures`, `errors` and `skipped` count child elements,
    and no other mismatch (#1832). The test keeps one outcome: a passing
    call is an expected failure, a failed call stays failed. The accepted
    shape is in
    [junit-artifact.md](junit-artifact.md#totals-must-agree-with-the-test-cases).
    A `pytest.skip()` raised in a fixture's teardown is **not** accepted:
    pytest counts it as one more test too, but the excess would equal the
    number of skipped tests, so a report missing that many passing tests
    would pass. That report stays unreadable (`status: error`, no counts).
    Only the refusal's wording changes (#1853): when the excess fits the
    shape, the reason adds that a `pytest.skip()` in teardown makes pytest
    count a test twice, names up to five test ids (`and N more` after
    them; ids are cut to the safe character set, 60 characters each) and
    says to move the skip out of teardown. The reason is not part of
    results.v1 (no property is added or changed). `render-test-summary.sh`
    carries it in-process from the JUnit reader to the job log (the
    `JUnit report unreadable` warning), the job summary (`GITHUB_STEP_SUMMARY`,
    one line per unreadable artifact, ten at most) and, when commenting is
    on, the test summary comment (the first reason and a count of the
    others, in place of `No test counts were parsed`; sanitised like any
    untrusted comment text). See
    [junit-artifact.md](junit-artifact.md#a-pytestskip-in-teardown-is-refused-and-named).
  - **Playwright**: a `test.fail()` test that failed as declared
    (`expectedStatus: "failed"`, `status: "expected"`) moves from passed to
    `xfailed`. One that passed is `unexpected` and stays failed (Playwright
    has no non-strict mode), so there is no `xpassed`; `flaky` stays failed.
    A stats-only report cannot tell them apart and is unchanged. The split
    is made in `parse_playwright_json` (#1702), so the results document,
    `run-playwright`'s outputs and the e2e merge (`total-passed`,
    `total-xfailed`) report the same counts. The status predicates are
    unchanged, so the merge's shard check still matches the suites against
    `stats.expected`, which keeps Playwright's meaning. The Playwright PR
    comment (`generate-playwright-comment.sh`) reports Playwright's own
    `stats` and is unchanged.
  - **Vitest**: not filled. `todo` tests are placeholders, not expected
    failures, and stay skipped; the JSON reporter counts a `test.fails` test
    that failed as passed with no field to tell it apart.
  - **TAP (bats)**: not filled. bats writes no `# TODO` directive, and
    reading `not ok ... # TODO` from a test name's text could turn a failed
    count into a passing one.
  - Lighthouse and OSV are audits; the counts do not apply.
- Rust's public `tests-total` output has always been `passed + failed`
  (skipped tests excluded). That stays: the rust aggregate runs with
  `TESTS_TOTAL_EXCLUDES_SKIPPED=true` and its publisher call sets
  `tests-total-excludes-skipped: true`, while `counts.total` in the document
  is the inclusive count. The PR comment's Total row is the sum of the rows
  it shows (#1831), so a Rust comment with skipped tests counts them in its
  Total.

### Expected-failure reasons from pytest

pytest-json-report (1.5.0) does not keep pytest's `report.wasxfail`, the
reason of an expected failure, so the pytest parser (`pytest_results_v1` in
`scripts/ci/lib/testing/parse/pytest.sh`, the parse step of `run-pytest.sh`)
reads each listed test's reason from the first of these sources that has one:

1. **The JUnit report of the same run** (`JUNIT_FILE`, the third argument of
   `pytest_results_v1`): the `message` of the test's
   `<skipped type="pytest.xfail">`, found by pytest's JUnit `classname` and
   `name` for the JSON test id (#1686). It is used when the report is
   readable and has a non-empty reason for the test: a bare
   `@pytest.mark.xfail` or `reason=""` keeps the JSON reason (the exception
   raised). A report that exists but cannot be read is ignored as a whole,
   and the parse step says so in one log line.
2. **A stage `wasxfail` string** in the JSON report, which pytest-json-report
   writes only when the project's conftest hook below adds it.
3. **The xfailed stage's `crash.message`**: for `pytest.xfail("...")` and
   `xfail(run=False)` that is the xfail reason (the `_pytest.outcomes.XFailed:`
   prefix removed); for a marked test that raised, it is the exception it
   raised, because the marker's `reason=` text is not in the report.
4. Otherwise the reason is empty.

The ids, the counts and the order of the list always come from the JSON
report.

**`run-pytest` and `reusable-test-python.yml`** produce the JUnit report
themselves (#1833), so the caller's repository needs no change. The run step
puts `--junitxml=<file> -o junit_family=xunit1` first on the command line,
before the caller's arguments, so nothing the caller writes (a `--`, for
example, after which pytest reads every word as a path) changes how they
parse. The step creates a directory under `RUNNER_TEMP` (falling back to
`TMPDIR`, then `/tmp`) and writes the file path as its `junit-file` output,
and the parse step reads it as `JUNIT_FILE`. The file is not uploaded. It
logs one line when it does: `run-pytest: added --junitxml=<path> to show
expected-failure reasons (set junit-reasons: false to turn this off)`. The
`junit-reasons` input (action and reusable, default on) turns the added
report off: no `--junitxml` and no `junit_family` of the run's own, and the
reasons come from the JSON report. A caller's own plain `--junitxml` is read
either way.

The added report uses the `xunit1` family because, under pytest's default
`xunit2`, `record_property` and `record_xml_attribute` emit a warning as soon
as any JUnit report is on: the JSON report would gain that warning, and a run
under `-W error` would fail where it passed before. In `xunit1` they do not
warn. The reader and the reason lookup read `xunit1` as they read `xunit2`,
teardown expected failures included.

pytest keeps only the last `--junitxml`, so a second option would replace a
caller's report. Whether the run may add one is decided from text alone by
`scripts/ci/lib/testing/pytest_junit_plan.py`, which runs none of the
caller's code. It looks for `junitxml`, `junit-xml` and `junit_family` in:

- the pytest arguments (`extra-args`, `test-path`, `markers`);
- `PYTEST_ADDOPTS`;
- every `@argfile` named in the arguments or in a configuration file's
  `addopts`, including nested files (one argument per line, relative to
  the working directory);
- the file given with `-c` or `--config-file`, including forms such as
  `-qc custom.ini` and `-qccustom.ini`;
- every `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`,
  `pyproject.toml`, `tox.ini` and `setup.cfg` in the working directory, in
  the directory of each path argument, and in all their parents.

Then:

- **No mention anywhere:** the run adds its report as above.
- **Only plain `--junitxml`/`--junit-xml` options** in the arguments,
  `PYTEST_ADDOPTS` or their argfiles, before any `--`: the run adds nothing and
  the parse step reads the caller's file, at the path of the last such
  option (resolved as pytest resolves it: `~` and `$VAR` expanded, relative
  to the working directory). It is read when it did not exist before the run,
  or when the run made it newer than its own earlier timestamp. For a
  symbolic link, the comparison uses the target file's timestamp.
- **Anything else**, including a mention in a configuration file or its
  argfiles, a `junit_family` choice, `-p no:junitxml`, `-o addopts=...` or
  an unreadable file. The run adds nothing, logs one line saying why, and
  takes reasons from the JSON report. This also applies when the check
  runs on Python 3.10 and finds possible argfiles in TOML, because that
  version lacks the standard library TOML parser.

**Set `junit-reasons: false` if a plugin adds `--junitxml` during pytest
startup** (`pytest_load_initial_conftests`). The text check cannot see this
option. With the default setting, pytest keeps the last `--junitxml`.

- If the plugin **appends** its option, pytest writes the project's report
  with the run's `junit_family=xunit1` setting. The step logs that its own
  report is missing. A project using the default `xunit2` now gets `file`
  and `line` attributes on `<testcase>`. The `record_property` warning
  disappears from the JSON report. Under `-W error` this can change the
  exit code from 1 to 0 and the reported result from failure to success.
- If the plugin **prepends** its option, pytest writes only the run's
  report. It leaves the project's file unwritten.

Turning the input off leaves both the plugin's path and the project's
JUnit family alone. Moving the run's options to the front of
`PYTEST_ADDOPTS` gives the same ordering in both cases (pytest 7.4 to 9.0).

pytest finds its configuration from the arguments. Setting `--rootdir`
alone does not make pytest read an ini file in that directory.

**Projects that run pytest themselves** and call the parser directly can pass
their own JUnit report as `JUNIT_FILE`, or add this hook to the root
`conftest.py` so the JSON report keeps the reason (source 2 above):

```python
import pytest


@pytest.hookimpl(wrapper=True, optionalhook=True)
def pytest_json_runtest_stage(report):
    stage = yield
    reason = getattr(report, "wasxfail", None)
    if isinstance(stage, dict) and isinstance(reason, str):
        if reason.startswith("reason: "):
            reason = reason[len("reason: "):]
        stage["wasxfail"] = reason
    return stage
```

`pytest_json_runtest_stage` is a first-result hook: pytest-json-report's own
implementation builds the stage dictionary, and a plain implementation that
returns a dictionary replaces it, losing the stage `outcome` the parser needs.
The wrapper adds one field to the dictionary that implementation built.
`optionalhook=True` keeps pytest from stopping with "unknown hook
'pytest_json_runtest_stage'" in a run where pytest-json-report is not loaded.
The prefix `reason:` and the space after it, which pytest 8.0 puts on some
reasons, are removed as pytest's JUnit writer removes them, so both sources
give the same text. Both forms here were checked with pytest-json-report
1.5.0 on pytest 7.4, 8.0 and 9.0, with the plugin loaded (the reasons reach
the results) and without it (the run is unaffected). When both sources are
present the JUnit report wins (source 1). `wrapper=True` needs pluggy 1.2 or
newer; with an older pluggy, use the old-style wrapper:

```python
import pytest


@pytest.hookimpl(hookwrapper=True, optionalhook=True)
def pytest_json_runtest_stage(report):
    outcome = yield
    stage = outcome.get_result()
    reason = getattr(report, "wasxfail", None)
    if isinstance(stage, dict) and isinstance(reason, str):
        if reason.startswith("reason: "):
            reason = reason[len("reason: "):]
        stage["wasxfail"] = reason
```

### Who reads what

- **Aggregate jobs** (`python` / `rust` / `node`): always download this call's
  documents, by exact name for a single version
  (`<prefix>-results-<version>`, so two single-version siblings on different
  versions stay invisible to each other) or by `<prefix>-results-*` with the
  by-name matrix check for a multi-version call (#803). The workflow-level
  `tests-passed` / `tests-failed` / `tests-total` / `tests-xfailed` /
  `tests-xpassed` (#1702) / `coverage-percent` / `passed` outputs are the
  aggregate's, for a single version and a matrix
  alike. The shell reusable's two paths (single job, sharded aggregate) each
  write and upload the document themselves.
- **`reusable-publish-test-summary.yml`**: new inputs
  `results-artifact-pattern` and `results-expected-count`. When the pattern
  is set the job downloads the documents and renders the totals comment from
  them; a missing, miscounted or malformed document fails the job rather than
  posting an empty comment. Without the pattern the `tests-*` /
  `coverage-percent` inputs render as before (direct callers are unaffected).
  The rich coverage path (`rich-coverage-comment`) is unchanged.
- **`reusable-required-check.yml`**: optional `results-artifact-pattern` /
  `results-expected-count`. When set, the gate downloads the documents and
  fails unless every one validates and reports `status: passed`, on top of
  the `upstream-result` / `passed-output` checks.
- **`reusable-coverage.yml`**: `coverage-percent` output and the fallback
  totals comment come from the document the coverage job writes.

### Conformance

`tests/bats/unit/lib/testing/test_results_contract.bats` runs every parser
fixture under `tests/fixtures/{pytest,vitest,playwright,junit,rust,security}`
through its wrapper and the schema, plus negative fixtures under
`tests/fixtures/results/`. The validator is a small jq interpreter of the
schema file itself (`type`, `properties`, `required`, `additionalProperties`,
`enum`, `minimum` / `maximum`, `minLength` / `maxLength` (characters),
`pattern`, `items`, `maxItems`, local `$ref` without siblings); the whole
schema file is preflighted before every validation, so any other keyword
anywhere in it is a hard error and the schema cannot grow a construct that
silently validates nothing. This was chosen over pinning a JSON Schema CLI
under the `versions.env` digest pattern (#1113): the contract
is one flat object, jq is already on every runner and in every tooling
checkout, and a pinned validator would have added a download plus two digests
to every test job for a check that takes ten lines of jq. Should v2 need
`oneOf` or formats, pin a validator then.

A consumer can validate its own run with the same library:

```bash
source .lgtm-ci-tooling/scripts/ci/lib/testing/results.sh
results_v1_validate results-download/python-results-3.12/results.json
```

## Fork PR summaries and reports

PR summaries and reports are skipped automatically on fork PRs (`head.repo.fork == true`).
This is enforced in `scripts/ci/actions/post-pr-comment.sh` and workflow `if`
conditions.

## Rustume example

Tag/release pipelines should call lint-only reusables (no `pull-requests: write`):

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
    with:
      tooling-ref: "<sha>"
      job-name: "🛠️ Lintro Code Quality & Analysis"
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        api.github.com:443
        ghcr.io:443
        api.osv.dev:443
        semgrep.dev:443
        metrics.semgrep.dev:443
```

Pull-request pipelines with comments call both reusables directly:

```yaml
jobs:
  quality:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-quality-lint.yml@<sha>
    permissions:
      contents: read
      packages: read
    with:
      tooling-ref: "<sha>"
      job-name: "🛠️ Lintro Code Quality & Analysis"
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        api.github.com:443
        ghcr.io:443
        api.osv.dev:443
        semgrep.dev:443
        metrics.semgrep.dev:443

  publish-quality-summary:
    needs: quality
    if: >-
      !cancelled()
      && github.event_name == 'pull_request'
      && github.event.pull_request.head.repo.fork == false
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-quality-summary.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
    with:
      exit-code: ${{ needs.quality.outputs.exit-code }}
      tooling-ref: "<sha>"

  rust-build:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-rust-build.yml@<sha>
    permissions:
      contents: read
    with:
      tooling-ref: "<sha>"
      job-name: "🔨 Build Check"
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        static.rust-lang.org:443
        crates.io:443

  rust-coverage:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-rust-test.yml@<sha>
    permissions:
      # actions: read — the aggregate job's artifact-availability wait (#803)
      actions: read
      contents: read
      pull-requests: write
    with:
      tooling-ref: "<sha>"
      job-name: "🦀 Rust Coverage"
      coverage: true
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        api.github.com:443
        static.rust-lang.org:443
        crates.io:443

  web-coverage:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-node-custom.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
    with:
      tooling-ref: "<sha>"
      job-name: "🌐 Web Coverage"
      working-directory: apps/web
      package-manager: bun
      test-command: bun run test:coverage
      coverage: true
      publish-test-summary: true
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        registry.npmjs.org:443
```

## External verification

Every structural defect in lgtm-ci's history was found by a consumer after
release, never by the repository's own tests (#279, #294, #412/#420, #935, #995):
BATS asserts YAML shape and shell behaviour, but cannot observe
GitHub's action-path resolution, the harden-runner pre/post hooks,
cross-repository context or permission validation. Internal lgtm-hq callers
mask these because they share the owner and pass `tooling-ref`.

### The fixture

[`TurboCoder13/lgtm-ci-consumer-fixture`](https://github.com/TurboCoder13/lgtm-ci-consumer-fixture)
is a public repository outside the `lgtm-hq` org that consumes lgtm-ci only
through `uses: lgtm-hq/lgtm-ci/.github/workflows/<file>.yml@<sha>` and the
direct `lgtm-hq/lgtm-ci/.github/actions/<name>@<sha>` form, pinned to one
exact SHA in every workflow file, with **no `tooling-ref`** and **no copied
lgtm-ci files** (its `scripts/check-no-vendoring.sh` enforces that). Its
`scripts/pin.sh <sha>` rewrites every pin; the README records every
before/after run. What each workflow proves:

<!-- markdownlint-disable MD013 -- evidence table -->

| Fixture workflow                                                                                                                            | Proves                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | Role                                                                                                           |
| ------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `python.yml`, `retry.yml`, `perms.yml`                                                                                                      | Python reusable at an exact SHA with no `tooling-ref` (#995); documented-minimum caller permissions parse (#735/#736); two-leg matrix drives the artifact-availability wait (#803); frozen `uv sync` (#1021)                                                                                                                                                                                                                                                                                                                                          | gate                                                                                                           |
| `node-bun.yml`, `node-npm.yml`, `node-pnpm.yml`                                                                                             | Each package manager installs only its own toolchain and leaves every lockfile untouched (#1077)                                                                                                                                                                                                                                                                                                                                                                                                                                                      | gate                                                                                                           |
| `rust.yml`, `verify-fresh-install.yml`, `vuln-suppression.yml`                                                                              | cargo-nextest, cargo-llvm-cov and osv-scanner install from digest-verified archives under block-mode egress (#1096)                                                                                                                                                                                                                                                                                                                                                                                                                                   | gate                                                                                                           |
| `siblings.yml`, `rust-build-siblings.yml`                                                                                                   | Sibling calls in one run get namespaced artifacts (`artifact-prefix`, #752/#1091) and namespaced concurrency groups (#1076)                                                                                                                                                                                                                                                                                                                                                                                                                           | gate                                                                                                           |
| `egress.yml`                                                                                                                                | The default preset reaches harden-runner's pre hook (a `quality` host is allowed); a host only another preset has (`rubygems.org`) and the replace list are denied (#913)                                                                                                                                                                                                                                                                                                                                                                             | gate                                                                                                           |
| `actions-direct.yml`, `build-python-direct.yml`                                                                                             | Direct composite path with no lgtm-ci checkout: nested `uses:` resolve (#1075), default-branch preflight on a shallow tag checkout (#1087)                                                                                                                                                                                                                                                                                                                                                                                                            | gate                                                                                                           |
| `coverage-lcov.yml`, `playwright.yml`                                                                                                       | Line-only LCOV through `reusable-coverage` (#1078); Playwright report artifact holds HTML + JSON + JUnit (#804)                                                                                                                                                                                                                                                                                                                                                                                                                                       | gate                                                                                                           |
| `e2e-matrix.yml`                                                                                                                            | `reusable-test-e2e-matrix` with `shards: 2`: every matrix key is an array, so both shard legs start and each runs a test (#1446)                                                                                                                                                                                                                                                                                                                                                                                                                      | gate                                                                                                           |
| `python-private-dep.yml`                                                                                                                    | Private git dependency in an uninstalled group does not break a frozen install (#1021)                                                                                                                                                                                                                                                                                                                                                                                                                                                                | gate                                                                                                           |
| `rust-release-build.yml`                                                                                                                    | Default `reusable-build-rust-binaries` matrix builds and runs a Windows binary (#1076)                                                                                                                                                                                                                                                                                                                                                                                                                                                                | gate                                                                                                           |
| `app-token-probe.yml`, `sbom-release-upload.yml`                                                                                            | Scoped App-token reach (#849); SBOM assets attached to a disposable prerelease that the run deletes again (#935)                                                                                                                                                                                                                                                                                                                                                                                                                                      | informational, expected `success`                                                                              |
| `verify-negative.yml`, `playwright-negative.yml`                                                                                            | Negative-by-design: a wrong tool digest refuses to install (#1096); the failure-path Playwright artifact still carries the report (#804)                                                                                                                                                                                                                                                                                                                                                                                                              | informational, expected `failure`; dispatched by its probe                                                     |
| `docker-scan-failure.yml`                                                                                                                   | Negative-by-design (#1081): the Docker multi-platform facade with `scan-exit-code: "1"` on an image with known HIGH/CRITICAL findings fails, and its verify job asserts both `trivy-<slug>` analyses (from its own workflow) still reached code scanning                                                                                                                                                                                                                                                                                              | informational, expected `failure`; dispatched by its probe                                                     |
| `perms-negative.yml`                                                                                                                        | An under-permissioned caller is rejected at parse time                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | informational, expected `startup_failure`; dispatched by its probe                                             |
| `perms-negative-node.yml`, `perms-negative-shell.yml`, `perms-negative-rust.yml`, `perms-negative-docker.yml`, `perms-negative-recover.yml` | The Node, shell, Rust, Docker multi-platform and release-recover facades, called with only the read scopes their read-only entry points need, are rejected at parse time, before any job starts or anything is published (#1081)                                                                                                                                                                                                                                                                                                                      | informational, expected `startup_failure`; no probe yet, so the canary dispatches each directly                |
| `readonly-node.yml` (and one `readonly-<family>.yml` per further variant)                                                                   | The generated read-only variant (`reusable-*-run.yml`, #1081) runs green with read scopes only, and its check job asserts the tests ran. One workflow per variant, so a candidate that predates a variant loses only that gate (`not_applicable`). `readonly-shell.yml`, `readonly-rust.yml` and `readonly-docker.yml` are expected gates, as are the Docker facade's `docker-facade-validate.yml`, `docker-publish.yml` (push to the fixture's GHCR package, keyless Cosign) and `docker-orchestrator.yml` (`reusable-docker.yml` with `runner-map`) | gate                                                                                                           |
| `recover.yml`                                                                                                                               | Release recovery end to end (#1081): the run is its own source run (attested artifact, a non-prerelease release missing that asset); the read-only plan entry must report `github-release` missing, a facade dry run must publish nothing, the facade's live resume must upload the asset, and the run deletes its release and tag                                                                                                                                                                                                                    | gate                                                                                                           |
| `docker-scan-failure-probe.yml`                                                                                                             | Dispatches `docker-scan-failure.yml` and is green exactly when its builds failed on Trivy findings and its verify job proved the SARIF still reached code scanning (#1081)                                                                                                                                                                                                                                                                                                                                                                            | gate                                                                                                           |
| `verify-negative-probe.yml`, `playwright-negative-probe.yml`, `perms-negative-probe.yml`                                                    | Each dispatches its negative on the same ref and asserts the designed failure: run conclusion plus job evidence (the `digest mismatch` annotation in both digest jobs; the failing e2e job next to a green report-verdict job; zero jobs for the parse-time rejection). Green exactly when the negative failed as designed; after a pass it deletes the red negative run, keeping its jobs and annotations in the probe's summary and `negative-evidence` artifact                                                                                    | informational, expected `success`                                                                              |
| `tooling-app.yml`                                                                                                                           | Tooling App credential (#1622): with the App pair the token is minted, used by the tooling checkout and revoked; with no secret both App steps skip and the checkout falls back to `github.token`                                                                                                                                                                                                                                                                                                                                                     | informational, expected `success` (needs the owner-held App secrets)                                           |
| `tooling-app-negative.yml`, `tooling-app-negative-probe.yml`                                                                                | Only the App client ID forwarded: the check step fails with `incomplete tooling App credential` before any mint or tooling checkout; the probe asserts that and deletes the red run                                                                                                                                                                                                                                                                                                                                                                   | negative: informational, expected `failure`, dispatched by its probe; probe: informational, expected `success` |
| `release-version-pr.yml`, `release-benign-hook.yml`, `release-tamper-hook.yml`                                                              | `reusable-release-version-pr` from outside the org with the fixture's single-repo App: version PR, well-behaved hook, tampering hook stopped (#849). The three share one fixture concurrency group (concurrent dispatch cancels one) and every success opens a version PR a human closes, so the canary lists them as `not_dispatched` and runs them only with `CANARY_INCLUDE_MANUAL=true`                                                                                                                                                           | manual                                                                                                         |

<!-- markdownlint-enable MD013 -->

`starter-python.yml` (the verbatim `examples/ci-python.yml`) runs on the
fixture's own pushes and has no `workflow_dispatch`, so the canary does not
dispatch it. `build-python-direct.yml` enforces the on-default-branch
preflight only on the fixture's `main` and tags: a canary branch commit is
by construction not on `main`, so on `canary/<sha>-<run-id>-<attempt>` the probe proves the
direct build path and the shallow-checkout handling, and the on-main check
is proven by the fixture's own pushes.

### The canary

`.github/workflows/external-consumer-canary.yml` runs the whole fixture
against one lgtm-ci candidate from inside lgtm-ci. Because GitHub forbids
expressions in `uses:`, the fixture cannot take the candidate as an input;
`scripts/ci/actions/external-canary.sh` instead:

1. resolves the candidate ref to a full SHA;
2. reads every fixture workflow from the fixture's `main`, rewrites each
   lgtm-ci pin to the candidate (the same pattern as the fixture's
   `scripts/pin.sh`), refuses any lgtm-ci reference that is not then pinned
   to the candidate, and commits the result through the git data API as the
   branch `canary/<sha>-<run-id>-<attempt>`, using `GITHUB_RUN_ID` and
   `GITHUB_RUN_ATTEMPT` so retained refs never block a retry of the same SHA.
   Local invocations use a timestamp and PID in place of the run ID.
   The fixture's `main` is never written;
3. looks up every lgtm-ci path each dispatchable fixture workflow
   references (`.github/workflows/<file>.yml`, `.github/actions/<name>`;
   push-only `starter-python.yml` is not checked) at the candidate through
   the contents API, deciding presence from the HTTP status (#1128), and
   every `with:` input it passes to an lgtm-ci reusable against that
   reusable's `workflow_call` inputs at the same refs (#1134): GitHub refuses
   a run that passes an undeclared input, so a new input the fixture adopts
   (such as `concurrency-scope`) would otherwise fail every older candidate,
   and a removed input is a consumer-breaking change. A path or input missing at the
   candidate is looked up at the candidate's merge base with `main`
   (compare API): present there means the candidate deletes or renames a
   public interface, reported `removed_by_candidate`, which fails the canary
   whatever the workflow's role; missing there too but present on `main`
   means it landed after the candidate branched, reported `not_applicable`
   (not dispatched, not a failure, the summary suggests a rebase). A path
   missing everywhere is dispatched as usual and the run reports it. A
   failed lookup fails the canary before any dispatch;
4. dispatches every gate and informational fixture workflow that declares
   `workflow_dispatch` on that branch (the fixture's `push` triggers are
   limited to `main`, so creating the branch starts nothing by itself);
   manual workflows are listed as `not_dispatched`. A negative-by-design
   workflow with a `<name>-probe.yml` is not dispatched directly: its row
   reads `via_probe` and the probe carries the verdict. A run that fails by
   design is red on the fixture's Actions page, a job calling a reusable
   cannot take `continue-on-error`, and a parse-time rejection cannot be
   caught inside its own run, so the assertion has to live in a second
   workflow. A probe inherits a `not_applicable` or `removed_by_candidate`
   verdict from its negative, and a negative whose probe is not dispatched
   is dispatched directly. A run that dispatches nothing at all (every
   workflow `not_applicable`) warns that nothing was exercised;
5. admits workflows with a rolling limit of six dispatched workflows,
   including queued ones (`CANARY_MAX_IN_FLIGHT`). A 1,500-second queue
   budget (`CANARY_QUEUE_TIMEOUT_SECONDS`) starts before admission: workflows
   still awaiting admission, run discovery, or their first actual job start
   when it expires are `queued-timeout`, with an `inconclusive` verdict that
   blocks gates (non-zero exit), never a pass or a product failure.
   These rows mean the candidate was **not exercised**, not that it passed.
   For dispatched workflows, this classification requires the latest run-list
   fetch to succeed; an outage at the queue deadline is `monitoring_failed`,
   which fails gates and remains informational for informational workflows.
   Each started workflow gets a separate 1,500-second execution budget
   (`CANARY_TIMEOUT_SECONDS`) from its earliest job's `started_at`, queried
   through the jobs API; workflow `run_started_at` includes queue time and
   is not used. A run GitHub never starts (still `queued` with no job) is
   dispatched once more within the same queue budget; see "Runs that never
   start" below. Execution expiry remains `timeout` and fails gates. This
   bounds scheduling plus execution to about 50 minutes with the defaults,
   within the 55-minute job timeout and one-hour fixture token lifetime.
   A failed dispatch response is ambiguous: polling keeps its slot and checks
   complete workflow-run listings (at most ten pages / 1,000 runs) within the
   original queue budget. Only one observed run on the exact owned branch,
   immutable fixture commit, workflow path and dispatch event, created between
   the pre-POST timestamp and the current poll, can supply its actual conclusion
   and URL. Missing, duplicate, stale, foreign, malformed, incomplete or unreadable
   evidence remains `dispatch_failed` and blocks gates even with the informational
   override. A matched run keeps the normal execution budget and real failure
   semantics. The summary preserves the original API diagnostic. Dispatch writes
   are never replayed because an ambiguous response could create duplicate runs;
6. writes a table (workflow, role, expected, conclusion, verdict, run URL) to
   the job summary, requests cancellation of its own unfinished fixture
   runs on every exit path (including probe children), and deletes its branch
   only after every attempted dispatch is visible and all runs on the owned
   ref are terminal. Unsettled, late-visible, or unqueryable runs retain the
   ref with a warning so pending jobs can still resolve it. A journal under
   `runner.temp` lets an `if: always()` cleanup step retry after cancellation.
   Cleanup also best-effort prunes other `canary/<sha>-*` refs for the same
   candidate, without cancelling their runs: the owning lgtm-ci workflow run ID
   and attempt are parsed from `canary/<sha>-<run-id>-<attempt>`. The exact attempt
   must have `status: completed` from
   `repos/lgtm-hq/lgtm-ci/actions/runs/<run-id>/attempts/<attempt>`; fixture run
   visibility alone cannot establish that the owner is finished. At least one
   fixture run must also be visible, and every fixture run on that exact ref
   (including probe children) must be terminal. Active owning attempts,
   unparsable refs, empty listings, failed lookups, and refs for other SHAs are
   left untouched. The owned ref still uses the dispatch journal rule above.
   `CANARY_KEEP_BRANCH=true` disables deletion of both owned and stale refs.
   The fixture uses the full ref for dispatch, probe children, and concurrency;
   no exact `canary/<sha>` name is assumed.
   New pushes cancel the previous canary for the same PR; different PRs keep
   separate concurrency groups. The canary fails when any **gate** workflow
   did not succeed (a `not_applicable` gate does not block; an
   `inconclusive` gate does)
   or any workflow is `removed_by_candidate`. Informational rows are
   compared with their expected conclusion and flagged `unexpected`, but
   never fail the run. The gate set is a fixed list in the script: a gate the
   fixture no longer exposes for dispatch is reported `not_dispatchable` and
   fails the canary, and a fixture workflow the script has never seen is a
   gate (fail closed).

With `CANARY_RETRY_INFRA=true` (default), a gate is re-dispatched at most once
after `startup_failure`, or after `failure` when the paginated jobs API proves
every failed job's first failed step was `Set up job`, `Pre Harden runner`,
`Harden runner`, `Checkout*`, or `Prepare .* Matrix`, with only skipped or
unconcluded steps afterward.

A `failure` inside an lgtm-ci step is retried only on a confirmed
infrastructure signature (#1475), read from the failed job's check-run
annotations (`GET /repos/{owner}/{repo}/check-runs/{job_id}/annotations`; a
job's id is its check-run id). Every failed job must have exactly one failed
step, named as the signature entry names it, and the job's failure annotations
must be exactly the signature's message plus at most GitHub's generic
`Process completed with exit code N.`. Annotations carry no step reference, so
that rule is what ties the message to the failed step: any other failure
annotation, from any step, fails closed. So does any job in the run that
ended `timed_out`, `cancelled`, `action_required` or not at all: no
signature explains it, and a retry could hide it. The one exception to the
failed-step rule is an entry in `CANARY_INFRA_DOWNSTREAM_STEPS`
(`scripts/ci/canary/runs.sh`), which names a fixture workflow file, job and
step that only report another job's failure:

- in the `check` job of each Docker gate fixture (`docker-publish.yml`,
  `readonly-docker.yml`, `docker-facade-validate.yml`,
  `docker-orchestrator.yml`) and of `e2e-matrix.yml`, the step that asserts
  only the reusable's result (product assertions run in a later step that is
  never excused);
- the e2e-matrix `Merge reports` step (job `e2e-matrix / Merge Reports`).

Each excused job must carry no failure annotation besides the exit-code line,
and the same step name in any other workflow or job is not excused. At least
one job must carry a signature, and
the canary reads the annotations of at most five jobs per run. The signatures
live in one list, `infra_canary_signatures` in
`scripts/ci/lib/infra-signatures.sh`. Each entry names the run it was seen in:

| Label                 | Failed step                                                                                                                                          | Annotation message (exact)                                                             | Seen in fixture run                                                               |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `docker-readiness`    | `Wait for hardener Docker readiness`                                                                                                                 | `Docker info timed out after harden-runner initialized (10s deadline + 2s kill grace)` | 43070043408 (lgtm-ci run 43069706743)                                             |
| `apt-mirror`          | `Install musl toolchain`, `Install Playwright browsers`, `Install kcov for coverage`, `run-playwright (direct)`, `Run Playwright` (e2e-matrix shard) | `apt could not reach a package mirror (DNS or network failure) after all retries`      | raw apt DNS failures in 43037513862, 43038650658, 43039395926 (before the helper) |
| `playwright-download` | `Install Playwright browsers`                                                                                                                        | `Playwright browser install timed out twice (<N>s per attempt)`                        | hang in 43557274435; message confirmed in 43572970694 (ubuntu, macOS)             |
| `apt-install-timeout` | `run-playwright (direct)`                                                                                                                            | `apt-get install timed out (<N>s per attempt, <M>s per helper run)`                    | 44502323850, 44522476762, 44524211464, 44714808270, 44725802818, 44743903836      |

`apt-mirror` is the one `::error::` that `scripts/ci/lib/apt_helper.py`
(#1432) prints when apt still cannot reach a mirror after its bounded
retries; a test keeps the pattern equal to the helper's
`NETWORK_ERROR_MESSAGE`. apt's own output (`E: Failed to fetch <url>
Temporary failure resolving '<host>'`) is plain text, not an annotation, so a
step that calls apt without the helper is still reported as `❌ gate failed`.
The helper prints it only when the install or update itself ended on a DNS
or network error, never for a package that fails to configure or a bad
name. When an e2e-matrix shard dies on apt, it uploads no report, so its
`Merge Reports` job (`if: always()`) fails too: the merge checks every shard
against the expected matrix. It gets the test job's result (`test-result`),
so with a failed test job each missing report is a `::warning::` and the
`Merge reports` step fails with only GitHub's exit-code annotation. That step
is a downstream entry, so the retry still applies. A missing report after a
green test job, or a malformed or inconsistent report from a leg that ran,
is an `::error::` and blocks the retry. Each failed shard and
downstream job costs one of the five annotation reads, so a run where more
than three shards fail is not retried.

`playwright-download` is the `::error::` that `playwright_install_with_retry`
(`scripts/ci/lib/testing/playwright_runner.sh`, #1563) prints when both
bounded browser download attempts hit their per-attempt timeout; a test keeps
the pattern equal to that message. A download that exits with an error (on
either attempt) prints `Playwright browser install failed twice (timeout or
error)` instead, which is not a signature: a bad browser name or an
unsupported version fails the same way every time. If the step's own
`timeout-minutes` backstop fires first, GitHub's timeout annotation is not a
signature either, so that run is not retried.

`apt-install-timeout` is the `::error::` that `scripts/ci/lib/apt_helper.py`
prints (`TIMEOUT_ERROR_MESSAGE`, #1571) when every `apt-get install` attempt
hit its deadline; a test keeps the pattern equal to that message. The entry
is keyed on the step `run-playwright (direct)`, like every entry on its step
name and not on a workflow; today only the consumer fixture's
`actions-direct.yml` (job `playwright`) has that step. In all six runs listed
there, the archive mirror sent the 21.9 MB of Playwright's nine font packages at
about 30 to 120 kB/s, while the same job downloads them in 0 to 17 s from a
healthy mirror (#1697). That job runs without harden-runner, so the helper
leaves the runner image's own mirror list in place, and apt fails over
between its mirrors on errors, not on a slow transfer. The canary reads no
log, so a slow mirror and a candidate change that makes the install hang read
the same: the first occurrence gets the one retry, and a second one in the
same canary is a gate failure, as for the harden-runner agent labels below.
The `did not start` variant (the budget spent before the install) and
`apt-get update timed out` are not signatures. The repeat rule needs the same
kind of label in both runs: `apt-install-timeout` twice, or a harden-runner
agent label twice. When the first run fails on one and the retried run on the
other (an agent failure, then the apt timeout, or the reverse), that is two
different infrastructure causes, and the row is _inconclusive_, which blocks
the canary like any inconclusive gate: it is never a pass.

The canary handles a fixture job whose harden-runner agent did not start
(#1616), or whose verify step refused harden-runner's eBPF fallback agent
(#1668), as the one exception to the one-failed-step rule (labels
`harden-runner-agent-startup` and `harden-runner-agent-ebpf`, rules in
`scripts/ci/lib/infra-signatures.sh`). The first failed step must be
`Verify harden-runner agent`, and every step before it must be `Set up job`,
`Pre Harden runner` or `Harden runner`, so no job step ran before the
failure. Later `always()` steps may fail, because nothing was checked out.
The job's only own annotation must be
`agent.service is not active; egress is not enforced` (start-up) or
`harden-runner installed its eBPF fallback agent; only the standard agent is
trusted` (eBPF), with at most one exit-code line per step that ran from the
verify step on. A continue-on-error step leaves its own exit-code line even
when it concludes `success`. Seen in fixture runs 44549619441 (actionlint)
and 44546927992 (docker arm64, where `Summarize blocked egress` also
failed). In an aggregate job, the reusable test workflows' `always()` step
`Fail if any matrix leg failed` also fails after the verify step; its own
message is allowed once, and only then (fixture runs 44141287243 and
43995921467). A matrix leg that really failed is a failed job of its own and
blocks the retry. The pinned agent exits when one allowed host fails to
resolve at start: a transient answer, SERVFAIL (`status 2`) or REFUSED
(`status 5`), or a permanent one, NXDOMAIN (`status 3`) for a host that does
not exist. The auto re-run requires the SERVFAIL or REFUSED line in
harden-runner's own output or the verify step's own output in the job log,
or, for the eBPF agent, harden-runner's TLS-status fallback line in its
pre-step. The canary reads no job logs (their storage host is outside its
egress allowlist), so it cannot tell the causes apart: the first occurrence
gets the one infrastructure retry, and when the retried run fails with
either label too, the gate fails. With the start-up label on the retried run
the message is "harden-runner agent start-up failed in both runs; a
candidate change (for example an allowed host that does not resolve) is the
likely cause"; with the eBPF label it is "harden-runner agent failed at job
start in both runs, the second time because harden-runner installed its
eBPF fallback agent, which is never trusted; its TLS-status check keeps
failing, or TLS inspection is enabled for the owner". Another verify
message, such as `agent.status is not Initialized after 60s`, is never
matched.

A failed end-of-job `Recheck harden-runner agent` step (the agent stopped
enforcing mid-job) is a real failure, in the canary and in the auto re-run:
the annotation is what a step that changed DNS or enforcement state
produces. Its known benign cause, harden-runner's TLS-status fallback to its
eBPF agent (fixture run 44565576621), no longer reaches it: the verify step
refuses that agent at job start (#1668).

When a reusable test workflow's prepare job fails on the harden-runner agent,
its aggregate job (`needs: [prepare, test]`, `if: always()`) fails too, on
its prepare gate. The canary excuses that aggregate job (#1670,
`scripts/ci/canary/prepare-gate.sh`; fixture runs 43858549864 and
43886292079 of `siblings.yml` and 43924199865 of `verify-fresh-install.yml`)
only when all of these hold:

- Its name is `<caller> / Aggregate <family> Results` for the family
  `Python`, `Rust` or `Node.js`, and no other job in the run has that name.
- Exactly one job in the run, whatever its conclusion, is named
  `<caller> / Prepare <family> Matrix`, with the same caller. The family is
  the same, except that `Node.js` pairs with `Node` (the six reusable test
  workflows have no other pair of differing names). That job failed with the
  harden-runner agent shape above, so its annotations must prove
  `harden-runner-agent-startup` or `harden-runner-agent-ebpf`. A prepare job
  with any other signature (the table above) does not excuse its aggregate.
- Its steps, in number order, are exactly these:
  - `Set up job`, `Pre Harden runner`, `Harden runner` and
    `Verify harden-runner agent`, each `success`;
  - `Fail on unknown egress-preset`, `skipped`;
  - `Fail if matrix preparation did not succeed`, `failure`;
  - any number of steps, each `skipped` (checkouts, tooling, aggregation);
  - `Fail if any matrix leg failed`, `failure`;
  - `Recheck harden-runner agent`, `Post Harden runner` and `Complete job`,
    each `success`.

  A completed job reports a step that did not run as `skipped`, so an
  unconcluded step fails closed.

- Its failure annotations are, exactly, the message
  `Matrix preparation concluded 'failure'; failing the check.` once, the
  message
  `A matrix test leg failed or its results could not be aggregated; failing the check.`
  once, and at most two exit-code lines.
- The candidate changes none of these paths against its merge base with
  main (a renamed or copied file counts under its old and its new name):
  - every file under `.github/workflows/` and `.github/actions/`, so
    workflow-level `env`, `defaults`, `permissions` and `on` are covered,
    whichever reusable a job's display name claims;
  - the scripts behind the steps an excused aggregate job runs:
    `scripts/ci/bootstrap/verify-harden-runner-agent.sh`,
    `scripts/ci/bootstrap/recheck-harden-runner-agent.sh` and
    `scripts/ci/bootstrap/fail-unknown-egress-preset.sh`. Those steps run
    only inline copies generated from them and the pinned harden-runner
    action. A test derives this list from the six reusable test workflows:
    it fails on any local action (`uses: ./...`, quoted or not), any action
    not pinned by a full commit SHA, a `uses:` value written on the next
    line or as a block scalar, and any token in those steps that looks
    like a repository file (a `.sh`, `.py` or `.bash` path, or a path under
    `scripts/`, `tools/`, `bin/`, `hack/`, `lib/` or `.github/`) other than
    these three scripts;
  - the canary's classifier and everything its process sources: all of
    `scripts/ci/canary/`, `scripts/ci/actions/external-canary.sh`, and the
    four libraries under `scripts/ci/lib/` that process sources
    (`infra-signatures.sh`, `log.sh`, `github/output.sh` and `cosign.sh`;
    other libraries there are not watched). A test walks every
    `source` and `.` from the entrypoint and `scripts/ci/canary/`
    transitively and fails when a sourced file is not watched, or when a
    `source` line has a form it cannot resolve, or when one of those files
    runs repository code another way (`eval`, `BASH_ENV`, a shell or
    interpreter started on a file, `jq -f`, `exec` of a command).

  Paths match as exact names or, for an entry ending in `/`, as prefixes;
  nothing from the API becomes a pattern. The canary reads the changed files
  from one compare call (`GET /repos/{owner}/{repo}/compare/main...<candidate>`
  on `api.github.com`, with the token and egress it already has). GitHub
  returns the whole file list on that first page, up to 300 files. The rule
  fails closed (no excuse) on any of these:
  - an API error, or a candidate SHA that is missing or not a full SHA;
  - a response that is not exactly one JSON value, or not an object;
  - a missing or malformed merge-base SHA;
  - `total_commits` that is not an integer from 0 to 250;
  - `files` missing, not a list, or with 300 or more entries;
  - a file entry that is not an object, has an empty or non-string
    `filename`, or a `status` outside GitHub's documented set (`added`,
    `removed`, `modified`, `renamed`, `copied`, `changed`, `unchanged`);
  - a `renamed` or `copied` entry without a non-empty string
    `previous_filename`, or any entry whose `previous_filename` is present
    but not a non-empty string.

  A candidate already on main compares with no files and passes.

Every other failed job in the run must carry a signature or be an excused
job, as above, and each aggregate job's annotation read counts toward the
five reads; the compare call is made once per classification, on top of
them. The aggregate job carries no label: the run is reported with its
prepare job's agent label, so an agent label on the retried run too is a gate
failure. A test pins the step order, both gate steps and the `needs` and
`if` lines of the aggregate job in all six reusable test workflows.

What this means, and where it stops:

- A pull request that changes any workflow, any action, one of the listed
  scripts, the classifier or a library the classifier sources gets no
  excuse from this rule until the change is on main; its aggregate failure
  stays a product failure.
- The step names, conclusions and annotations the rule reads come from the
  candidate's own workflows, and the jobs API shows no step body. The
  changed-files rule is part of the canary script, which runs from the pull
  request head, so the candidate's classifier is still the code that decides.
  Watching the classifier's own files means a pull request that edits it
  cannot use this excuse on itself, but a reviewer is what catches such an
  edit: this rule narrows the excuse, it is not a trust boundary.
- An excuse never turns a gate green: it buys one automatic retry, and the
  same agent failure on the retry is a gate failure.

A fixture `check` job whose one step asserts both the reusable's result and
product outputs, such as `readonly-node.yml`'s, is never excused: its
exit-code line does not show which assertion failed.

The apt helper's deadline message (`apt-get <update|install> timed out
(<call>s per attempt, <total>s per helper run)`, #1571) is not a signature
yet: one is added only after the exact message has been seen in a real run.

Egress refusals are not signatures. Under the block policy, harden-runner
resolves a host that is not allowed to a sinkhole, so a download fails with
`ECONNREFUSED` every time (the `Setup Bun` failure in run 43037817354 was this
kind). A test failure, an exit code or any other failed step never matches.

API and annotation-read errors fail closed. The retry never fires for other lgtm-ci
step failures, for execution or queue timeouts, or for informational,
negative-by-design, manual or probe (`*-probe.yml`) workflows. Retries share
the original queue budget and `CANARY_MAX_IN_FLIGHT` limit; set
`CANARY_RETRY_INFRA=false` to disable them. The summary uses the second run's
conclusion and verdict, with `retried once (<reason>); first run: <url>`
(`startup_failure`, `infra`, or `infra:<labels>` for a signature). A failed
retry dispatch response is ambiguous like any other: within the original
queue budget, polling may adopt one matching run other than the first run.
If none appears, the first conclusion is preserved with a
`retry dispatch failed` note. A final gate `startup_failure`, jobs-API-proven
setup failure or signature failure, including one surviving the single retry,
and a failed retry dispatch have verdict **⚠️ inconclusive** and exit non-zero.
That evidence travels in the result row itself, so the verdict never depends
on `CANARY_STATE_DIR`.
The final log calls the result inconclusive, not a pass or a product failure,
and the annotation and summary give the instruction below. A retry that
succeeds passes. A genuine lgtm-ci-step failure, or a retry that fails without
a signature, remains `fail`.

**Runs that never start (#1601).** GitHub sometimes creates a dispatched run
and never starts it: the run stays `queued`, the jobs API reports
`total_count: 0`, and the run cannot be cancelled (both cancel and
force-cancel answer HTTP 409 "Cannot cancel a workflow run that has not been
queued yet"). A run that only waits for a runner is different: its jobs exist
and are `queued`. When a dispatched gate or informational run is still
`queued` with no job at all `CANARY_REDISPATCH_AFTER_SECONDS` (default 300)
after its dispatch, the canary dispatches that workflow once more on the same
ref, with the same (no) inputs, and judges it by the new run:

- Detection costs no extra call per poll for healthy runs. The jobs of a run
  are counted (`jobs?per_page=1`, `total_count`) only when the run is still
  `queued`, has no started job and is past the threshold, and only once for
  a run that has jobs. A failed count never triggers a second dispatch.
- The new run is matched like an infrastructure retry: only runs created
  after the second dispatch, other than the first run's URL, can supply its
  result. A failed second dispatch response is reconciled the same way and,
  if no matching run appears, the fixture stays `queued-timeout` with a
  note.
- The first run is asked to cancel (GitHub's answer, normally the 409, is
  logged) and is then left alone. If it starts late, the canary cancels it
  once and keeps watching it. The second run decides, with two exceptions
  that keep a failure from being hidden:
  - If the first run is seen to finish anyway with a conclusion other than
    `cancelled` or the expected one, while the second run concluded as
    expected, the first run's conclusion takes the row: a failure of either
    run counts. That run is classified like any other, so a proven
    fixture infrastructure failure is inconclusive for a gate; it is never
    dispatched a third time. The canary does not wait for the first run once every
    fixture is resolved, so only a conclusion seen while polling counts.
  - If the first run started late and the second run concluded `cancelled`
    (GitHub can cancel it when both runs share a concurrency group), a gate
    is inconclusive, not failed.

  Cleanup cancels every unfinished run on the ref and keeps the ref while a
  run is unsettled, as for any other run. A later canary prunes that ref
  (#1605; for another candidate through the sweep below) once the attempt that owns it has
  completed (read from lgtm-ci's Actions API, using the run and attempt in
  the ref name) and every unfinished run on it is still `queued` and has no
  job. Its latest attempt must also be at least
  `CANARY_NEVER_STARTED_PRUNE_HOURS` old (default 24, and never less). The
  age runs from the later of `created_at` and `run_started_at`, because a
  re-run keeps `created_at`. The canary tries to delete each such run once.
  It then lists the ref again and reads every run still unfinished on it,
  which must be one of the runs checked, still `queued` on the same attempt,
  with no job, and old enough. Only then does it delete the ref, whether or
  not GitHub allowed the run delete. An empty second listing (every run
  deleted) also lets the ref go. That is safe for four reasons:
  - GitHub ends a job that waits for a runner after 24 hours, so a run with
    no job at that age has no job that could start.
  - The run is pinned to its head SHA, not to the ref.
  - Deleting the ref was tested live: the fixture's run delete for such a
    run answered HTTP 403 "Could not delete the workflow run", even for the
    repository owner. Deleting its ref answered 204, and the run stayed
    `queued` with no job.
  - The owning canary attempt has completed, so no canary reads the result of
    a fixture run on that ref. The re-reads narrow the race but cannot close
    it, because GitHub has no compare-and-delete: if such a run still started
    after the ref is gone, the cost is one failed fixture run nobody waits for.

  A ref removed while a refused run is still listed `queued` is logged and
  counted in the summary, so the queued runs left behind stay visible. A ref
  whose runs were all deleted but whose own delete then failed lists no runs
  from then on. A ref with no run goes only once its owning attempt
  completed at least `CANARY_NEVER_STARTED_PRUNE_HOURS` ago (the attempt's
  `updated_at`; the attempts API has no `completed_at`): no canary attempt
  waits that long for a run to appear, and an earlier empty listing cannot
  prove that an ambiguous dispatch was rejected. A ref
  whose run is younger than the threshold is kept, logged and counted. Any
  API error, missing or unparseable timestamp, job on the run, changed
  attempt or active owning attempt keeps the ref. So does a threshold that is
  unset, malformed or below 24 hours; such refs are logged but not counted.
  The full run rejects such a threshold up front.

  **Cross-SHA sweep (#1652).** The steps above alone reach only refs of the
  current candidate, so leftovers of earlier candidates were never revisited.
  After its own cleanup (stale refs of its SHA, then its own ref), every
  canary that created a ref sweeps the `canary/` refs of other candidates
  through the same per-ref decision (one function serves both). The sweep:
  - checks at most `CANARY_SWEEP_MAX_REFS` refs per canary run (default 20,
    0 disables it, at most 999). Three quarters of the cap, rounded up, go
    to the oldest refs by the run id in the name. The last quarter is taken
    from the younger refs, starting at an offset of `GITHUB_RUN_NUMBER`
    modulo their count (one ref further each run, so every younger ref takes
    its turn first), so refs kept for good at the head of the queue cannot
    stop all progress. That rotating quarter is checked first, because it changes
    every run: slow refs at the head of the queue cannot use up the budget
    before it is reached;
  - has a wall-clock budget, `CANARY_SWEEP_BUDGET_SECONDS` (default 120). It
    checks the budget before each ref and stops once it is spent, reporting
    "budget exhausted" and how many refs are left for the next run;
  - bounds every API call it makes: GNU `timeout` ends a call after
    `CANARY_SWEEP_CALL_TIMEOUT_SECONDS` (default 30) or at the budget's end,
    whichever comes first, and starts no call after it. `timeout` signals the
    call's whole process group, and SIGKILL follows 5 seconds after a SIGTERM
    that is ignored. A timed-out call counts as an API error and keeps the
    ref. Only GNU coreutils `timeout` qualifies (`gnutimeout` first, then
    `timeout`, checked by `--version`): the uutils `timeout` that
    ubuntu-26.04 ships as `timeout` sends that SIGKILL to the direct child
    only, so a descendant that ignores SIGTERM survived it (#1656), as
    `scripts/ci/docker/wait-for-harden-runner.sh` already notes. The check
    runs once per sweep, after the job-limit check and inside the budget:
    each candidate must print its banner within 3 seconds (or what is left
    of the budget, if less), read with bash's own `read -t` so that a
    `timeout` that hangs is killed and rejected; no GNU `timeout` in time
    skips the sweep. The call writes its output to files in a per-sweep
    spool directory rather than to the caller's pipe, so even a descendant
    that leaves the process group, which no `timeout` reaches, cannot keep
    the sweep waiting. A response that cannot be read back from those files
    fails the call like an API error (a failed call keeps its own status),
    so it never passes for an empty listing. The files go after each call,
    and the directory when the sweep ends, also on SIGTERM, SIGINT or SIGHUP;
    only a hard SIGKILL leaves them, on a runner VM that is discarded. The
    whole sweep therefore ends within the budget plus 5 seconds;
  - is skipped when the job is too close to its limit. The script records
    its start (`$CANARY_STATE_DIR/started`) when it begins. The sweep runs
    only if its budget plus the 5-second kill grace ends at least 10 minutes
    before `CANARY_JOB_TIMEOUT_MINUTES` (55, the job's `timeout-minutes`,
    contract-tested) counted from that start. The 10 minutes cover the steps
    before the script (harden-runner, checkout, token mint, about one to two
    minutes), the steps after it (the always-run cleanup step and the
    1-minute harden-runner recheck) and slack. A missing or unreadable start,
    or no GNU `timeout`, also skips the sweep;
  - never touches a ref whose name is not `canary/<40-hex>-<run>-<attempt>`
    (for example a bare `canary/<sha>`), and lists it in a `~~~` fenced block
    in the summary, so backticks, `<`, `>` or `|` in a name stay literal text
    (Git forbids `~` in ref names; one is replaced all the same);
  - runs once per canary run, in a subshell, after the verdict is written: a
    sweep error or timeout is logged and ignored, never changing the canary's
    result. Inside that subshell `set -e` is off (it runs on the left of
    `||`), so each call is checked explicitly. The own-ref cleanup's status
    is kept and returned after the sweep;
  - reports in the log and the step summary the refs removed, the refs kept
    with their reason (owning attempt active, unfinished run, never-started
    run too young, no run and owning attempt completed too recently,
    unverifiable, API error or timeout), the refs left for the next run by
    the cap or the budget, the unparseable names and the never-started runs
    left queued without a ref. "Unverifiable" means the owning attempt's
    completion time is unreadable or in the future, or the threshold is
    unset, malformed or below 24 hours.

  The full run rejects a malformed `CANARY_SWEEP_MAX_REFS`,
  `CANARY_SWEEP_BUDGET_SECONDS`, `CANARY_SWEEP_CALL_TIMEOUT_SECONDS` or
  `CANARY_JOB_TIMEOUT_MINUTES` up front; the cleanup-only path skips the
  sweep instead. `CANARY_NEVER_STARTED_PRUNE_HOURS`, `CANARY_SWEEP_MAX_REFS`
  and `CANARY_SWEEP_BUDGET_SECONDS` are set once in the job's `env:`, so the
  canary step (and its EXIT trap) and the always-run `--cleanup` step use the
  same values.

  API cost per canary run: one paginated listing of `canary/` refs, then per
  ref one owner read in lgtm-ci (status and completion time in one call), one
  page of fixture runs and the ref delete, so 3 calls; a ref held by `k`
  never-started runs costs `4 + 5k`. With the default cap that is about 60
  calls when no ref holds a never-started run, and the budget bounds the time
  whatever the count.

- A fixture is dispatched at most twice for any reason: after a second
  dispatch for a never-started run there is no infrastructure retry, and
  after an infrastructure retry there is no second dispatch for a run that
  never starts. At most `CANARY_MAX_REDISPATCHES` (default 3; 0 disables
  it) such second dispatches happen per canary run; further never-started
  runs end `queued-timeout`. One or two of about 45 runs never started per
  canary attempt when this was observed, so three leaves headroom while an
  outage still ends inconclusive. Both settings must be plain decimal
  numbers without leading zeros.
- This path never dispatches a run that started and failed again (only the
  infrastructure retry above does, and only with proof), and a fixture
  whose second run never starts either stays `queued-timeout`
  (inconclusive). Manual workflows are never dispatched a second time;
  `not_dispatched`, `via_probe` and `not_applicable` rows are not dispatched
  at all.
- The second dispatch uses the original queue budget and in-flight limit (a
  never-started run frees its slot), so it adds no time to the canary's
  bound of about 50 minutes; a run detected too close to the queue deadline
  ends `queued-timeout`.

The log has one line per second dispatch (`re-dispatching <file>: run <url>
is still queued with no jobs ...`). The summary links both runs in the Run
column (`[run](<second>) · [first run, not started in time](<first>)`, or
`[run](<first>) · [second run](<second>)` when a late first run decides) and
adds a note per fixture dispatched twice.

**Clearing a commit after an infrastructure failure.** The all-checks gate
keeps every earlier failed or cancelled run on a commit gating it, even after
a later run on that commit succeeds (see
[the all-checks gate](reusable-workflows.md#all-checks-gate-reusable-all-checks-gateyml)).
So a fresh canary run, an empty commit or a `labeled` re-trigger does not
clear a commit whose only failure was infrastructure. Re-run the failed
canary run instead:

```bash
gh run rerun <canary-run-id> --repo lgtm-hq/lgtm-ci --failed
```

The re-run keeps the run ID and replaces its attempt, so once it succeeds the
run counts as green. `all-checks-gate-rerun.yml` then refreshes the failed
`All Checks Gate` on the same head SHA. The inconclusive annotation prints
this command with the run ID filled in. Re-run only a canary whose failed
rows are `⚠️ inconclusive`. A `❌ gate failed` row is a product failure: fix
it with a new commit. The one exception is an apt DNS failure confirmed in
the fixture job log, which the canary cannot classify yet (see above).

For `pull_request` events, the candidate PR number from the workflow context
is queried through the lgtm-ci GitHub API at start and again after polling,
before the final verdict. A closed or merged candidate ends with `::notice::`
and exit 0 because the canary no longer applies; cleanup still runs. Failed,
empty, or unrecognized API state lookups fail closed, never as a closed PR.
Manual dispatch has no PR context and is unchanged.

When it runs:

- **Every pull request** starts the single canary job (`opened`,
  `synchronize`, `reopened`, `ready_for_review`, `labeled`) so the check
  always reports. The job lists the PR's changed files through the API (not
  an `on.pull_request.paths` filter, which would leave the check unreported
  and deadlock a required check) and runs the fixture set only when the PR
  touches `.github/workflows/**`, `.github/actions/**`, `scripts/ci/**`,
  `schemas/**` or `examples/**`. Otherwise it exits green with the summary
  line `Skipped: no adoption-relevant changes`.
- **Label `needs-external-canary`** forces the full set on any PR, whatever
  it touches; every later push to the labelled PR re-runs it at the new head.
  A `labeled` event for any other label is skipped, so adding an unrelated
  label does not re-run the fixture set.
- **Fork PRs skip**: they cannot read the App secrets. Re-run from a same-repo
  branch with the force label when a fork PR needs the evidence.
- **Dispatch it** from the Actions tab with `ref` set to any commit, branch or
  tag (empty means the commit the workflow was dispatched on, e.g. `main`).
  Dispatch always runs the full set.

**Override (owner only, by convention).** The label `canary-informational`
makes a run whose gate failed report success: each failed gate becomes a
`::warning` annotation and the summary says why the run is green. It exists
for the observation period, when a fixture defect or a GitHub incident must
not block unrelated work. GitHub lets anyone with triage access apply a
label, so "owner only" is a convention, not an enforced rule; the table
still shows the red rows so the failure stays visible. Remove the label once
the cause is fixed. Blocking `inconclusive` results cannot be overridden.

**Status.** The canary is **not** a required check yet and the ruleset is
untouched. It is promoted to required after an observation period on real
PRs (#1123). Until then a red canary is a signal to read, not a merge
block. One full run dispatches roughly 25 fixture workflows (one on a
Windows runner), and the release-path workflows open and leave a version PR
in the fixture that is closed by hand.

### Token scope and rotation

The fixture token is a GitHub App installation token minted per run by
`actions/create-github-app-token` from two repository secrets on
`lgtm-hq/lgtm-ci`: `EXTERNAL_FIXTURE_APP_ID` and
`EXTERNAL_FIXTURE_APP_PRIVATE_KEY`. The App (`lgtm-ci-fixture-release`) is
owned by the fixture owner and installed on the single repository
`TurboCoder13/lgtm-ci-consumer-fixture` only, and its permission set must
include the three permissions below: GitHub refuses the mint (HTTP 422,
"The permissions requested are not granted to this installation") when the
App or its installation lacks one. The mint step names that repository and
requests **Actions: write** (dispatch and poll),
**Contents: write** (create and delete the `canary/<sha>-<run-id>-<attempt>` branch) and
**Workflows: write** (GitHub refuses to write anything under
`.github/workflows/` without it, through the git data API too; a token
without it fails at "create tree" with HTTP 403). The token has no access to
any lgtm-hq repository; the candidate ref, PR file list, and stale canary
owners' run status are read with the job's own `github.token` (`contents: read`,
`pull-requests: read`, and `actions: read`). The mint step is skipped on fork PRs and
runs with `continue-on-error`, so a failed mint never turns a skip run red;
a full run then fails with "GH_TOKEN is required for a full run". The
token reaches the canary step as one named env value, there is no
`secrets: inherit`, and the hardened job can reach only `github.com:443` and
`api.github.com:443` (preset `external-canary`), which is all the mint step
needs as well. The infrastructure retry reads check-run annotations from
`api.github.com`, not job logs, because the job-logs API redirects to a
`productionresultssa<N>.blob.core.windows.net` results host that the preset
deliberately leaves out (#1475).

**Why an App token instead of a PAT (#1123).** The canary used to run on
`EXTERNAL_FIXTURE_TOKEN`, a fine-grained personal access token. A PAT is tied
to a person and expires on a calendar date (a silent red canary once it
lapses). The App belongs to no personal session and has no calendar expiry,
which is what makes the canary fit to become a required check. Each
installation token is scoped to the fixture repository and the three
permissions above and expires one hour after the mint, so a leaked _token_
is short-lived. The App private key is long-lived: this workflow passes it
only to the mint action, but a leaked key stays usable until it is deleted in
the App settings. `EXTERNAL_FIXTURE_TOKEN` is no longer read and can be
deleted.

What that does **not** protect against: on `pull_request` the job runs the
workflow and the script from the PR head, so a same-repository author with
push access can read the installation token or the App secrets, or point the
token at the fixture's `main`. The reach is the fixture only, which exists to
be written by candidates, and fork PRs never see the secrets. Treat the App
as a fixture credential, not an lgtm-ci one; a fixture ruleset on `main` is
the owner's lever against a hostile candidate.

Rotation: installation tokens rotate themselves (one per run). To rotate the
App key, generate a new private key in the App settings, update
`EXTERNAL_FIXTURE_APP_PRIVATE_KEY`, delete the old key, and run the canary
once by dispatch. If the key leaks, delete it in the App settings; nothing
else is affected because the App is installed on the fixture only.

## Related docs

- [release-security-policy.md](release-security-policy.md) — mandatory evidence,
  build-then-publish ordering, blocking failures and recovery for every publish
- [python-release-publish.md](python-release-publish.md) — Python tag-push layout
- [reusable-workflows.md](reusable-workflows.md) — per-workflow inputs and outputs

## AI review authentication

`reusable-ai-review.yml` adds optional `auth` / `LINTRO_AI_AUTH` and
`CODEX_AUTH_JSON` without retiring generic reusable secret slots. Auth resolves
input → variable → static tuple default: Anthropic/OpenAI CLI use OAuth; API
transports and Cursor CLI use API keys. The full capability matrix, explicit
review-source mappings, session renewal and cleanup contract are in
[AI code review](reusable-workflows.md#ai-code-review-reusable-ai-reviewyml).

Auth, provider and transport must be visible at harden-runner job start under
block egress. No later resolver widens that allowlist. Empty/unsupported tuples,
missing/competing credentials and conflicting effective bare policy fail before
provider invocation. Credential-free installation precedes an isolated review
invocation; PR settings/hooks/dotenv/helper/PATH additions do not enter that scope.

Large PRs can exceed GitHub's diff-rendering limit. The wrapper gives Lintro a
fresh bare Git context inside its private invocation HOME, so Lintro can fetch
and verify the PR head and merge base and reconstruct the diff. No reviewed
worktree or Git configuration is imported. System/global Git configuration and
templates are disabled, hooks are disabled, and the token-free credential helper
serves only the workflow read token for the exact HTTPS repository. Fetch/post
tokens and all Git-context environment variables are removed before invoking a
provider CLI; the private HOME remains denied to Codex. Provider configuration
and the empty execution directory are unchanged.
