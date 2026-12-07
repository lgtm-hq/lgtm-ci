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
	install_fixture security/harden-runner-agent/healthy-agent.log \
		"$ROOT/home/agent/agent.log"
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

# The build record the verify step accepted at startup (its output `build`,
# trailing space trimmed), as the healthy fixture logs it.
BUILD='Fri, 13 Nov 2026 10:00:00 GMT:[buildInfo] tag=v0.18.0 commit=7bfa6297a2bacca7a0844515ebf5a7ef90764d98 branch=HEAD'
AUDIT_STOPPED="::error title=harden-runner agent stopped::audit logging agent stopped mid-job"

_audit() {
	_recheck HARDEN_RUNNER_AGENT=audit HARDEN_RUNNER_BUILD="$BUILD" "$@"
}

@test "recheck-harden-runner-agent: confirmed audit fallback does not claim blocking enforcement" {
	rm "$ROOT/etc/systemd/resolved.conf"
	_audit
	assert_success
	assert_output "Audit agent active; egress is not blocked"
}

@test "recheck-harden-runner-agent: audit logging must remain active" {
	_audit SERVICE_STATE=failed
	assert_failure
	assert_output --partial "audit logging agent stopped mid-job"
}

@test "recheck-harden-runner-agent: audit rejects a reverted or failed initialization while active" {
	local record
	for record in 'Reverted changes' 'Reverted changes: firewall restored' \
		'Reverted changes (dns)' 'Error in Initialization' \
		'Error in Initialization tracer failed' 'Error in Initialization: failed'; do
		install_fixture security/harden-runner-agent/healthy-agent.log \
			"$ROOT/home/agent/agent.log"
		printf 'Fri, 13 Nov 2026 10:04:16 GMT:%s\n' "$record" >>"$ROOT/home/agent/agent.log"
		_audit
		assert_failure 1
		assert_output "$AUDIT_STOPPED (agent log unreadable or failed)"
	done
}

@test "recheck-harden-runner-agent: audit fails when the required log cannot be read" {
	rm "$ROOT/home/agent/agent.log"
	_audit
	assert_failure 1
	assert_output "$AUDIT_STOPPED (agent log unreadable or failed)"
	mkdir "$ROOT/home/agent/agent.log"
	_audit
	assert_failure 1
	assert_output "$AUDIT_STOPPED (agent log unreadable or failed)"
}

@test "recheck-harden-runner-agent: audit ignores unrelated process text" {
	printf '%s\n' 'Reverted changes' 'Error in Initialization argument' \
		'Fri, 13 Nov 2026 10:04:16 GMT:process arguments: Reverted changes' \
		'Fri, 13 Nov 2026 10:04:16 GMT:Reverted changesets listed' >>"$ROOT/home/agent/agent.log"
	_audit
	assert_success
	assert_output "Audit agent active; egress is not blocked"
}

@test "recheck-harden-runner-agent: audit rejects empty, truncated and unrelated logs" {
	local text
	for text in '' $' \n\t' 'unrelated log data' \
		'Fri, 13 Nov 2026 10:00:00 GMT:[buildInfo] tag=v0.18.0 commit=short' \
		'Fri, 13 Nov 2026 10:00:00 GMT:process arguments: [buildInfo] commit=7bfa6297a2bacca7a0844515ebf5a7ef90764d98'; do
		printf '%s\n' "$text" >"$ROOT/home/agent/agent.log"
		_audit
		assert_failure 1
		assert_output "$AUDIT_STOPPED (agent.log no longer starts with the build verified at startup)"
	done
}

@test "recheck-harden-runner-agent: audit requires the startup build record to stay first and only" {
	local restarted='Fri, 13 Nov 2026 10:09:00 GMT:[buildInfo] tag=v0.18.0 commit=7bfa6297a2bacca7a0844515ebf5a7ef90764d98 branch=HEAD '
	# A restart replaced the log: same binary, new start.
	printf '%s\n' "$restarted" 'Fri, 13 Nov 2026 10:09:01 GMT:read config' >"$ROOT/home/agent/agent.log"
	_audit
	assert_failure 1
	assert_output "$AUDIT_STOPPED (agent.log no longer starts with the build verified at startup)"
	# A restart appended to the log: two build records.
	install_fixture security/harden-runner-agent/healthy-agent.log "$ROOT/home/agent/agent.log"
	printf '%s\n' "$restarted" >>"$ROOT/home/agent/agent.log"
	_audit
	assert_failure 1
	assert_output "$AUDIT_STOPPED (agent.log no longer starts with the build verified at startup)"
}

@test "recheck-harden-runner-agent: audit without the startup build record fails" {
	install_fixture security/harden-runner-agent/healthy-agent.log "$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=audit
	assert_failure 1
	assert_output "$AUDIT_STOPPED (agent.log no longer starts with the build verified at startup)"
	_recheck HARDEN_RUNNER_AGENT=audit HARDEN_RUNNER_BUILD="${BUILD/v0.18.0/v0.18.1}"
	assert_failure 1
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
	# Only the audit and opt-in eBPF branches read agent.log; the standard
	# agent keeps the DNS and systemd verdict.
	run sed -n '/lgtm-ci-inline:begin/,/lgtm-ci-inline:end/{/^  audit)$/,/^    ;;$/d; /^  ebpf)$/,/^    ;;$/d;p;}' "$SCRIPT"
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

@test "recheck-harden-runner-agent: unrelated tracer lines do not fail the eBPF agent" {
	cp "$EBPF_LOG" "$ROOT/home/agent/agent.log"
	printf '%s\n' 'Thu, 19 Nov 2026 16:40:00 GMT:[tracerManager] skipped deny-list, no denied endpoints' \
		'Thu, 19 Nov 2026 16:40:01 GMT:[tracerManager] flushed DNS cache' \
		'audit-policy applied' >>"$ROOT/home/agent/agent.log"
	_recheck HARDEN_RUNNER_AGENT=ebpf LGTM_CI_ALLOW_HARDEN_RUNNER_EBPF_AGENT=true
	assert_success
}
