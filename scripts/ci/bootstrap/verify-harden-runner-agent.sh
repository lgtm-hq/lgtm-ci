#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail a job whose harden-runner agent is not verifiably enforcing
#
# Source of truth for the inline "Verify harden-runner agent" steps that follow
# every step-security/harden-runner step in .github/workflows (#1203, #1450).
# The pinned harden-runner (v2.22.3) logs an agent startup failure, or skips
# the agent outright, and still exits 0, so the job would run unhardened. The
# step stays inline because it runs before any checkout: nothing else is on
# disk. scripts/ci/bootstrap/sync_inline_blocks.py copies the lines between
# the markers below into each workflow and fails CI on drift. Keep the body
# self-contained: no sourcing, no checkout, no network.
#
# Owner decision (#1203): a job never passes without verified hardening.
#   - The step has no platform if:, so it runs on every runner, including the
#     hosted macOS and Windows runners where harden-runner itself is skipped.
#   - egress-policy must be block; audit is rejected on every runner.
#   - Self-hosted runners (including GHES) then get a warning, also written
#     to the step summary, that egress enforcement is not verified; hosted
#     macOS and Windows get a notice. The agent check is skipped on both.
#   - A public repository on a self-hosted runner fails (#1552): it is never
#     intended and fork pull requests could run there. REPOSITORY_PRIVATE
#     comes from github.event.repository.private; only "false" is public, so
#     private and internal repositories (true) and an event without a
#     repository payload (empty) keep the warning.
#   - GitHub-hosted Linux: the agent must be installed, agent.service active
#     and /home/agent/agent.status "Initialized" within 60 seconds. Runners
#     where the agent cannot run (container jobs, ubuntu-slim, an agent that
#     was never installed) fail, as do a private repository whose agent has
#     no subscription and silently downgrades to audit, and an agent.json
#     that is missing or whose egress_policy is not block.
#   - The agent writes Initialized before it reads its setup error channel, so
#     a setup error can still revert it just after. After Initialized the
#     check waits a settle period, then requires agent.service active again
#     and no "Reverted changes" or "Error in Initialization" message of the
#     agent's own in agent.log (timestamp-anchored; logged process arguments
#     do not count). An agent.log or annotation.log that exists but cannot be
#     read fails.
#   - Reading agent.log is safe only here. The agent logs root-process
#     arguments unescaped (v0.18.0 eventhandler.go:119, %v), so an argument
#     with a newline can put a line identical to its own timestamped message
#     into the log. This step runs right after harden-runner and before any
#     job step, so no caller-controlled argument is in the log yet. The
#     end-of-job recheck runs after the job's steps and decides from systemd
#     state only.
#   - Only the standard agent is trusted (#1668, owner decision). When its
#     TLS-status call fails, harden-runner v2.22.3 prints "[!] Unable to check
#     TLS_STATUS. Defaulting to TLS enabled." (src/tls-inspect.ts) and
#     installs the eBPF agent (step-security/agent-ebpf v1.9.5) in place of
#     step-security/agent v0.18.0, at the same path, with the same agent.json
#     and the same agent.service unit (src/install-agent.ts). The two differ
#     in the first line each writes to agent.log, its build info: v0.18.0
#     logs "[buildInfo] tag=<tag> commit=<sha> branch=<branch>"
#     (buildinfo.go), the eBPF agent "[buildInfo] name=AgentAlpha
#     branch=<branch> tag=<tag> commit=<sha>" (fixture run 44565576621). The
#     eBPF agent fails with its own message, and any agent whose build info
#     is not the standard agent's fails too. agent.log must hold exactly one
#     build record, as its first record: a log that spans two agent starts
#     fails. The standard agent points /etc/systemd/resolved.conf at its DNS
#     proxy (DNS=127.0.0.1) before it writes Initialized, the eBPF agent
#     never does, so that is required too.
#   - Opt-in (#1668, owner decision): with
#     LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT exactly "true" (the caller's
#     repository or organization variable of that name, passed through the
#     step's env:), the eBPF agent is accepted, never blind: its build record
#     must be the only one and the first, every NetMode it logs must be ebpf,
#     its tracer must log "block-policy applied" (waited for up to 30s) and
#     no other policy line, agent.service must still be active after that,
#     and the policy lines are read again after that last is-active check.
#     These replace the resolved.conf check for that agent only; the revert,
#     subscription and agent.json checks still apply. The step then writes a
#     warning saying the switch accepted it. Any other value is off.
#   - The step writes agent=standard or agent=ebpf to its output; the recheck
#     steps read it as steps.verify-harden-runner.outputs.agent, which no
#     later step can change.
#   - An inactive agent's own start-up errors (timestamped "Error ..." and
#     "Reverted changes" lines of agent.log) are printed before the step
#     fails (#1669), each prefixed with "verify-harden-runner-agent:
#     agent.log: ". harden-runner waits only 9 seconds for the agent, so an
#     agent that fails later is otherwise reported only in its post step,
#     after job steps ran. Printing is diagnostic only: at most the first
#     1 MiB of the log, 20 lines of at most 512 bytes, every byte outside a
#     small safe set (no "#", "[", "]" or control character) replaced by "?",
#     so a printed line cannot be a workflow command.
#   - disable-sudo-and-containers (#1770): a job whose harden step sets it
#     (the version-update hook, which runs caller code) passes
#     DISABLE_SUDO_AND_CONTAINERS "true". On GitHub-hosted Linux the step then
#     requires "disable_sudo_and_containers":true in agent.json, a failing
#     `sudo -n true`, a `sudo -n -l` that lists no privilege (exit 1 with one
#     line: sudo's "sudo: a password is required" or listpw=never "Sorry,
#     user ... may not run sudo on ...", or sudo-rs' "sudo: Sorry, user ..."
#     or "sudo: interactive authentication is required"; any other answer
#     fails), and no
#     readable or writable Docker or containerd socket. No sudo binary passes.
#     The agent only logs an error when it cannot remove sudo (v0.18.0
#     agent.go) and the eBPF agent's source is not public, so the effect is
#     checked, not the setting alone. These checks run last, after every
#     agent.log read, as the agent logs the sudo calls. What they do not
#     cover: setuid programs and other routes to root, a NOPASSWD rule hidden
#     by a non-default listpw (always, or all with a password rule beside it),
#     and other container endpoints. Self-hosted and non-Linux runners add
#     that the removal is not verified either. Any other value than empty,
#     "false" or "true" fails on every runner.
#   - This is a startup snapshot. The generated "Recheck harden-runner agent"
#     step (recheck-harden-runner-agent.sh) takes a second one at job end.
#
# Environment variables:
#   EGRESS_POLICY      - The egress-policy the step passed to harden-runner
#   RUNNER_ENVIRONMENT - github-hosted or self-hosted (set by the runner)
#   RUNNER_OS          - Linux, Windows or macOS (set by the runner)
#   REPOSITORY_PRIVATE - github.event.repository.private: true, false or empty
#   USER               - Unset on ubuntu-slim, where harden-runner skips
#   GITHUB_STEP_SUMMARY - Step summary file; the self-hosted warning goes there
#   GITHUB_OUTPUT      - Step output file; gets agent=standard or agent=ebpf
#   LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT - vars.<same name>: exactly "true"
#                        accepts the eBPF fallback agent with proof (#1668)
#   DISABLE_SUDO_AND_CONTAINERS - The harden step's disable-sudo-and-containers
#                        (#1770): "true" requires the removal proven
#   HARDEN_RUNNER_ROOT - Test-only filesystem prefix; workflows never set it
#   HARDEN_RUNNER_SETTLE_SECONDS - Test-only settle period (default 3)
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin verify-harden-runner-agent
# harden-runner exits 0 when its agent fails to start (#1203). Source:
# scripts/ci/bootstrap/verify-harden-runner-agent.sh
if [[ "${EGRESS_POLICY:-}" != block ]]; then
  printf '::error title=egress-policy rejected::egress-policy %q is not accepted. ' \
    "${EGRESS_POLICY:-}"
  echo "Set egress-policy: block with an allow-list (egress-preset/allowed-endpoints)"
  exit 1
