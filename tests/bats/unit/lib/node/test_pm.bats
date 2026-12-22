#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/node/pm.sh (#1077)
#
# Each helper is exercised per manager against recording mocks of bun, npm,
# npx and pnpm, so the assertions are on the exact command the helper emits.
# Nothing here touches a real package manager.

bats_require_minimum_version 1.5.0

load "../../../../helpers/common"
load "../../../../helpers/mocks"

PM_LIB="${PROJECT_ROOT}/scripts/ci/lib/node/pm.sh"

setup() {
	setup_temp_dir
	save_path
	mock_command_record bun
	mock_command_record npm
	mock_command_record npx
	mock_command_record pnpm
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Run one helper under a given manager; args are passed verbatim. `-e` and
# `pipefail` match the runner scripts, so a listing command's exit status
# leaking through a pipe shows up here, not in CI.
#
# No `-u` here: kcov instruments nested bash through a BASH_ENV preamble that
# enables `set -x` with `PS4='kcov@${BASH_SOURCE}…'`, and BASH_SOURCE is unset
# in a `bash -c` child, so every traced line would abort with "unbound
# variable" under `-u`. The runner scripts (test_run_*.bats) source pm.sh as
# files under the full `set -euo pipefail`, which covers the `-u` contract;
# keeping BASH_ENV here keeps this file's coverage of pm.sh.
_pm() {
	local manager="$1"
	shift
	PACKAGE_MANAGER="$manager" \
		bash -c 'set -eo pipefail; source "$1"; shift; "$@"' _ "$PM_LIB" "$@"
}

_calls() {
	cat "${BATS_TEST_TMPDIR}/mock_calls_$1"
}

# =============================================================================
# pm_require: contract on PACKAGE_MANAGER
# =============================================================================

@test "pm_require: empty manager fails with the required-input message and exit 2" {
	run _pm "" pm_require
	assert_failure 2
	assert_output --partial "package-manager is required for execution actions"
}

@test "pm_require: unknown manager is named and rejected with exit 2" {
	run _pm yarn pm_require
	assert_failure 2
	assert_output --partial "Unsupported package manager: yarn"
	assert_output --partial "bun, npm, pnpm"
}

@test "pm_require: each supported manager echoes its name" {
	local manager
	for manager in bun npm pnpm; do
		run _pm "$manager" pm_require
		assert_success
		assert_output "$manager"
	done
}

@test "pm_require: unknown manager does not invoke any tool" {
	run _pm yarn pm_run test
	assert_failure 2
	assert_equal "$(_calls bun)$(_calls npm)$(_calls npx)$(_calls pnpm)" ""
}

# =============================================================================
# pm_run
# =============================================================================

@test "pm_run bun: bun run <script> with args" {
	run _pm bun pm_run test --watch=false
	assert_success
	assert_equal "$(_calls bun)" "run test --watch=false"
}

@test "pm_run npm: npm run <script> -- args" {
	run _pm npm pm_run test --watch=false
	assert_success
	assert_equal "$(_calls npm)" "run test -- --watch=false"
}

@test "pm_run pnpm: pnpm run <script> with args" {
	run _pm pnpm pm_run test --watch=false
	assert_success
	assert_equal "$(_calls pnpm)" "run test --watch=false"
}

@test "pm_run: script name is required" {
	run -1 _pm npm pm_run
	assert_output --partial "script name required"
}

# =============================================================================
# pm_exec
# =============================================================================

@test "pm_exec bun: bun x --no-install <bin> (never bun run, which prefers a same-named script)" {
	run _pm bun pm_exec vitest run --reporter=json
	assert_success
	assert_equal "$(_calls bun)" "x --no-install vitest run --reporter=json"
}

@test "pm_exec npm: npx --no-install <bin>" {
	run _pm npm pm_exec vitest run --reporter=json
	assert_success
	assert_equal "$(_calls npx)" "--no-install vitest run --reporter=json"
	assert_equal "$(_calls npm)" ""
}

@test "pm_exec pnpm: pnpm exec <bin>" {
	run _pm pnpm pm_exec playwright install chromium
	assert_success
	assert_equal "$(_calls pnpm)" "exec playwright install chromium"
}

@test "pm_exec_argv: sets the command pm_exec runs without running it (#1432)" {
	local manager expected
	for manager in bun npm pnpm; do
		case "$manager" in
		bun) expected="bun x --no-install playwright install-deps chromium" ;;
		npm) expected="npx --no-install playwright install-deps chromium" ;;
		pnpm) expected="pnpm exec playwright install-deps chromium" ;;
		esac
		# shellcheck disable=SC2016 # expanded by eval in the child shell
		run _pm "$manager" eval 'pm_exec_argv playwright install-deps chromium && printf "%s\n" "${PM_EXEC_ARGV[*]}"'
		assert_success
		assert_output "$expected"
	done
	assert_equal "$(_calls bun)$(_calls npx)$(_calls pnpm)" ""
}

