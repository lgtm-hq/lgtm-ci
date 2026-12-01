#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Check if coverage meets a minimum threshold, per metric
#
# Environment variables:
#   COVERAGE - Current line coverage percentage (0 to 100)
#   THRESHOLD - Minimum line coverage percentage required (0 to 100; 0 skips)
#   FAIL_ON_ERROR - Whether to fail if below threshold (default: true)
#   THRESHOLD_BRANCHES, THRESHOLD_FUNCTIONS, THRESHOLD_STATEMENTS - Optional
#     minimum branch, function and statement coverage (0 to 100; empty or 0:
#     none) (#1775)
#   COVERAGE_FILE, COVERAGE_FORMAT - The coverage report and its format
#     (istanbul, coverage-py, lcov, cobertura or auto), required with a
#     branch, function or statement threshold. Every metric, lines included,
#     is then read from the report by the reader the coverage comment uses
#     (lib/testing/coverage/metrics.sh), and COVERAGE is not used. A metric
#     with a threshold that the report does not measure is not met.

set -euo pipefail

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/testing/coverage/metrics.sh
source "$SCRIPT_DIR/../lib/testing/coverage/metrics.sh"

: "${COVERAGE:=0}"
: "${THRESHOLD:=0}"
: "${FAIL_ON_ERROR:=true}"
: "${COVERAGE_FILE:=}"
: "${COVERAGE_FORMAT:=auto}"

# Per-metric thresholds (#1775): empty or 0 is none, anything but a
# percentage is refused by name.
coverage_threshold_read BRANCHES_THRESHOLD branches "${THRESHOLD_BRANCHES:-}" || exit 1
coverage_threshold_read FUNCTIONS_THRESHOLD functions "${THRESHOLD_FUNCTIONS:-}" || exit 1
coverage_threshold_read STATEMENTS_THRESHOLD statements "${THRESHOLD_STATEMENTS:-}" || exit 1

# Fail (or only report, with FAIL_ON_ERROR=false) a coverage check that is not met.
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

# -----------------------------------------------------------------------------
# Per-metric check: every metric read from the coverage report (#1775)
# -----------------------------------------------------------------------------
if [[ -n "$BRANCHES_THRESHOLD$FUNCTIONS_THRESHOLD$STATEMENTS_THRESHOLD" ]]; then
	coverage_threshold_read LINES_THRESHOLD lines "$THRESHOLD" || exit 1
	if [[ -z "$COVERAGE_FILE" ]]; then
		log_error "A branch, function or statement threshold needs coverage-file: the report the metrics are read from"
		exit 1
	fi
	if [[ ! -f "$COVERAGE_FILE" ]]; then
		log_error "Coverage file not found: the coverage check cannot read any metric"
		exit 1
	fi
	coverage_metrics_read "$COVERAGE_FILE" "$COVERAGE_FORMAT" || exit 1
	met=()
	missed=()
	for metric in lines branches functions statements; do
		value_var="COVERAGE_METRIC_${metric^^}"
		threshold_var="${metric^^}_THRESHOLD"
		value="${!value_var}"
		threshold="${!threshold_var}"
		# An unreadable value is never a pass, with a threshold or without
		# one (#1692): the comment calls the whole report unreadable too.
		if [[ " ${COVERAGE_METRICS_UNREADABLE[*]} " == *" ${metric} "* ]] ||
			{ [[ "$value" != "$COVERAGE_NOT_MEASURED" ]] && ! coverage_is_percentage "$value"; }; then
			log_error "The coverage report's ${metric} value is not a number from 0 to 100"
			exit 1
		fi
		case "$(coverage_metric_verdict "$value" "$threshold")" in
		met) met+=("${metric} ${value}% >= ${threshold}%") ;;
		below) missed+=("${metric} ${value}% < ${threshold}%") ;;
		unavailable) missed+=("${metric} not measured by the report (threshold ${threshold}%)") ;;
		esac
	done
	if ((${#missed[@]} > 0)); then
		joined="$(printf '%s; ' "${missed[@]}")"
		not_met "Coverage is below its thresholds: ${joined%; }"
	fi
	joined="$(printf '%s; ' "${met[@]}")"
	set_github_output "passed" "true"
	set_github_output "message" "Coverage meets its thresholds: ${joined%; }"
	log_success "Coverage meets its thresholds: ${joined%; }"
	exit 0
fi

# -----------------------------------------------------------------------------
# Line check: COVERAGE against THRESHOLD, as before #1775
# -----------------------------------------------------------------------------
# Validate numeric inputs
if ! coverage_is_percentage "$COVERAGE"; then
	log_error "Invalid COVERAGE value: $COVERAGE (must be a number from 0 to 100)"
	exit 1
fi
if ! coverage_is_percentage "$THRESHOLD"; then
	log_error "Invalid THRESHOLD value: $THRESHOLD (must be a number from 0 to 100)"
	exit 1
fi

# Skip check if threshold is 0 (already validated as numeric above)
if awk -v t="$THRESHOLD" 'BEGIN { exit (t > 0 ? 1 : 0) }'; then
	set_github_output "passed" "true"
	set_github_output "message" "Coverage check skipped (threshold is 0)"
	log_info "Coverage check skipped (threshold is 0)"
	exit 0
fi

# Compare coverage to threshold
if awk -v c="$COVERAGE" -v t="$THRESHOLD" 'BEGIN { exit (c >= t ? 0 : 1) }'; then
	set_github_output "passed" "true"
	set_github_output "message" "Coverage ${COVERAGE}% meets threshold ${THRESHOLD}%"
	log_success "Coverage ${COVERAGE}% meets threshold ${THRESHOLD}%"
else
	not_met "Coverage ${COVERAGE}% is below threshold ${THRESHOLD}%"
fi