fi
# The harden step's disable-sudo-and-containers (#1770), checked last below.
unverified=""
case "${DISABLE_SUDO_AND_CONTAINERS:-}" in
  "" | false) no_sudo=false ;;
  true)
    no_sudo=true
    unverified="; the removal of sudo and containers is not verified either"
    ;;
  *)
    printf '::error title=disable-sudo-and-containers rejected::%q is not true or false\n' \
      "${DISABLE_SUDO_AND_CONTAINERS}"
    exit 1
    ;;
esac
case "${RUNNER_ENVIRONMENT:-}/${RUNNER_OS:-}" in
  github-hosted/Linux) ;;
  self-hosted/?*)
    # A public repository on a self-hosted runner is never intended (#1552):
    # fork pull requests could run there. Empty (no payload) is not public.
    # No exemption for GitHub Enterprise Server (owner decision): a public
    # repository there must be made internal or private to run.
    if [[ "${REPOSITORY_PRIVATE:-}" == false ]]; then
      echo "::error title=public repository on self-hosted runner::a public" \
        "repository must not run on a self-hosted runner (RUNNER_OS=${RUNNER_OS}):" \
        "fork pull requests could run code there. Use a GitHub-hosted runner" \
        "(check the runner variable or runner-image input), or make the" \
        "repository internal or private"
      exit 1
    fi
    line="harden-runner egress enforcement not verified; this job may run"
    line+=" without enforcement (RUNNER_ENVIRONMENT=${RUNNER_ENVIRONMENT},"
    line+=" RUNNER_OS=${RUNNER_OS})${unverified}"
    echo "::warning title=hardening not verified::$line"
    if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
      echo "$line" >> "$GITHUB_STEP_SUMMARY"
    fi
    exit 0
    ;;
  github-hosted/?*)
    echo "::notice title=hardening not verified::harden-runner is not verified on" \
      "this runner (${RUNNER_ENVIRONMENT} ${RUNNER_OS}); no egress enforcement" \
      "claimed${unverified}"
    exit 0
    ;;
  *)
    echo "::error title=unknown runner::RUNNER_ENVIRONMENT and RUNNER_OS are required"
    exit 1
    ;;
