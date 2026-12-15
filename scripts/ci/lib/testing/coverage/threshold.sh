#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Coverage threshold checking utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/threshold.sh"
#   check_coverage_threshold 85.5 80
#   coverage_thresholds_resolve LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
#   coverage_threshold_decision LINES BRANCHES FUNCTIONS STATEMENTS
#
# One enforcement decision (#1775). The coverage gate
# (actions/check-coverage-threshold.sh) and the coverage comment
# (actions/generate-coverage-comment.sh with ENFORCED_THRESHOLDS=true) both
# resolve their thresholds with coverage_thresholds_resolve and judge the
# metrics with coverage_threshold_decision, so the comment states the
# thresholds the gate enforced and the verdict the gate reached.
#
# Threshold inputs and their precedence:
#   - LEGACY is the single line threshold callers have always had
#     (threshold, coverage-threshold): 0 or empty disables it.
#   - LINES, BRANCHES, FUNCTIONS and STATEMENTS are the per-metric thresholds:
#     empty is not configured, and 0 is a configured threshold of 0%, which
#     every measured value meets.
#   - LINES, when configured, is the line threshold whatever LEGACY says.
#   - Anything that is not a number from 0 to 100 is refused.
#   - Blanks around any of the five are ignored, and a resolved threshold is
#     plain decimal: zeros before its whole part are dropped (085 is 85), so
#     no consumer's shell arithmetic reads it as octal.
#
# A metric value is a percentage, COVERAGE_NOT_MEASURED (the report does not
# measure it) or anything else (unreadable). A configured threshold on a
# metric that is not measured is unavailable: never met.

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_COVERAGE_THRESHOLD_LOADED:-}" ]] && return 0
readonly _LGTM_CI_TESTING_COVERAGE_THRESHOLD_LOADED=1

# Check if coverage meets a threshold
# Usage: check_coverage_threshold 85.5 80
# Returns: 0 if coverage >= threshold, 1 otherwise, 2 for invalid input
check_coverage_threshold() {
	local coverage="${1:-0}"
	local threshold="${2:-0}"

	# Validate numeric inputs (non-negative only for coverage/threshold)
	if ! [[ "$coverage" =~ ^[0-9]*\.?[0-9]+$ ]]; then
		echo "Error: coverage value '$coverage' is not a valid non-negative number" >&2
		return 2
	fi
	if ! [[ "$threshold" =~ ^[0-9]*\.?[0-9]+$ ]]; then
		echo "Error: threshold value '$threshold' is not a valid non-negative number" >&2
		return 2
	fi

	# Use awk for floating point comparison
	awk -v cov="$coverage" -v thresh="$threshold" 'BEGIN { exit (cov >= thresh ? 0 : 1) }'
}

# Get coverage delta between two values
# Usage: get_coverage_delta 85.5 80.0
# Output: +5.5 or -5.5 (no trailing newline for inline usage)
get_coverage_delta() {
	local current="${1:-0}"
	local previous="${2:-0}"

	# Validate numeric inputs
	if ! [[ "$current" =~ ^-?[0-9]*\.?[0-9]+$ ]]; then
		echo "Error: current value '$current' is not a valid number" >&2
		return 2
	fi
	if ! [[ "$previous" =~ ^-?[0-9]*\.?[0-9]+$ ]]; then
		echo "Error: previous value '$previous' is not a valid number" >&2
		return 2
	fi

	awk -v cur="$current" -v prev="$previous" 'BEGIN {
		delta = cur - prev
		if (delta >= 0) {
			printf "+%.2f", delta
		} else {
			printf "%.2f", delta
		}
	}'
}

# The metrics a threshold can be set for, in the order every consumer lists
# them.
readonly COVERAGE_THRESHOLD_METRICS="lines branches functions statements"

