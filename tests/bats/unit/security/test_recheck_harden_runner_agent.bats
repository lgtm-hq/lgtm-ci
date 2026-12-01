#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/bootstrap/recheck-harden-runner-agent.sh (#1203, #1668)
#
# The source script of the generated "Recheck harden-runner agent" step that
# ends every job with the startup verify step, and of the copy right before
# each irreversible publish step (#1551). sync_inline_blocks.py --check
# keeps every inline copy equal to this body;
# test_harden_runner_verify_contract.py pins where the copies sit. systemctl
# is stubbed. For the standard agent the verdict is systemd state plus its resolved.conf;
# agent.log is never read. The eBPF agent (opt-in, #1668) is checked separately.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/bootstrap/recheck-harden-runner-agent.sh"

setup() {
	scrub_ci_step_env
	# Keep kcov tracing through env -i, or the script is never measured.
	kcov_trace_env
	ROOT="${BATS_TEST_TMPDIR}/root"
	STUBS="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$ROOT/home/agent" "$ROOT/etc/systemd" "$STUBS"
	# What a healthy agent writes before Initialized (v0.18.0 dnsconfig.go).
	printf '[Resolve]\nDNS=127.0.0.1\nDomains=~.\n' \
		>"$ROOT/etc/systemd/resolved.conf"
	# is-active answers from SERVICE_STATE; show prints SHOW_OUTPUT (or exits
	# SHOW_STATUS when set); any other call is a bug.
	cat >"$STUBS/systemctl" <<'STUB'
#!/usr/bin/env bash
case "$*" in
'is-active --quiet agent.service') [[ "$SERVICE_STATE" == active ]] ;;
'show agent.service -p ActiveState,SubState,Result,ExecMainStatus')
	[[ -z "${SHOW_STATUS:-}" ]] || exit "$SHOW_STATUS"
	printf '%s' "${SHOW_OUTPUT:-}"
	;;
*) exit 90 ;;
esac
STUB
	chmod +x "$STUBS/systemctl"
	# Symlinks to real tools last: chmod would follow them to root-owned
	# binaries on Linux runners.
	ln -s "$BASH" "$STUBS/bash"
	ln -s "$(command -v grep)" "$STUBS/grep"
}

# Run the script with only the stubs on PATH, as on a GitHub-hosted Linux
# runner unless the caller overrides a variable. HARDEN_RUNNER_ROOT points at
# a fake resolved.conf and an agent.log the script must ignore.
_recheck() {
	run env -i "${KCOV_TRACE_ENV[@]}" PATH="$STUBS" HARDEN_RUNNER_ROOT="$ROOT" SERVICE_STATE=active HARDEN_RUNNER_AGENT=standard \
		RUNNER_ENVIRONMENT=github-hosted RUNNER_OS=Linux "$@" \
		"$BASH" "$SCRIPT"
}

STOPPED="::error title=harden-runner agent stopped::harden-runner agent stopped enforcing mid-job; steps after it ran unhardened"

@test "recheck-harden-runner-agent: an active agent passes" {
	_recheck
	assert_success
	assert_output "harden-runner agent is still active and enforcing DNS"
}

@test "recheck-harden-runner-agent: a failed agent.service fails with its Result" {
	_recheck SERVICE_STATE=failed SHOW_OUTPUT=$'ActiveState=failed\nSubState=failed\nResult=exit-code\nExecMainStatus=1\n'
	assert_failure 1
	assert_output "$STOPPED (agent.service is not active: ActiveState=failed SubState=failed Result=exit-code ExecMainStatus=1)"
}

@test "recheck-harden-runner-agent: an inactive agent.service fails with its Result" {
	_recheck SERVICE_STATE=inactive SHOW_OUTPUT=$'ActiveState=inactive\nSubState=dead\nResult=success\nExecMainStatus=0\n'
	assert_failure 1
	assert_output "$STOPPED (agent.service is not active: ActiveState=inactive SubState=dead Result=success ExecMainStatus=0)"
}

