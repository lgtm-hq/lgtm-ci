#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/prepare-junit-download.sh (#1959)

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/prepare-junit-download.sh"

setup() {
	setup_temp_dir
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export GITHUB_RUN_ID=123 GITHUB_RUN_ATTEMPT=1
	: >"$GITHUB_OUTPUT"
}

teardown() {
	teardown_temp_dir
}

_output() {
	sed -n "s/^$1=//p" "$GITHUB_OUTPUT"
}

@test "prepare-junit-download.sh: writes the sentinel and composes the pattern" {
	JUNIT_ARTIFACT='test-reports-*' run bash "$SCRIPT"
	assert_success
	local name path
	name="$(_output name)"
	path="$(_output path)"
	[[ "$name" =~ ^lgtm-ci-junit-sentinel-123-1-[0-9a-f]{32}$ ]]
	[[ "$path" == "${RUNNER_TEMP}"/junit-sentinel.*/lgtm-ci-junit-sentinel ]]
	[[ "$(cat "$path")" == "$name" ]]
	[[ "$(_output pattern)" == "{test-reports-*,${name}}" ]]
}

@test "prepare-junit-download.sh: escapes top-level commas and keeps braces" {
	JUNIT_ARTIFACT='a,b{c,d}' run bash "$SCRIPT"
	assert_success
	[[ "$(_output pattern)" == "{a\\,b{c,d},$(_output name)}" ]]
}

@test "prepare-junit-download.sh: trims surrounding blanks before composing" {
	JUNIT_ARTIFACT=$' \treports-* \t' run bash "$SCRIPT"
	assert_success
	[[ "$(_output pattern)" == "{reports-*,$(_output name)}" ]]
}

@test "prepare-junit-download.sh: a malformed run id falls back to zero" {
	GITHUB_RUN_ID='1;x' JUNIT_ARTIFACT=x run bash "$SCRIPT"
	assert_success
	[[ "$(_output name)" =~ ^lgtm-ci-junit-sentinel-0-1-[0-9a-f]{32}$ ]]
}

@test "prepare-junit-download.sh: refuses patterns whose meaning would change" {
	local pattern
	for pattern in '' '!x' '#x' '.x' '{a,.b}' '{a' 'a}' "a\\" ' ' $'\t \t'; do
		: >"$GITHUB_OUTPUT"
		JUNIT_ARTIFACT="$pattern" run bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error title=invalid junit-artifact::"
		[[ ! -s "$GITHUB_OUTPUT" ]]
	done
}

@test "prepare-junit-download.sh: needs RUNNER_TEMP and GITHUB_OUTPUT" {
	JUNIT_ARTIFACT=x RUNNER_TEMP="${BATS_TEST_TMPDIR}/missing" run bash "$SCRIPT"
	assert_failure
	assert_output --partial "RUNNER_TEMP is not a directory"
	JUNIT_ARTIFACT=x GITHUB_OUTPUT='' run bash "$SCRIPT"
	assert_failure
	assert_output --partial "GITHUB_OUTPUT is not set"
}
