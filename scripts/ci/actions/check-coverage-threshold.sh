#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Check if coverage meets its minimum thresholds, per metric
#
# Environment variables:
#   COVERAGE - Current line coverage percentage (0 to 100). Empty or unset
#     reads as 0 for the single line threshold, as it always has; with a
#     per-metric threshold and no report it is no measurement at all, so a
#     line threshold is not met, even at 0
#   THRESHOLD - The single line threshold callers have always had (0 to 100;
#     0 skips the check; blanks around it are ignored, as for every threshold)
#   THRESHOLD_LINES, THRESHOLD_BRANCHES, THRESHOLD_FUNCTIONS,
#   THRESHOLD_STATEMENTS - Optional per-metric thresholds (#1775): empty is
#     not configured; a number from 0 to 100 is enforced, 0 included (every
#     measured value meets it). THRESHOLD_LINES, when set, is the line
#     threshold whatever THRESHOLD says. Anything else fails the step.
#   COVERAGE_FILE, COVERAGE_FORMAT - The coverage report and its format
#     (istanbul, coverage-py, cobertura, lcov, json or auto). With a per-metric
#     threshold and a report, every metric, lines included, is read from the
#     report by the reader the coverage comment uses
#     (lib/testing/coverage/metrics.sh) and COVERAGE is not used. Without a
#     report only the line percentage in COVERAGE is known.
#   FAIL_ON_ERROR - Whether to fail if a threshold is not met (default: true)
#
# One decision (lib/testing/coverage/threshold.sh), shared with the coverage
# comment. A threshold on a metric the evidence does not measure is
# unavailable and not met, never passed. A value that is not a number from 0
# to 100 fails the step whatever FAIL_ON_ERROR says.

set -euo pipefail

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing/coverage/metrics.sh
source "$SCRIPT_DIR/../lib/testing/coverage/metrics.sh"

# Whether a line percentage was given at all, before the single threshold's
# default of 0 hides the difference (#1775).
COVERAGE_GIVEN="$(coverage_threshold_trim "${COVERAGE-}")"
: "${COVERAGE:=0}"
# One whitespace rule for every threshold: the resolver trims them all, so
# the single line threshold is trimmed before its own check too.
THRESHOLD="$(coverage_threshold_trim "${THRESHOLD-}")"
: "${THRESHOLD:=0}"
: "${FAIL_ON_ERROR:=true}"
: "${COVERAGE_FILE:=}"
: "${COVERAGE_FORMAT:=auto}"
: "${THRESHOLD_LINES:=}"
: "${THRESHOLD_BRANCHES:=}"
: "${THRESHOLD_FUNCTIONS:=}"
: "${THRESHOLD_STATEMENTS:=}"

# The single line threshold is refused with the message it has always had.
if ! coverage_is_percentage "$THRESHOLD"; then
	log_error "Invalid THRESHOLD value: $THRESHOLD (must be a number from 0 to 100)"
	exit 1
fi
coverage_thresholds_resolve "$THRESHOLD" "$THRESHOLD_LINES" "$THRESHOLD_BRANCHES" \
	"$THRESHOLD_FUNCTIONS" "$THRESHOLD_STATEMENTS" || exit 1

# Per-metric mode: a per-metric threshold input is not empty. That is the
# test the workflows' own conditions apply (inputs.<name> != ''), blanks
# included, so the gate and the report a workflow stages for the comment
# never choose differently. The line check on COVERAGE alone, with its
# messages, is what callers had before #1775.
PER_METRIC="false"
if [[ -n "${THRESHOLD_LINES}${THRESHOLD_BRANCHES}${THRESHOLD_FUNCTIONS}${THRESHOLD_STATEMENTS}" ]]; then
	PER_METRIC="true"
fi