esac
root="${HARDEN_RUNNER_ROOT:-}"
failed="::error title=harden-runner agent failed::"
reason=""
if [[ -e "$root/.dockerenv" || -e "$root/run/.containerenv" ]]; then
  reason="container job"
elif [[ -z "${USER:-}" ]]; then
  reason="no USER, e.g. ubuntu-slim"
elif ! command -v systemctl > /dev/null; then
  reason="no systemd"
elif [[ ! -e "$root/etc/systemd/system/agent.service" ]]; then
  reason="agent not installed (API 409 unavailable, skip-harden-runner property,"
  reason+=" or install error)"
fi
if [[ -n "$reason" ]]; then
  echo "::error title=harden-runner unavailable::harden-runner agent unavailable" \
    "on this runner ($reason): use a supported GitHub-hosted Linux runner"
  exit 1
fi
status_file="$root/home/agent/agent.status"
# Match only the agent's own messages: WriteLog prefixes each line with
# "Mon, 02 Jan 2006 15:04:05 GMT:", and root-process arguments it logs must
# not match. An argument with a newline could still forge a line, but no job
# step has run yet.
agent_log="$root/home/agent/agent.log"
stamp='[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} '
stamp+='[0-9]{2}:[0-9]{2}:[0-9]{2} [A-Z]+:'
# Print the agent's own start-up errors (#1669); never changes the verdict.
agent_errors() (
  export LC_ALL=C
  set +e +o pipefail
  if [[ ! -e "$agent_log" ]]; then
    echo "agent.log is missing; no agent start-up error to show"
    exit 0
  fi
  if [[ ! -f "$agent_log" || ! -r "$agent_log" ]]; then
    echo "agent.log is not a readable file; no agent start-up error to show"
    exit 0
  fi
  unsafe='[^[:alnum:] .,:;_=/@()+-]'
  shown=0
  while IFS= read -r line; do
    line="${line:0:512}"
    printf 'verify-harden-runner-agent: agent.log: %s\n' "${line//$unsafe/?}"
    shown=$((shown + 1))
  done < <(head -c 1048576 -- "$agent_log" 2> /dev/null |
    grep -aE -m 20 "^${stamp}(Error .*|Reverted changes)\$") 2> /dev/null
  if ((shown == 0)); then
    echo "agent.log has no agent start-up error line"
  fi
)
deadline=$(($(date +%s) + 60))
while true; do
  if ! systemctl is-active --quiet agent.service; then
    agent_errors || true
    echo "${failed}agent.service is not active; egress is not enforced"
    exit 1
  fi
  status=""
  if [[ -e "$status_file" ]] && ! status="$(< "$status_file")"; then
    echo "${failed}cannot read /home/agent/agent.status"
    exit 1
  fi
  case "$status" in
    Initialized) break ;;
    "") ;; # Not written yet: file creation can precede the status write.
    *)
      printf '%sunexpected agent status %q\n' "$failed" "$status"
      exit 1
      ;;
  esac
  if (($(date +%s) >= deadline)); then
    echo "${failed}agent.status is not Initialized after 60s"
    exit 1
  fi
  sleep 1
