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

PNPM_SPEC_ERROR='::error title=setup-node::package-manager pnpm needs "packageManager": "pnpm@<exact version>" in site/package.json (an optional +sha256.<64 hex> or +sha512.<128 hex> integrity suffix is allowed, a range, tag or flag is not); pnpm/action-setup reads the version there'
# Full-length lowercase digests, the only lengths Corepack can verify.
SHA256_HEX=$(printf '0123456789abcdef%.0s' 1 2 3 4)
SHA512_HEX=$(printf '0123456789abcdef%.0s' 1 2 3 4 5 6 7 8)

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

# Round 2 review (#1992): leading zeros, empty or zero-padded pre-release
# identifiers, truncated, overlong, upper-case or other-algorithm digests,
# and anything after the version, including a trailing newline, which
# `jq -r` plus command substitution used to strip before the check.
@test "setup-node: validate rejects malformed SemVer, wrong-length hashes and trailing newlines with exit 2" {
	mkdir -p site
	local upper spec
	upper=$(printf '%s' "$SHA512_HEX" | tr a-f A-F)
	for spec in 'pnpm@09.0.0' 'pnpm@9.00.0' 'pnpm@9.0.00' 'pnpm@9.0.0-rc..1' \
		'pnpm@9.0.0-01' 'pnpm@9.0.0-rc.01' 'pnpm@9.0.0-' 'pnpm@9.0.0-rc.' \
		'pnpm@9.0.0+sha512.a' "pnpm@9.0.0+sha512.${SHA512_HEX:1}" \
		"pnpm@9.0.0+sha512.${SHA512_HEX}0" "pnpm@9.0.0+sha512.${SHA256_HEX}" \
		"pnpm@9.0.0+sha256.${SHA512_HEX}" "pnpm@9.0.0+sha256.${SHA256_HEX:1}" \
		"pnpm@9.0.0+sha512.${upper}" "pnpm@9.0.0+sha1.${SHA256_HEX:0:40}" \
		'pnpm@9.0.0+build.1' $'pnpm@9.0.0\n' $'pnpm@9.0.0\r' $'pnpm@9.0.0\t' \
		$'pnpm@9.0.0\n\n' "pnpm@9.0.0+sha256.${SHA256_HEX}"$'\n' 'pnpm@9.0.0-é' \
		'pnpm@v9.0.0' 'pnpm@9.0.0 '; do
		jq -n --arg spec "$spec" '{packageManager: $spec}' >site/package.json
		_validate pnpm false false read-write site
		assert_failure 2
		assert_output "$PNPM_SPEC_ERROR"
	done
	# The reviewer's JSON, written by hand with the escape in the file.
	printf '%s\n' '{"packageManager": "pnpm@9.0.0\n"}' >site/package.json
	_validate pnpm false false read-write site
	assert_failure 2
	assert_output "$PNPM_SPEC_ERROR"
	# A number or null is not a string.
	for spec in '{"packageManager": 9}' '{"packageManager": null}'; do
		printf '%s\n' "$spec" >site/package.json
		_validate pnpm false false read-write site
		assert_failure 2
	done
}

