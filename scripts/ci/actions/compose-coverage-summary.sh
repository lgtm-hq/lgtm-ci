#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Decide whether a rich coverage comment may stand alone (#1787).
#
# A coverage table says nothing about the test job. When the producer did not
# succeed, or its test results are missing or carry no real counts, the
# comment must say so above the table, or a passing coverage report would
# read as a passing run. In that case this script writes the test summary
# (status, counts or the missing-results diagnostic) followed by the full
# coverage table, threshold verdicts included, to COMMENT_OUTPUT.
#
# Environment:
#   COVERAGE_BODY       The rich coverage comment (generate-coverage-comment)
#   TEST_SUMMARY_FILE   The test summary render-test-summary.sh wrote
#   JOB_RESULT          The producer's result (inputs.job-result)
#   RESULTS_STATE_FILE  The results state render-test-summary.sh wrote: ok,
#                       none (the caller has no counts by design), unavailable
#                       or error. Missing or empty reads as not ok
#   COMMENT_OUTPUT      Where to write the combined comment
#   GITHUB_OUTPUT       mode=coverage (post COVERAGE_BODY alone) or
#                       mode=combined (post COMMENT_OUTPUT)

set -euo pipefail

: "${COVERAGE_BODY:?COVERAGE_BODY is required}"
: "${TEST_SUMMARY_FILE:?TEST_SUMMARY_FILE is required}"
: "${COMMENT_OUTPUT:?COMMENT_OUTPUT is required}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

state=""
if [[ -n "${RESULTS_STATE_FILE:-}" && -f "$RESULTS_STATE_FILE" ]]; then
	state="$(<"$RESULTS_STATE_FILE")"
fi
# A caller that never has counts (none) keeps its table alone on success, as
# one whose counts are real (ok) does.
if [[ "${JOB_RESULT:-}" == "success" && "$state" =~ ^(ok|none)$ ]]; then
	printf 'mode=coverage\n' >>"$GITHUB_OUTPUT"
	exit 0
fi

if [[ ! -s "$TEST_SUMMARY_FILE" ]]; then
	echo "::error title=test summary missing::the producer's result is not success but" \
		"no test summary was rendered, so the coverage table cannot be posted alone" >&2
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
