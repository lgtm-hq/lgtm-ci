#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Generate coverage test summary markdown from coverage results
#
# Required environment variables:
#   COVERAGE_FILE - Path to coverage summary JSON file
#   FORMAT - Coverage format: istanbul, coverage-py, cobertura, lcov, or auto
#   REPORT_URL - URL to full report (optional)
#   THRESHOLD_LINES - Minimum line coverage percentage
#   THRESHOLD_BRANCHES - Minimum branch coverage percentage
#   THRESHOLD_FUNCTIONS - Minimum function coverage percentage
#   ENFORCED_THRESHOLDS - "true": the thresholds are the ones the run's
#     coverage gate (check-coverage-threshold.sh) enforced (#1775), resolved
#     and judged by the functions the gate uses
#     (lib/testing/coverage/threshold.sh), from the report as the gate reads
#     it (lib/testing/coverage/metrics.sh). THRESHOLD is the single line
#     threshold (0 or empty: none); THRESHOLD_LINES, THRESHOLD_BRANCHES,
#     THRESHOLD_FUNCTIONS and THRESHOLD_STATEMENTS are the per-metric ones
#     (empty: not configured, shown as -; 0: a threshold of 0%), and
#     THRESHOLD_LINES, when set, is the line threshold whatever THRESHOLD
#     says. A threshold on a metric the report does not measure is
#     unavailable and not met; a malformed threshold fails the step.
#     "false" (the default): the comment's own check, as before:
#     THRESHOLD_LINES, THRESHOLD_BRANCHES and THRESHOLD_FUNCTIONS default to
#     80, 70 and 80, and THRESHOLD and THRESHOLD_STATEMENTS are not read.
#   TEST_SUITE_NAME - Suite name for the heading (optional)
#
# Caller inputs are untrusted (#1676): the suite name and thresholds are
# inserted as sanitised text, and the report URL is linked only when it is a
# plain HTTPS URL (docs/comment-sanitize.md).

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# Source shared libraries for score_emoji and output helpers
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

if [[ -f "$LIB_DIR/github/format.sh" ]]; then
	# shellcheck source=../lib/github/format.sh
	source "$LIB_DIR/github/format.sh"
fi

# Required: multi-line outputs go only through set_github_output_multiline
# (random delimiter, #1675).
# shellcheck source=../lib/github/output.sh
source "$LIB_DIR/github/output.sh"

# shellcheck source=../lib/github/comment_sanitize.sh
source "$LIB_DIR/github/comment_sanitize.sh"

if [[ -f "$LIB_DIR/testing/coverage/extract.sh" ]]; then
	# shellcheck source=../lib/testing/coverage/extract.sh
	source "$LIB_DIR/testing/coverage/extract.sh"
fi

: "${COVERAGE_FILE:=coverage/coverage-summary.json}"
: "${FORMAT:=auto}"
: "${REPORT_URL:=}"
: "${TEST_SUITE_NAME:=}"
: "${ENFORCED_THRESHOLDS:=false}"
: "${THRESHOLD:=}"
: "${THRESHOLD_STATEMENTS:=}"
case "$ENFORCED_THRESHOLDS" in
true)
	# The gate's reader and decision (#1775).
	# shellcheck source=../lib/testing/coverage/metrics.sh
	source "$LIB_DIR/testing/coverage/metrics.sh"
	: "${THRESHOLD_LINES:=}"
	: "${THRESHOLD_BRANCHES:=}"
	: "${THRESHOLD_FUNCTIONS:=}"
	# comment-safe: checked as numbers from 0 to 100 or refused; never printed
	coverage_thresholds_resolve "$THRESHOLD" "$THRESHOLD_LINES" "$THRESHOLD_BRANCHES" "$THRESHOLD_FUNCTIONS" "$THRESHOLD_STATEMENTS" || exit 1
	;;
false)
	: "${THRESHOLD_LINES:=80}"
	: "${THRESHOLD_BRANCHES:=70}"
	: "${THRESHOLD_FUNCTIONS:=80}"
	;;
