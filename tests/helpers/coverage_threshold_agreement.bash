#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run the coverage gate and the coverage comment on one report and
#   one set of thresholds, to prove they reach the same decision (#1775)
#
# The gate (scripts/ci/actions/check-coverage-threshold.sh) and the comment
# (scripts/ci/actions/generate-coverage-comment.sh with
# ENFORCED_THRESHOLDS=true) get the inputs a publishing workflow hands both:
# the single line threshold, the four per-metric thresholds, the report and
# its format. The gate also gets the line percentage the workflow's parse step
# reads (extract_coverage_percent), which is all it reads when only the single
# line threshold is set.
#
# Usage: load "../../../helpers/coverage_threshold_agreement"
#        agreement_gate REPORT FORMAT LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
#        agreement_comment REPORT FORMAT LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
#        Each prints "true" or "false": the passed output, or "false" when the
#        script refused its input and wrote none.
#        AGREEMENT_REPORTS     "fixture format" rows, relative to tests/fixtures
#        AGREEMENT_THRESHOLDS  "LEGACY,LINES,BRANCHES,FUNCTIONS,STATEMENTS" rows

# shellcheck disable=SC2034 # read by the tests that load this file
AGREEMENT_REPORTS=(
	"vitest/coverage-summary-distinct-statements.json istanbul"
	"vitest/coverage-summary-0.json istanbul"
	"vitest/coverage-summary-empty-map.json istanbul"
	"coverage/coverage.json coverage-py"
	"coverage/lcov-full.info lcov"
	"coverage/lcov-line-only.info lcov"
	"coverage/sample_cobertura.xml cobertura"
	"coverage/istanbul-summary-malformed.json istanbul"
	"coverage/not-coverage.json auto"
)

# Every row configures a threshold: with none, no workflow runs the gate.
# shellcheck disable=SC2034 # read by the tests that load this file
AGREEMENT_THRESHOLDS=(
	"80,,,,"
	"50,,,,"
	"80,0,,,"
	"0,0,,,"
	"0,85.5,,,"
	"0,85.51,,,"
	"80,,70,,"
	"0,,75,,"
	"0,,,0,"
	"0,,,,0"
	"0,,,,82.27"
	"0,,,,82.28"
	"0,85,70,90,82"
	"80,60,30,60,50"
)

# The passed line of a GITHUB_OUTPUT file, or false when there is none.
# Usage: _agreement_passed OUTPUT_FILE
_agreement_passed() {
	local passed
	passed="$(sed -n 's/^passed=//p' "$1" | tail -n 1)"
	printf '%s\n' "${passed:-false}"
}

# Usage: agreement_gate REPORT FORMAT LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
agreement_gate() {
	local report="$1" format="$2" outputs percent
	outputs="$(mktemp "${BATS_TEST_TMPDIR}/gate-output.XXXXXX")"
	# The line percentage as a workflow's parse step reads it.
	percent="$(
		# shellcheck source=scripts/ci/lib/testing/coverage/extract.sh
		source "${PROJECT_ROOT}/scripts/ci/lib/testing/coverage/extract.sh"
		extract_coverage_percent "$report" "$format" 2>/dev/null || true
	)"
	env GITHUB_OUTPUT="$outputs" COVERAGE="$percent" THRESHOLD="$3" THRESHOLD_LINES="$4" \
		THRESHOLD_BRANCHES="$5" THRESHOLD_FUNCTIONS="$6" THRESHOLD_STATEMENTS="$7" \
		COVERAGE_FILE="$report" COVERAGE_FORMAT="$format" FAIL_ON_ERROR=false \
		bash "${PROJECT_ROOT}/scripts/ci/actions/check-coverage-threshold.sh" >/dev/null 2>&1 || true
	_agreement_passed "$outputs"
}

# Usage: agreement_comment REPORT FORMAT LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
agreement_comment() {
	local report="$1" format="$2" outputs
	outputs="$(mktemp "${BATS_TEST_TMPDIR}/comment-output.XXXXXX")"
	env GITHUB_OUTPUT="$outputs" ENFORCED_THRESHOLDS=true THRESHOLD="$3" THRESHOLD_LINES="$4" \
		THRESHOLD_BRANCHES="$5" THRESHOLD_FUNCTIONS="$6" THRESHOLD_STATEMENTS="$7" \
		COVERAGE_FILE="$report" FORMAT="$format" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/generate-coverage-comment.sh" >/dev/null 2>&1 || true
	_agreement_passed "$outputs"
}