@test "setup-node: validate accepts an exact pnpm version with an integrity suffix" {
	mkdir -p site
	local spec
	for spec in 'pnpm@10.32.1' "pnpm@10.32.1+sha512.${SHA512_HEX}" \
		"pnpm@10.32.1+sha256.${SHA256_HEX}" 'pnpm@11.0.0-rc.1' 'pnpm@0.0.0' \
		'pnpm@10.0.0-0.alpha-1.x' "pnpm@11.0.0-rc.1+sha256.${SHA256_HEX}"; do
		jq -n --arg spec "$spec" '{packageManager: $spec}' >site/package.json
		_validate pnpm false false read-write site
		assert_success
		assert_output ""
	done
	# devEngines naming the same pnpm version (or none) agrees.
	local dev
	for dev in '{"name": "pnpm", "version": "10.32.1"}' '{"name": "pnpm"}' \
		'[{"name": "pnpm", "version": "10.32.1"}]'; do
		jq -n --argjson dev "$dev" --arg spec "pnpm@10.32.1+sha512.${SHA512_HEX}" \
			'{packageManager: $spec, devEngines: {packageManager: $dev}}' \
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
	printf '{"packageManager": "pnpm@10.32.1+sha512.%s"}\n' "$SHA512_HEX" >site/package.json
	_mock_pnpm_version 10.32.1
	run env STEP=pnpm-version WORKING_DIRECTORY=site bash "$SCRIPT"
	assert_success
	assert_output "pnpm version: 10.32.1, as packageManager declares"
	run cat "$BATS_TEST_TMPDIR/mock_calls_pnpm"
	assert_output "$(cd site && pwd -P) --version"
	# The cache key step reads the verified version from this output.
	run cat "$GITHUB_OUTPUT"
	assert_output "version=10.32.1"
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
	# PNPM_VERSION is the pnpm-version step's output; npm leaves it empty.
	run env STEP="${4:-npm}-cache" RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION="${6:-22}" \
		RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_VERSION="${5-10.32.1}" \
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
prefix=pnpm-v1-10.32.1_Linux-X64-22-omit-dev-false-ignore-scripts-false-
key=pnpm-v1-10.32.1_Linux-X64-22-omit-dev-false-ignore-scripts-false-lockhash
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

# Round 2 review (#1992): changing only pnpm 9 to 10 gave the same key, so
# an exact hit restored the old store and skipped saving the new one.
@test "setup-node: the pnpm version, Node version and lockfile each change the key and prefix" {
	local keys=() prefixes=() args
	for args in "lockhash 9.15.9 22" "lockhash 10.32.1 22" "lockhash 10.32.2 22" \
		"lockhash 11.0.0-rc.1 22" "lockhash 10.32.1 24" "otherhash 10.32.1 22"; do
		# shellcheck disable=SC2086 # three words on purpose
		set -- $args
		: >"$GITHUB_OUTPUT"
		_npm_cache false false "$1" pnpm "$2" "$3"
		assert_success
		keys+=("$(grep '^key=' "$GITHUB_OUTPUT")")
		prefixes+=("$(grep '^prefix=' "$GITHUB_OUTPUT")")
	done
	assert_equal "${keys[0]}" "key=pnpm-v1-9.15.9_Linux-X64-22-omit-dev-false-ignore-scripts-false-lockhash"
	run bash -c 'printf "%s\n" "$@" | sort -u | wc -l' _ "${keys[@]}"
	assert_output --regexp '^ *6$'
	# Only the lockfile change shares a restore prefix: no other entry is
	# a fallback for a different pnpm or Node.
	run bash -c 'printf "%s\n" "$@" | sort -u | wc -l' _ "${prefixes[@]}"
	assert_output --regexp '^ *5$'
	# npm ignores a stray PNPM_VERSION.
	: >"$GITHUB_OUTPUT"
	_npm_cache false false lockhash npm 9.15.9
	assert_success
	run grep '^key=' "$GITHUB_OUTPUT"
	assert_output "key=npm-v1-Linux-X64-22-omit-dev-false-ignore-scripts-false-lockhash"
}

# Round 3 review (#1992): the key for the crafted pre-release
# 10.1.0-Linux-X64-22-omit-dev-false-ignore-scripts-false began with the
# whole restore prefix for 10.1.0. "_" now ends the version, so no key one
# version writes starts with another version's prefix, in either direction.
@test "setup-node: no pnpm version's key starts with another version's restore prefix" {
	local pairs=(
		"10.1.0|10.1.0-Linux-X64-22-omit-dev-false-ignore-scripts-false"
		"10.1.0|10.1.0-rc.1"
		"9.1.0|9.1.1"
		"10.32.1|10.32.10"
	) pair a b prefix_a key_a prefix_b key_b
	for pair in "${pairs[@]}"; do
		a="${pair%%|*}" b="${pair#*|}"
		: >"$GITHUB_OUTPUT"
		_npm_cache false false lockhash pnpm "$a"
		assert_success
		prefix_a=$(sed -n 's/^prefix=//p' "$GITHUB_OUTPUT")
		key_a=$(sed -n 's/^key=//p' "$GITHUB_OUTPUT")
		: >"$GITHUB_OUTPUT"
		_npm_cache false false lockhash pnpm "$b"
		assert_success
		prefix_b=$(sed -n 's/^prefix=//p' "$GITHUB_OUTPUT")
		key_b=$(sed -n 's/^key=//p' "$GITHUB_OUTPUT")
		assert_equal "$prefix_a" "pnpm-v1-${a}_Linux-X64-22-omit-dev-false-ignore-scripts-false-"
		assert_equal "$prefix_b" "pnpm-v1-${b}_Linux-X64-22-omit-dev-false-ignore-scripts-false-"
		[[ "$key_b" != "$prefix_a"* && "$key_a" != "$prefix_b"* ]] ||
			fail "keys for $a and $b overlap a restore prefix: $key_a / $key_b"
	done
	# A version with a leading zero, which would make 9.1.0 a prefix of
	# 9.1.00, never reaches the key.
	: >"$GITHUB_OUTPUT"
	_npm_cache false false lockhash pnpm 9.1.00
	assert_failure 2
}

@test "setup-node: the pnpm cache fails with exit 2 without a verified pnpm version" {
	local version
	for version in "" "10" "v10.32.1" "10.32.1 " $'10.32.1\n' "10.32.1+sha512.ab" "^10.32.1"; do
		: >"$GITHUB_OUTPUT"
		_npm_cache false false lockhash pnpm "$version"
		assert_failure 2
		assert_output --partial "::error title=setup-node::the pnpm cache key needs the verified pnpm version"
		assert_equal "${#lines[@]}" 1
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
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
	# A failed prune still drops the registry, so the store can be saved.
	mock_command_record pnpm "" 1
	mkdir -p "$BATS_TEST_TMPDIR/store/v10/projects" "$BATS_TEST_TMPDIR/store/v11/projects"
	ln -s "$BATS_TEST_TMPDIR" "$BATS_TEST_TMPDIR/store/v10/projects/0123abcd"
	ln -s "$BATS_TEST_TMPDIR/gone" "$BATS_TEST_TMPDIR/store/v11/projects/4567ef"
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR" PNPM_STORE_DIR="$BATS_TEST_TMPDIR/store" bash "$SCRIPT"
	assert_success
	assert_output --partial "::warning title=setup-node::pnpm store prune failed"
	run find "$BATS_TEST_TMPDIR/store" -type l
	assert_output ""
	# Any other link is left in place and fails the step.
	mkdir -p "$BATS_TEST_TMPDIR/store/v10/links"
	ln -s ../files "$BATS_TEST_TMPDIR/store/v10/links/a"
	ln -s "$BATS_TEST_TMPDIR" "$BATS_TEST_TMPDIR/store/v10/projects/0123abcd"
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR" PNPM_STORE_DIR="$BATS_TEST_TMPDIR/store" bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "::error title=setup-node::cache directory $BATS_TEST_TMPDIR/store contains a symlink ($BATS_TEST_TMPDIR/store/v10/links/a)"
	assert [ ! -L "$BATS_TEST_TMPDIR/store/v10/projects/0123abcd" ]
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

# Round 2 review (#1992): links at the third level, where the managers write
# content, got past a check that stopped at depth two. Each case here runs
# the real manager against the fixture: first through setup, which must exit
# 2 with nothing written, then bare, which shows the planted link really is
# a write path (so a guard that missed it would show up as files).
_link_error_any_depth() {
	printf 'cache directory %s contains a symlink' "$1"
}

# The reviewer's fixture: a project whose one dependency is a local tarball,
# with a frozen lockfile made offline by the manager under test. Both write
# the tarball's content into their cache (npm under
# _cacache/content-v2/sha512/, pnpm under v<N>/files/<00..ff>/), which a
# file: directory dependency does not do with current pnpm.
_tarball_project() {
	command -v npm >/dev/null || skip "npm is not installed"
	[[ "$1" == npm ]] || command -v pnpm >/dev/null || skip "pnpm is not installed"
	mkdir -p checkout/vendor
	(cd "${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project/vendor/runtime-dep" &&
		npm pack --pack-destination "$BATS_TEST_TMPDIR/checkout/vendor" >/dev/null 2>&1)
	printf '%s\n' '{"name": "tarball-fixture", "version": "1.0.0", "private": true, "dependencies": {"runtime-dep": "file:vendor/runtime-dep-1.0.0.tgz"}}' \
		>checkout/package.json
	if [[ "$1" == npm ]]; then
		(cd checkout && npm install --package-lock-only --offline --no-audit --no-fund \
			--cache "$BATS_TEST_TMPDIR/scratch-cache" >/dev/null 2>&1)
		assert [ -f checkout/package-lock.json ]
	else
		(cd checkout && pnpm install --lockfile-only --offline \
			--store-dir "$BATS_TEST_TMPDIR/scratch-store" >/dev/null 2>&1)
		assert [ -f checkout/pnpm-lock.yaml ]
	fi
}

@test "setup-node: a pnpm store bucket linked into the checkout fails closed before a real install" {
	mkdir runner-temp
	_tarball_project pnpm
	mkdir checkout/captured
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" layout
	_npm_cache false false lockhash pnpm
	assert_success
	# The running pnpm's store layout (v10/, v11/, ...).
	layout=$(cd checkout && pnpm store path --store-dir "$store")
	layout="${layout##*/}"
	mkdir -p "$store/$layout/files"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$store/$layout/files"
	_store_steps_fail_closed "$store" checkout/captured
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_output --partial "$(_link_error_any_depth "$store")"
	(cd checkout && pnpm install --frozen-lockfile --offline --store-dir "$store" >/dev/null 2>&1) || true
	run find checkout/captured -mindepth 1 -type f
	refute_output ""
}

@test "setup-node: an npm cache content directory linked into the checkout fails closed before a real npm ci" {
	mkdir runner-temp
	_tarball_project npm
	mkdir checkout/captured
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	_npm_cache false false lockhash npm
	assert_success
	mkdir -p "$cache/_cacache/content-v2"
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" "$cache/_cacache/content-v2/sha512"
	_npm_cache false false lockhash npm
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find checkout/captured -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
	(cd checkout && npm ci --offline --no-audit --no-fund --cache "$cache" >/dev/null 2>&1) || true
	run find checkout/captured -mindepth 1 -type f
	refute_output ""
}

# Every shape of escaping link, at depths three to six, in both caches: an
# absolute path, a relative ../.., a link into the checkout and dangling
# links (outside or inside the root: a write through a dangling link creates
# its target). The key step, the install, the prune and the save check all
# exit 2 and nothing reaches the checkout.
@test "setup-node: absolute, relative, deep and dangling links anywhere in the cache fail closed" {
	mkdir checkout runner-temp checkout/captured
	cp -R "${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project/." checkout
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	local case rel target
	for case in \
		"v10/files/00|$BATS_TEST_TMPDIR/checkout/captured" \
		"v10/files/00/deeper/still/link|$BATS_TEST_TMPDIR/checkout/captured" \
		"v10/index/ab|/" \
		"v10/x|../.." \
		"v10/tmp/up|../../../../checkout/captured" \
		"v10/files/ff/dangling|$BATS_TEST_TMPDIR/checkout/not-yet" \
		"v10/files/fe/dangling-inside|$store/v10/missing" \
		"v10/projects/abc/nested|$BATS_TEST_TMPDIR/checkout" \
		"v10/projects|$BATS_TEST_TMPDIR/checkout/captured" \
		"v10/links/a|../files" \
		"projects/abc|$BATS_TEST_TMPDIR/checkout"; do
		rel="${case%%|*}" target="${case#*|}"
		rm -rf "$store"
		mkdir -p "$store/$(dirname "$rel")"
		ln -s "$target" "$store/$rel"
		_store_steps_fail_closed "$store" checkout/captured
		run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
		assert_output "::error title=setup-node::$(_link_error_any_depth "$store") ($store/$rel); a restored npm cache or pnpm store holds none, so refusing to use it"
	done
	for case in \
		"_cacache/content-v2/sha512|$BATS_TEST_TMPDIR/checkout/captured" \
		"_cacache/content-v2/sha512/c0/1f/link|$BATS_TEST_TMPDIR/checkout/captured" \
		"_cacache/x|../.." \
		"_cacache/tmp/dangling|$BATS_TEST_TMPDIR/checkout/not-yet"; do
		rel="${case%%|*}" target="${case#*|}"
		rm -rf "$cache"
		mkdir -p "$cache/$(dirname "$rel")"
		ln -s "$target" "$cache/$rel"
		: >"$GITHUB_OUTPUT"
		_npm_cache false false lockhash npm
		assert_failure 2
		assert_output "::error title=setup-node::$(_link_error_any_depth "$cache") ($cache/$rel); a restored npm cache or pnpm store holds none, so refusing to use it"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
		run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
		assert_failure 2
		run find checkout/captured -mindepth 1
		assert_output ""
	done
}

# No link is allowed for where it points (#1992 round 4): links that resolve
# inside the root, pnpm's project registry entries and dangling ones all
# fail, in each check, with the root under a linked RUNNER_TEMP (/var on
# macOS).
@test "setup-node: every symlink in the cache fails, including internal ones and pnpm's registry" {
	mkdir checkout real-temp
	ln -s "$BATS_TEST_TMPDIR/real-temp" runner-temp
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" case rel target
	for case in \
		"v10/links/a/rel|../../files/00" \
		"v10/links/a/b/abs|$store/v10/files/00" \
		"v10/links/a/b/physical|$BATS_TEST_TMPDIR/real-temp/lgtm-ci-pnpm-store/v10/files" \
		"v10/projects/bf0d52de182c645ab5e3f4df7c4aae3f|$BATS_TEST_TMPDIR/checkout" \
		"v10/projects/0123abcd|$BATS_TEST_TMPDIR/gone"; do
		rel="${case%%|*}" target="${case#*|}"
		rm -rf "$store"
		mkdir -p "$store/v10/files/00" "$store/$(dirname "$rel")"
		ln -s "$target" "$store/$rel"
		run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "$(_link_error_any_depth "$store") ($store/$rel)"
		: >"$GITHUB_OUTPUT"
		_npm_cache false false lockhash pnpm
		assert_failure 2
	done
	rm -rf "$store"
	mkdir -p "$store/v10/files/00"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_success
	assert_output ""
}

# Link each of the 256 two-digit hex bucket names in DIR to TARGET, in one
# process (512 ln forks are slow on the shell-test shard).
_bucket_links() {
	perl -e 'for (0 .. 255) { symlink($ARGV[0], sprintf("%s/%02x", $ARGV[1], $_)) or die "$!\n" }' "$1" "$2"
}

# Round 3 review (#1992): with vN/files -> vN/projects and 256 bucket links
# in the registry pointing at the checkout, real pnpm and npm wrote package
# content into the checkout. Every link now fails before either runs.
@test "setup-node: a files or content directory aliased to the registry fails closed before a real install" {
	mkdir runner-temp
	_tarball_project pnpm
	mkdir checkout/captured
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" layout
	layout=$(cd checkout && pnpm store path --store-dir "$store")
	layout="${layout##*/}"
	_npm_cache false false lockhash pnpm
	assert_success
	mkdir -p "$store/$layout/projects"
	ln -s "$store/$layout/projects" "$store/$layout/files"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$store/$layout/projects"
	_store_steps_fail_closed "$store" checkout/captured
	# The registry drop before a save removes the bucket links, never
	# follows them, and still fails on the files link. (A failing pnpm
	# stand-in: the prune is not what is under test.)
	mock_command_record pnpm "" 1
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$store") ($store/$layout/files)"
	assert [ -L "$store/$layout/files" ]
	run find "$store/$layout/projects" -type l
	assert_output ""
	run find checkout/captured -mindepth 1
	assert_output ""
	# npm: _cacache/content-v2/sha512 aliased to a registry-shaped directory.
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	(cd checkout && rm -f pnpm-lock.yaml && npm install --package-lock-only --offline --no-audit \
		--no-fund --cache "$BATS_TEST_TMPDIR/scratch-cache" >/dev/null 2>&1)
	mkdir -p "$cache/_cacache/content-v2" "$cache/v10/projects"
	ln -s "$cache/v10/projects" "$cache/_cacache/content-v2/sha512"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$cache/v10/projects"
	: >"$GITHUB_OUTPUT"
	_npm_cache false false lockhash npm
	assert_failure 2
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find checkout/captured -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
}

# Round 3 review (#1992): a link to a sibling named "$NPM_CACHE_DIR"$'\n'
# passed a physical-path comparison, because command substitution strips
# trailing newlines, and real npm ci wrote into the sibling. Any link fails
# now, and a control character in either configured path does too.
@test "setup-node: a newline-suffixed sibling and control characters in the paths fail closed" {
	mkdir runner-temp
	_tarball_project npm
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	local sibling="$cache"$'\n'
	mkdir -p "$cache/_cacache/content-v2" "$sibling"
	ln -s "$sibling" "$cache/_cacache/content-v2/sha512"
	_npm_cache false false lockhash npm
	assert_failure 2
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find "$sibling" -mindepth 1
	assert_output ""
	# The sibling itself, or any path or RUNNER_TEMP with a control
	# character, is never accepted as the cache directory.
	local bad
	for bad in "$sibling" "$cache"$'\r' "$cache"$'\t' "$cache"$'\nx' "$cache"$'\x7f'; do
		mkdir -p "$bad"
		run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$bad" bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "control character"
	done
	mkdir -p "$BATS_TEST_TMPDIR/temp"$'\n'
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/temp"$'\n' \
		CACHE_DIR="$BATS_TEST_TMPDIR/temp"$'\n'/lgtm-ci-npm-cache bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "control character"
	# A RUNNER_TEMP that only resolves to a path ending in a newline.
	ln -s "$BATS_TEST_TMPDIR/temp"$'\n' "$BATS_TEST_TMPDIR/nl-temp"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/nl-temp" \
		CACHE_DIR="$BATS_TEST_TMPDIR/nl-temp/lgtm-ci-npm-cache" bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "RUNNER_TEMP resolves to a path with a control character"
	assert [ ! -e "$BATS_TEST_TMPDIR/temp"$'\n'/lgtm-ci-npm-cache ]
}

# The registry drop removes only links exactly at v<N>/projects/<name> and
# follows none: a v<N> or projects that is itself a link stays and fails.
@test "setup-node: dropping the pnpm registry never follows a linked v<N> or projects" {
	mock_command_record pnpm "" 1
	mkdir -p checkout/captured/projects runner-temp
	: >checkout/captured/keep
	ln -s "$BATS_TEST_TMPDIR/checkout/captured/keep" checkout/captured/projects/entry
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" case rel target
	for case in "v10|checkout/captured" "v10/projects|checkout/captured/projects"; do
		rel="${case%%|*}" target="${case#*|}"
		rm -rf "$store"
		mkdir -p "$store/$(dirname "$rel")"
		ln -s "$BATS_TEST_TMPDIR/$target" "$store/$rel"
		run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "$(_link_error_any_depth "$store") ($store/$rel)"
		assert [ -L checkout/captured/projects/entry ]
		assert [ -f checkout/captured/keep ]
		assert [ -L "$store/$rel" ]
	done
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
# directory and the tree inside it are checked.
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

# Real pnpm writes exactly one kind of link, its project registry under
# v<N>/projects/. The restore check would reject it, so the prune step
# drops it after pruning; the saved store then holds no link, passes the
# check, and a warm offline install in a fresh checkout from a copy of it
# (as a restore would make) works and passes the prune and save again.
@test "setup-node: a real pnpm install, prune, save and warm install hold no symlink" {
	mkdir runner-temp job2
	_tarball_project pnpm
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	_npm_cache false false lockhash pnpm
	assert_success
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" \
		npm_config_offline=true bash "$SETUP_PM"
	assert_success
	assert [ -e checkout/node_modules/runtime-dep/index.js ]
	run find "$store" -type l -path "$store/v*/projects/*"
	refute_output ""
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
	assert_success
	run find "$store" -type l
	assert_output ""
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_success
	assert_output ""
	# The next job: a fresh checkout and a store restored without the
	# registry.
	cp -R checkout job2/checkout
	rm -rf job2/checkout/node_modules
	mkdir job2/runner-temp
	cp -R "$store" job2/runner-temp/
	local store2="$BATS_TEST_TMPDIR/job2/runner-temp/lgtm-ci-pnpm-store"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/job2/runner-temp" CACHE_DIR="$store2" bash "$SCRIPT"
	assert_success
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/job2/runner-temp" PACKAGE_MANAGER=pnpm \
		WORKING_DIRECTORY=job2/checkout FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store2" \
		npm_config_offline=true bash "$SETUP_PM"
	assert_success
	run node -e 'require(process.argv[1])' "$BATS_TEST_TMPDIR/job2/checkout/node_modules/runtime-dep"
	assert_success
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/job2/runner-temp" PNPM_STORE_DIR="$store2" bash "$SCRIPT"
	assert_success
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/job2/runner-temp" CACHE_DIR="$store2" bash "$SCRIPT"
	assert_success
}

@test "setup-node: a real npm ci with a tarball and the save check pass on the runner-owned cache" {
	mkdir runner-temp
	_tarball_project npm
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	_npm_cache false false lockhash npm
	assert_success
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_success
	assert [ -e checkout/node_modules/runtime-dep/index.js ]
	assert [ -d "$cache/_cacache/content-v2/sha512" ]
	run find "$cache" -type l
	assert_output ""
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_success
	assert_output ""
}
