#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Coverage threshold checking utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/threshold.sh"
#   check_coverage_threshold 85.5 80
#   coverage_threshold_read VAR NAME VALUE   (one threshold: none or 0..100)
#   coverage_metric_verdict VALUE THRESHOLD  (none|met|below|unavailable|unreadable)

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

# Tell whether VALUE is a percentage: a plain number from 0 to 100 (#1692):
# a threshold of 100.5 can never be met, and coverage of 150 is no reading.
# Usage: coverage_is_percentage VALUE
coverage_is_percentage() {
	[[ "$1" =~ ^[0-9]+(\.[0-9]+)?$ ]] && awk -v p="$1" 'BEGIN { exit (p <= 100 ? 0 : 1) }'
}

# Read one threshold into VAR: empty, or a percentage of 0, is no threshold
# (VAR empty), as the gate has always skipped a threshold of 0; any other
# percentage is kept as written. Anything else is refused with an ::error
# naming the threshold (never the value, which may carry a workflow command).
# Usage: coverage_threshold_read VAR NAME VALUE
# Returns: 0; 1 when VALUE is not a percentage.
coverage_threshold_read() {
	local var="$1" name="$2" value="${3-}"
	value="${value#"${value%%[![:space:]]*}"}"
	value="${value%"${value##*[![:space:]]}"}"
	if [[ -z "$value" ]]; then
		printf -v "$var" '%s' ""
		return 0
	fi
	if ! coverage_is_percentage "$value"; then
		echo "::error::The ${name} threshold is not a number from 0 to 100"
		return 1
	fi
	if awk -v t="$value" 'BEGIN { exit (t > 0 ? 1 : 0) }'; then
		value=""
	fi
	printf -v "$var" '%s' "$value"
}

# Judge one metric against its threshold.
# Usage: coverage_metric_verdict VALUE THRESHOLD
# Output: none (no threshold), met, below, unavailable (the report does not
#   measure the metric: n/a) or unreadable (the value is not a percentage).
coverage_metric_verdict() {
	local value="$1" threshold="$2"
	if [[ -z "$threshold" ]]; then
		echo "none"
	elif [[ "$value" == "${COVERAGE_NOT_MEASURED:-n/a}" ]]; then
		echo "unavailable"
	elif ! coverage_is_percentage "$value"; then
		echo "unreadable"
	elif awk -v v="$value" -v t="$threshold" 'BEGIN { exit (v >= t ? 0 : 1) }'; then
		echo "met"
	else
		echo "below"
	fi
}

# Export functions
export -f check_coverage_threshold get_coverage_delta
export -f coverage_is_percentage coverage_threshold_read coverage_metric_verdict