@test "pm_exec_argv: empty PACKAGE_MANAGER fails with exit 2" {
	run _pm "" pm_exec_argv playwright
	assert_failure 2
	assert_output --partial "package-manager is required"
}

@test "pm_exec npm: never touches bun" {
	run _pm npm pm_exec vitest run
	assert_success
	assert_equal "$(_calls bun)" ""
}

@test "pm_exec: propagates the binary's exit code" {
	mock_command_record npx "" 7
	run _pm npm pm_exec vitest run
	assert_failure 7
}

# =============================================================================
# pm_add_dev
# =============================================================================

@test "pm_add_dev bun: bun add -d" {
	run _pm bun pm_add_dev vitest @vitest/coverage-v8
	assert_success
	assert_equal "$(_calls bun)" "add -d vitest @vitest/coverage-v8"
}

@test "pm_add_dev npm: npm install --save-dev" {
	run _pm npm pm_add_dev vitest
	assert_success
	assert_equal "$(_calls npm)" "install --save-dev vitest"
}

@test "pm_add_dev pnpm: pnpm add -D" {
	run _pm pnpm pm_add_dev vitest
	assert_success
	assert_equal "$(_calls pnpm)" "add -D vitest"
}

@test "pm_add_dev: at least one package is required" {
	run _pm npm pm_add_dev
	assert_failure 2
	assert_output --partial "at least one package required"
	assert_equal "$(_calls npm)" ""
}

# =============================================================================
# pm_has
# =============================================================================

@test "pm_has bun: present in bun pm ls" {
	mock_command_record bun "$(printf '%s\n' '/tmp/node_modules (2)' '├── @vitest/coverage-v8@3.2.4' '└── vitest@3.2.4')"
	run _pm bun pm_has vitest
	assert_success
	assert_equal "$(_calls bun)" "pm ls"
}

@test "pm_has bun: absent from bun pm ls" {
	mock_command_record bun "$(printf '%s\n' '/tmp/node_modules (1)' '└── @vitest/coverage-v8@3.2.4')"
	run _pm bun pm_has vitest
	assert_failure 1
}

@test "pm_has bun: scoped package matches whole name" {
	mock_command_record bun "$(printf '%s\n' '/tmp/node_modules (1)' '└── @playwright/test@1.49.1')"
	run _pm bun pm_has @playwright/test
	assert_success
	run _pm bun pm_has playwright
	assert_failure 1
}

@test "pm_has npm: present in npm ls --json" {
	mock_command_record npm '{"name":"fixture","dependencies":{"vitest":{"version":"3.2.4"}}}'
	run _pm npm pm_has vitest
	assert_success
	assert_equal "$(_calls npm)" "ls --json --depth=0 vitest"
}

@test "pm_has npm: absent from npm ls --json even when npm exits non-zero" {
	mock_command_record npm '{"name":"fixture","dependencies":{}}' 1
	run _pm npm pm_has vitest
	assert_failure 1
}

@test "pm_has npm: present survives a non-zero npm exit for unrelated tree problems" {
	mock_command_record npm '{"name":"fixture","problems":["extraneous: x"],"dependencies":{"vitest":{"version":"3.2.4"}}}' 1
	run _pm npm pm_has vitest
	assert_success
}

@test "pm_has pnpm: present as a devDependency in pnpm ls --json" {
	mock_command_record pnpm '[{"name":"fixture","devDependencies":{"@playwright/test":{"version":"1.49.1"}}}]'
	run _pm pnpm pm_has @playwright/test
	assert_success
	assert_equal "$(_calls pnpm)" "ls --json --depth 0 @playwright/test"
}

@test "pm_has pnpm: present as a dependency in pnpm ls --json" {
	mock_command_record pnpm '[{"name":"fixture","dependencies":{"vitest":{"version":"3.2.4"}}}]'
	run _pm pnpm pm_has vitest
	assert_success
}

@test "pm_has pnpm: present survives a non-zero pnpm exit under pipefail" {
	mock_command_record pnpm '[{"name":"fixture","devDependencies":{"vitest":{"version":"3.2.4"}}}]' 1
	run _pm pnpm pm_has vitest
	assert_success
}

@test "pm_has bun: present survives a non-zero bun exit under pipefail" {
	mock_command_record bun "$(printf '%s\n' '/tmp/node_modules (1)' '└── vitest@3.2.4')" 1
	run _pm bun pm_has vitest
	assert_success
}

@test "pm_has pnpm: absent from pnpm ls --json" {
	mock_command_record pnpm '[{"name":"fixture"}]'
	run _pm pnpm pm_has vitest
	assert_failure 1
}

