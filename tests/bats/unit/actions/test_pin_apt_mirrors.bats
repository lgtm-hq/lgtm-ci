#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/pin-apt-mirrors.sh (#1993)

load "../../../helpers/common"

setup() {
	export SCRIPT="$PROJECT_ROOT/scripts/ci/actions/pin-apt-mirrors.sh"
	export APT_MIRROR_FILE="$BATS_TEST_TMPDIR/apt-mirrors.txt"
	export LGTM_CI_APT_EGRESS_CONFIG="$BATS_TEST_TMPDIR/agent.json"
	export LGTM_CI_APT_MACHINE=x86_64
	# No sudo in tests: install as the test user.
	export APT_PIN_SUDO=""
	unset LGTM_CI_APT_KEEP_MIRRORS
	printf '%s\t%s\n' \
		http://us-west-2.ec2.archive.ubuntu.com/ubuntu/ priority:1 \
		https://archive.ubuntu.com/ubuntu/ priority:2 \
		https://security.ubuntu.com/ubuntu/ priority:3 >"$APT_MIRROR_FILE"
}

write_agent() {
	printf '{"egress_policy":"%s","allowed_endpoints":"%s"}\n' "$1" "$2" \
		>"$LGTM_CI_APT_EGRESS_CONFIG"
}

@test "pin-apt-mirrors: block mode pins the list to the allowed hosts" {
	write_agent block "archive.ubuntu.com:80 azure.archive.ubuntu.com:80 security.ubuntu.com:80"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "[apt] pinned the apt mirror list"
	run grep -c "ec2\|https://" "$APT_MIRROR_FILE"
	assert_output "0"
	run grep -F "http://azure.archive.ubuntu.com/ubuntu" "$APT_MIRROR_FILE"
	assert_success
	local mode
	mode="$(stat -c '%a' "$APT_MIRROR_FILE" 2>/dev/null || stat -f '%Lp' "$APT_MIRROR_FILE")"
	[ "$mode" = "644" ]
}

@test "pin-apt-mirrors: audit mode leaves the list unchanged" {
	write_agent audit "archive.ubuntu.com:80"
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "left as it is"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
}

@test "pin-apt-mirrors: LGTM_CI_APT_KEEP_MIRRORS skips the rewrite" {
	write_agent block "archive.ubuntu.com:80"
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	LGTM_CI_APT_KEEP_MIRRORS=TRUE run bash "$SCRIPT"
	assert_success
	assert_output --partial "LGTM_CI_APT_KEEP_MIRRORS is set"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
}

@test "pin-apt-mirrors: no mirror list on the runner is a no-op" {
	rm -f "$APT_MIRROR_FILE"
	write_agent block "archive.ubuntu.com:80"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "no $APT_MIRROR_FILE on this runner"
	[ ! -e "$APT_MIRROR_FILE" ]
}

@test "pin-apt-mirrors: a second run changes nothing" {
	write_agent block "archive.ubuntu.com:80 azure.archive.ubuntu.com:80"
	run bash "$SCRIPT"
	assert_success
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/after-first"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "already names"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/after-first"
}

@test "pin-apt-mirrors: a failed install fails the step" {
	write_agent block "archive.ubuntu.com:80"
	APT_PIN_SUDO=false run bash "$SCRIPT"
	assert_failure
}

@test "pin-apt-mirrors: checkout-and-harden runs it on GitHub-hosted Linux only" {
	local action="$PROJECT_ROOT/.github/actions/checkout-and-harden/action.yml"
	run grep -F "run: bash .lgtm-ci-tooling/scripts/ci/actions/pin-apt-mirrors.sh" "$action"
	assert_success
	run grep -F "runner.environment == 'github-hosted'" "$action"
	assert_success
	run grep -F "runner.os == 'Linux'" "$action"
	assert_success
}
