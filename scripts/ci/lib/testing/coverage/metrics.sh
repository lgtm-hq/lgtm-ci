#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: The four coverage metrics as evidence for a threshold (#1775)
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/metrics.sh"
#   coverage_metrics_read "coverage-summary.json" istanbul
#
# The coverage gate and the coverage comment read a report through this one
# function before they judge it (threshold.sh), so both see the same values.
# It adds no reader: every number comes from extract.sh. What it adds is the
# difference between a metric the report measures and one it does not, which
# extract_coverage_details leaves at its initial 0 for some formats. A
# threshold is never judged against that 0, or against another metric's
# percentage standing in for the missing one.

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_TESTING_COVERAGE_METRICS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_TESTING_COVERAGE_METRICS_LOADED=1

_LGTM_CI_TESTING_COV_METRICS_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"

# shellcheck source=extract.sh
source "$_LGTM_CI_TESTING_COV_METRICS_DIR/extract.sh"
# shellcheck source=threshold.sh
source "$_LGTM_CI_TESTING_COV_METRICS_DIR/threshold.sh"

# Basename of the file a job stages in place of a coverage summary when it
# has none the comment may show (stage-node-coverage-test-summary.sh, #1775).
# It is no coverage report: a reader of a coverage artifact skips it by this
# exact name, and by no pattern, so a real report is never skipped with it.
readonly COVERAGE_SUMMARY_NOT_STAGED="COVERAGE-SUMMARY-NOT-STAGED.txt"

# Internal: tell whether any file entry of a per-file Istanbul report holds
# METRIC. Without one the weighted percentage is 0 over a total of 0, which
# is no measurement.
# Usage: _coverage_metrics_map_has "coverage.json" branches
_coverage_metrics_map_has() {
	# shellcheck disable=SC2016 # jq program, not shell
	jq -e --arg m "$2" '[to_entries[] | select(.key != "total") | .value | objects | has($m)] | any' \
		"$1" >/dev/null 2>&1
}

# Read the four metrics of a coverage report as evidence for a threshold.
# Usage: coverage_metrics_read FILE [FORMAT]
#        FORMAT as for coverage_report_readable (lcov, cobertura, coverage-py,
#        istanbul, json); detected when omitted, empty or auto.
# Sets: COVERAGE_METRIC_LINES, COVERAGE_METRIC_BRANCHES,
#       COVERAGE_METRIC_FUNCTIONS, COVERAGE_METRIC_STATEMENTS: each a
#       percentage, COVERAGE_NOT_MEASURED (the report does not measure the
#       metric) or COVERAGE_INVALID (the report holds it, but not as a number
#       from 0 to 100);
#       COVERAGE_METRICS_READER: extract_coverage_details' COVERAGE_READER, or
#       empty when the file is missing or no reader knows it.
#
# What each reader measures:
#   istanbul-summary  all four; istanbul's blank metric ("Unknown", an empty
#                     coverage map) is not measured
#   istanbul-map      each metric some file entry holds
#   coverage-py       lines, and branches when the report has
#                     percent_covered_branches (the key extract.sh reads;
#                     #1719 tracks coverage.py's other branch keys)
#   cobertura         lines, and branches when the root has a branch-rate
#   lcov              lines, and the branches and functions it has totals for
#   json              lines ({"coverage": n})
# A missing file measures nothing. A file no reader can read has an invalid
# line percentage: it is unreadable evidence, never an absence of evidence.
# Returns: 0, always: the values say what was read.
coverage_metrics_read() {
	local file="${1-}" format="${2-}" metric name
	local COVERAGE_LINES COVERAGE_BRANCHES COVERAGE_FUNCTIONS COVERAGE_STATEMENTS COVERAGE_READER
	COVERAGE_METRIC_LINES="$COVERAGE_NOT_MEASURED"
	COVERAGE_METRIC_BRANCHES="$COVERAGE_NOT_MEASURED"
	COVERAGE_METRIC_FUNCTIONS="$COVERAGE_NOT_MEASURED"
	COVERAGE_METRIC_STATEMENTS="$COVERAGE_NOT_MEASURED"
	COVERAGE_METRICS_READER=""
	[[ -f "$file" ]] || return 0
	[[ "$format" == auto ]] && format=""

	COVERAGE_READER=""
	if ! extract_coverage_details "$file" "$format" 2>/dev/null || [[ -z "$COVERAGE_READER" ]]; then
		COVERAGE_METRIC_LINES="$COVERAGE_INVALID"
		return 0
	fi
	COVERAGE_METRICS_READER="$COVERAGE_READER"
	COVERAGE_METRIC_LINES="$COVERAGE_LINES"

	case "$COVERAGE_READER" in
	istanbul-summary | lcov)
		COVERAGE_METRIC_BRANCHES="$COVERAGE_BRANCHES"
		COVERAGE_METRIC_FUNCTIONS="$COVERAGE_FUNCTIONS"
		COVERAGE_METRIC_STATEMENTS="$COVERAGE_STATEMENTS"
		;;
	istanbul-map)
		for metric in lines branches functions statements; do
			if _coverage_metrics_map_has "$file" "$metric"; then
				name="COVERAGE_${metric^^}"
				printf -v "COVERAGE_METRIC_${metric^^}" '%s' "${!name}"
			else
				printf -v "COVERAGE_METRIC_${metric^^}" '%s' "$COVERAGE_NOT_MEASURED"
			fi
		done
		;;
	coverage-py)
		if [[ "$COVERAGE_BRANCHES" == "$COVERAGE_INVALID" ]] ||
			jq -e '.totals | has("percent_covered_branches")' "$file" >/dev/null 2>&1; then
			COVERAGE_METRIC_BRANCHES="$COVERAGE_BRANCHES"
		fi
		;;
	cobertura)
		local _line_rate branch_rate
		read -r _line_rate branch_rate < <(_cobertura_rates "$file")
		[[ "$branch_rate" == absent ]] || COVERAGE_METRIC_BRANCHES="$COVERAGE_BRANCHES"
		;;
	esac

	# istanbul's blank metric is not measured, as n/a is.
	for metric in LINES BRANCHES FUNCTIONS STATEMENTS; do
		name="COVERAGE_METRIC_${metric}"
		[[ "${!name}" != "$COVERAGE_UNKNOWN" ]] || printf -v "$name" '%s' "$COVERAGE_NOT_MEASURED"
	done

	# The whole-report check the merge, the badge and the comment use (#1692):
	# a metric it calls unreadable is unreadable here too.
	while IFS= read -r metric; do
		case "$metric" in
		lines | branches | functions | statements)
			printf -v "COVERAGE_METRIC_${metric^^}" '%s' "$COVERAGE_INVALID"
			;;
		esac
	done < <(coverage_report_readable "$file" "$format" || true)
	return 0
}

export COVERAGE_SUMMARY_NOT_STAGED
export -f _coverage_metrics_map_has coverage_metrics_read
