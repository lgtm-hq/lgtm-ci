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
		IGNORE_SCRIPTS="${3-false}" CACHE_MODE="${4:-read-write}" \
		WORKING_DIRECTORY="${5:-.}" bash "$SCRIPT"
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

@test "setup-node: validate rejects auto, an empty and an unknown manager with exit 2" {
	local manager
	for manager in auto "" yarn "npm --registry=x" "pnpm --prod"; do
		_validate "$manager"
		assert_failure 2
		assert_output "::error title=setup-node::package-manager must be bun, npm or pnpm, got '$manager'; it is never inferred"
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

@test "setup-node: validate rejects install options and cache modes for bun" {
	_validate bun true
	assert_failure 2
	assert_output "::error title=setup-node::omit-dev is supported with package-manager npm or pnpm, not bun"
	_validate bun false true
	assert_failure 2
	assert_output --partial "ignore-scripts is supported with package-manager npm or pnpm"
	_validate bun false false off
	assert_failure 2
	assert_output "::error title=setup-node::cache-mode off needs package-manager npm or pnpm; use cache: false for bun"
}

# pnpm (#1982): pnpm/action-setup reads the version from packageManager in
# the working directory's package.json, so validation checks it is there.
@test "setup-node: validate accepts pnpm with every option when packageManager names pnpm" {
	mkdir -p site
	printf '{"packageManager": "pnpm@10.12.1"}\n' >site/package.json
	local mode
	for mode in read-write restore-only off; do
		_validate pnpm true true "$mode" site
		assert_success
		assert_output ""
	done
}

PNPM_SPEC_ERROR='::error title=setup-node::package-manager pnpm needs "packageManager": "pnpm@<exact version>" in site/package.json (an optional +sha256. or +sha512. integrity suffix is allowed, a range, tag or flag is not); pnpm/action-setup reads the version there'

@test "setup-node: validate rejects pnpm without a pnpm packageManager with exit 2" {
	mkdir -p site
	local manifest
	for manifest in '{}' '{"packageManager": "npm@10.0.0"}' '{"packageManager": "pnpm@"}' \
		'{"packageManager": ["pnpm@10"]}' 'not json'; do
		printf '%s\n' "$manifest" >site/package.json
		_validate pnpm false false read-write site
		assert_failure 2
		assert_output "$PNPM_SPEC_ERROR"
	done
	rm site/package.json
	_validate pnpm false false read-write site
	assert_failure 2
}

# pnpm/action-setup runs `self-update <suffix>`, so a flag such as --version
# prints the bootstrap version and exits 0 with the wrong pnpm installed.
@test "setup-node: validate rejects a packageManager that is not an exact pnpm version with exit 2" {
	mkdir -p site
	local spec
	for spec in 'pnpm@--version' 'pnpm@-v' 'pnpm@^10.0.0' 'pnpm@~10.32.1' 'pnpm@10' \
		'pnpm@10.32' 'pnpm@latest' 'pnpm@10.x' 'pnpm@>=10.0.0' 'pnpm@10.32.1 ' \
		' pnpm@10.32.1' 'pnpm@10.32.1 --help' 'pnpm@10.32.1;id' 'pnpm@10.32.1$(id)' \
		$'pnpm@10.32.1\n11.0.0' 'pnpm@10.32.1+sha1.abcd' 'pnpm@10.32.1+sha512.' \
		'pnpm@10.32.1+sha512.xyz' 'pnpm@v10.32.1' 'PNPM@10.32.1'; do
		jq -n --arg spec "$spec" '{packageManager: $spec}' >site/package.json
		_validate pnpm false false read-write site
		assert_failure 2
		assert_output "$PNPM_SPEC_ERROR"
	done
}

@test "setup-node: validate accepts an exact pnpm version with an integrity suffix" {
	mkdir -p site
	local spec
	for spec in 'pnpm@10.32.1' 'pnpm@10.32.1+sha512.abcdef0123456789ABCDEF' \
		'pnpm@10.32.1+sha256.0f1e2d' 'pnpm@11.0.0-rc.1'; do
		jq -n --arg spec "$spec" '{packageManager: $spec}' >site/package.json
		_validate pnpm false false read-write site
		assert_success
		assert_output ""
	done
	# devEngines naming the same pnpm version (or none) agrees.
	local dev
	for dev in '{"name": "pnpm", "version": "10.32.1"}' '{"name": "pnpm"}' \
		'[{"name": "pnpm", "version": "10.32.1"}]'; do
		jq -n --argjson dev "$dev" \
			'{packageManager: "pnpm@10.32.1+sha512.abcd", devEngines: {packageManager: $dev}}' \
			>site/package.json
		_validate pnpm false false read-write site
		assert_success
		assert_output ""
	done
}

# pnpm/action-setup prefers devEngines.packageManager, and pnpm ignores the
# packageManager version when they disagree.
@test "setup-node: validate rejects a conflicting devEngines.packageManager with exit 2" {
	mkdir -p site
	local dev
	for dev in '{"name": "pnpm", "version": "11.28.10"}' '{"name": "pnpm", "version": "^10.32.1"}' \
		'{"name": "npm", "version": "10.32.1"}' '{"name": "pnpm", "version": 10}' \
		'[{"name": "pnpm", "version": "10.32.1"}, {"name": "pnpm", "version": "11.28.10"}]' \
		'"pnpm@11.28.10"'; do
		jq -n --argjson dev "$dev" \
			'{packageManager: "pnpm@10.32.1", devEngines: {packageManager: $dev}}' \
			>site/package.json
		_validate pnpm false false read-write site
		assert_failure 2
		assert_output '::error title=setup-node::devEngines.packageManager in site/package.json conflicts with "packageManager": "pnpm@10.32.1"; pnpm/action-setup would install the devEngines version. Name pnpm at 10.32.1 there too, or remove it'
	done
}

# A pnpm stub that records where it ran and prints the given version.
_mock_pnpm_version() {
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	printf '%s\n' "$1" >"$BATS_TEST_TMPDIR/bin/.pnpm_version"
	cat >"$BATS_TEST_TMPDIR/bin/pnpm" <<STUB
#!/usr/bin/env bash
printf '%s %s\n' "\$(pwd -P)" "\$*" >>'$BATS_TEST_TMPDIR/mock_calls_pnpm'
cat '$BATS_TEST_TMPDIR/bin/.pnpm_version'
STUB
	chmod +x "$BATS_TEST_TMPDIR/bin/pnpm"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "setup-node: pnpm-version accepts the declared pnpm run in working-directory" {
	mkdir -p site
	printf '{"packageManager": "pnpm@10.32.1+sha512.abcd"}\n' >site/package.json
	_mock_pnpm_version 10.32.1
	run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
	assert_success
	assert_output "pnpm version: 10.32.1, as packageManager declares"
	run cat "$BATS_TEST_TMPDIR/mock_calls_pnpm"
	assert_output "$(cd site && pwd -P) --version"
}

@test "setup-node: pnpm-version fails with exit 2 when the effective pnpm disagrees" {
	mkdir -p site
	printf '{"packageManager": "pnpm@10.32.1"}\n' >site/package.json
	local actual
	for actual in 11.28.10 10.32.10 '' $'10.32.1\n::warning::injected'; do
		_mock_pnpm_version "$actual"
		run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
		assert_failure 2
		assert_line --index 0 --partial "::error title=setup-node::pnpm in site reports version '"
		assert_output --partial "but packageManager declares 10.32.1; refusing to install with it"
		refute_line --regexp '^::warning'
	done
	# A pnpm that fails, and a manifest edited after validation, fail too.
	mock_command_record pnpm "" 1
	run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
	assert_failure 2
	printf '{"packageManager": "pnpm@--version"}\n' >site/package.json
	_mock_pnpm_version 11.28.10
	run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
	assert_failure 2
	assert_output "$PNPM_SPEC_ERROR"
	printf '%s\n' '{"packageManager": "pnpm@10.32.1", "devEngines": {"packageManager": {"name": "pnpm", "version": "11.28.10"}}}' >site/package.json
	run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "devEngines.packageManager in site/package.json conflicts"
}

@test "setup-node: validate rejects an unknown cache-mode with exit 2" {
	_validate npm false false read-only
	assert_failure 2
	assert_output "::error title=setup-node::cache-mode must be read-write, restore-only or off"
}

_npm_cache() {
	# A runner always has RUNNER_TEMP; the cache directory goes inside it.
	[[ -e "$BATS_TEST_TMPDIR/runner-temp" ]] || mkdir "$BATS_TEST_TMPDIR/runner-temp"
	run env STEP="${4:-npm}-cache" RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION=22 \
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

# pnpm store cache (#1982)
# =============================================================================

@test "setup-node: the pnpm cache key isolates each option and never matches an npm key" {
	mock_command_record pnpm
	_npm_cache false false lockhash pnpm
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "$(
		cat <<OUT
path=$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store
prefix=pnpm-v1-Linux-X64-22-omit-dev-false-ignore-scripts-false-
key=pnpm-v1-Linux-X64-22-omit-dev-false-ignore-scripts-false-lockhash
OUT
	)"
	local keys=() options manager
	for manager in npm pnpm; do
		for options in "false false" "true false" "false true" "true true"; do
			: >"$GITHUB_OUTPUT"
			# shellcheck disable=SC2086 # two words on purpose
			_npm_cache $options lockhash "$manager"
			keys+=("$(grep '^key=' "$GITHUB_OUTPUT")")
		done
	done
	run bash -c 'printf "%s\n" "$@" | sort -u | wc -l' _ "${keys[@]}"
	assert_output --regexp '^ *8$'
	run cat "$BATS_TEST_TMPDIR/mock_calls_pnpm"
	assert_output ""
}

@test "setup-node: no pnpm lockfile hash warns and emits no cache key" {
	_npm_cache false false "" pnpm
	assert_success
	assert_output "::warning title=setup-node::no pnpm-lock.yaml in working-directory; pnpm cache skipped"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	run cat "$GITHUB_ENV"
	assert_output ""
}

# A later caller install (install-dependencies: "false") must use the
# restored store. pnpm up to 10 reads npm_config_*, later ones pnpm_config_*.
@test "setup-node: the pnpm cache exports the store for later caller installs" {
	_npm_cache false false lockhash pnpm
	assert_success
	local pinned="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	run cat "$GITHUB_ENV"
	assert_output "npm_config_store_dir=$pinned"$'\n'"pnpm_config_store_dir=$pinned"
	command -v pnpm >/dev/null || skip "pnpm is not installed"
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project/." .
	local exports=()
	mapfile -t exports <"$GITHUB_ENV"
	run env "${exports[@]}" pnpm store path
	assert_success
	assert_output --partial "$pinned/"
}

@test "setup-node: pnpm-prune prunes the pinned store and only warns on failure" {
	mock_command_record pnpm
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR" PNPM_STORE_DIR="$BATS_TEST_TMPDIR/store dir" bash "$SCRIPT"
	assert_success
	run cat "$BATS_TEST_TMPDIR/mock_calls_pnpm"
	assert_output "store prune --store-dir $BATS_TEST_TMPDIR/store dir"
	mock_command_record pnpm "" 1
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR" PNPM_STORE_DIR="$BATS_TEST_TMPDIR/store" bash "$SCRIPT"
	assert_success
	assert_output --partial "::warning title=setup-node::pnpm store prune failed"
}

# =============================================================================
# Runner-owned cache directories are never symlinks (#1992 review)
# =============================================================================

SETUP_PM="${PROJECT_ROOT}/scripts/ci/actions/setup-package-manager.sh"

_link_error() {
	printf '::error title=setup-node::cache directory %s is a symlink, not a directory, or not directly inside RUNNER_TEMP; refusing to use it' "$1"
}

# Every step that touches the store: the key step before the restore, the
# install, the prune and the check before the save.
_store_steps_fail_closed() {
	local store="$1" captured="$2"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_ENV"
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output --partial "::error title=setup-node::cache directory $store"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	run cat "$GITHUB_ENV"
	assert_output ""
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" \
		npm_config_offline=true bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "cache directory $store"
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	# Nothing reached the checkout: the link target is as it was and no
	# install ran.
	run find "$captured" -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
}

# The reviewer's reproduction: with the link in place pnpm 10 wrote the
# fixture's tarball contents and index into the checkout. Real pnpm runs
# here when installed, so a missing check would show up as files.
@test "setup-node: a pnpm store linked into the checkout fails closed with exit 2" {
	mkdir checkout runner-temp
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project/." checkout
	mkdir checkout/captured
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" runner-temp/lgtm-ci-pnpm-store
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output "$(_link_error "$store")"
	_store_steps_fail_closed "$store" checkout/captured
	assert [ -L "$store" ]
}

# A link planted after the key step (between the restore and the install),
# or one level down where pnpm writes v<N>/, fails the later steps too.
@test "setup-node: a store link planted after the restore or inside the store fails closed" {
	mkdir checkout runner-temp
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project/." checkout
	mkdir checkout/captured
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	_npm_cache false false lockhash pnpm
	assert_success
	assert [ -d "$store" ]
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" "$store/v10"
	_store_steps_fail_closed "$store" checkout/captured
	rm "$store/v10"
	mkdir "$store/v10"
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" "$store/v10/files"
	_store_steps_fail_closed "$store" checkout/captured
	rm -r "$store"
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" "$store"
	_store_steps_fail_closed "$store" checkout/captured
	# A file where the store belongs fails the same way.
	rm "$store"
	: >"$store"
	_store_steps_fail_closed "$store" checkout/captured
}

@test "setup-node: an npm cache linked into the checkout fails closed with exit 2" {
	mkdir checkout runner-temp checkout/captured
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" runner-temp/lgtm-ci-npm-cache
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	_npm_cache false false lockhash npm
	assert_failure 2
	assert_output "$(_link_error "$cache")"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	printf '{"name": "x", "version": "1.0.0"}\n' >checkout/package.json
	mock_command_record npm
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=false NPM_CACHE_DIR="$cache" bash "$SETUP_PM"
	assert_failure 2
	run cat "$BATS_TEST_TMPDIR/mock_calls_npm"
	assert_output ""
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find checkout/captured -mindepth 1
	assert_output ""
}

# RUNNER_TEMP itself may sit behind a link (/var on macOS); only the cache
# directory and its first two levels must be real.
@test "setup-node: the cache check accepts a linked RUNNER_TEMP and rejects a directory elsewhere" {
	mkdir real-temp
	ln -s "$BATS_TEST_TMPDIR/real-temp" runner-temp
	_npm_cache false false lockhash pnpm
	assert_success
	assert [ -d real-temp/lgtm-ci-pnpm-store ]
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" \
		CACHE_DIR="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" bash "$SCRIPT"
	assert_success
	mkdir -p elsewhere/lgtm-ci-pnpm-store
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" \
		CACHE_DIR="$BATS_TEST_TMPDIR/elsewhere/lgtm-ci-pnpm-store" bash "$SCRIPT"
	assert_failure 2
	run env -u RUNNER_TEMP STEP=cache-check CACHE_DIR="$BATS_TEST_TMPDIR/real-temp/lgtm-ci-pnpm-store" bash "$SCRIPT"
	assert_failure 2
}

# pnpm keeps its own project links under v<N>/projects/, deeper than the
# check looks, so a real install, prune and save check pass.
@test "setup-node: a real pnpm install, prune and save check pass on the runner-owned store" {
	command -v pnpm >/dev/null || skip "pnpm is not installed"
	mkdir checkout runner-temp
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project/." checkout
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	_npm_cache false false lockhash pnpm
	assert_success
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" \
		npm_config_offline=true bash "$SETUP_PM"
	assert_success
	assert [ -e checkout/node_modules/runtime-dep ]
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
	assert_success
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_success
	assert_output ""
}
