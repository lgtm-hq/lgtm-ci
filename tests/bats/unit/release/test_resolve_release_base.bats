#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/resolve-release-base.sh (#910)
#
# Cases refer to the consumer-side cases of #910 (see the build report).

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/resolve-release-base.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_resolve() {
	run bash -c 'cd "$RS_WORK" && DEFAULT_BRANCH=main "$@" "$0" 2>&1' "$SCRIPT" env "$@"
}

@test "case 1 ordinary: base is the event commit when main has not moved" {
	local tip
	tip="$(rs_remote_tip)"
	run_resolve
	assert_success
	assert_line "base-sha=${tip}"
	assert_line "live-tip=${tip}"
	assert_line "base-moved=false"
	refute_output --partial "::notice"
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$tip"
}

@test "case 3 old re-run: base is the live tip several commits ahead of the event commit" {
	rs_land "fix: one"
	rs_land "feat: two"
	local tip event
	tip="$(rs_remote_tip)"
	event="$(git -C "$RS_WORK" rev-parse HEAD)"
	run_resolve
	assert_success
	assert_line "base-sha=${tip}"
	assert_output --partial "::notice title=release base::computing on the live main tip ${tip}"
	# Network only (fix round 1): the work tree is checked out by
	# checkout-release-base.sh in a step without a token.
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$event"
	run git -C "$RS_WORK" cat-file -e "${tip}^{commit}"
	assert_success
}

@test "fix round 1 (Sol 6): a shallow checkout is deepened before any ancestry decision" {
	git clone -q --depth 1 "file://${RS_REMOTE}" "${BATS_TEST_TMPDIR}/shallow"
	assert_equal "$(git -C "${BATS_TEST_TMPDIR}/shallow" rev-parse --is-shallow-repository)" "true"
	run bash -c 'cd "$BATS_TEST_TMPDIR/shallow" && DEFAULT_BRANCH=main "$0" 2>&1' "$SCRIPT"
	assert_success
	assert_equal "$(git -C "${BATS_TEST_TMPDIR}/shallow" rev-parse --is-shallow-repository)" "false"
}

@test "fix round 1 (Opus nit): only the exact branch ref counts in the remote listing" {
	(cd "$RS_OTHER" && git push -q origin "main:refs/heads/x/refs/heads/main")
	run_resolve
	assert_success
	assert_line "base-sha=$(rs_remote_tip)"
}

@test "fix round 1: a failure writes a machine-readable failure-reason output" {
	git -C "$RS_WORK" remote set-url origin "${BATS_TEST_TMPDIR}/missing.git"
	run_resolve
	assert_failure
	assert_equal "$(get_github_output failure-reason)" "remote-unreadable"
}

@test "case 10 shipped then later change then old re-run: computes on the later change with fresh tags" {
	rs_land "chore(release): version 1.1.0"
	rs_land_tag v1.1.0
	rs_land "fix: later change"
	run_resolve
	assert_success
	assert_line "base-sha=$(rs_remote_tip)"
	run git -C "$RS_WORK" rev-parse --verify -q "refs/tags/v1.1.0"
	assert_success
}

@test "case 12 remote unreadable: a fetch error fails red, never 'not moved'" {
	git -C "$RS_WORK" remote set-url origin "${BATS_TEST_TMPDIR}/missing.git"
	run_resolve
	assert_failure
	assert_output --partial "::error title=remote unreadable::"
	refute_output --partial "base-sha="
}

@test "case 13 default branch missing on origin fails red with its own reason" {
	run bash -c 'cd "$RS_WORK" && DEFAULT_BRANCH=trunk "$0" 2>&1' "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=default branch missing::origin has no branch trunk"
}

@test "case 13 default branch name unknown or invalid fails red" {
	run bash -c 'cd "$RS_WORK" && DEFAULT_BRANCH= "$0" 2>&1' "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=default branch unknown::"
	run bash -c 'cd "$RS_WORK" && DEFAULT_BRANCH="bad..name" "$0" 2>&1' "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=default branch unreadable::"
}

@test "case 12 tags are mirrored: a tag deleted on origin is gone locally" {
	git -C "$RS_WORK" tag v9.9.9
	run_resolve
	assert_success
	run git -C "$RS_WORK" rev-parse --verify -q "refs/tags/v9.9.9"
	assert_failure
}

@test "case 21 bound base: EXPECTED_BASE is checked out and a move is reported" {
	local base
	base="$(rs_remote_tip)"
	rs_land "feat: after prepare"
	run_resolve EXPECTED_BASE="$base"
	assert_success
	assert_line "base-sha=${base}"
	assert_line "live-tip=$(rs_remote_tip)"
	assert_line "base-moved=true"
	assert_equal "$(git -C "$RS_WORK" rev-parse HEAD)" "$base"
}

@test "case 21 bound base: a malformed EXPECTED_BASE fails red" {
	run_resolve EXPECTED_BASE="not-a-sha"
	assert_failure
	assert_output --partial "::error title=release base unreadable::"
}

@test "credential rule: the token reaches git only through the environment" {
	mkdir -p "${BATS_TEST_TMPDIR}/spy"
	cat >"${BATS_TEST_TMPDIR}/spy/git" <<'SPY'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$BATS_TEST_TMPDIR/git-argv.log"
env | grep -c '^GIT_CONFIG_VALUE_0=AUTHORIZATION: basic ' >>"$BATS_TEST_TMPDIR/git-env.log" || true
# One line per call: whether a token variable or global config is visible.
printf '%s|%s|%s\n' "${GH_TOKEN:+token}" "${GIT_CONFIG_GLOBAL:-global}" "$*" >>"$BATS_TEST_TMPDIR/git-calls.log"
exec /usr/bin/env -u GIT_CONFIG_COUNT -u GIT_CONFIG_KEY_0 -u GIT_CONFIG_VALUE_0 "$REAL_GIT" "$@"
SPY
	chmod +x "${BATS_TEST_TMPDIR}/spy/git"
	run bash -c 'cd "$RS_WORK" && REAL_GIT="$(command -v git)" PATH="$BATS_TEST_TMPDIR/spy:$PATH" \
		GH_TOKEN=secret-token-value DEFAULT_BRANCH=main "$0" 2>&1' "$SCRIPT"
	assert_success
	run grep -c "secret-token-value" "${BATS_TEST_TMPDIR}/git-argv.log"
	assert_output "0"
	run grep -c "^1$" "${BATS_TEST_TMPDIR}/git-env.log"
	refute_output "0"
	# Fix round 1 (Sol 2): every non-network git call runs with no token
	# variable and no global config; only ls-remote and fetch see the token.
	run grep -vE '\|(-c core.hooksPath=/dev/null )?(ls-remote|fetch) ' "${BATS_TEST_TMPDIR}/git-calls.log"
	refute_output --partial "token|"
	refute_output --partial "|global|"
	run grep -E '^token\|.*(ls-remote|fetch) ' "${BATS_TEST_TMPDIR}/git-calls.log"
	assert_success
}
