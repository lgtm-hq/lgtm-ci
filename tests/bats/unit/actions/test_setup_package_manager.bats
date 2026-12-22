#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Check setup-package-manager.sh's named npm and pnpm install options
# (#1835, #1982), first against recording mocks, then with the real npm and
# pnpm on offline fixture projects, which proves the options take effect,
# that a stale pnpm lockfile is rejected and that Bun is never called.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/setup-package-manager.sh"
FIXTURE="${PROJECT_ROOT}/tests/fixtures/setup-node/npm-project"
PNPM_FIXTURE="${PROJECT_ROOT}/tests/fixtures/setup-node/pnpm-project"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	save_path
	unset PACKAGE_MANAGER FROZEN_LOCKFILE OMIT_DEV IGNORE_SCRIPTS
	# NPM_CACHE_DIR and PNPM_STORE_DIR must sit directly inside RUNNER_TEMP.
	export RUNNER_TEMP="$BATS_TEST_TMPDIR"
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

@test "setup-package-manager: NPM_CACHE_DIR reaches npm as one --cache argument" {
	mock_command_record npm
	touch package.json package-lock.json
	run env PACKAGE_MANAGER=npm OMIT_DEV=true IGNORE_SCRIPTS=false \
		NPM_CACHE_DIR="$BATS_TEST_TMPDIR/pinned cache" bash "$SCRIPT"
	assert_success
	run env PACKAGE_MANAGER=npm FROZEN_LOCKFILE=false \
		NPM_CACHE_DIR="$BATS_TEST_TMPDIR/pinned cache" bash "$SCRIPT"
	assert_success
	run _calls npm
	assert_output "ci --omit=dev --cache=$BATS_TEST_TMPDIR/pinned cache"$'\n'"install --cache=$BATS_TEST_TMPDIR/pinned cache"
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

@test "setup-package-manager: an explicitly empty option fails with exit 2 before npm runs" {
	mock_command_record npm
	touch package.json package-lock.json
	_install npm "" false
	assert_failure 2
	assert_output "omit-dev must be true or false, got: "
	_install npm false ""
	assert_failure 2
	assert_output "ignore-scripts must be true or false, got: "
	run _calls npm
	assert_output ""
}

@test "setup-package-manager: npm-shrinkwrap.json alone allows a frozen npm ci" {
	mock_command_record npm
	touch package.json npm-shrinkwrap.json
	_install npm true false
	assert_success
	run _calls npm
	assert_output "ci --omit=dev"
}

@test "setup-package-manager: a frozen npm install without either npm lockfile fails" {
	mock_command_record npm
	touch package.json bun.lock
	_install npm false false
	assert_failure 1
	assert_output "FROZEN_LOCKFILE=true requires package-lock.json or npm-shrinkwrap.json for npm install"
	run _calls npm
	assert_output ""
}

@test "setup-package-manager: bun rejects the install options before installing" {
	mock_command_record bun
	touch package.json bun.lock
	_install bun true false
	assert_failure 2
	_install bun false true
	assert_failure 2
	run _calls bun
	assert_output ""
}

@test "setup-package-manager: pnpm install receives each named option and the store as one argument" {
	mock_command_record pnpm
	mock_command_record bun
	touch package.json pnpm-lock.yaml
	_install pnpm true true
	assert_success
	_install pnpm false false
	assert_success
	run env PACKAGE_MANAGER=pnpm OMIT_DEV=true FROZEN_LOCKFILE=false \
		PNPM_STORE_DIR="$BATS_TEST_TMPDIR/pinned store" NPM_CACHE_DIR=/ignored bash "$SCRIPT"
	assert_success
	run _calls pnpm
	assert_output "install --frozen-lockfile --prod --ignore-scripts"$'\n'"install --frozen-lockfile"$'\n'"install --prod --store-dir=$BATS_TEST_TMPDIR/pinned store"
	run _calls bun
	assert_output ""
}

@test "setup-package-manager: a frozen pnpm install without pnpm-lock.yaml fails before pnpm runs" {
	mock_command_record pnpm
	touch package.json package-lock.json bun.lock
	_install pnpm false false
	assert_failure 1
	assert_output "FROZEN_LOCKFILE=true requires pnpm-lock.yaml for pnpm install"
	run _calls pnpm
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

# setup-node restores and saves NPM_CACHE_DIR; a project .npmrc pointing the
# cache at node_modules must not redirect npm away from it. npm writes its
# debug log under <cache>/_logs, which shows where the cache really was.
@test "setup-package-manager: NPM_CACHE_DIR outranks a project .npmrc cache=node_modules" {
	command -v npm >/dev/null || skip "npm is not installed"
	cp -R "$FIXTURE/." .
	printf 'cache=node_modules\n' >.npmrc
	mock_command_record bun
	run env PACKAGE_MANAGER=npm FROZEN_LOCKFILE=true \
		NPM_CACHE_DIR="$BATS_TEST_TMPDIR/pinned-cache" npm_config_offline=true \
		npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false \
		bash "$SCRIPT"
	assert_success
	assert_file_exists node_modules/runtime-dep/index.js
	assert_dir_exists "$BATS_TEST_TMPDIR/pinned-cache/_logs"
	assert_file_not_exists node_modules/_logs
	assert_file_not_exists node_modules/_cacache
}

# An inherited uppercase NPM_CONFIG_CACHE names the same npm setting as
# npm_config_cache, and which one wins depends on environment order. The
# install must still use NPM_CACHE_DIR, the directory setup-node saves.
@test "setup-package-manager: NPM_CACHE_DIR outranks an inherited NPM_CONFIG_CACHE" {
	command -v npm >/dev/null || skip "npm is not installed"
	cp -R "$FIXTURE/." .
	mock_command_record bun
	local inherited="$BATS_TEST_TMPDIR/inherited-cache"
	local option
	for option in true false; do
		run env PACKAGE_MANAGER=npm FROZEN_LOCKFILE="$option" \
			NPM_CONFIG_CACHE="$inherited" NPM_CACHE_DIR="$BATS_TEST_TMPDIR/pinned-cache" npm_config_offline=true \
			npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false \
			bash "$SCRIPT"
		assert_success
	done
	assert_file_exists node_modules/runtime-dep/index.js
	assert_dir_exists "$BATS_TEST_TMPDIR/pinned-cache/_logs"
	assert_file_not_exists "$inherited"
}

# The real pnpm, offline: the fixture's file: dependencies resolve from the
# fixture itself and the root postinstall leaves a marker when scripts run.
# The fixture has no packageManager field, which a current pnpm would try to
# download; setup-node checks that field before the install instead.
_real_pnpm() {
	command -v pnpm >/dev/null || skip "pnpm is not installed"
	[[ -f package.json ]] || cp -R "$PNPM_FIXTURE/." .
	mock_command_record bun
	run env PACKAGE_MANAGER=pnpm OMIT_DEV="$1" IGNORE_SCRIPTS="$2" FROZEN_LOCKFILE=true \
		PNPM_STORE_DIR="$BATS_TEST_TMPDIR/pnpm-store" npm_config_offline=true \
		pnpm_config_offline=true npm_config_update_notifier=false bash "$SCRIPT"
}

@test "setup-package-manager: real pnpm honours --prod and --ignore-scripts" {
	_real_pnpm true true
	assert_success
	assert_file_exists node_modules/runtime-dep/index.js
	refute [ -e node_modules/dev-dep -o -L node_modules/dev-dep ]
	assert_file_not_exists postinstall-ran
	assert_dir_exists "$BATS_TEST_TMPDIR/pnpm-store"
	run cmp pnpm-lock.yaml "$PNPM_FIXTURE/pnpm-lock.yaml"
	assert_success
	run _calls bun
	assert_output ""
}

@test "setup-package-manager: real pnpm without options installs dev deps and runs scripts" {
	_real_pnpm false false
	assert_success
	assert_file_exists node_modules/runtime-dep/index.js
	assert_file_exists node_modules/dev-dep/index.js
	assert_file_exists postinstall-ran
	run cmp pnpm-lock.yaml "$PNPM_FIXTURE/pnpm-lock.yaml"
	assert_success
}

@test "setup-package-manager: real pnpm rejects a lockfile that no longer matches package.json" {
	command -v pnpm >/dev/null || skip "pnpm is not installed"
	cp -R "$PNPM_FIXTURE/." .
	jq 'del(.devDependencies)' package.json >package.json.new
	mv package.json.new package.json
	_real_pnpm false false
	assert_failure
	assert_output --partial "ERR_PNPM_OUTDATED_LOCKFILE"
	refute [ -e node_modules/runtime-dep ]
	run cmp pnpm-lock.yaml "$PNPM_FIXTURE/pnpm-lock.yaml"
	assert_success
}