# Evidence: the report when per-metric thresholds come with one, else the
# line percentage alone. Without a report, a per-metric check takes a line
# percentage only when one was given: a missing one is not a measured 0.
EVIDENCE="percent"
LINES_VALUE="$COVERAGE"
BRANCHES_VALUE="$COVERAGE_NOT_MEASURED"
FUNCTIONS_VALUE="$COVERAGE_NOT_MEASURED"
STATEMENTS_VALUE="$COVERAGE_NOT_MEASURED"
if [[ "$PER_METRIC" == "true" && -n "$COVERAGE_FILE" ]]; then
	case "$COVERAGE_FORMAT" in
	auto | json | istanbul | coverage-py | cobertura | lcov) ;;
	*)
		log_error "Invalid COVERAGE_FORMAT (must be istanbul, coverage-py, cobertura, lcov, json or auto)"
		exit 1
		;;
	esac
	EVIDENCE="report"
	coverage_metrics_read "$COVERAGE_FILE" "$COVERAGE_FORMAT"
	LINES_VALUE="$COVERAGE_METRIC_LINES"
	BRANCHES_VALUE="$COVERAGE_METRIC_BRANCHES"
	FUNCTIONS_VALUE="$COVERAGE_METRIC_FUNCTIONS"
	STATEMENTS_VALUE="$COVERAGE_METRIC_STATEMENTS"
	if [[ ! -f "$COVERAGE_FILE" ]]; then
		log_warn "Coverage report not found: no metric is measured"
	fi
elif [[ "$PER_METRIC" == "true" && -z "$COVERAGE_GIVEN" ]]; then
	LINES_VALUE="$COVERAGE_NOT_MEASURED"
elif ! coverage_is_percentage "$COVERAGE"; then
	log_error "Invalid COVERAGE value: $COVERAGE (must be a number from 0 to 100)"
	exit 1
fi

coverage_threshold_decision "$LINES_VALUE" "$BRANCHES_VALUE" "$FUNCTIONS_VALUE" "$STATEMENTS_VALUE"

# One "metric value% >= threshold%" phrase per metric with the given verdict.
# Usage: describe VERDICT
describe() {
	local metric value threshold verdict phrases=()
	for metric in $COVERAGE_THRESHOLD_METRICS; do
		verdict="COVERAGE_VERDICT_${metric^^}"
		[[ "${!verdict}" == "$1" ]] || continue
		value="${metric^^}_VALUE"
		threshold="COVERAGE_ENFORCED_${metric^^}"
		case "$1" in
		met) phrases+=("${metric} ${!value}% >= ${!threshold}%") ;;
		below) phrases+=("${metric} ${!value}% < ${!threshold}%") ;;
		unavailable) phrases+=("${metric} not measured (threshold ${!threshold}%)") ;;
		unreadable) phrases+=("${metric}") ;;
		esac
	done
	((${#phrases[@]} == 0)) && return 0
	local joined
	joined="$(printf '%s; ' "${phrases[@]}")"
	printf '%s' "${joined%; }"
}

# Report a check that is not met and fail, or only report with
# FAIL_ON_ERROR=false.
# Usage: not_met MESSAGE
not_met() {
	set_github_output "passed" "false"
	set_github_output "message" "$1"
	log_error "$1"
	if [[ "$FAIL_ON_ERROR" == "true" ]]; then
		exit 1
	fi
	exit 0
}

case "$COVERAGE_DECISION" in
unreadable)
	# Malformed evidence is an error, not a missed threshold (#1692).
	MESSAGE="Unreadable coverage values (not numbers from 0 to 100): $(describe unreadable)"
	set_github_output "passed" "false"
	set_github_output "message" "$MESSAGE"
	log_error "$MESSAGE"
	exit 1
	;;
none)
	MESSAGE="Coverage check skipped (threshold is 0)"
	[[ "$PER_METRIC" == "false" ]] || MESSAGE="Coverage check skipped (no threshold is configured)"
	set_github_output "passed" "true"
	set_github_output "message" "$MESSAGE"
	log_info "$MESSAGE"
	;;
passed)
	MESSAGE="Coverage ${COVERAGE}% meets threshold ${COVERAGE_ENFORCED_LINES}%"
	[[ "$PER_METRIC" == "false" ]] || MESSAGE="Coverage meets its thresholds: $(describe met)"
	set_github_output "passed" "true"
	set_github_output "message" "$MESSAGE"
	log_success "$MESSAGE"
	;;
*)
	if [[ "$PER_METRIC" == "false" ]]; then
		not_met "Coverage ${COVERAGE}% is below threshold ${COVERAGE_ENFORCED_LINES}%"
	fi
	MISSED="$(describe below)"
	UNAVAILABLE="$(describe unavailable)"
	if [[ -n "$UNAVAILABLE" && "$EVIDENCE" == "percent" ]]; then
		UNAVAILABLE+=": no evidence was given (coverage-file, or coverage-percent for lines)"
	fi
	not_met "Coverage does not meet its thresholds: ${MISSED}${MISSED:+${UNAVAILABLE:+; }}${UNAVAILABLE}"
	;;
esac