@test "recheck-harden-runner-agent: an inactive agent fails even when systemctl show fails" {
	_recheck SERVICE_STATE=failed SHOW_STATUS=1
	assert_failure 1
	assert_output "$STOPPED (agent.service is not active)"
}

@test "recheck-harden-runner-agent: agent.log is ignored; systemd state decides" {
	# v0.18.0 logs root-process arguments unescaped, so a step can forge a
	# line identical to the agent's own "Reverted changes" message. Healthy
	# service, forged log: pass.
	install_fixture security/harden-runner-agent/healthy-agent.log \
		"$ROOT/home/agent/agent.log"
	cat >>"$ROOT/home/agent/agent.log" <<'LOG'
Fri, 13 Nov 2026 10:04:16 GMT:sudo process started: Exe: /usr/bin/printf, Arguments: [printf x
Fri, 13 Nov 2026 10:04:16 GMT:Reverted changes
Fri, 13 Nov 2026 10:04:16 GMT:Error in Initialization
 y]
LOG
	_recheck
	assert_success
	assert_output "harden-runner agent is still active and enforcing DNS"
	# An unreadable log does not matter either.
	if [[ "$(id -u)" != 0 ]]; then
		chmod 000 "$ROOT/home/agent/agent.log"
		_recheck
		chmod 644 "$ROOT/home/agent/agent.log"
		assert_success
	fi
}

@test "recheck-harden-runner-agent: self-hosted and non-Linux runners pass silently" {
	local runner
	printf 'Fri, 13 Nov 2026 10:10:00 GMT:Reverted changes\n' \
		>"$ROOT/home/agent/agent.log"
	for runner in self-hosted/Linux self-hosted/macOS github-hosted/macOS \
		github-hosted/Windows; do
		_recheck RUNNER_ENVIRONMENT="${runner%/*}" RUNNER_OS="${runner#*/}" \
			SERVICE_STATE=failed
		assert_success
		assert_output ""
	done
}

@test "recheck-harden-runner-agent: missing runner variables fail" {
	_recheck RUNNER_ENVIRONMENT=
	assert_failure 1
	assert_output --partial "::error title=unknown runner::"
	_recheck RUNNER_OS=
	assert_failure 1
	assert_output --partial "::error title=unknown runner::"
}

@test "recheck-harden-runner-agent: the inline body has no sourcing, checkout, network or wait" {
	run sed -n '/lgtm-ci-inline:begin/,/lgtm-ci-inline:end/p' "$SCRIPT"
	assert_success
	assert_output --partial "lgtm-ci-inline:begin recheck-harden-runner-agent"
	refute_output --regexp '(^|[[:space:]])(source|\.|curl|wget|git|exec|sleep) '
	refute_output --partial 'agent.status'
	refute_output --partial 'agent.json'
	refute_output --partial 'set -euo pipefail'
	# agent.log is read only in the opt-in eBPF branch (#1668), never for the
	# standard agent.
	run sed -n '/lgtm-ci-inline:begin/,/lgtm-ci-inline:end/{/^  ebpf)$/,/^    ;;$/d;p;}' "$SCRIPT"
	assert_output --partial 'standard) ;;'
	refute_output --partial 'agent.log'
}

@test "recheck-harden-runner-agent: an active agent mid-revert (DNS restored) fails" {
	# RevertChanges clears the firewall, restores resolved.conf, then restarts
	# Docker before exiting, so the unit can still be active here.
	printf '[Resolve]\n#DNS=\n' >"$ROOT/etc/systemd/resolved.conf"
	_recheck
	assert_failure 1
	assert_output "$STOPPED (resolved.conf no longer uses the agent's DNS proxy: revert in progress or DNS changed by a step)"
}

@test "recheck-harden-runner-agent: a missing resolved.conf fails" {
	rm "$ROOT/etc/systemd/resolved.conf"
	_recheck
	assert_failure 1
	assert_output --partial "resolved.conf no longer uses the agent's DNS proxy"
}

