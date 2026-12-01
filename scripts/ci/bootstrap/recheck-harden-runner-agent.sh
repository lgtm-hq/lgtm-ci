#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail a job whose harden-runner agent stopped enforcing mid-job
#
# Source of truth for the inline "Recheck harden-runner agent" step, the last
# step of every job that runs the "Verify harden-runner agent" step (#1203),
# and of the "Recheck harden-runner agent before <step>" step right before
# each irreversible publish, push, release or attestation step (#1551).
# scripts/ci/bootstrap/sync_inline_blocks.py copies the lines between the
# markers below into each workflow and fails CI on drift. Keep the body
# self-contained: no sourcing, no checkout, no network.
#
# The pinned agent (v0.18.0) runs as a Type=simple unit with no Restart=, so
# an agent that reverts its changes exits and leaves agent.service inactive or
# failed. agent.status and agent.json do not change on a revert. The step:
#   - runs only when the startup verify step succeeded
#     (if: !cancelled() && steps.verify-harden-runner.outcome == 'success');
#   - exits 0 silently on self-hosted and non-Linux runners, where the
#     startup step already reported that hardening is not verified;
#   - on GitHub-hosted Linux fails if agent.service is not active, and names
#     the unit's ActiveState, SubState, Result and ExecMainStatus in the error;
#   - also fails if /etc/systemd/resolved.conf no longer points at the agent's
#     DNS proxy (DNS=127.0.0.1). A revert clears the firewall, restores this
#     file, then restarts Docker (slow) before the process exits, so an agent
#     still "active" mid-revert is caught here. The agent writes the file
#     (0644, "[Resolve] DNS=127.0.0.1 Domains=~.") before Initialized.
#   - knows which agent the verify step proved from its output
#     (HARDEN_RUNNER_AGENT, steps.verify-harden-runner.outputs.agent): the
#     checks above are for the standard agent; a missing or unknown value
#     fails. The eBPF fallback agent (#1668) needs
#     LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT exactly "true" here too, the
#     unit active, its own build, NetMode:ebpf and "block-policy applied"
#     lines still in agent.log, and no other policy line or revert line of
#     its own there, in place of resolved.conf, which it never changes. What
#     this proves: the unit is still active and the agent logged no other
#     policy and no revert. A step can write agent.log, so it can make the
#     check fail but cannot be told apart from the agent.
#   - with DISABLE_SUDO_AND_CONTAINERS exactly "true" (the harden step's
#     disable-sudo-and-containers, #1770), for either agent, also fails if
#     `sudo -n true` succeeds, `sudo -n -l` lists a privilege or gives any
#     answer the verify step does not accept, or the Docker or containerd
#     socket is readable or writable again: a revert restores the sudoers
#     file. The verify step already rejected any other value. Setuid programs
#     and other routes to root are outside these probes.
#
# For the standard agent the verdict never reads agent.log. The
# agent logs root-process arguments unescaped (v0.18.0 eventhandler.go:119,
# %v), so by job end any step can write a line into agent.log that looks
# exactly like the agent's own timestamped "Reverted changes" message (a
# newline inside an argument), and a log check would fail a healthy job. By
# job end a revert has long finished and the process has exited, so systemd
# state is enough. The startup step still reads agent.log: it runs before any
# job step, when no caller-controlled argument can be in the log.
#
# Limits: this is a second snapshot, not continuous monitoring. It fails the
# job (and so blocks needs: dependents) after an accidental agent failure, but
# it cannot undo what steps already did unhardened, and a malicious step with
# root or sudo can stop the agent and forge every file this step reads. A job
# whose harden step sets disable-sudo-and-containers (the version-update hook,
# #1770) gives its steps neither.
#
# Environment variables:
#   RUNNER_ENVIRONMENT - github-hosted or self-hosted (set by the runner)
#   RUNNER_OS          - Linux, Windows or macOS (set by the runner)
#   HARDEN_RUNNER_AGENT - steps.verify-harden-runner.outputs.agent: standard
#                        or ebpf
#   LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT - vars.<same name>; exactly "true"
#                        accepts the eBPF fallback agent with proof (#1668)
#   DISABLE_SUDO_AND_CONTAINERS - The harden step's disable-sudo-and-containers
#                        (#1770): "true" requires the removal to hold
#   HARDEN_RUNNER_ROOT - Test-only filesystem prefix; workflows never set it
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin recheck-harden-runner-agent
# Recheck of the harden-runner agent, before each irreversible publish
# step (#1551) and at job end (#1203). Source:
# scripts/ci/bootstrap/recheck-harden-runner-agent.sh
case "${RUNNER_ENVIRONMENT:-}/${RUNNER_OS:-}" in
  github-hosted/Linux) ;;
  self-hosted/?* | github-hosted/?*) exit 0 ;; # Reported by the startup step.
  *)
    echo "::error title=unknown runner::RUNNER_ENVIRONMENT and RUNNER_OS are required"
    exit 1
    ;;
