#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/run-tests.sh: which runner it takes, and
#          the exit code it hands on.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/run-tests.sh"

setup() {
	setup_temp_dir
	setup_github_env
	save_path
	export WORKING_DIRECTORY="${BATS_TEST_TMPDIR}/project"
	mkdir -p "$WORKING_DIRECTORY"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

@test "run-tests detect: names the runner of the project, or unknown" {
	run env STEP=detect bash "$SCRIPT"
	assert_success
	assert_github_output "runner" "unknown"

	: >"$GITHUB_OUTPUT"
	printf '[tool.pytest.ini_options]\n' >"${WORKING_DIRECTORY}/pyproject.toml"
	run env STEP=detect bash "$SCRIPT"
	assert_success
	assert_github_output "runner" "pytest"
}

@test "run-tests run: the exit code of the runner is that of the step" {
	mock_command "uv" "" 3
	run env STEP=run RUNNER=pytest bash "$SCRIPT"
	assert_failure 3
	assert_github_output "runner" "pytest"
	assert_github_output "exit-code" "3"
}

@test "run-tests run: without a runner it fails and says so" {
	run env STEP=run RUNNER=auto bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "Could not auto-detect test runner"

	run env STEP=run RUNNER=other bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "Unknown or unsupported runner: other"
}

@test "run-tests validate: rejects an unknown Python package manager" {
	run env STEP=validate PYTHON_PACKAGE_MANAGER=other bash "$SCRIPT"
	assert_failure 2
}
