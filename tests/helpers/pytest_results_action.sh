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

STEP=check REPORT="${INPUT_REPORT:-}" JUNIT="${INPUT_JUNIT:-}" COVERAGE="${INPUT_COVERAGE:-}" \
	EXIT_CODE="${INPUT_EXIT_CODE:-}" MATRIX_KEY="${INPUT_MATRIX_KEY:-}" \
	MATRIX_VALUE="${INPUT_MATRIX_VALUE:-}" bash "${actions}/pytest-results.sh"

# The parse step's outputs, kept apart so the verify step reads only its own.
parse_output="$(mktemp)"
trap 'rm -f -- "$parse_output"' EXIT
STEP=parse GITHUB_OUTPUT="$parse_output" RESULTS_FILE="${INPUT_REPORT:-}" \
	COVERAGE_FILE="${INPUT_COVERAGE:-}" JUNIT_FILE="${INPUT_JUNIT:-}" \
	EXIT_CODE="${INPUT_EXIT_CODE:-}" MATRIX_KEY="${INPUT_MATRIX_KEY:-}" \
	MATRIX_VALUE="${INPUT_MATRIX_VALUE:-}" RESULTS_RUNNER=pytest-results \
	bash "${actions}/run-pytest.sh"
cat "$parse_output" >>"$GITHUB_OUTPUT"
results_json="$(sed -n 's/^results-json=//p' "$parse_output" | tail -n 1)"

STEP=verify REPORT="${INPUT_REPORT:-}" RESULTS_JSON="$results_json" bash "${actions}/pytest-results.sh"
