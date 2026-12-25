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

@test "validate-python-pm-inputs.sh: any raw extras with pipenv exit 2, naming the Pipfile" {
	local extras
	for extras in dev " , " " " "," "-E"; do
		_validate pipenv "$extras" read-write
		assert_failure 2
		assert_output --partial "::error title=Extras not supported::package-manager: pipenv takes no extras"
		assert_output --partial "Declare the extra on the dependency's entry in the Pipfile"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
}

@test "validate-python-pm-inputs.sh: poetry takes extra names and rejects an empty element" {
	local extras
	for extras in dev "dev,test" " dev , test " "postgres-binary,my_extra,v1.2"; do
		: >"$GITHUB_OUTPUT"
		_validate poetry "$extras" read-write
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=poetry"
	done
	for extras in " , " " " "," "dev," ",dev" "dev,,test"; do
		: >"$GITHUB_OUTPUT"
		_validate poetry "$extras" read-write
		assert_failure 2
		assert_output --partial "::error title=Invalid extras::extras has an empty element"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
}

@test "validate-python-pm-inputs.sh: a flag or an invalid name exits 2 with uv and poetry alike" {
	local extras manager
	# shellcheck disable=SC2016 # the command substitution is data, never expanded
	for manager in uv poetry; do
		for extras in "-E" "--all-extras" "--index-url=https://example.invalid" "dev,-x" \
			"dev;id" 'dev$(id)' "dev/../x" ".dev" "dev." "_dev" "dev-" $'d\303\251v'; do
			: >"$GITHUB_OUTPUT"
			_validate "$manager" "$extras" read-write
			assert_failure 2
			assert_output --partial "::error title=Invalid extras::"
			assert_output --partial "is not an extra name"
			run cat "$GITHUB_OUTPUT"
			assert_output ""
		done
	done
}

@test "validate-python-pm-inputs.sh: uv keeps its split of the value" {
	local extras
	# Blank elements were always skipped and spaces removed under uv.
	for extras in "dev,test" " , " " " "dev, full,," "de v"; do
		_validate uv "$extras" read-write
		assert_success
	done
}

# One table for both validators: the generated step and setup-python.sh's
# validate step must give every value the same exit status. One value per
# kind is enough here (the rejection tests hold the long lists), and each
# extra spawn costs time under kcov.
@test "validate-python-pm-inputs.sh: agrees with setup-python.sh's validate step on each kind of extras value" {
	local setup="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
	local extras manager inline
	# shellcheck disable=SC2016 # the command substitution is data, never expanded
	for manager in uv pipenv poetry; do
		for extras in "" " dev , test " "a.b_c-d" "dev, full,," " " "-E" "dev test" \
			'dev$(id)' ".dev" $'dev\n-x' $'d\303\251v' "dev%0Ax"; do
			_validate "$manager" "$extras" read-write
			inline="$status"
			run env STEP=validate PYTHON_PACKAGE_MANAGER="$manager" EXTRAS="$extras" \
				CACHE_MODE=read-write bash "$setup"
			assert_equal "${manager}:${extras}:${status}" "${manager}:${extras}:${inline}"
		done
	done
}

@test "validate-python-pm-inputs.sh: a percent sign in a rejected name cannot start a second command" {
	_validate poetry "dev%0A::warning::x" read-write
	assert_failure 2
	assert_output --partial "dev%250A::warning::x is not an extra name"
	refute_line --regexp '^::warning'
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
