#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run the script steps of .github/actions/pytest-results in order, as
# the runner does after the staging step (#1834)
#
# The step environment mirrors action.yml; tests/python/test_pytest_results_action.py
# pins action.yml to the same names and values, so the two cannot drift apart.
# A step that fails stops the sequence with its exit status, as in a
# composite action.
#
# Usage: INPUT_REPORT=pytest.json [INPUT_JUNIT=...] [INPUT_COVERAGE=...]
#        [INPUT_EXIT_CODE=...] [INPUT_MATRIX_KEY=... INPUT_MATRIX_VALUE=...]
#        GITHUB_OUTPUT=<file> pytest_results_action.sh SCRIPTS_DIR

set -euo pipefail

scripts="${1:?SCRIPTS_DIR is required}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
actions="${scripts}/ci/actions"

# Each step's outputs are kept apart, as the runner keeps them: the check
# step's exit-code output feeds the parse step, and only the parse step's
# outputs are the action's.
check_output="$(mktemp)"
parse_output="$(mktemp)"
trap 'rm -f -- "$check_output" "$parse_output"' EXIT
STEP=check GITHUB_OUTPUT="$check_output" REPORT="${INPUT_REPORT:-}" JUNIT="${INPUT_JUNIT:-}" \
	COVERAGE="${INPUT_COVERAGE:-}" EXIT_CODE="${INPUT_EXIT_CODE:-}" MATRIX_KEY="${INPUT_MATRIX_KEY:-}" \
	MATRIX_VALUE="${INPUT_MATRIX_VALUE:-}" bash "${actions}/pytest-results.sh"
exit_code="$(sed -n 's/^exit-code=//p' "$check_output" | tail -n 1)"

report="$(sed -n 's/^report=//p' "$check_output")"
junit="$(sed -n 's/^junit=//p' "$check_output")"
coverage="$(sed -n 's/^coverage=//p' "$check_output")"

STEP=parse GITHUB_OUTPUT="$parse_output" RESULTS_FILE="$report" \
	COVERAGE_FILE="$coverage" JUNIT_FILE="$junit" \
	EXIT_CODE="$exit_code" MATRIX_KEY="${INPUT_MATRIX_KEY:-}" \
	MATRIX_VALUE="${INPUT_MATRIX_VALUE:-}" RESULTS_RUNNER=pytest-results \
	bash "${actions}/run-pytest.sh"
cat "$parse_output" >>"$GITHUB_OUTPUT"
results_json="$(sed -n 's/^results-json=//p' "$parse_output" | tail -n 1)"

STEP=verify REPORT="$report" RESULTS_JSON="$results_json" bash "${actions}/pytest-results.sh"