*)
	echo "::error::enforced-thresholds must be true or false"
	exit 1
	;;
esac

mapfile -d '' _safe_text < <(printf '%s\0' "$TEST_SUITE_NAME" "$THRESHOLD_LINES" "$THRESHOLD_BRANCHES" \
	"$THRESHOLD_FUNCTIONS" | comment_sanitize text --nul)
SUITE_NAME_TEXT="${_safe_text[0]-}"
LINES_THRESHOLD_TEXT="${_safe_text[1]-}"
BRANCHES_THRESHOLD_TEXT="${_safe_text[2]-}"
FUNCTIONS_THRESHOLD_TEXT="${_safe_text[3]-}"
SAFE_REPORT_URL="$(printf '%s' "$REPORT_URL" | comment_sanitize url)"

# Threshold column. The comment's own thresholds always have a value and
# statements has none. An enforced threshold (COVERAGE_ENFORCED_*, a number
# coverage_thresholds_resolve checked) is shown as resolved, or as - when the
# metric has none: never as 0% unless the caller set 0 (#1775).
threshold_cell() {
	if [[ -n "$1" ]]; then
		printf '%s%%' "$1"
	else
		printf -- '-'
	fi
}
if [[ "$ENFORCED_THRESHOLDS" == "true" ]]; then
	LINES_THRESHOLD_TEXT="$COVERAGE_ENFORCED_LINES"
	BRANCHES_THRESHOLD_TEXT="$COVERAGE_ENFORCED_BRANCHES"
	FUNCTIONS_THRESHOLD_TEXT="$COVERAGE_ENFORCED_FUNCTIONS"
	LINES_THRESHOLD_CELL="$(threshold_cell "$COVERAGE_ENFORCED_LINES")"
	BRANCHES_THRESHOLD_CELL="$(threshold_cell "$COVERAGE_ENFORCED_BRANCHES")"
	FUNCTIONS_THRESHOLD_CELL="$(threshold_cell "$COVERAGE_ENFORCED_FUNCTIONS")"
	STATEMENTS_THRESHOLD_CELL="$(threshold_cell "$COVERAGE_ENFORCED_STATEMENTS")"
else
	LINES_THRESHOLD_CELL="${LINES_THRESHOLD_TEXT}%"
	BRANCHES_THRESHOLD_CELL="${BRANCHES_THRESHOLD_TEXT}%"
	FUNCTIONS_THRESHOLD_CELL="${FUNCTIONS_THRESHOLD_TEXT}%"
	STATEMENTS_THRESHOLD_CELL="-"
fi
NOT_MEASURED="${COVERAGE_NOT_MEASURED:-n/a}"
UNREADABLE_CELL="⚠️ unreadable"
UNAVAILABLE_CELL="⚠️ unavailable"

# Join the arguments with ", ".
join_names() {
	local IFS=","
	local joined="$*"
	printf '%s' "${joined//,/, }"
}