@test "recheck-harden-runner-agent: DNS=127.0.0.1 only as part of a longer line fails" {
	printf '[Resolve]\nDNS=127.0.0.10\n#DNS=127.0.0.1 old\n' \
		>"$ROOT/etc/systemd/resolved.conf"
	_recheck
	assert_failure 1
}

# --- which agent the verify step proved (#1668) -----------------------------

EBPF_LOG="${PROJECT_ROOT}/tests/fixtures/security/harden-runner-agent/ebpf-agent.log"

@test "recheck-harden-runner-agent: a missing or unknown verified agent fails closed" {
	local agent
	for agent in '' Standard eBPF other; do
		_recheck HARDEN_RUNNER_AGENT="$agent"
		assert_failure 1
		assert_output "::error title=harden-runner agent unproven::the verify step did not record which agent it verified (steps.verify-harden-runner.outputs.agent)"
	done
}

@test "recheck-harden-runner-agent: the standard agent is unchanged with the switch on" {
	_recheck LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_success
	assert_output "harden-runner agent is still active and enforcing DNS"
	printf '[Resolve]\nDNS=8.8.8.8\n' >"$ROOT/etc/systemd/resolved.conf"
	_recheck LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_failure 1
	assert_output --partial "resolved.conf no longer uses the agent's DNS proxy"
}

@test "recheck-harden-runner-agent: the eBPF agent with the switch and its block-mode lines passes" {
	# resolved.conf is the eBPF agent's untouched one: not required.
	printf '[Resolve]\n' >"$ROOT/etc/systemd/resolved.conf"
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_success
	assert_output "harden-runner eBPF agent is still active in block mode (accepted because LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT is true)"
}

@test "recheck-harden-runner-agent: the eBPF agent without the switch set to exactly true fails" {
	local value
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	for value in '' false TRUE True 1 yes ' true' 'true '; do
		_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT="$value"
		assert_failure 1
		assert_output "::error title=harden-runner agent refused::the eBPF fallback agent is running but LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT is not true"
	done
}

@test "recheck-harden-runner-agent: the eBPF agent missing any block-mode line fails" {
	local drop
	for drop in 'name=AgentAlpha' 'NetMode:ebpf' 'block-policy applied'; do
		grep -vF "$drop" "$EBPF_LOG" >"$ROOT/home/agent/agent.log"
		_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
		assert_failure 1
		assert_output "$STOPPED (agent.log no longer shows the eBPF agent's block mode)"
	done
	rm "$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_failure 1
	assert_output "$STOPPED (agent.log no longer shows the eBPF agent's block mode)"
}

@test "recheck-harden-runner-agent: an inactive eBPF agent fails before anything else" {
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true SERVICE_STATE=failed SHOW_STATUS=1
	assert_failure 1
	assert_output "$STOPPED (agent.service is not active)"
}

@test "recheck-harden-runner-agent: block-policy followed by another policy fails (#1672 review)" {
	local line
	for line in 'audit-policy applied' 'deny-list applied, denied endpoints:[x]' 'failed to apply block-policy : boom'; do
		cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
		printf 'Thu, 19 Nov 2026 16:40:00 GMT:[tracerManager] %s\n' "$line" >>"$ROOT/home/agent/agent.log"
		_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
		assert_failure 1
		assert_output "$STOPPED (the eBPF agent applied a policy other than block)"
	done
}

@test "recheck-harden-runner-agent: an eBPF agent that logged a revert fails" {
	local line
	for line in 'Reverted changes' 'Error in Initialization tracer failed'; do
		cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
		printf 'Thu, 19 Nov 2026 16:40:00 GMT:%s\n' "$line" >>"$ROOT/home/agent/agent.log"
		_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
		assert_failure 1
		assert_output "$STOPPED (agent.log reports that the eBPF agent reverted)"
	done
}

# --- #1770: DISABLE_SUDO_AND_CONTAINERS ----------------------------------------

NO_SUDO='DISABLE_SUDO_AND_CONTAINERS=true'

