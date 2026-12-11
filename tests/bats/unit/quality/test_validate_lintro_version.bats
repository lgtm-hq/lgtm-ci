#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/quality/validate-lintro-version.sh

load "../../../helpers/common"
load "../../../helpers/mocks"

setup() {
	setup_temp_dir
	export SCRIPT="${PROJECT_ROOT}/scripts/ci/quality/validate-lintro-version.sh"
	export LINTRO_IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:test"
	export PYPROJECT="${BATS_TEST_TMPDIR}/pyproject.toml"
	mock_command docker "lintro, version 1.2.3"
}

teardown() {
	teardown_temp_dir
}

@test "validate-lintro-version.sh passes when the pin matches the image" {
	printf '%s\n' '[project]' 'dev = ["lintro==1.2.3"]' >"$PYPROJECT"

	run bash "$SCRIPT"

	assert_success
	assert_output --partial "Lintro versions are in sync: 1.2.3"
}

@test "validate-lintro-version.sh mismatch names the file and line it compared" {
	printf '%s\n' '[project]' '' 'dev = ["lintro==1.0.0"]' >"$PYPROJECT"

	run bash "$SCRIPT"

	assert_failure
	assert_output --partial "Version mismatch! pyproject.toml (1.0.0) != Docker image (1.2.3)"
	assert_output --partial "Compared: first lintro==X.Y.Z in ${PYPROJECT}, line 3 (lintro==1.0.0)"
	assert_output --partial "Update ${PYPROJECT} line 3 to: lintro==1.2.3"
}

@test "validate-lintro-version.sh compares the first match even inside a comment" {
	printf '%s\n' '# Keep in sync: lintro==1.0.0' 'dev = ["lintro==1.2.3"]' >"$PYPROJECT"

	run bash "$SCRIPT"

	assert_failure
	assert_output --partial "line 1 (lintro==1.0.0)"
}

@test "validate-lintro-version.sh fails when no exact pin exists" {
	printf '%s\n' 'dev = ["lintro>=1.2.3"]' >"$PYPROJECT"

	run bash "$SCRIPT"

	assert_failure
	assert_output --partial "Could not find pinned lintro version (lintro==X.Y.Z) in ${PYPROJECT}"
}