# The gate's decision on the four metrics (#1775), as the status the comment
# shows. COVERAGE_DECISION and the COVERAGE_DECISION_* lists are
# coverage_threshold_decision's.
# Usage: enforced_status   (sets PASSED, STATUS_EMOJI, STATUS_TEXT, COVERAGE_STATUS)
enforced_status() {
	local metric threshold met=()
	PASSED=true
	case "$COVERAGE_DECISION" in
	unreadable)
		PASSED=false
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="UNREADABLE"
		COVERAGE_STATUS="The coverage report has values that are not numbers; see the job log."
		;;
	failed)
		PASSED=false
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="BELOW TARGET"
		COVERAGE_STATUS=""
		if ((${#COVERAGE_DECISION_BELOW[@]} > 0)); then
			COVERAGE_STATUS="Below target: $(join_names "${COVERAGE_DECISION_BELOW[@]}")."
		else
			STATUS_TEXT="UNAVAILABLE"
		fi
		if ((${#COVERAGE_DECISION_UNAVAILABLE[@]} > 0)); then
			COVERAGE_STATUS+="${COVERAGE_STATUS:+ }Not measured by this report, so not met: $(join_names "${COVERAGE_DECISION_UNAVAILABLE[@]}")."
		fi
		;;
	passed)
		STATUS_EMOJI="✅"
		STATUS_TEXT="PASSED"
		for metric in "${COVERAGE_DECISION_MET[@]}"; do
			case "$metric" in
			lines) threshold="$COVERAGE_ENFORCED_LINES" ;;
			branches) threshold="$COVERAGE_ENFORCED_BRANCHES" ;;
			functions) threshold="$COVERAGE_ENFORCED_FUNCTIONS" ;;
			*) threshold="$COVERAGE_ENFORCED_STATEMENTS" ;;
			esac
			met+=("${metric} >= ${threshold}%")
		done
		COVERAGE_STATUS="Target met ($(join_names "${met[@]}"))"
		;;
	*)
		STATUS_EMOJI="ℹ️"
		STATUS_TEXT="RECORDED"
		COVERAGE_STATUS="Coverage recorded; no threshold is configured."
		;;
	esac
}

if [[ -n "$TEST_SUITE_NAME" ]]; then
	COVERAGE_HEADING="## 📊 Code Coverage Report — ${SUITE_NAME_TEXT}"
else
	COVERAGE_HEADING="## 📊 Code Coverage Report"
fi

GENERATED_DATE=$(date -u +%Y-%m-%d)
COMMIT_LINE="- **Commit:** unknown"
if declare -f format_github_commit_line &>/dev/null; then
	COMMIT_LINE=$(format_github_commit_line)
fi
BUILD_URL=""
if declare -f get_github_actions_run_url &>/dev/null; then
	BUILD_URL=$(get_github_actions_run_url || true)
fi

# Check if coverage file exists
if [[ ! -f "$COVERAGE_FILE" ]]; then
	github_annotation "::warning::Coverage file not found at $COVERAGE_FILE"
	# Without a report no metric is measured. With enforced thresholds the
	# comment says so, a configured threshold is unavailable and the
	# percentage outputs are n/a, never 0 (#1775).
	MISSING_COVERAGE="⚪ 0%"
	MISSING_LINES="0%"
	MISSING_BRANCHES="0%"
	MISSING_FUNCTIONS="0%"
	MISSING_STATEMENTS="0%"
	MISSING_VALUE="0"
	if [[ "$ENFORCED_THRESHOLDS" == "true" ]]; then
		missing_cell() {
			if [[ -n "$1" ]]; then
				printf '%s' "$UNAVAILABLE_CELL"
			else
				printf '%s' "$NOT_MEASURED"
			fi
		}
		MISSING_COVERAGE="$UNAVAILABLE_CELL"
		MISSING_LINES="$(missing_cell "$COVERAGE_ENFORCED_LINES")"
		MISSING_BRANCHES="$(missing_cell "$COVERAGE_ENFORCED_BRANCHES")"
		MISSING_FUNCTIONS="$(missing_cell "$COVERAGE_ENFORCED_FUNCTIONS")"
		MISSING_STATEMENTS="$(missing_cell "$COVERAGE_ENFORCED_STATEMENTS")"
		MISSING_VALUE="$NOT_MEASURED"
	fi
	BODY="${COVERAGE_HEADING}

This PR has been analyzed using **lgtm-ci** - our unified code coverage workflow.

### 📊 Status: ⚠️ MISSING

**Build:** ⚠️ No coverage data found

**Coverage:** ${MISSING_COVERAGE}

**Status:** Coverage report was not generated.

### 📊 Coverage Details

| Metric | Coverage | Threshold |
|--------|----------|-----------|
| **Lines** | ${MISSING_LINES} | ${LINES_THRESHOLD_CELL} |
| **Branches** | ${MISSING_BRANCHES} | ${BRANCHES_THRESHOLD_CELL} |
| **Functions** | ${MISSING_FUNCTIONS} | ${FUNCTIONS_THRESHOLD_CELL} |
| **Statements** | ${MISSING_STATEMENTS} | ${STATEMENTS_THRESHOLD_CELL} |