# A sudo for the two probes; any other call is a bug. `-n true` exits
# SUDO_STATUS (default 1, refused). `-n -l` prints SUDO_LIST (default: sudo's
# answer when no rule needs no password) and exits SUDO_LIST_STATUS (default 1).
_sudo_stub() {
	cat >"$STUBS/sudo" <<'STUB'
#!/usr/bin/env bash
[[ "${LC_ALL:-}" == C ]] || exit 91
case "$*" in
'-n true')
	printf '%s\n' "${SUDO_TRUE-sudo: a password is required}" >&2
	exit "${SUDO_STATUS:-1}"
	;;
'-n -l')
	printf '%s\n' "${SUDO_LIST-sudo: a password is required}" >&2
	exit "${SUDO_LIST_STATUS:-1}"
	;;
*) exit 90 ;;
esac
STUB
	chmod +x "$STUBS/sudo"
}

UNPROVEN='::error title=sudo removal unproven::sudo -n -l gave an unexpected answer'

@test "recheck-harden-runner-agent: sudo and containers still removed passes (#1770)" {
	# No sudo binary at all.
	_recheck "$NO_SUDO"
	assert_success
	assert_output "harden-runner agent is still active and enforcing DNS"
	# sudo refuses, and lists nothing without a password (or under listpw=never).
	_sudo_stub
	_recheck "$NO_SUDO"
	assert_success
	_recheck "$NO_SUDO" SUDO_LIST='Sorry, user runner may not run sudo on runnervm.'
	assert_success
}

@test "recheck-harden-runner-agent: a command-scoped NOPASSWD rule fails (#1770)" {
	_sudo_stub
	_recheck "$NO_SUDO" SUDO_LIST_STATUS=0 \
		SUDO_LIST=$'User runner may run the following commands on runnervm:\n    (root) NOPASSWD: /bin/sh'
	assert_failure 1
	assert_output "$STOPPED (sudo -n -l lists privileges again although disable-sudo-and-containers is set)"
}

@test "recheck-harden-runner-agent: the live answers of both hosted images pass (#1770)" {
	# Run 46611773364: ubuntu-24.04 (sudo 1.9.15p5), then ubuntu-26.04
	# (sudo-rs 0.2.13) on two runner hostnames; then sudo-rs with a password rule.
	local host
	_sudo_stub
	_recheck "$NO_SUDO" SUDO_TRUE='sudo: a password is required' \
		SUDO_LIST='sudo: a password is required'
	assert_success
	for host in runnervm3lb7s ip-10-0-136-198; do
		_recheck "$NO_SUDO" SUDO_TRUE="sudo: I'm sorry runner. I'm afraid I can't do that" \
			SUDO_LIST="sudo: Sorry, user runner may not run sudo on $host."
		assert_success
		assert_output "harden-runner agent is still active and enforcing DNS"
	done
	_recheck "$NO_SUDO" SUDO_LIST='sudo: interactive authentication is required'
	assert_success
}

@test "recheck-harden-runner-agent: sudo-rs rules and answers it cannot classify fail (#1770)" {
	local answer
	_sudo_stub
	_recheck "$NO_SUDO" SUDO_LIST_STATUS=0 \
		SUDO_LIST=$'User runner may run the following commands on runnervm3lb7s:\n    (root) NOPASSWD: /bin/sh'
	assert_failure 1
	assert_output "$STOPPED (sudo -n -l lists privileges again although disable-sudo-and-containers is set)"
	for answer in 'sudo: Interaction is required' \
		'sudo: Sorry, user runner may not run sudo on runnervm3lb7s' \
		$'sudo: Sorry, user runner\nx may not run sudo on h.'; do
		_recheck "$NO_SUDO" SUDO_LIST="$answer"
		assert_failure 1
		assert_output "$UNPROVEN (exit 1) at the recheck; the removal of sudo is unproven"
	done
}

