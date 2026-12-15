#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Check setup-node's Bun cache outputs, warnings and install arguments.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-node.sh"
WARNING="::warning title=setup-node::no bun lockfile matched cache-dependency-path; cache key will not track dependencies"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	save_path
	unset FROZEN_LOCKFILE CACHE_DEPENDENCY_HASH
	mock_command_record bun "$BATS_TEST_TMPDIR/cache"
	cd "$BATS_TEST_TMPDIR"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# The runner evaluates hashFiles in the workspace before invoking this step.
_check_cache() {
	local digest="$1"
	local directory="${2:-$BATS_TEST_TMPDIR/cache}"
	run env STEP=bun-cache CACHE_DEPENDENCY_HASH="$digest" bash "$SCRIPT"
	assert_success
	if [[ -n "$digest" ]]; then
		assert_output ""
	else
		assert_output "$WARNING"
	fi
	run cat "$GITHUB_OUTPUT"
	assert_output "dir=$directory"$'\n'"hash=$digest"
}

_check_deps() {
	run env STEP=deps bash "$SCRIPT"
	assert_success
	refute_output --partial "::warning"
	run cat "$BATS_TEST_TMPDIR/mock_calls_bun"
	assert_output "$1"
}

@test "setup-node: a text lockfile freezes the install and matches the cache" {
	touch package.json bun.lock
	_check_cache text
	_check_deps $'pm cache\ninstall --frozen-lockfile'
}

@test "setup-node: a binary lockfile freezes the install and matches the cache" {
	touch package.json bun.lockb
	_check_cache binary
	_check_deps $'pm cache\ninstall --frozen-lockfile'
}

@test "setup-node: both lockfiles produce one frozen install" {
	touch package.json bun.lock bun.lockb
	_check_cache combined
	_check_deps $'pm cache\ninstall --frozen-lockfile'
}

@test "setup-node: reusable workflows without a dependency hash get only the cache directory" {
	touch package.json
	run env -u CACHE_DEPENDENCY_HASH STEP=bun-cache bash "$SCRIPT"
	assert_success
	refute_output --partial "::warning"
	run cat "$GITHUB_OUTPUT"
	assert_output "dir=$BATS_TEST_TMPDIR/cache"
}

@test "setup-node: no lockfile warns once and installs without freezing" {
	touch package.json
	_check_cache ""
	_check_deps $'pm cache\ninstall'
}

@test "setup-node: an unmatched custom path warns despite a local lockfile" {
	touch package.json bun.lockb
	_check_cache ""
	_check_deps $'pm cache\ninstall --frozen-lockfile'
}

@test "setup-node: a custom cache match does not freeze an unlocked project" {
	touch package.json custom.lock
	_check_cache custom
	_check_deps $'pm cache\ninstall'
}

@test "setup-node: disabled cache runs only the install without a warning" {
	touch package.json
	_check_deps install
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "setup-node: frozen-lockfile opt-out allows updates with a lockfile" {
	touch package.json bun.lock
	export FROZEN_LOCKFILE=false
	_check_deps install
}

@test "setup-node: a nested project freezes from its own working directory" {
	mkdir -p packages/app
	touch packages/app/package.json packages/app/bun.lock
	_check_cache nested "$HOME/.bun/install/cache"
	cd packages/app
	_check_deps "install --frozen-lockfile"
}

@test "setup-node: no manifest or lockfile skips Bun and uses the default cache dir" {
	_check_cache "" "$HOME/.bun/install/cache"
	_check_deps ""
}

@test "setup-node: either lockfile alone still triggers a frozen install" {
	touch bun.lock
	_check_deps "install --frozen-lockfile"
	mv bun.lock bun.lockb
	_check_deps $'install --frozen-lockfile\ninstall --frozen-lockfile'
}