### 📋 Report Details
- **Generated:** ${GENERATED_DATE}
${COMMIT_LINE}"

	if [[ -n "$BUILD_URL" ]]; then
		BODY="${BODY}

---

[View full build details](${BUILD_URL})"
	fi

	BODY="${BODY}

<sub>Generated by lgtm-ci coverage workflow</sub>"

	{
		echo "lines=${MISSING_VALUE}"
		echo "branches=${MISSING_VALUE}"
		echo "functions=${MISSING_VALUE}"
		echo "statements=${MISSING_VALUE}"
		echo "passed=false"
	} >>"$GITHUB_OUTPUT"
	set_github_output_multiline "body" "$BODY"
	exit 0
fi

# The format as the caller gave it: with enforced thresholds the report is
# read as that format, as the gate reads it.
GIVEN_FORMAT="$FORMAT"
# "json" names a file type, not a report layout; detect which one it is
[[ "$FORMAT" == "json" ]] && FORMAT="auto"
# The format the caller declared (auto: none); the whole-report check below
# reads the file as that format, as the merge and convert steps do (#1692).
DECLARED_FORMAT="$FORMAT"

if [[ "$ENFORCED_THRESHOLDS" == "true" ]]; then
	# The report as the gate reads it (#1775): coverage_metrics_read gives
	# each metric as a percentage, n/a (not measured) or invalid, with no
	# metric standing in for another.
	case "$GIVEN_FORMAT" in
	auto | json | istanbul | coverage-py | cobertura | lcov) ;;
	*)
		github_annotation "::error::Unknown coverage format: $GIVEN_FORMAT"
		exit 1
		;;
	esac
	coverage_metrics_read "$COVERAGE_FILE" "$GIVEN_FORMAT"
	LINES_RAW="$COVERAGE_METRIC_LINES"
	BRANCHES_RAW="$COVERAGE_METRIC_BRANCHES"
	FUNCTIONS_RAW="$COVERAGE_METRIC_FUNCTIONS"
	STATEMENTS_RAW="$COVERAGE_METRIC_STATEMENTS"
	# The one decision, on the values as read: comment_read_decimal below
	# replaces an unreadable one.
	coverage_threshold_decision "$LINES_RAW" "$BRANCHES_RAW" "$FUNCTIONS_RAW" "$STATEMENTS_RAW"