esac
stopped="::error title=harden-runner agent stopped::harden-runner agent stopped"
stopped+=" enforcing mid-job; steps after it ran unhardened"
if ! systemctl is-active --quiet agent.service; then
  # Detail only: the verdict above is is-active. systemctl show failing
  # leaves the detail empty.
  unit="$(systemctl show agent.service \
    -p ActiveState,SubState,Result,ExecMainStatus 2> /dev/null)" || unit=""
  unit="${unit//$'\n'/ }"
  echo "$stopped (agent.service is not active${unit:+: $unit})"
  exit 1
fi
# disable-sudo-and-containers (#1770): sudo and both sockets must still be
# unusable. A revert restores the sudoers file; a restarted daemon recreates
# its socket.
if [[ "${DISABLE_SUDO_AND_CONTAINERS:-}" == true ]]; then
  # The verify step's sudo proof again: no non-interactive privilege at all.
  # sudo -n -l exits 0 while any NOPASSWD rule is left (sudo and sudo-rs);
  # with none it exits 1 with exactly one line from no_rule (see the verify
  # step for each). No sudo passes.
  no_rule='^(sudo: a password is required|sudo: interactive authentication is required'
  no_rule+='|(sudo: )?Sorry, user [^ ]+ may not run sudo on [^ ]+\.)$'
  if command -v sudo > /dev/null; then
    if LC_ALL=C sudo -n true > /dev/null 2>&1; then
      echo "$stopped (sudo works again although disable-sudo-and-containers is set)"
      exit 1
    fi
    sudo_status=0
    sudo_list="$(LC_ALL=C sudo -n -l 2>&1)" || sudo_status=$?
    if ((sudo_status == 0)); then
      echo "$stopped (sudo -n -l lists privileges again although" \
        "disable-sudo-and-containers is set)"
      exit 1
    fi
    if ((sudo_status != 1)) || [[ "$sudo_list" == *$'\n'* ||
      ! "$sudo_list" =~ $no_rule ]]; then
      echo "::error title=sudo removal unproven::sudo -n -l gave an unexpected" \
        "answer (exit $sudo_status) at the recheck; the removal of sudo is unproven"
      exit 1
    fi
  fi
  for socket in var/run/docker.sock run/containerd/containerd.sock; do
    path="${HARDEN_RUNNER_ROOT:-}/$socket"
    if [[ -r "$path" || -w "$path" ]]; then
      echo "$stopped (/$socket is accessible again although" \
        "disable-sudo-and-containers is set)"
      exit 1
    fi
  done
fi
# Which agent the verify step proved, from its step output (#1668).
case "${HARDEN_RUNNER_AGENT:-}" in
  standard) ;;
  ebpf)
    if [[ "${LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT:-}" != true ]]; then
      echo "::error title=harden-runner agent refused::the eBPF fallback agent is" \
        "running but LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT is not true"
      exit 1
    fi
    # Its block-mode lines must still be there, and no other policy or revert
    # line of its own may have appeared since (the v1.9.5 binary has
    # "deny-list applied", "failed to apply ...", "Reverted changes" and
    # "Error in Initialization"). Any job step can write agent.log by now, so
    # this cannot prove enforcement: a step can only make it fail.
    log="${HARDEN_RUNNER_ROOT:-}/home/agent/agent.log"
    stamp='[A-Z][a-z]{2}, [0-9]{2} [A-Z][a-z]{2} [0-9]{4} '
    stamp+='[0-9]{2}:[0-9]{2}:[0-9]{2} [A-Z]+:'
    for proof in '\[buildInfo\] name=AgentAlpha ' '.*NetMode:ebpf[ }]' \
      '\[tracerManager\] block-policy applied$'; do
      if ! grep -qE -m 1 "^${stamp}${proof}" "$log" 2> /dev/null; then
        echo "$stopped (agent.log no longer shows the eBPF agent's block mode)"
        exit 1
      fi
    done
    policy="^${stamp}\[tracerManager\] ([a-z-]+-policy applied|deny-list"
    policy+=" applied|failed to apply )"
    others="$(grep -E "$policy" "$log" 2> /dev/null |
      grep -vE "^${stamp}\[tracerManager\] block-policy applied\$")" || others=""
    if [[ -n "$others" ]]; then
      echo "$stopped (the eBPF agent applied a policy other than block)"
      exit 1
    fi
    if grep -qE "^${stamp}(Reverted changes|Error in Initialization( .*)?)\$" \
      "$log" 2> /dev/null; then
      echo "$stopped (agent.log reports that the eBPF agent reverted)"
      exit 1
    fi
    echo "harden-runner eBPF agent is still active in block mode (accepted" \
      "because LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT is true)"
    exit 0
    ;;
  *)
    echo "::error title=harden-runner agent unproven::the verify step did not" \
      "record which agent it verified (steps.verify-harden-runner.outputs.agent)"
    exit 1
    ;;
esac
# A revert in progress leaves the unit active but has already restored DNS.
resolved="${HARDEN_RUNNER_ROOT:-}/etc/systemd/resolved.conf"
if ! grep -qxF 'DNS=127.0.0.1' "$resolved" 2> /dev/null; then
  echo "$stopped (resolved.conf no longer uses the agent's DNS proxy: revert" \
    "in progress or DNS changed by a step)"
  exit 1
fi
echo "harden-runner agent is still active and enforcing DNS"
# lgtm-ci-inline:end recheck-harden-runner-agent
