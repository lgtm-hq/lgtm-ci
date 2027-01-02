# Egress allowlists

<!-- Begin guidance -->

Choose an [egress preset](egress-presets.md) and check the [caller examples](egress-examples.md).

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

Presets are defined once in `scripts/ci/egress/presets.yml`
(`presets.py names` lists them). Because the workflow cannot read that file
at run time, `scripts/ci/egress/presets.py` renders presets into a
JSON map and `scripts/ci/egress/sync_workflow_presets.py` writes it into each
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
(`sync_workflow_presets.py --accepted <file>` prints it). The script also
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
140 of them, see `results-storage` in `presets.yml`) belong to three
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
job may reach against `presets.py --json`.

Every other exact host on a domain where anyone can register a name (a
storage account, a bucket) carries its evidence of ownership next to it in
`presets.yml`: an upstream source file and line, GitHub's or the vendor's API,
or the fixture job that reached it (#1644). A host without evidence is
removed. `tests/python/test_egress_presets.py` pins these hosts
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
their fixed `github-minimal` baseline (with `allowed-endpoints` applied as in
every other job), and the hook hosts never select or revive a
preset. The input accepts only exact entries of a
short approved list, `hook-approved` in `presets.yml`
(today `registry.npmjs.org:443` and `release-assets.githubusercontent.com:443`),
which the sync script renders as `env.LGTM_CI_EGRESS_HOOK_APPROVED` into the
workflows that read it. **Adding a host to that list is an owner decision**:
code fetched from it runs in the hook job and can write into the release
pull request. `tests/python/test_release_hook_egress.py` evaluates every
job's allow-list per mode, preset and hook value. The rules, the path list
and the runner restriction are in
[reusable-workflows.md](../guides/version-hook.md#toolchain-extra-hosts-and-path-list-1753).

Consequences of the contract:

- **Add hosts to a preset, not to a workflow.** Edit `presets.yml`, run
  `uv run python scripts/ci/egress/sync_workflow_presets.py`, and commit the
  workflows and `presets.json` with it. The contract tests
  (`tests/python/test_sync_workflow_presets.py`,
  `tests/python/test_egress_workflow_contract.py`)
  and `scripts/ci/actions/validate-harden-runner-action-ref.sh` fail on any
  embedded copy that differs from the render, on any harden-runner block that
  carries a literal host list, and on any block that reads `steps.*`,
  `needs.*` or other non-job-start context. The single exception is the
  scorecard job in `reusable-scorecards.yml`, which takes exactly
  `needs.egress-preset.outputs.allowed-endpoints` (#1173, see below).
- Every harden-runner block in a workflow honours the same caller inputs,
  coordinator jobs (`prepare`, `aggregate`, …) included. A few jobs select a
  fixed baseline instead of `egress-preset`: the failure reporters and
  notifiers, the pending-approval reporter, the release channel check and the
  Rust release tag verification take
  `fromJSON(env.LGTM_CI_EGRESS_PRESETS)['github-minimal']`, and the Rust
  GitHub release job takes `['github-tooling']`. The Homebrew re-dispatch and
  record jobs of `reusable-release-recover-resume.yml` also take the fixed
  `github-minimal` baseline: they talk to the GitHub API only and read no log
  or artifact, so they carry no results storage (#1644). A caller cannot
  select another preset for any of these jobs, but each still honours
  `allowed-endpoints` and `allowed-endpoints-mode` like every other job
  (#2287), so a caller on GitHub Enterprise Cloud can add its tenant hosts and
  a replacement list keeps applying to them. The release channel check adds one
  exact host per registry its inputs name to that baseline; append mode keeps
  them, a non-empty replacement list must name them itself.
  `scripts/ci/workflows/validate_egress_input_coverage.py` enforces this for
  every hardened reusable; its only exceptions are the two SBOM `validate`
  jobs (#1960).
- A reusable job that calls another reusable hands on `runner-image`,
  `allowed-endpoints` and `allowed-endpoints-mode` whenever both declare
  them, so the test-summary and link-check publishers and the Rust release
  build follow the caller too (#2286). The publisher keeps its own preset, so
  in `replace` mode a caller's list also replaces the publisher's baseline:
  list the GitHub hosts it needs as well, or use `append`.
  `validate_nested_egress_forwarding.py` enforces the forwarding.
- `allowed-endpoints` defaults to `""` everywhere. On workflows whose
  `allowed-endpoints-mode` defaults to `replace` (most reusables; Rust
  reusables default to `append`), passing a list without
  `allowed-endpoints-mode: append` opts out of the preset entirely, so the
  list must include the GitHub hosts the job needs (see the `github-minimal`
  preset for the floor).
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
- **Ubuntu apt hosts follow the allowlist, not the other way round (#1993).**
  GitHub's Ubuntu images read every Ubuntu suite through
  `/etc/apt/apt-mirrors.txt`, whose hosts depend on the cloud the runner
  lands in: `http://azure.archive.ubuntu.com` on Azure, a regional
  `*.ec2.archive.ubuntu.com` mirror then `https://archive.ubuntu.com` and
  `https://security.ubuntu.com` on AWS. A caller's own apt call, such as
  `playwright install --with-deps` in a `test-command`, used to pass on
  Azure runners and fail on AWS ones with `connect (111: Connection refused)`
  when the allowlist held the Ubuntu hosts on `:80` only. So
  `checkout-and-harden`, on GitHub-hosted Linux runners whose sparse set
  includes `scripts/ci/`, rewrites that one file to the allowed archive
  hosts (`scripts/ci/actions/pin-apt-mirrors.sh`, `scripts/ci/lib/apt_pin.py`).
  It does so only when harden-runner's agent configuration proves `block`
  and every entry of the list is a stock Ubuntu archive mirror, and only to
  hosts the job's allowlist already names, so the allowlist is
  never widened; details in [apt.md](apt.md#runner-mirror-list-pin). An
  allowlist for apt therefore needs one of `azure.archive.ubuntu.com:80`,
  `archive.ubuntu.com:80` or `archive.ubuntu.com:443`, not every regional
  mirror.

## Egress opt-out variable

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
  [What audit mode sends to StepSecurity](egress-profiles.md#what-audit-mode-sends-to-stepsecurity).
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
  ([Egress profiles](egress-profiles.md#egress-profiles-for-a-copy-under-another-namespace-1597)).
- **GitHub Enterprise Server.** On github.com a called workflow resolves
  `vars` to the caller's variables. On GitHub Enterprise Server this is
  unverified; where it resolves empty, jobs keep blocking.

Generated `audit` and `none` copies replace the expression with their literal
policy, so the variable has no effect on them.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-recover-resume`](../reference/reusable-release-recover-resume.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-scorecards`](../reference/reusable-scorecards.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