else
	# Auto-detect format
	if [[ "$FORMAT" == "auto" ]]; then
		if jq -e '.total' "$COVERAGE_FILE" >/dev/null 2>&1; then
			FORMAT="istanbul"
		elif jq -e '.totals' "$COVERAGE_FILE" >/dev/null 2>&1; then
			FORMAT="coverage-py"
		elif declare -f detect_coverage_format &>/dev/null; then
			case "$(detect_coverage_format "$COVERAGE_FILE")" in
			lcov) FORMAT="lcov" ;;
			cobertura) FORMAT="cobertura" ;;
			coverage-py) FORMAT="coverage-py" ;;
			istanbul) FORMAT="istanbul" ;;
			*) FORMAT="istanbul" ;;
			esac
		else
			FORMAT="istanbul"
		fi
	fi

	# Extract coverage based on format (raw float values). A percentage the file
	# does not hold as a number (absent, null, a string such as "n/a" or
	# "Unknown", or a file that is not JSON) is unreadable (#1676), never 0.
	# A percentage must also be from 0 to 100 (#1692): 500% is not a pass. The
	# jq definitions are extract.sh's (_COVERAGE_JQ_DEFS), so the comment and the
	# gate judge a report alike; without them every percentage is unreadable.
	_pct() {
		jq -r "${_COVERAGE_JQ_DEFS:-} $1"' | if type == "number" and . >= 0 and . <= 100 then . else "invalid" end' \
			"$COVERAGE_FILE" 2>/dev/null || echo "invalid"
	}
	case "$FORMAT" in
	istanbul)
		LINES_RAW=$(_pct '.total.lines.pct')
		BRANCHES_RAW=$(_pct '.total.branches.pct')
		FUNCTIONS_RAW=$(_pct '.total.functions.pct')
		STATEMENTS_RAW=$(_pct '.total.statements.pct')
		;;
	coverage-py)
		LINES_RAW=$(_pct '.totals.percent_covered')
		# Without branch coverage, coverage.py writes no branch key at all, and
		# the line percentage stands in for the branch row. Any branch key the
		# file does hold is checked first by extract.sh's coverage_py_branches_ok
		# (#1692): by presence (has), not by value; counts are whole numbers in
		# range, percentages are 0 to 100, num_branches and covered_branches come
		# together with covered <= num, and a branch percentage agrees with them.
		# Otherwise it is unreadable, never replaced by the line percentage.
		# Which percentage key coverage.py 7.x writes for the branch row is #1719.
		BRANCHES_RAW=$(_pct '.totals | if coverage_py_branches_ok | not then "invalid"
			elif has("percent_covered_branches") then .percent_covered_branches
			else .percent_covered end')
		FUNCTIONS_RAW=$LINES_RAW # Python coverage doesn't track functions separately
		STATEMENTS_RAW=$LINES_RAW
		;;
	lcov)
		if ! declare -f extract_coverage_details &>/dev/null; then
			echo "::error::LCOV support requires scripts/ci/lib/testing/coverage/extract.sh"
			exit 1
		fi
		extract_coverage_details "$COVERAGE_FILE" "$FORMAT"
		LINES_RAW=${COVERAGE_LINES:-invalid}
		BRANCHES_RAW=${COVERAGE_BRANCHES:-invalid}
		FUNCTIONS_RAW=${COVERAGE_FUNCTIONS:-invalid}
		# LCOV has no statement data: extract.sh gives n/a (#1776), never the
		# line percentage.
		STATEMENTS_RAW=${COVERAGE_STATEMENTS:-invalid}
		;;
	cobertura)
		if ! declare -f extract_coverage_details &>/dev/null; then
			echo "::error::Cobertura support requires scripts/ci/lib/testing/coverage/extract.sh"
			exit 1
		fi
		extract_coverage_details "$COVERAGE_FILE" "$FORMAT"
		LINES_RAW=${COVERAGE_LINES:-invalid}
		BRANCHES_RAW=${COVERAGE_BRANCHES:-invalid}
		FUNCTIONS_RAW=$LINES_RAW # Cobertura XML only exposes line/branch rates
		STATEMENTS_RAW=$LINES_RAW
		;;
	*)
		github_annotation "::error::Unknown coverage format: $FORMAT"
		exit 1
		;;
	esac
fi

# A metric the coverage file does not measure (line-only LCOV has no branch or
# function totals) is reported as n/a and never shown as 0% (#1078). With the
# comment's own thresholds it neither passes nor fails; an enforced threshold
# on it is unavailable and not met (#1775).
is_measured() { [[ "$1" != "$NOT_MEASURED" ]]; }

# The percentages come from the coverage file (#1676): a measured value that
# is not a plain non-negative number is unreadable, fails the check and is
# shown as unreadable; n/a (not measured) passes.
comment_read_decimal LINES_RAW "line coverage" "$LINES_RAW" "$NOT_MEASURED"
comment_read_decimal BRANCHES_RAW "branch coverage" "$BRANCHES_RAW" "$NOT_MEASURED"
comment_read_decimal FUNCTIONS_RAW "function coverage" "$FUNCTIONS_RAW" "$NOT_MEASURED"
comment_read_decimal STATEMENTS_RAW "statement coverage" "$STATEMENTS_RAW" "$NOT_MEASURED"
unreadable() { [[ " ${COMMENT_UNREADABLE[*]} " == *" $1 "* ]]; }