@test "recheck-harden-runner-agent: an existing socket at mode 0000 is closed (#1770)" {
	[[ "$(id -u)" != 0 ]] || skip "root reads any file"
	command -v python3 >/dev/null || skip "python3 binds the socket"
	local socket
	for socket in var/run/docker.sock run/containerd/containerd.sock; do
		mkdir -p "$ROOT/${socket%/*}"
		(cd "$ROOT/${socket%/*}" && python3 -c \
			'import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])' \
			"${socket##*/}")
		[[ -S "$ROOT/$socket" ]]
		chmod 000 "$ROOT/$socket"
	done
	_recheck "$NO_SUDO"
	assert_success
	chmod 600 "$ROOT/var/run/docker.sock"
	_recheck "$NO_SUDO"
	assert_failure 1
	assert_output "$STOPPED (/var/run/docker.sock is accessible again although disable-sudo-and-containers is set)"
}

@test "recheck-harden-runner-agent: an unexpected sudo -n -l answer fails closed (#1770)" {
	# bats' run sets $status, so the expected exit is kept in `code`.
	local case code
	_sudo_stub
	for case in '1|sudo: unable to read /etc/sudoers' '1|' '126|sudo: a password is required'; do
		code="${case%%|*}"
		_recheck "$NO_SUDO" SUDO_LIST="${case#*|}" SUDO_LIST_STATUS="$code"
		assert_failure 1
		assert_output "$UNPROVEN (exit $code) at the recheck; the removal of sudo is unproven"
	done
}

@test "recheck-harden-runner-agent: sudo working again fails, for either agent (#1770)" {
	_sudo_stub
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	_recheck "$NO_SUDO" SUDO_STATUS=0
	assert_failure 1
	assert_output "$STOPPED (sudo works again although disable-sudo-and-containers is set)"
	_recheck "$NO_SUDO" SUDO_STATUS=0 HARDEN_RUNNER_AGENT=ebpf \
		LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_failure 1
	assert_output "$STOPPED (sudo works again although disable-sudo-and-containers is set)"
}

@test "recheck-harden-runner-agent: an accessible container socket fails (#1770)" {
	[[ "$(id -u)" != 0 ]] || skip "root reads any file"
	local socket mode
	for socket in var/run/docker.sock run/containerd/containerd.sock; do
		for mode in 660 400 200; do
			rm -rf "$ROOT/var" "$ROOT/run"
			mkdir -p "$ROOT/${socket%/*}"
			: >"$ROOT/$socket"
			chmod "$mode" "$ROOT/$socket"
			_recheck "$NO_SUDO"
			assert_failure 1
			assert_output "$STOPPED (/$socket is accessible again although disable-sudo-and-containers is set)"
		done
		chmod 000 "$ROOT/$socket"
		_recheck "$NO_SUDO"
		assert_success
	done
}

@test "recheck-harden-runner-agent: without the option sudo is not checked (#1770)" {
	local value
	_sudo_stub
	mkdir -p "$ROOT/var/run"
	: >"$ROOT/var/run/docker.sock"
	for value in '' false; do
		_recheck DISABLE_SUDO_AND_CONTAINERS="$value" SUDO_STATUS=0
		assert_success
		assert_output "harden-runner agent is still active and enforcing DNS"
	done
}

@test "recheck-harden-runner-agent: unverified runners skip the sudo check (#1770)" {
	local runner
	_sudo_stub
	for runner in self-hosted/Linux github-hosted/macOS; do
		_recheck "$NO_SUDO" SUDO_STATUS=0 RUNNER_ENVIRONMENT="${runner%/*}" \
			RUNNER_OS="${runner#*/}"
		assert_success
		assert_output ""
	done
}

@test "recheck-harden-runner-agent: an inactive agent is reported before sudo (#1770)" {
	_sudo_stub
	_recheck "$NO_SUDO" SUDO_STATUS=0 SERVICE_STATE=failed SHOW_STATUS=1
	assert_failure 1
	assert_output "$STOPPED (agent.service is not active)"
}

@test "recheck-harden-runner-agent: unrelated tracer lines do not fail the eBPF agent" {
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	printf '%s\n' 'Thu, 19 Nov 2026 16:40:00 GMT:[tracerManager] skipped deny-list, no denied endpoints' \
		'Thu, 19 Nov 2026 16:40:01 GMT:[tracerManager] flushed DNS cache' \
		'audit-policy applied' >>"$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_success
}
