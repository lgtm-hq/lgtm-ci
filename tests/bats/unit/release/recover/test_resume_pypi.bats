#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: PyPI file resume: detection wiring, file selection, record (#1938)

load "../../../../helpers/common"
load "../../../../helpers/mocks"

DETECT="${PROJECT_ROOT}/scripts/ci/release/recover/detect-channels.sh"
RECORD="${PROJECT_ROOT}/scripts/ci/release/recover/record-recovery.sh"
DIST="${PROJECT_ROOT}/scripts/ci/actions/python-dist.sh"

setup() {
	setup_temp_dir
	save_path
	export PROJECT_ROOT
	export GITHUB_REPOSITORY=lgtm-hq/lgtm-ci
	export TAG=v1.2.3
	export CHANNELS='["pypi"]'
	export PYPI_PACKAGE=pkg
	export RELEASE_MANIFEST="${BATS_TEST_TMPDIR}/SHA256SUMS"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/out"
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	: >"$GITHUB_OUTPUT"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# The comparison itself is covered in test_release_recover_pypi_files.py; this
# mocks its three-line answer.
mock_verdict() {
	mock_command_multi "python3" "*pypi_files.py*) printf '%s\n' '$1' '$2' '$3';;"
}

@test "detect-channels: missing PyPI files are resumable and listed" {
	mock_verdict MISSING "resumable: 1/2 files published" '["pkg-1.2.3-py3-none-any.whl"]'

	run bash "$DETECT"
	assert_success
	run grep -xF 'missing=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF 'unresumable=[]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF 'pypi_missing_files=["pkg-1.2.3-py3-none-any.whl"]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: a PyPI digest mismatch refuses the run" {
	mock_verdict MISMATCH "published files differ. Tier three" '[]'

	run bash "$DETECT"
	assert_failure
	assert_output --partial "tier three"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: a comparison that fails uploads nothing" {
	mock_command_multi "python3" '*) exit 1;;'

	run bash "$DETECT"
	assert_success
	assert_output --partial "the PyPI comparison failed"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
	run grep -xF 'pypi_missing_files=[]' "$GITHUB_OUTPUT"
	assert_success
}

@test "detect-channels: without a manifest an absent project is not resumable" {
	export RELEASE_MANIFEST=""
	export PYPI_PACKAGE="pkg pkg-data"
	mock_command_multi "curl" '
		*pypi/pkg/1.2.3*) printf "200";;
		*pypi/pkg-data/1.2.3*) printf "404";;
	'

	run bash "$DETECT"
	assert_success
	assert_output --partial "ABSENT | pkg-data not visible on PyPI"
	run grep -xF 'unresumable=["pypi"]' "$GITHUB_OUTPUT"
	assert_success
}

@test "record-recovery: PyPI files still missing keep the issue open" {
	export WORKFLOW_KEY=release-publish RESOLVE_RESULT=success
	export MISSING_SET='["pypi"]'
	local body="${BATS_TEST_TMPDIR}/body"
	mock_command_multi "gh" "
		*issue*list*) echo 77;;
		*issue*comment*) cp \"\${!#}\" '$body';;
		*issue*close*) exit 99;;
	"

	run bash "$RECORD"
	assert_success
	run grep -F "pypi still missing (resume result: not uploaded by the caller's resume-pypi job)" "$body"
	assert_success
}

select_env() {
	export STEP=select-dist
	export WORKING_DIRECTORY="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORKING_DIRECTORY/dist"
	touch "$WORKING_DIRECTORY/dist/pkg-1.2.3.tar.gz" \
		"$WORKING_DIRECTORY/dist/pkg-1.2.3-py3-none-any.whl"
}

@test "select-dist: keeps only the listed files" {
	select_env
	export ONLY_FILES='["pkg-1.2.3-py3-none-any.whl"]'

	run bash "$DIST"
	assert_success
	run ls "$WORKING_DIRECTORY/dist"
	assert_output "pkg-1.2.3-py3-none-any.whl"
}

@test "select-dist: an empty, unsafe or unknown list removes nothing" {
	select_env
	local list
	for list in '' '[]' 'x' '["../pkg-1.2.3.tar.gz"]' '["other-1.2.3.tar.gz"]'; do
		ONLY_FILES="$list" run bash "$DIST"
		assert_failure
	done
	run ls "$WORKING_DIRECTORY/dist"
	assert_line "pkg-1.2.3.tar.gz"
	assert_line "pkg-1.2.3-py3-none-any.whl"
}