# The same whole-report check the merge, the threshold check and the badge
# use (#1692): any metric extract.sh calls unreadable is unreadable here too,
# so the comment and the gate can never disagree about one file.
if declare -f coverage_report_readable &>/dev/null; then
	while IFS= read -r _metric; do
		case "$_metric" in
		lines) _label="line coverage" ;;
		branches) _label="branch coverage" ;;
		functions) _label="function coverage" ;;
		*) _label="statement coverage" ;;
		esac
		if ! unreadable "$_label"; then
			github_annotation "::warning::The report's ${_label} value is not a number; the comment says so" >&2
			COMMENT_UNREADABLE+=("$_label")
		fi
	done < <(coverage_report_readable "$COVERAGE_FILE" "$DECLARED_FORMAT" || true)
fi

# With enforced thresholds the comment and the decision name the same
# unreadable metrics: neither may call a report readable that the other
# refuses.
if [[ "$ENFORCED_THRESHOLDS" == "true" ]]; then
	for _metric in "${COVERAGE_DECISION_UNREADABLE[@]}"; do
		case "$_metric" in
		lines) _label="line coverage" ;;
		branches) _label="branch coverage" ;;
		functions) _label="function coverage" ;;
		*) _label="statement coverage" ;;
		esac
		unreadable "$_label" || COMMENT_UNREADABLE+=("$_label")
	done
	((${#COMMENT_UNREADABLE[@]} == 0)) || COVERAGE_DECISION="unreadable"
fi

# Round to integers for display; n/a passes through
display_percent() {
	if is_measured "$1"; then
		printf "%.0f" "$1"
	else
		printf "%s" "$NOT_MEASURED"
	fi
}
LINES=$(display_percent "$LINES_RAW")
BRANCHES=$(display_percent "$BRANCHES_RAW")
FUNCTIONS=$(display_percent "$FUNCTIONS_RAW")
STATEMENTS=$(display_percent "$STATEMENTS_RAW")

# Table cell: emoji + percent for a measured metric, bare n/a otherwise
metric_cell() {
	local value="$1" threshold="$2"
	if is_measured "$value"; then
		echo "$(score_emoji "$value" "$threshold") ${value}%"
	else
		echo "$NOT_MEASURED"
	fi
}

# The percentage a judged metric is shown as: the rounded SHOWN, unless
# rounding would contradict the verdict beside its threshold (72.28 met
# against 72.28 would read 72%; 85.5 below 86 would read 86%). Then the value
# is cut, not rounded, to the fewest decimals (one to six) that agree with the
# verdict, and failing that it is shown as the report gives it.
# Usage: verdict_percent RAW SHOWN VERDICT THRESHOLD
verdict_percent() {
	awk -v v="$1" -v s="$2" -v verdict="$3" -v t="$4" '
		function agrees(x) { return verdict == "met" ? (x + 0 >= t + 0) : (x + 0 < t + 0) }
		BEGIN {
			if (agrees(s)) { printf "%s", s; exit }
			for (n = 1; n <= 6; n++) {
				scale = 10 ^ n
				cut = sprintf("%.*f", n, int(v * scale) / scale)
				if (agrees(cut)) { printf "%s", cut; exit }
			}
			printf "%s", v
		}'
}

# Table cell for a metric under an enforced threshold (#1775), from the
# gate's verdict on the value as read, never on the rounded one: green only
# when met, yellow within 10 points below, red further below
# (coverage_verdict_emoji); unavailable when a threshold is set on a metric
# the report does not measure; the bare value when the metric has no
# threshold.
# Usage: enforced_cell LABEL RAW SHOWN VERDICT THRESHOLD   (sets ENFORCED_CELL)
enforced_cell() {
	local label="$1" raw="$2" shown="$3" verdict="$4" threshold="$5"
	if unreadable "$label"; then
		ENFORCED_CELL="$UNREADABLE_CELL"
		return 0
	fi
	case "$verdict" in
	met | below)
		# comment-safe: awk formats a number comment_read_decimal checked; it reads no file
		shown="$(verdict_percent "$raw" "$shown" "$verdict" "$threshold")"
		ENFORCED_CELL="$(coverage_verdict_emoji "$verdict" "$raw" "$threshold") ${shown}%"
		;;
	unavailable) ENFORCED_CELL="$UNAVAILABLE_CELL" ;;
	*)
		ENFORCED_CELL="$shown"
		if is_measured "$raw"; then
			ENFORCED_CELL+="%"
		fi
		;;
	esac
}

