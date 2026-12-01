#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for the bun-cache steps of scripts/ci/actions/setup-node.sh (#1778)
#
# bun-cache prints the Bun install cache directory (reusable-site-quality.yml).
# bun-cache-plan gives the Node test facades' read-write and restore-only
# cache steps one key, restore-key list and path list: the values the
# facade's cache step computed in expressions before #1778, byte for byte, so
# read-write restores and saves the same entries as before.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-node.sh"
HASH="3f9a1c0d5e7b2a4c6e8f0a1b3c5d7e9f1a2b4c6d8e0f2a4b6c8d0e2f4a6b8c0d"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK"
	mock_command bun "/home/runner/.bun/install/cache"
}

teardown() {
	teardown_temp_dir
}

plan() {
	: >"$GITHUB_OUTPUT"
	run bash -c 'cd "$1" && STEP=bun-cache-plan RUNNER_OS="$2" NODE_VERSION="$3" \
		WORKING_DIRECTORY="$4" LOCK_HASH="$5" bash "$0"' \
		"$SCRIPT" "$WORK" "$@"
}

# Print one output of GITHUB_OUTPUT: a key=value line or a key<<DELIM block.
output_value() {
	awk -v key="$1" '
		index($0, key "=") == 1 && !delim { print substr($0, length(key) + 2); exit }
		index($0, key "<<") == 1 && !delim { delim = substr($0, length(key) + 3); next }
		delim && $0 == delim { exit }
		delim { print }
	' "$GITHUB_OUTPUT"
}

@test "setup-node: bun-cache uses bun pm cache with a package.json" {
	echo '{}' >"$WORK/package.json"
	run bash -c 'cd "$1" && STEP=bun-cache bash "$0"' "$SCRIPT" "$WORK"
	assert_success
	run output_value dir
	assert_output "/home/runner/.bun/install/cache"
}

@test "setup-node: bun-cache falls back to HOME without a package.json" {
	run bash -c 'cd "$1" && HOME=/home/someone STEP=bun-cache bash "$0"' "$SCRIPT" "$WORK"
	assert_success
	run output_value dir
	assert_output "/home/someone/.bun/install/cache"
}

# Golden: what the cache step's expressions gave before #1778 for the
# default inputs (working-directory ".", Node 22 on Linux).
@test "setup-node: bun-cache-plan gives the pre-#1778 key, restore-keys and path" {
	echo '{}' >"$WORK/package.json"
	plan Linux 22 . "$HASH"
	assert_success
	run output_value key
	assert_output "bun-Linux-22-${HASH}"
	run output_value restore-keys
	assert_output "bun-Linux-22-"$'\n'"bun-Linux-"
	run output_value path
	assert_output "/home/runner/.bun/install/cache"$'\n'"./node_modules"
	run output_value dir
	assert_output "/home/runner/.bun/install/cache"
}

@test "setup-node: bun-cache-plan keeps a working directory and an empty lock hash" {
	plan macOS 24.11.1 packages/web ""
	assert_success
	run output_value key
	assert_output "bun-macOS-24.11.1-"
	run output_value path
	assert_output "${HOME}/.bun/install/cache"$'\n'"packages/web/node_modules"
}

@test "setup-node: bun-cache-plan requires each input" {
	local name entry
	local -a vars=(RUNNER_OS=Linux NODE_VERSION=22 WORKING_DIRECTORY=. "LOCK_HASH=${HASH}")
	for name in RUNNER_OS NODE_VERSION WORKING_DIRECTORY LOCK_HASH; do
		local -a kept=()
		for entry in "${vars[@]}"; do
			[[ "$entry" == "${name}="* ]] || kept+=("$entry")
		done
		run env -u "$name" STEP=bun-cache-plan "${kept[@]}" bash "$SCRIPT"
		assert_failure
		assert_output --partial "${name} is required"
	done
}

@test "setup-node: bun-cache-plan refuses a cache directory with a newline" {
	echo '{}' >"$WORK/package.json"
	mock_command bun $'/tmp/a\nkey=forged'
	plan Linux 22 . "$HASH"
	assert_failure
	run output_value key
	assert_output ""
}

@test "setup-node: an unknown step fails" {
	run env STEP=nope bash "$SCRIPT"
	assert_failure
	assert_output "Unknown step: nope"
}