# Tell whether VALUE is a percentage: a plain number from 0 to 100 (#1692). A
# threshold of 100.5 can never be met, and coverage of 150 is no reading.
# Usage: coverage_is_percentage VALUE
coverage_is_percentage() {
	[[ "${1-}" =~ ^[0-9]+(\.[0-9]+)?$ ]] && awk -v p="$1" 'BEGIN { exit (p <= 100 ? 0 : 1) }'
}

# Print VALUE without the blanks around it.
# Usage: coverage_threshold_trim VALUE
coverage_threshold_trim() {
	local value="${1-}"
	value="${value#"${value%%[![:space:]]*}"}"
	printf '%s' "${value%"${value##*[![:space:]]}"}"
}

# Read one threshold into VAR: empty (after trimming blanks) is not
# configured and leaves VAR empty; a percentage is kept as written, 0
# included, less the zeros before its whole part (085 becomes 85 and 007.50
# becomes 7.50), which Bash arithmetic would read as octal. Anything else is
# refused with an ::error naming the threshold, never the value, which may
# carry a workflow command.
# Usage: coverage_threshold_read VAR NAME VALUE
# Returns: 0; 1 when VALUE is neither empty nor a percentage.
coverage_threshold_read() {
	local _ctr_var="$1" _ctr_name="$2" _ctr_value
	_ctr_value="$(coverage_threshold_trim "${3-}")"
	if [[ -n "$_ctr_value" ]] && ! coverage_is_percentage "$_ctr_value"; then
		echo "::error::The ${_ctr_name} coverage threshold is not a number from 0 to 100"
		return 1
	fi
	if [[ "$_ctr_value" =~ ^0+([0-9].*)$ ]]; then
		_ctr_value="${BASH_REMATCH[1]}"
	fi
	printf -v "$_ctr_var" '%s' "$_ctr_value"
}

# Resolve the thresholds a run enforces from the legacy line threshold and the
# per-metric ones (precedence: this file's header).
# Usage: coverage_thresholds_resolve LEGACY LINES BRANCHES FUNCTIONS STATEMENTS
# Sets: COVERAGE_ENFORCED_LINES, COVERAGE_ENFORCED_BRANCHES,
#       COVERAGE_ENFORCED_FUNCTIONS, COVERAGE_ENFORCED_STATEMENTS: each a
#       percentage, or empty when the metric has no threshold.
# Returns: 0; 1 when a threshold is not a number from 0 to 100.
coverage_thresholds_resolve() {
	local legacy
	COVERAGE_ENFORCED_LINES=""
	COVERAGE_ENFORCED_BRANCHES=""
	COVERAGE_ENFORCED_FUNCTIONS=""
	COVERAGE_ENFORCED_STATEMENTS=""
	coverage_threshold_read legacy "single line (threshold)" "${1-}" || return 1
	coverage_threshold_read COVERAGE_ENFORCED_LINES lines "${2-}" || return 1
	coverage_threshold_read COVERAGE_ENFORCED_BRANCHES branches "${3-}" || return 1
	coverage_threshold_read COVERAGE_ENFORCED_FUNCTIONS functions "${4-}" || return 1
	coverage_threshold_read COVERAGE_ENFORCED_STATEMENTS statements "${5-}" || return 1
	# The legacy threshold has always been skipped at 0; it stands in for the
	# line threshold only when no per-metric line threshold is configured.
	if [[ -z "$COVERAGE_ENFORCED_LINES" && -n "$legacy" ]] &&
		awk -v t="$legacy" 'BEGIN { exit (t > 0 ? 0 : 1) }'; then
		COVERAGE_ENFORCED_LINES="$legacy"
	fi
	return 0
}

# Judge one metric against its threshold.
# Usage: coverage_metric_verdict VALUE THRESHOLD
# Output: unreadable (VALUE is neither a percentage nor not measured, with a
#   threshold or without one), none (no threshold), unavailable (a threshold
#   on a metric the report does not measure), met or below.
coverage_metric_verdict() {
	local value="${1-}" threshold="${2-}"
	if [[ "$value" != "${COVERAGE_NOT_MEASURED:-n/a}" ]] && ! coverage_is_percentage "$value"; then
		echo "unreadable"
	elif [[ -z "$threshold" ]]; then
		echo "none"
	elif [[ "$value" == "${COVERAGE_NOT_MEASURED:-n/a}" ]]; then
		echo "unavailable"
	elif awk -v v="$value" -v t="$threshold" 'BEGIN { exit (v >= t ? 0 : 1) }'; then
		echo "met"
	else
		echo "below"
	fi
}

# The traffic light for a judged metric, from the verdict and the values as
# decimals, never through shell arithmetic: green when met, yellow when below
# by at most 10 points, red further below; nothing for any other verdict.
# Usage: coverage_verdict_emoji VERDICT VALUE THRESHOLD
coverage_verdict_emoji() {
	case "${1-}" in
	met) printf '🟢' ;;
	below)
		if awk -v v="${2-}" -v t="${3-}" 'BEGIN { exit (v >= t - 10 ? 0 : 1) }'; then
			printf '🟡'
		else
			printf '🔴'
		fi
		;;
	esac
}

