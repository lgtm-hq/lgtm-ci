#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/bootstrap/python-results-gate.sh (#1982)
#
# The script is the source of the generated "Fail if validation or
# collection did not succeed" step, the only step of reusable-test-python.yml's
# shell-only aggregate-gate job, which carries the required check name
# `Aggregate Python Results`.
# tests/python/test_reusable_test_python_package_manager.py runs the rendered
# step and pins that job's permissions, needs and condition.

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/bootstrap/python-results-gate.sh"

# Run the script with VALIDATE_RESULT and COLLECT_RESULT.
_gate() {
	run env VALIDATE_RESULT="$1" COLLECT_RESULT="$2" bash "$SCRIPT"
}

@test "python-results-gate.sh: passes only when both jobs succeeded" {
	_gate success success
	assert_success
	assert_output "Python input validation and result collection succeeded."
}

@test "python-results-gate.sh: a validation result other than success fails, naming it" {
	local result
	for result in failure cancelled skipped ""; do
		_gate "$result" skipped
		assert_failure 1
		assert_output "::error::Python input validation concluded '${result}'; failing the check."
	done
}

@test "python-results-gate.sh: a collection result other than success fails, naming it" {
	local result
	for result in failure cancelled skipped ""; do
		_gate success "$result"
		assert_failure 1
		assert_output "::error::Python result collection concluded '${result}'; failing the check."
	done
}

@test "python-results-gate.sh: unset results fail closed" {
	run env -u VALIDATE_RESULT -u COLLECT_RESULT bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "Python input validation concluded ''"
}