# Fallback score_emoji if library not available
if ! declare -f score_emoji &>/dev/null; then
	score_emoji() {
		local score=$1
		local threshold=$2
		local warn=$((threshold - 10))
		((warn < 0)) && warn=0
		if [[ $score -ge $threshold ]]; then
			echo "🟢"
		elif [[ $score -ge $warn ]]; then
			echo "🟡"
		else echo "🔴"; fi
	}
fi

if [[ "$ENFORCED_THRESHOLDS" == "true" ]]; then
	enforced_cell "line coverage" "$LINES_RAW" "$LINES" "$COVERAGE_VERDICT_LINES" "$COVERAGE_ENFORCED_LINES"
	LINES_CELL="$ENFORCED_CELL"
	enforced_cell "branch coverage" "$BRANCHES_RAW" "$BRANCHES" "$COVERAGE_VERDICT_BRANCHES" "$COVERAGE_ENFORCED_BRANCHES"
	BRANCHES_CELL="$ENFORCED_CELL"
	enforced_cell "function coverage" "$FUNCTIONS_RAW" "$FUNCTIONS" "$COVERAGE_VERDICT_FUNCTIONS" "$COVERAGE_ENFORCED_FUNCTIONS"
	FUNCTIONS_CELL="$ENFORCED_CELL"
	enforced_cell "statement coverage" "$STATEMENTS_RAW" "$STATEMENTS" "$COVERAGE_VERDICT_STATEMENTS" "$COVERAGE_ENFORCED_STATEMENTS"
	STATEMENTS_CELL="$ENFORCED_CELL"
	COVERAGE_LINE="$LINES_CELL"
	enforced_status
