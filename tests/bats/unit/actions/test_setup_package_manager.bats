#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Check setup-package-manager.sh's named npm install options (#1835),
# first against a recording npm mock, then with the real npm on an offline
# fixture project, which proves --omit=dev and --ignore-scripts take effect
# and that Bun is never called.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-package-manager.sh"
FIXTURE="${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	save_path
	unset PACKAGE_MANAGER FROZEN_LOCKFILE OMIT_DEV IGNORE_SCRIPTS
	mkdir -p "$BATS_TEST_TMPDIR/project"
	cd "$BATS_TEST_TMPDIR/project"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_install() {
	run env PACKAGE_MANAGER="$1" OMIT_DEV="$2" IGNORE_SCRIPTS="$3" \
		FROZEN_LOCKFILE="${4:-true}" bash "$SCRIPT"
}

_calls() {
	cat "$BATS_TEST_TMPDIR/mock_calls_$1"
}

@test "setup-package-manager: npm ci receives each named option as one argument" {
	mock_command_record npm
	touch package.json package-lock.json
	_install npm true true
	assert_success
	_install npm false false
	assert_success
	_install npm true false false
	assert_success
	run _calls npm
	assert_output $'ci --omit=dev --ignore-scripts\nci\ninstall --omit=dev'
}

@test "setup-package-manager: an invalid option fails with exit 2 before npm runs" {
	mock_command_record npm
	touch package.json package-lock.json
	_install npm "true --registry=https://example.invalid" false
	assert_failure 2
	assert_output "omit-dev must be true or false, got: true --registry=https://example.invalid"
	run _calls npm
	assert_output ""
}

@test "setup-package-manager: bun and pnpm reject npm-only options before installing" {
	mock_command_record bun
	mock_command_record pnpm
	touch package.json bun.lock pnpm-lock.yaml
	_install bun true false
	assert_failure 2
	_install pnpm false true
	assert_failure 2
	run bash -c 'cat "$1" "$2"' _ "$BATS_TEST_TMPDIR/mock_calls_bun" "$BATS_TEST_TMPDIR/mock_calls_pnpm"
	assert_output ""
}

@test "setup-package-manager: unset options keep the existing bun install" {
	mock_command_record bun
	touch package.json bun.lock
	run env PACKAGE_MANAGER=bun bash "$SCRIPT"
	assert_success
	run _calls bun
	assert_output "install --frozen-lockfile"
}

# The real npm, offline: file: dependencies resolve from the fixture itself,
# and the package's postinstall script leaves a marker when scripts run.
_real_npm() {
	command -v npm >/dev/null || skip "npm is not installed"
	cp -R "$FIXTURE/." .
	mock_command_record bun
	run env PACKAGE_MANAGER=npm OMIT_DEV="$1" IGNORE_SCRIPTS="$2" FROZEN_LOCKFILE=true \
		npm_config_cache="$BATS_TEST_TMPDIR/npm-cache" npm_config_offline=true \
		npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false \
		bash "$SCRIPT"
	assert_success
	run _calls bun
	assert_output ""
}

@test "setup-package-manager: real npm honours --omit=dev and --ignore-scripts" {
	_real_npm true true
	assert_file_exists node_modules/runtime-dep/index.js
	refute [ -e node_modules/dev-dep -o -L node_modules/dev-dep ]
	assert_file_not_exists postinstall-ran
	run cmp package-lock.json "$FIXTURE/package-lock.json"
	assert_success
}

@test "setup-package-manager: real npm without options installs dev deps and runs scripts" {
	_real_npm false false
	assert_file_exists node_modules/runtime-dep/index.js
	assert_file_exists node_modules/dev-dep/index.js
	assert_file_exists postinstall-ran
	run cmp package-lock.json "$FIXTURE/package-lock.json"
	assert_success
}