@test "pm_has npm: an npm that prints nothing and fails reports absent, not present" {
	mock_command_record npm "" 1
	run _pm npm pm_has vitest
	assert_failure
}

@test "pm_has npm: malformed npm output reports absent" {
	mock_command_record npm "npm ERR! something broke" 1
	run _pm npm pm_has vitest
	assert_failure
}

@test "pm_has pnpm: a pnpm that prints nothing and fails reports absent" {
	mock_command_record pnpm "" 1
	run _pm pnpm pm_has vitest
	assert_failure
}

@test "pm_has bun: a bun that prints nothing and fails reports absent" {
	mock_command_record bun "" 1
	run _pm bun pm_has vitest
	assert_failure
}

@test "pm_has: empty manager fails with exit 2 before any lookup" {
	run _pm "" pm_has vitest
	assert_failure 2
	assert_output --partial "package-manager is required"
}

# =============================================================================
# Loading
# =============================================================================

@test "pm.sh: sourcing twice is a no-op" {
	run bash -c "source '$PM_LIB' && source '$PM_LIB' && declare -f pm_has >/dev/null && echo ok"
	assert_success
	assert_output "ok"
}

@test "pm.sh: never consults lockfiles to pick a manager" {
	run grep -nE 'bun\.lock|package-lock|pnpm-lock' "$PM_LIB"
	assert_failure
	refute_output
}

# =============================================================================
# pm_install_flags: named boolean install options (#1835)
# =============================================================================

# These run under the full `set -euo pipefail`, so they go through a script
# file rather than `bash -c`: kcov's BASH_ENV trace prompt expands
# ${BASH_SOURCE}, which a `bash -c` child leaves unset (see _pm above).
_flags_script() {
	local script="${BATS_TEST_TMPDIR}/flags.sh"
	cat >"$script" <<'SH'
set -euo pipefail
source "$1"
pm_install_flags
case "$2" in
count) echo "${#PM_INSTALL_FLAGS[@]}" ;;
*) for f in ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}; do printf "<%s>" "$f"; done ;;
esac
SH
	printf '%s\n' "$script"
}

_flags() {
	run env OMIT_DEV="$2" IGNORE_SCRIPTS="$3" PACKAGE_MANAGER="$1" \
		bash "$(_flags_script)" "$PM_LIB" list
}

@test "pm_install_flags: npm maps each true option to one quoted argument" {
	_flags npm true true
	assert_success
	assert_output "<--omit=dev><--ignore-scripts>"
	_flags npm false true
	assert_output "<--ignore-scripts>"
	_flags npm true false
	assert_output "<--omit=dev>"
}

@test "pm_install_flags: unset or false options add nothing for every manager" {
	local manager
	for manager in bun npm pnpm; do
		_flags "$manager" false false
		assert_success
		assert_output ""
		run env -u OMIT_DEV -u IGNORE_SCRIPTS PACKAGE_MANAGER="$manager" \
			bash "$(_flags_script)" "$PM_LIB" count
		assert_success
		assert_output "0"
	done
}

@test "pm_install_flags: a non-boolean value is rejected with exit 2" {
	local value
	for value in yes TRUE 1 "--registry=https://example.invalid" "true --omit=optional"; do
		_flags npm "$value" false
		assert_failure 2
		assert_output "omit-dev must be true or false, got: $value"
		_flags npm false "$value"
		assert_failure 2
		assert_output "ignore-scripts must be true or false, got: $value"
	done
}

@test "pm_install_flags: an explicitly empty option is rejected with exit 2, not read as false" {
	local manager
	for manager in bun npm pnpm; do
		_flags "$manager" "" false
		assert_failure 2
		assert_output "omit-dev must be true or false, got: "
		_flags "$manager" false ""
		assert_failure 2
		assert_output "ignore-scripts must be true or false, got: "
	done
}

@test "pm_install_flags: pnpm maps omit-dev to --prod and ignore-scripts to itself (#1982)" {
	_flags pnpm true true
	assert_success
	assert_output "<--prod><--ignore-scripts>"
	_flags pnpm false true
	assert_output "<--ignore-scripts>"
	_flags pnpm true false
	assert_output "<--prod>"
}

@test "pm_install_flags: bun rejects a true option instead of ignoring it" {
	_flags bun true false
	assert_failure 2
	assert_output "omit-dev is supported with package-manager npm or pnpm, not bun"
	_flags bun false true
	assert_failure 2
	assert_output "ignore-scripts is supported with package-manager npm or pnpm, not bun"
}

@test "pm_install_flags: an unknown manager fails like pm_require" {
	_flags yarn false false
	assert_failure 2
	assert_output --partial "Unsupported package manager: yarn"
}
