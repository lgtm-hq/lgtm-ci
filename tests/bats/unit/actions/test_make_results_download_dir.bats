#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/make-results-download-dir.sh

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/make-results-download-dir.sh"

setup() {
	setup_temp_dir
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
}

teardown() {
	teardown_temp_dir
}

@test "make-results-download-dir.sh: creates an empty directory under RUNNER_TEMP" {
	run bash "$SCRIPT"
	assert_success
	assert_output ""
	run cat "$GITHUB_OUTPUT"
	assert_output --regexp "^path=${RUNNER_TEMP}/results-download\.[A-Za-z0-9]{8}$"
	dir="$(sed -n 's/^path=//p' "$GITHUB_OUTPUT")"
	[[ -d "$dir" ]]
	[[ -z "$(find "$dir" -mindepth 1 -print -quit)" ]]
}

@test "make-results-download-dir.sh: each run gets a new directory" {
	bash "$SCRIPT"
	bash "$SCRIPT"
	run sed -n 's/^path=//p' "$GITHUB_OUTPUT"
	assert_success
	[[ "${#lines[@]}" -eq 2 ]]
	[[ "${lines[0]}" != "${lines[1]}" ]]
}

@test "make-results-download-dir.sh: ignores existing workspace and runner results" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	mkdir -p "$workspace/results-download" "$RUNNER_TEMP/results-download"
	touch "$workspace/results-download/results.json" "$RUNNER_TEMP/results-download/results.json"
	cd "$workspace" || exit 1

	run bash "$SCRIPT"
	assert_success
	local dir
	dir="$(sed -n 's/^path=//p' "$GITHUB_OUTPUT")"
	[[ -d "$dir" && "${dir%/*}" == "$RUNNER_TEMP" ]]
	run find "$dir" -mindepth 1
	assert_success
	assert_output ""
	[[ -f results-download/results.json && -f "$RUNNER_TEMP/results-download/results.json" ]]
}

@test "make-results-download-dir.sh: tolerates a trailing slash on RUNNER_TEMP" {
	RUNNER_TEMP="${RUNNER_TEMP}/" run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --regexp "^path=${BATS_TEST_TMPDIR}/runner-temp/results-download\.[A-Za-z0-9]{8}$"
}

@test "make-results-download-dir.sh: fails without RUNNER_TEMP" {
	run env -u RUNNER_TEMP bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=results download directory::RUNNER_TEMP is not a directory"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "make-results-download-dir.sh: fails when RUNNER_TEMP is not a directory" {
	RUNNER_TEMP="${BATS_TEST_TMPDIR}/missing" run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "RUNNER_TEMP is not a directory"
}

@test "make-results-download-dir.sh: fails without GITHUB_OUTPUT" {
	run env -u GITHUB_OUTPUT bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=results download directory::GITHUB_OUTPUT is not set"
	run find "$RUNNER_TEMP" -mindepth 1
	assert_output ""
}

@test "make-results-download-dir.sh: a label names the directory, for the coverage download (#1775)" {
	DOWNLOAD_LABEL=coverage run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --regexp "^path=${RUNNER_TEMP}/coverage-download\.[A-Za-z0-9]{8}$"
	dir="$(sed -n 's/^path=//p' "$GITHUB_OUTPUT")"
	[[ -d "$dir" ]]
	[[ -z "$(find "$dir" -mindepth 1 -print -quit)" ]]
}

@test "make-results-download-dir.sh: the coverage directory is new, whatever the checkout and runner hold (#1775)" {
	local workspace="${BATS_TEST_TMPDIR}/workspace"
	mkdir -p "$workspace/coverage-test-summary/custom" "$RUNNER_TEMP/coverage-download"
	touch "$workspace/coverage-test-summary/custom/summary.json" "$RUNNER_TEMP/coverage-download/summary.json"
	cd "$workspace" || exit 1

	DOWNLOAD_LABEL=coverage run bash "$SCRIPT"
	assert_success
	local dir
	dir="$(sed -n 's/^path=//p' "$GITHUB_OUTPUT")"
	[[ -d "$dir" && "${dir%/*}" == "$RUNNER_TEMP" && "$dir" != "$workspace"* ]]
	run find "$dir" -mindepth 1
	assert_output ""
}

@test "make-results-download-dir.sh: a malformed label is refused and nothing is created (#1775)" {
	local label
	for label in "../x" "a b" "Coverage" "a/b" "-a" "a-"; do
		: >"$GITHUB_OUTPUT"
		DOWNLOAD_LABEL="$label" run bash "$SCRIPT"
		assert_failure 1
		assert_output --partial "DOWNLOAD_LABEL must be lower-case letters and hyphens"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
	run find "$RUNNER_TEMP" -mindepth 1
	assert_output ""
}
