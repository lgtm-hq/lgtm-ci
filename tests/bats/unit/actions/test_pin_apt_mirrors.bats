#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/pin-apt-mirrors.sh (#1993)

load "../../../helpers/common"

setup() {
	export SCRIPT="$PROJECT_ROOT/scripts/ci/actions/pin-apt-mirrors.sh"
	export CHECK="$PROJECT_ROOT/tests/fixtures/apt-mirror-pin/check-mirrors.sh"
	export APT_MIRROR_FILE="$BATS_TEST_TMPDIR/apt/apt-mirrors.txt"
	export LGTM_CI_APT_EGRESS_CONFIG="$BATS_TEST_TMPDIR/agent.json"
	export LGTM_CI_APT_MACHINE=x86_64
	# Unprivileged test mode: APT_MIRROR_FILE is honoured, sudo never runs.
	export APT_PIN_TEST_MODE=1
	unset LGTM_CI_APT_KEEP_MIRRORS
	mkdir -p "$BATS_TEST_TMPDIR/apt" "$BATS_TEST_TMPDIR/bin"
	printf '%s\t%s\n' \
		http://us-west-2.ec2.archive.ubuntu.com/ubuntu/ priority:1 \
		https://archive.ubuntu.com/ubuntu/ priority:2 \
		https://security.ubuntu.com/ubuntu/ priority:3 >"$APT_MIRROR_FILE"
}

write_agent() {
	printf '{"egress_policy":"%s","allowed_endpoints":"%s"}\n' "$1" "$2" \
		>"$LGTM_CI_APT_EGRESS_CONFIG"
}

# A command on PATH that records its arguments and fails.
fail_shim() {
	printf '#!/usr/bin/env bash\necho "$0 $*" >>"%s/calls"\nexit 1\n' \
		"$BATS_TEST_TMPDIR" >"$BATS_TEST_TMPDIR/bin/$1"
	chmod +x "$BATS_TEST_TMPDIR/bin/$1"
}

staged_leftovers() {
	find "$BATS_TEST_TMPDIR/apt" -name '.apt-mirrors.txt.*' | wc -l | tr -d ' '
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
	[ "$(staged_leftovers)" = "0" ]
}

@test "pin-apt-mirrors: the pinned Azure list passes the self-test check" {
	write_agent block "archive.ubuntu.com:80 azure.archive.ubuntu.com:80 security.ubuntu.com:80"
	printf 'http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n' >"$APT_MIRROR_FILE"
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_failure
	run bash "$SCRIPT"
	assert_success
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_success
}

@test "pin-apt-mirrors: a custom or mixed list is left as it is, unlogged" {
	# A made-up user and password, joined here so no scanner sees a credential URL.
	local userinfo="user:s3cret"
	write_agent block "archive.ubuntu.com:80 azure.archive.ubuntu.com:80"
	printf '%s\t%s\n' \
		http://azure.archive.ubuntu.com/ubuntu/ priority:1 \
		"https://${userinfo}@mirror.example.com/ubuntu/?token=abc" priority:2 \
		>"$APT_MIRROR_FILE"
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "1 of its 2 entries is not a stock Ubuntu archive mirror"
	refute_output --partial "s3cret"
	refute_output --partial "token"
	refute_output --partial "mirror.example.com"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
}

@test "pin-apt-mirrors: a FIFO at the list path is refused without blocking" {
	write_agent audit "archive.ubuntu.com:80"
	rm -f "$APT_MIRROR_FILE"
	mkfifo "$APT_MIRROR_FILE"
	run timeout 10 bash "$SCRIPT"
	assert_success
	assert_output --partial "not a regular file"
	[ -p "$APT_MIRROR_FILE" ]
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

@test "pin-apt-mirrors: a failed rename fails the step and keeps the old list" {
	write_agent block "archive.ubuntu.com:80"
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	fail_shim mv
	PATH="$BATS_TEST_TMPDIR/bin:$PATH" run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=apt mirror pin failed::could not rename"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	[ "$(staged_leftovers)" = "0" ]
}

@test "pin-apt-mirrors: the list path is fixed outside test mode and never passed to sudo" {
	# Audit mode: production mode reads the real list but never writes it.
	write_agent audit "archive.ubuntu.com:80"
	cp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	fail_shim sudo
	APT_PIN_TEST_MODE="" PATH="$BATS_TEST_TMPDIR/bin:$PATH" run bash "$SCRIPT"
	assert_success
	assert_output --partial "APT_MIRROR_FILE is ignored outside APT_PIN_TEST_MODE"
	refute_output --partial "$APT_MIRROR_FILE"
	cmp "$APT_MIRROR_FILE" "$BATS_TEST_TMPDIR/before"
	[ ! -e "$BATS_TEST_TMPDIR/calls" ]
	run grep -F 'readonly SYSTEM_MIRROR_FILE=/etc/apt/apt-mirrors.txt' "$SCRIPT"
	assert_success
}

@test "pin-apt-mirrors: test mode never runs sudo" {
	write_agent block "archive.ubuntu.com:80"
	fail_shim sudo
	PATH="$BATS_TEST_TMPDIR/bin:$PATH" run bash "$SCRIPT"
	assert_success
	[ ! -e "$BATS_TEST_TMPDIR/calls" ]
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

@test "check-mirrors: the image's own lists fail the self-test check" {
	printf 'http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\n' >"$APT_MIRROR_FILE"
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_failure
	assert_output --partial "lacks lgtm-ci's pinned-list header"
}

@test "check-mirrors: wrong order, extra or missing entries fail" {
	local header='# Egress-allowed Ubuntu archive hosts, in priority order (#1664).'
	printf '%s\n%s\t%s\n%s\t%s\n' "$header" \
		http://archive.ubuntu.com/ubuntu priority:1 \
		http://azure.archive.ubuntu.com/ubuntu priority:2 >"$APT_MIRROR_FILE"
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_failure
	assert_output --partial "entry 1"
	printf '%s\n%s\t%s\n' "$header" \
		http://azure.archive.ubuntu.com/ubuntu priority:1 >"$APT_MIRROR_FILE"
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_failure
	assert_output --partial "has 1 entries, expected 2"
	printf '%s\n%s\t%s\n%s\t%s\n%s\t%s\n' "$header" \
		http://azure.archive.ubuntu.com/ubuntu priority:1 \
		http://archive.ubuntu.com/ubuntu priority:2 \
		https://archive.ubuntu.com/ubuntu priority:3 >"$APT_MIRROR_FILE"
	run bash "$CHECK" "$APT_MIRROR_FILE"
	assert_failure
}

@test "check-mirrors: the self-test runs the refused-first-mirror fallback probe" {
	local fixture="$PROJECT_ROOT/tests/fixtures/apt-mirror-pin"
	run grep -F "bash check-mirrors.sh && bash probe-fallback.sh && playwright install --with-deps" \
		"$fixture/package.json"
	assert_success
	run grep -F $'printf \'%s\\tpriority:1\\n%s\\tpriority:2\\n\' "$refused" "$fallback"' \
		"$fixture/probe-fallback.sh"
	assert_success
}