# The one enforcement decision: judge the four metrics against the thresholds
# coverage_thresholds_resolve set.
# Usage: coverage_threshold_decision LINES BRANCHES FUNCTIONS STATEMENTS
# Sets: COVERAGE_VERDICT_LINES, COVERAGE_VERDICT_BRANCHES,
#       COVERAGE_VERDICT_FUNCTIONS, COVERAGE_VERDICT_STATEMENTS
#       (coverage_metric_verdict's output for each metric);
#       COVERAGE_DECISION_MET, COVERAGE_DECISION_BELOW,
#       COVERAGE_DECISION_UNAVAILABLE, COVERAGE_DECISION_UNREADABLE (arrays of
#       metric names);
#       COVERAGE_DECISION: unreadable (some value is unreadable: never a
#       pass, whatever the thresholds), failed (a threshold is below or
#       unavailable), passed (every configured threshold is met) or none (no
#       threshold is configured).
coverage_threshold_decision() {
	local metric verdict threshold
	local -a values=("${1-}" "${2-}" "${3-}" "${4-}")
	local index=0
	COVERAGE_DECISION_MET=()
	COVERAGE_DECISION_BELOW=()
	COVERAGE_DECISION_UNAVAILABLE=()
	COVERAGE_DECISION_UNREADABLE=()
	for metric in $COVERAGE_THRESHOLD_METRICS; do
		threshold="COVERAGE_ENFORCED_${metric^^}"
		verdict="$(coverage_metric_verdict "${values[$index]}" "${!threshold-}")"
		printf -v "COVERAGE_VERDICT_${metric^^}" '%s' "$verdict"
		case "$verdict" in
		met) COVERAGE_DECISION_MET+=("$metric") ;;
		below) COVERAGE_DECISION_BELOW+=("$metric") ;;
		unavailable) COVERAGE_DECISION_UNAVAILABLE+=("$metric") ;;
		unreadable) COVERAGE_DECISION_UNREADABLE+=("$metric") ;;
		esac
		index=$((index + 1))
	done
	if ((${#COVERAGE_DECISION_UNREADABLE[@]} > 0)); then
		COVERAGE_DECISION="unreadable"
	elif ((${#COVERAGE_DECISION_BELOW[@]} + ${#COVERAGE_DECISION_UNAVAILABLE[@]} > 0)); then
		COVERAGE_DECISION="failed"
	elif ((${#COVERAGE_DECISION_MET[@]} > 0)); then
		COVERAGE_DECISION="passed"
	else
		COVERAGE_DECISION="none"
	fi
}

# Export functions
export COVERAGE_THRESHOLD_METRICS
export -f check_coverage_threshold get_coverage_delta
export -f coverage_is_percentage coverage_threshold_trim coverage_threshold_read
export -f coverage_thresholds_resolve coverage_metric_verdict coverage_verdict_emoji
export -f coverage_threshold_decision
