# Harden-runner agent verification (#1203)

<!-- Begin guidance -->

**Owner decision: a job never passes without verified hardening.** For a caller
that sets `LGTM_CI_EGRESS_POLICY=audit` this is superseded by the owner
decision of 2026-12-11 ([Egress opt-out variable](egress-allowlists.md#egress-opt-out-variable));
everything below describes the default, `block`. harden-runner
(observed from v2.22.3) logs an agent startup failure, or skips the agent
outright, and its pre hook still exits 0. Enforcement is reverted and the job
used to pass unhardened (21 such jobs in fixture runs). So every
`step-security/harden-runner` step in `.github/workflows` and in the
caller-owned `examples/` is immediately followed by a
`Verify harden-runner agent` step, with one [Scorecards exception](agent-rechecks.md):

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
([Egress opt-out variable](egress-allowlists.md#egress-opt-out-variable)). This is a **breaking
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
[Egress opt-out variable](egress-allowlists.md#egress-opt-out-variable) section. On self-hosted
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
agent) and the canary retries it once; see [automatic retries](../guides/reruns.md)
and [canary retries](canary-retries.md).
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

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
