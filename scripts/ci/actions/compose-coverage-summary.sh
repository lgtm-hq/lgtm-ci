#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Decide whether a rich coverage comment may stand alone (#1787).
#
# A coverage table says nothing about the tests. It is posted alone only when
# the producer succeeded and its counts are real (state ok) with tests run and
# none failed (verdict passed). Anything else, a failed or cancelled producer,
# missing results, no counts, or failed tests behind a green job, must show
# above the table, or a passing coverage report would read as a passing run.
# This script then writes the test summary (status, counts or the diagnostic)
# followed by the full coverage table, threshold verdicts included, to
# COMMENT_OUTPUT.
#
# Environment:
#   COVERAGE_BODY       The rich coverage comment (generate-coverage-comment)
#   TEST_SUMMARY_FILE   The test summary render-test-summary.sh wrote
#   JOB_RESULT          The producer's result (inputs.job-result)
#   RESULTS_STATE_FILE  A state= line from render-test-summary.sh (ok, none,
#                       unavailable or error) and a verdict= line (passed,
#                       failed or none) that generate-test-summary.sh appends
#                       from the counts it rendered. A missing file or line
#                       reads as neither ok nor passed
#   COMMENT_OUTPUT      Where to write the combined comment
#   GITHUB_OUTPUT       mode=coverage (post COVERAGE_BODY alone) or
#                       mode=combined (post COMMENT_OUTPUT)

set -euo pipefail

: "${COVERAGE_BODY:?COVERAGE_BODY is required}"
: "${TEST_SUMMARY_FILE:?TEST_SUMMARY_FILE is required}"
: "${COMMENT_OUTPUT:?COMMENT_OUTPUT is required}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

state=""
verdict=""
if [[ -n "${RESULTS_STATE_FILE:-}" && -f "$RESULTS_STATE_FILE" ]]; then
	while IFS='=' read -r key value; do
		case "$key" in
		state) state="$value" ;;
		verdict) verdict="$value" ;;
		esac
	done <"$RESULTS_STATE_FILE"
fi
if [[ "${JOB_RESULT:-}" == "success" && "$state" == "ok" && "$verdict" == "passed" ]]; then
	printf 'mode=coverage\n' >>"$GITHUB_OUTPUT"
	exit 0
fi

if [[ ! -s "$TEST_SUMMARY_FILE" ]]; then
	echo "::error title=test summary missing::the tests did not verifiably pass but no test" \
		"summary was rendered, so the coverage table cannot be posted alone" >&2
	exit 1
fi

combined="$(mktemp)"
trap 'rm -f "$combined"' EXIT
{
	cat "$TEST_SUMMARY_FILE"
	printf '\n---\n\n'
	# The table's own status is the coverage verdict, not the run's.
	printf '%s\n' "$COVERAGE_BODY" | awk '
		!done && /^### 📊 Status:/ { sub(/^### 📊 Status:/, "### 📊 Coverage status:"); done = 1 }
		{ print }
	'
} >"$combined"
mv "$combined" "$COMMENT_OUTPUT"
trap - EXIT
printf 'mode=combined\n' >>"$GITHUB_OUTPUT"