done
# The agent writes Initialized before it reads its setup error channel, so a
# setup error can revert it just after: settle, then look again.
sleep "${HARDEN_RUNNER_SETTLE_SECONDS:-3}"
if ! systemctl is-active --quiet agent.service; then
  agent_errors || true
  echo "${failed}agent.service stopped just after Initialized; egress is not enforced"
  exit 1
fi
# Only the standard agent is trusted (#1668): refuse harden-runner's eBPF
# fallback agent, then require the standard agent's build info. grep exit 2
# (unreadable log) fails closed here and below.
if [[ ! -e "$agent_log" ]]; then
  echo "${failed}/home/agent/agent.log is missing; the agent build is unproven"
  exit 1
fi
agent=standard
grep_status=0
grep -qE "^${stamp}\[buildInfo\] name=AgentAlpha( |\$)" "$agent_log" ||
  grep_status=$?
case "$grep_status" in
  0)
    # Opt-in (#1668): only the exact value true accepts the eBPF agent, and
    # only with its own evidence of block mode below.
    if [[ "${LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT:-}" != true ]]; then
      echo "::error title=harden-runner agent refused::harden-runner installed its" \
        "eBPF fallback agent; only the standard agent is trusted"
      exit 1
    fi
    agent=ebpf
    ;;
  1) ;;
  *)
    echo "${failed}cannot read /home/agent/agent.log; egress enforcement is unproven"
    exit 1
    ;;
esac
standard="^${stamp}\[buildInfo\] tag=v[0-9][^ ]* commit=[0-9a-f]{40} branch=[^ ]+ ?\$"
ebpf="^${stamp}\[buildInfo\] name=AgentAlpha branch=[^ ]+ tag=v[0-9][^ ]*"
ebpf+=" commit=[0-9a-f]{40}\$"
build="$standard"
[[ "$agent" == standard ]] || build="$ebpf"
grep_status=0
builds="$(grep -E "^${stamp}\[buildInfo\]" "$agent_log")" || grep_status=$?
if ((grep_status > 1)); then
  echo "${failed}cannot read /home/agent/agent.log; egress enforcement is unproven"
  exit 1
fi
if [[ -z "$builds" ]] || grep -qvE "$build" <<< "$builds"; then
  echo "${failed}agent.log does not identify the ${agent} agent; egress" \
    "enforcement is unproven"
  exit 1
fi
# One agent start only: exactly one build record, and it is the log's first
# record. A log that spans two starts could lend the first start's evidence
# to the agent now running.
first="$(grep -m 1 -E "^${stamp}" "$agent_log")" || first=""
if [[ "$builds" == *$'\n'* || "$builds" != "$first" ]]; then
  echo "${failed}agent.log does not start with exactly one build record of the" \
    "${agent} agent; egress enforcement is unproven"
  exit 1
