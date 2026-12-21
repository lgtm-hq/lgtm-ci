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
	# Never write to a real runner's GITHUB_ENV from a test.
	export GITHUB_ENV="$BATS_TEST_TMPDIR/github_env"
	: >"$GITHUB_ENV"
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

# =============================================================================
# package-manager validation and the npm cache key (#1835)
# =============================================================================

_validate() {
	run env STEP=validate PACKAGE_MANAGER="$1" OMIT_DEV="${2-false}" \
		IGNORE_SCRIPTS="${3-false}" CACHE_MODE="${4:-read-write}" bash "$SCRIPT"
}

@test "setup-node: validate accepts the defaults and every npm option" {
	_validate bun
	assert_success
	assert_output ""
	local mode
	for mode in read-write restore-only off; do
		_validate npm true true "$mode"
		assert_success
		assert_output ""
	done
}

@test "setup-node: validate rejects auto, pnpm, an empty and an unknown manager with exit 2" {
	local manager
	for manager in auto pnpm "" yarn "npm --registry=x"; do
		_validate "$manager"
		assert_failure 2
		assert_output "::error title=setup-node::package-manager must be bun or npm, got '$manager'; it is never inferred"
	done
	run cat "$BATS_TEST_TMPDIR/mock_calls_bun"
	assert_output ""
}

@test "setup-node: validate rejects non-boolean install options with exit 2" {
	_validate npm yes
	assert_failure 2
	assert_output "::error title=setup-node::omit-dev must be true or false, got: yes"
	_validate npm false "--ignore-scripts"
	assert_failure 2
	assert_output "::error title=setup-node::ignore-scripts must be true or false, got: --ignore-scripts"
}

@test "setup-node: validate rejects explicitly empty install options with exit 2" {
	_validate npm "" false
	assert_failure 2
	assert_output "::error title=setup-node::omit-dev must be true or false, got: "
	_validate npm false ""
	assert_failure 2
	assert_output "::error title=setup-node::ignore-scripts must be true or false, got: "
}

@test "setup-node: validate rejects npm-only options and cache modes for bun" {
	_validate bun true
	assert_failure 2
	assert_output "::error title=setup-node::omit-dev is supported with package-manager npm only, not bun"
	_validate bun false true
	assert_failure 2
	assert_output --partial "ignore-scripts is supported with package-manager npm only"
	_validate bun false false off
	assert_failure 2
	assert_output "::error title=setup-node::cache-mode off needs package-manager npm; use cache: false for bun"
}

@test "setup-node: validate rejects an unknown cache-mode with exit 2" {
	_validate npm false false read-only
	assert_failure 2
	assert_output "::error title=setup-node::cache-mode must be read-write, restore-only or off"
}

_npm_cache() {
	run env STEP=npm-cache RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION=22 \
		RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" \
		OMIT_DEV="$1" IGNORE_SCRIPTS="$2" CACHE_DEPENDENCY_HASH="$3" bash "$SCRIPT"
}

@test "setup-node: the npm cache key isolates each install option" {
	mock_command_record npm "$BATS_TEST_TMPDIR/npm-cache"
	_npm_cache false false lockhash
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "$(
		cat <<OUT
path=$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache
prefix=npm-v1-Linux-X64-22-omit-dev-false-ignore-scripts-false-
key=npm-v1-Linux-X64-22-omit-dev-false-ignore-scripts-false-lockhash
OUT
	)"
	local keys=() options
	for options in "false false" "true false" "false true" "true true"; do
		: >"$GITHUB_OUTPUT"
		# shellcheck disable=SC2086 # two words on purpose
		_npm_cache $options lockhash
		keys+=("$(grep '^key=' "$GITHUB_OUTPUT")")
	done
	run bash -c 'printf "%s\n" "$@" | sort -u | wc -l' _ "${keys[@]}"
	assert_output --regexp '^ *4$'
	run cat "$BATS_TEST_TMPDIR/mock_calls_npm"
	assert_output ""
}

@test "setup-node: no npm lockfile hash warns and emits no cache key" {
	mock_command_record npm "$BATS_TEST_TMPDIR/npm-cache"
	_npm_cache false false ""
	assert_success
	assert_output "::warning title=setup-node::no package-lock.json or npm-shrinkwrap.json in working-directory; npm cache skipped"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	run cat "$GITHUB_ENV"
	assert_output ""
	run cat "$BATS_TEST_TMPDIR/mock_calls_npm"
	assert_output ""
}

# A project .npmrc must not choose what the cache archives: with npm's own
# answer this path would be node_modules, and a default-branch save would
# upload the installed tree (#1835).
@test "setup-node: a project .npmrc cache=node_modules does not move the npm cache path" {
	command -v npm >/dev/null || skip "npm is not installed"
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project/." .
	printf 'cache=node_modules\n' >.npmrc
	run env -u npm_config_cache -u NPM_CONFIG_CACHE npm config get cache
	assert_output "$(pwd -P)/node_modules"
	_npm_cache false false lockhash
	assert_success
	run grep '^path=' "$GITHUB_OUTPUT"
	assert_output "path=$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	refute_output --partial node_modules
}

# With install-dependencies: "false" the action restores the cache but skips
# its own install, so a later caller step running `npm ci` must find the
# restored directory through the job environment. Both spellings are written:
# GITHUB_ENV cannot unset an inherited NPM_CONFIG_CACHE, and npm may honour
# either one when they disagree.
@test "setup-node: the npm cache exports its directory for later caller installs" {
	_npm_cache false false lockhash
	assert_success
	local pinned="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	run cat "$GITHUB_ENV"
	assert_output "npm_config_cache=$pinned"$'\n'"NPM_CONFIG_CACHE=$pinned"
	command -v npm >/dev/null || skip "npm is not installed"
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project/." .
	printf 'cache=node_modules\n' >.npmrc
	local exports=()
	mapfile -t exports <"$GITHUB_ENV"
	run env NPM_CONFIG_CACHE="$BATS_TEST_TMPDIR/inherited" "${exports[@]}" npm config get cache
	assert_success
	# npm collapses the doubled slash a trailing-slash TMPDIR leaves.
	assert_output "${pinned//\/\//\/}"
}

@test "setup-node: the npm cache needs RUNNER_TEMP" {
	run env -u RUNNER_TEMP STEP=npm-cache RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION=22 \
		OMIT_DEV=false IGNORE_SCRIPTS=false CACHE_DEPENDENCY_HASH=lockhash bash "$SCRIPT"
	assert_failure
	assert_output --partial "RUNNER_TEMP"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	run cat "$GITHUB_ENV"
	assert_output ""
}
