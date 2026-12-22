#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Shared helpers for the setup-node npm and pnpm cache tests (#1982).
#
# test_setup_node.bats holds the fast cases; test_setup_node_real_pm.bats
# runs the real managers. They are separate files so the shell-test planner,
# which places whole files, can put them on different shards.

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-node.sh"
SETUP_PM="${PROJECT_ROOT}/scripts/ci/actions/setup-package-manager.sh"

# The pnpm-cache step asks pnpm for enable-global-virtual-store. A stub
# answers it (PNPM_GVS, default "undefined", as pnpm prints for an unset
# setting) and fails any other call, or a call that would load the
# project's .pnpmfile.cjs, so the key tests need no real pnpm.
# REAL_PNPM_CONFIG=1 leaves the pnpm on PATH in place.
_pnpm_config_path() {
	local stub="$BATS_TEST_TMPDIR/pnpm-config-stub"
	if [[ -n "${REAL_PNPM_CONFIG:-}" ]]; then
		printf '%s\n' "$PATH"
		return
	fi
	if [[ ! -x "$stub/pnpm" ]]; then
		mkdir -p "$stub"
		cat >"$stub/pnpm" <<'STUB'
#!/usr/bin/env bash
[[ "$*" == "config get enable-global-virtual-store" ]] || exit 99
[[ "${npm_config_ignore_pnpmfile:-}" == true ]] || exit 98
printf '%s\n' "${PNPM_GVS:-undefined}"
STUB
		chmod +x "$stub/pnpm"
	fi
	printf '%s\n' "$stub:$PATH"
}

# Run the npm-cache or pnpm-cache step: OMIT_DEV IGNORE_SCRIPTS HASH
# [MANAGER] [PNPM_VERSION] [NODE_VERSION], from the current directory.
_npm_cache() {
	# A runner always has RUNNER_TEMP; the cache directory goes inside it.
	[[ -e "$BATS_TEST_TMPDIR/runner-temp" ]] || mkdir "$BATS_TEST_TMPDIR/runner-temp"
	local path
	path=$(_pnpm_config_path)
	# PNPM_VERSION is the pnpm-version step's output; npm leaves it empty.
	run env PATH="$path" STEP="${4:-npm}-cache" RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION="${6:-22}" \
		RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_VERSION="${5-10.32.1}" \
		OMIT_DEV="$1" IGNORE_SCRIPTS="$2" CACHE_DEPENDENCY_HASH="$3" bash "$SCRIPT"
}

_link_error() {
	printf '::error title=setup-node::cache directory %s is a symlink, not a directory, or not directly inside RUNNER_TEMP; refusing to use it' "$1"
}

_link_error_any_depth() {
	printf 'cache directory %s contains a symlink or special file' "$1"
}

# Every step that touches the store: the key step before the restore, the
# install and the check after the restore and before the save. Each exits 2
# with one error line and nothing written.
_store_steps_fail_closed() {
	local store="$1" captured="$2"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_ENV"
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output --partial "::error title=setup-node::cache directory $store"
	assert_equal "${#lines[@]}" 1
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	run cat "$GITHUB_ENV"
	assert_output ""
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" \
		npm_config_offline=true bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "cache directory $store"
	assert_equal "${#lines[@]}" 1
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	assert_equal "${#lines[@]}" 1
	# Nothing reached the checkout: the link target is as it was and no
	# install ran.
	run find "$captured" -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
}

# The reviewer's fixture: a project whose one dependency is a local tarball,
# with a frozen lockfile made offline by the manager under test. Both write
# the tarball's content into their cache (npm under
# _cacache/content-v2/sha512/, pnpm under v<N>/files/<00..ff>/), which a
# file: directory dependency does not do with current pnpm. DIR (default
# checkout) is where the project goes.
_tarball_project() {
	local dir="${2:-checkout}"
	command -v npm >/dev/null || skip "npm is not installed"
	[[ "$1" == npm ]] || command -v pnpm >/dev/null || skip "pnpm is not installed"
	mkdir -p "$dir/vendor"
	(cd "${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project/vendor/runtime-dep" &&
		npm pack --pack-destination "$BATS_TEST_TMPDIR/$dir/vendor" >/dev/null 2>&1)
	printf '%s\n' '{"name": "tarball-fixture", "version": "1.0.0", "private": true, "dependencies": {"runtime-dep": "file:vendor/runtime-dep-1.0.0.tgz"}}' \
		>"$dir/package.json"
	if [[ "$1" == npm ]]; then
		(cd "$dir" && npm install --package-lock-only --offline --no-audit --no-fund \
			--cache "$BATS_TEST_TMPDIR/scratch-cache" >/dev/null 2>&1)
		assert [ -f "$dir/package-lock.json" ]
	else
		(cd "$dir" && pnpm install --lockfile-only --offline \
			--store-dir "$BATS_TEST_TMPDIR/scratch-store" >/dev/null 2>&1)
		assert [ -f "$dir/pnpm-lock.yaml" ]
	fi
}

# Link each of the 256 two-digit hex bucket names in DIR to TARGET, in one
# process (512 ln forks are slow on the shell-test shard).
_bucket_links() {
	perl -e 'for (0 .. 255) { symlink($ARGV[0], sprintf("%s/%02x", $ARGV[1], $_)) or die "$!\n" }' "$1" "$2"
}