fi
if [[ "$agent" == ebpf ]]; then
  # The eBPF agent's own evidence of block mode replaces resolved.conf, which
  # it never changes: every feature-flag line it logs has NetMode:ebpf, and
  # its tracer logs "block-policy applied", which can follow Initialized by
  # a second (fixture run 44396392356), so wait for it within 30s. Any other
  # policy line of its tracer (the v1.9.5 binary also has "deny-list
  # applied" and "failed to apply ..."), a missing piece or an unreadable log
  # fails, and the policy lines are read again after the last is-active.
  modes="$(grep -E "^${stamp}.*NetMode:" "$agent_log")" || modes=""
  if [[ -z "$modes" ]] || grep -qvE 'NetMode:ebpf[ }]' <<< "$modes"; then
    echo "${failed}the eBPF agent does not report NetMode:ebpf; egress" \
      "enforcement is unproven"
    exit 1
  fi
  policy_re="^${stamp}\[tracerManager\] ([a-z-]+-policy applied|deny-list"
  policy_re+=" applied|failed to apply )"
  block_re="^${stamp}\[tracerManager\] block-policy applied\$"
  # Print block, other, none or unreadable.
  ebpf_policy() {
    local lines status=0
    lines="$(grep -E "$policy_re" "$agent_log")" || status=$?
    if ((status > 1)); then
      echo unreadable
    elif [[ -z "$lines" ]]; then
      echo none
    elif grep -qvE "$block_re" <<< "$lines"; then
      echo other
    else
      echo block
    fi
  }
  # Succeed on block; otherwise print why and fail.
  ebpf_policy_ok() {
    case "$1" in
      block) return 0 ;;
      other)
        echo "${failed}the eBPF agent applied a policy other than block; egress" \
          "is not enforced"
        ;;
      none)
        echo "${failed}the eBPF agent did not log block-policy applied within 30s;" \
          "egress enforcement is unproven"
        ;;
      *)
        echo "${failed}cannot read /home/agent/agent.log; egress enforcement is unproven"
        ;;
    esac
    return 1
  }
  deadline=$(($(date +%s) + 30))
  policy="$(ebpf_policy)"
  while [[ "$policy" == none ]] && (($(date +%s) < deadline)); do
    sleep 1
    policy="$(ebpf_policy)"
  done
  ebpf_policy_ok "$policy" || exit 1
  if ! systemctl is-active --quiet agent.service; then
    agent_errors || true
    echo "${failed}agent.service stopped while the eBPF agent was checked;" \
      "egress is not enforced"
    exit 1
  fi
  # A policy logged during the wait or the is-active check counts too.
  ebpf_policy_ok "$(ebpf_policy)" || exit 1
fi
grep_status=1
if [[ -e "$agent_log" ]]; then
  grep_status=0
  grep -qE "^${stamp}(Reverted changes|Error in Initialization( .*)?)\$" \
    "$agent_log" || grep_status=$?
fi
case "$grep_status" in
  0)
    agent_errors || true
    echo "${failed}agent.log reports a reverted initialization; egress is not enforced"
    exit 1
    ;;
  1) ;;
  *)
    echo "${failed}cannot read /home/agent/agent.log; egress enforcement is unproven"
    exit 1
    ;;
esac
# Without a subscription the agent turns a private repository's block into
# audit, notes it in annotation.log and still reports Initialized.
annotations="$root/home/agent/annotation.log"
grep_status=1
if [[ -e "$annotations" ]]; then
  grep_status=0
  grep -q 'subscription is required' "$annotations" || grep_status=$?
fi
case "$grep_status" in
  0)
    echo "::error title=StepSecurity subscription required::private repository" \
      "without a StepSecurity subscription: the agent downgraded block to audit." \
      "Resolve the repository's StepSecurity subscription or enrollment;" \
      "another runner will not help"
    exit 1
    ;;
  1) ;;
  *)
    echo "${failed}cannot read /home/agent/annotation.log; egress-policy is unproven"
    exit 1
    ;;