else
	# Check thresholds using raw float values to avoid false positives from rounding
	# Use awk for float comparison (POSIX-compatible)
	# Thresholds are compared as numbers here; the comment shows the sanitised
	# *_THRESHOLD_TEXT copies.
	PASSED=true
	# comment-safe: numeric comparison
	if ! awk -v val="$LINES_RAW" -v thresh="$THRESHOLD_LINES" 'BEGIN { exit !(val >= thresh) }'; then
		PASSED=false
	fi
	# comment-safe: numeric comparison
	if is_measured "$BRANCHES_RAW" && ! awk -v val="$BRANCHES_RAW" -v thresh="$THRESHOLD_BRANCHES" 'BEGIN { exit !(val >= thresh) }'; then
		PASSED=false
	fi
	# comment-safe: numeric comparison
	if is_measured "$FUNCTIONS_RAW" && ! awk -v val="$FUNCTIONS_RAW" -v thresh="$THRESHOLD_FUNCTIONS" 'BEGIN { exit !(val >= thresh) }'; then
		PASSED=false
	fi
	# An unreadable percentage is never a pass.
	((${#COMMENT_UNREADABLE[@]} == 0)) || PASSED=false

	# Generate comment body
	# score_emoji validates the threshold as a number and prints an emoji.
	COVERAGE_EMOJI=$(score_emoji "$LINES" "$THRESHOLD_LINES")           # comment-safe: emoji only
	LINES_CELL="$(metric_cell "$LINES" "$THRESHOLD_LINES")"             # comment-safe: emoji, checked number and %, or n/a
	BRANCHES_CELL="$(metric_cell "$BRANCHES" "$THRESHOLD_BRANCHES")"    # comment-safe: emoji, checked number and %, or n/a
	FUNCTIONS_CELL="$(metric_cell "$FUNCTIONS" "$THRESHOLD_FUNCTIONS")" # comment-safe: emoji, checked number and %, or n/a
	STATEMENTS_CELL="$(is_measured "$STATEMENTS" && echo "${STATEMENTS}%" || echo "$NOT_MEASURED")"
	COVERAGE_LINE="${COVERAGE_EMOJI} ${LINES}%"
	if unreadable "line coverage"; then
		LINES_CELL="$UNREADABLE_CELL"
		COVERAGE_LINE="$UNREADABLE_CELL"
	fi
	unreadable "branch coverage" && BRANCHES_CELL="$UNREADABLE_CELL"
	unreadable "function coverage" && FUNCTIONS_CELL="$UNREADABLE_CELL"
	unreadable "statement coverage" && STATEMENTS_CELL="$UNREADABLE_CELL"
	if ((${#COMMENT_UNREADABLE[@]} > 0)); then
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="UNREADABLE"
		COVERAGE_STATUS="The coverage report has values that are not numbers; see the job log."
	elif [[ "$PASSED" == "true" ]]; then
		STATUS_EMOJI="✅"
		STATUS_TEXT="PASSED"
		# Name only the thresholds that were actually checked
		CHECKED="lines >= ${LINES_THRESHOLD_TEXT}%"
		is_measured "$BRANCHES_RAW" && CHECKED+=", branches >= ${BRANCHES_THRESHOLD_TEXT}%"
		is_measured "$FUNCTIONS_RAW" && CHECKED+=", functions >= ${FUNCTIONS_THRESHOLD_TEXT}%"
		COVERAGE_STATUS="Target met (${CHECKED})"
	else
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="BELOW TARGET"
		COVERAGE_STATUS="Coverage is below one or more thresholds."
	fi
fi

set_github_output lines "$LINES"
set_github_output branches "$BRANCHES"
set_github_output functions "$FUNCTIONS"
set_github_output statements "$STATEMENTS"

# Output pass status (grouped with metrics above if needed)
set_github_output passed "$PASSED"

UNREADABLE_NOTES=""
if ((${#COMMENT_UNREADABLE[@]} > 0)); then
	UNREADABLE_NOTES=$'\n\n'"$(comment_unreadable_lines)"
fi

BODY="${COVERAGE_HEADING}

This PR has been analyzed using **lgtm-ci** - our unified code coverage workflow.

### 📊 Status: ${STATUS_EMOJI} ${STATUS_TEXT}

**Build:** ✅ Coverage report generated

**Coverage:** ${COVERAGE_LINE}

**Status:** ${COVERAGE_STATUS}

### 📊 Coverage Details

| Metric | Coverage | Threshold |
|--------|----------|-----------|
| **Lines** | ${LINES_CELL} | ${LINES_THRESHOLD_CELL} |
| **Branches** | ${BRANCHES_CELL} | ${BRANCHES_THRESHOLD_CELL} |
| **Functions** | ${FUNCTIONS_CELL} | ${FUNCTIONS_THRESHOLD_CELL} |
| **Statements** | ${STATEMENTS_CELL} | ${STATEMENTS_THRESHOLD_CELL} |${UNREADABLE_NOTES}

### 📋 Report Details
- **Generated:** ${GENERATED_DATE}
${COMMIT_LINE}"

if [[ -n "$SAFE_REPORT_URL" ]]; then
	BODY="${BODY}

### 🔎 View Detailed Report

Direct Link: [HTML Coverage Report](${SAFE_REPORT_URL})"
elif [[ -n "${REPORT_URL//[[:space:]]/}" ]]; then
	echo "::warning::report-url is not a plain HTTPS URL with an ASCII host; the link is left out of the coverage report"
fi

if [[ -n "$BUILD_URL" ]]; then
	BODY="${BODY}

---

[View full build details](${BUILD_URL})"
fi

BODY="${BODY}

<sub>Generated by lgtm-ci coverage workflow</sub>"

set_github_output_multiline "body" "$BODY"
