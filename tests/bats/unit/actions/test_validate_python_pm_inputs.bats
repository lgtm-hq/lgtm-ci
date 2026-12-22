#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/bootstrap/validate-python-pm-inputs.sh (#1982)
#
# The script is the source of the generated "Validate package-manager
# inputs" step, the only step of reusable-test-python.yml's shell-only
# validate-inputs job. tests/python/test_reusable_test_python_package_manager.py
# runs the rendered step and pins that job's permissions and place.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/bootstrap/validate-python-pm-inputs.sh"

setup() {
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
}

# Run the script with PYTHON_PACKAGE_MANAGER, EXTRAS and CACHE_MODE.
_validate() {
	run env PYTHON_PACKAGE_MANAGER="$1" EXTRAS="$2" CACHE_MODE="$3" bash "$SCRIPT"
}

@test "validate-python-pm-inputs.sh: an explicit empty manager exits 2, never uv" {
	_validate "" "" read-write
	assert_failure 2
	assert_output --partial "package-manager is empty"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "validate-python-pm-inputs.sh: unknown managers exit 2" {
	local manager
	for manager in auto " " POETRY PIPENV "uv "; do
		_validate "$manager" "" read-write
		assert_failure 2
		assert_output --partial "Unsupported package manager"
	done
}

@test "validate-python-pm-inputs.sh: any raw extras with pipenv or poetry exit 2" {
	local extras manager
	for manager in pipenv poetry; do
		for extras in dev " , " " " ","; do
			_validate "$manager" "$extras" read-write
			assert_failure 2
			assert_output --partial "install-extras is uv-only"
		done
	done
	_validate uv " , " read-write
	assert_success
}

@test "validate-python-pm-inputs.sh: cache-mode rules" {
	_validate pipenv "" rw
	assert_failure 2
	_validate uv "" off
	assert_failure 2
	assert_output --partial "needs package-manager pipenv or poetry; omit cache-mode for uv"
	refute_output --partial "cache: false"
	_validate pipenv "" restore-only
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "package-manager=pipenv"
}

@test "validate-python-pm-inputs.sh: prints a hostile value as data" {
	# shellcheck disable=SC2016 # the dollar must reach the script unexpanded
	run env PYTHON_PACKAGE_MANAGER='$(touch pwned)' EXTRAS="" CACHE_MODE=read-write \
		bash -c 'cd "$1" && bash "$0"' "$SCRIPT" "$BATS_TEST_TMPDIR"
	assert_failure 2
	[[ ! -e "${BATS_TEST_TMPDIR}/pwned" ]]
}

@test "validate-python-pm-inputs.sh: poetry passes with every cache-mode" {
	local mode
	for mode in read-write restore-only off; do
		: >"$GITHUB_OUTPUT"
		_validate poetry "" "$mode"
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=poetry"
	done
}