esac
agent_json="$root/home/agent/agent.json"
if [[ ! -e "$agent_json" ]]; then
  echo "${failed}/home/agent/agent.json is missing; egress-policy block is unproven"
  exit 1
fi
if ! grep -q '"egress_policy":"block"' "$agent_json"; then
  echo "${failed}the agent configuration does not carry egress_policy block"
  exit 1
fi
if [[ "$agent" == standard ]] &&
  ! grep -qxF 'DNS=127.0.0.1' "$root/etc/systemd/resolved.conf" 2> /dev/null; then
  echo "${failed}resolved.conf does not use the agent's DNS proxy; egress is not enforced"
  exit 1
fi
# Last, after every agent.log read: the agent logs this sudo call (#1770).
# The agent truncates /etc/sudoers.d/runner and sets both sockets to mode 0000
# (v0.18.0 sudo.go), and only logs an error when that fails: prove the effect.
if [[ "$no_sudo" == true ]]; then
  if ! grep -qF '"disable_sudo_and_containers":true' "$agent_json"; then
    echo "${failed}the agent configuration does not carry" \
      "disable_sudo_and_containers; sudo and containers are not removed"
    exit 1
  fi
  # Non-interactive sudo must grant nothing, not only `true`. `sudo -n -l`
  # exits 0 as soon as one NOPASSWD rule is left, even for a single command:
  # sudo (sudoers(5) listpw "any") and sudo-rs 0.2.13 (check_list_permission
  # takes the rule that needs no password) alike. With no rule, or only
  # password rules, it exits 1 with exactly one line from no_rule: sudo's
  # "a password is required" (or its listpw=never "Sorry" line), sudo-rs'
  # "Sorry" line (no rule) or "interactive authentication is required".
  # ubuntu-24.04 (sudo 1.9.15p5) and ubuntu-26.04 (sudo-rs 0.2.13) answered
  # the first and the third in run 46611773364. Any other answer fails
  # closed; no sudo at all passes.
  no_rule='^(sudo: a password is required|sudo: interactive authentication is required'
  no_rule+='|(sudo: )?Sorry, user [^ ]+ may not run sudo on [^ ]+\.)$'
  if command -v sudo > /dev/null; then
    if LC_ALL=C sudo -n true > /dev/null 2>&1; then
      echo "${failed}sudo still works although disable-sudo-and-containers is set"
      exit 1
    fi
    sudo_status=0
    sudo_list="$(LC_ALL=C sudo -n -l 2>&1)" || sudo_status=$?
    if ((sudo_status == 0)); then
      echo "${failed}sudo -n -l still lists privileges although" \
        "disable-sudo-and-containers is set"
      exit 1
    fi
    if ((sudo_status != 1)) || [[ "$sudo_list" == *$'\n'* ||
      ! "$sudo_list" =~ $no_rule ]]; then
      echo "${failed}sudo -n -l gave an unexpected answer (exit $sudo_status);" \
        "the removal of sudo is unproven"
      exit 1
    fi
  fi
  for socket in var/run/docker.sock run/containerd/containerd.sock; do
    if [[ -r "$root/$socket" || -w "$root/$socket" ]]; then
      echo "${failed}/$socket is still accessible although" \
        "disable-sudo-and-containers is set"
      exit 1
    fi
  done
fi
# The recheck steps read which agent was verified from this step's output,
# which no later step can change.
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  printf 'agent=%s\n' "$agent" >> "$GITHUB_OUTPUT"
fi
if [[ "$agent" == ebpf ]]; then
  echo "::warning title=harden-runner eBPF agent accepted::harden-runner's eBPF" \
    "fallback agent was accepted because LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT" \
    "is true; it logged NetMode:ebpf and block-policy applied"
fi
if [[ "$no_sudo" == true ]]; then
  echo "harden-runner agent is active and initialized with egress-policy block;" \
    "sudo -n grants no privilege and the Docker and containerd sockets are closed"
else
  echo "harden-runner agent is active and initialized with egress-policy block"
fi
# lgtm-ci-inline:end verify-harden-runner-agent
