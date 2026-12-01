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
#   THRESHOLD_STATEMENTS - Minimum statement coverage percentage (optional;
#     empty: none, shown as -)
#   STRICT_THRESHOLDS - "true": the thresholds are the ones the run's coverage
#     gate enforced (#1775), read as the gate reads them: empty or 0 is no
#     threshold (shown as -), a metric the report does not measure is n/a,
#     and a threshold on such a metric fails as unavailable. "false" (the
#     default): the thresholds default to 80/70/80 and read as before.
#   TEST_SUITE_NAME - Suite name for the heading (optional)
#
# Caller inputs are untrusted (#1676): the suite name and thresholds are
# inserted as sanitised text, and the report URL is linked only when it is a
# plain HTTPS URL (docs/comment-sanitize.md).

set -euo pipefail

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

# The report reader and the threshold verdicts the gate uses (#1775).
# shellcheck source=../lib/testing/coverage/metrics.sh
source "$LIB_DIR/testing/coverage/metrics.sh"

: "${COVERAGE_FILE:=coverage/coverage-summary.json}"
: "${FORMAT:=auto}"
: "${REPORT_URL:=}"
: "${TEST_SUITE_NAME:=}"
: "${STRICT_THRESHOLDS:=false}"
case "$STRICT_THRESHOLDS" in
true)
	# A number from 0 to 100 or refused; the comment shows the sanitised
	# *_THRESHOLD_TEXT copies below.
	coverage_threshold_read THRESHOLD_LINES lines "${THRESHOLD_LINES-}" || exit 1                # comment-safe: validated, never printed
	coverage_threshold_read THRESHOLD_BRANCHES branches "${THRESHOLD_BRANCHES-}" || exit 1       # comment-safe: validated, never printed
	coverage_threshold_read THRESHOLD_FUNCTIONS functions "${THRESHOLD_FUNCTIONS-}" || exit 1    # comment-safe: validated, never printed
	coverage_threshold_read THRESHOLD_STATEMENTS statements "${THRESHOLD_STATEMENTS-}" || exit 1 # comment-safe: validated, never printed
	;;
false)
	: "${THRESHOLD_LINES:=80}"
	: "${THRESHOLD_BRANCHES:=70}"
	: "${THRESHOLD_FUNCTIONS:=80}"
	: "${THRESHOLD_STATEMENTS:=}"
	;;
*)
	echo "::error::STRICT_THRESHOLDS must be true or false"
	exit 1
	;;
esac

mapfile -d '' _safe_text < <(printf '%s\0' "$TEST_SUITE_NAME" "$THRESHOLD_LINES" "$THRESHOLD_BRANCHES" \
	"$THRESHOLD_FUNCTIONS" "$THRESHOLD_STATEMENTS" | comment_sanitize text --nul)
SUITE_NAME_TEXT="${_safe_text[0]-}"
LINES_THRESHOLD_TEXT="${_safe_text[1]-}"
BRANCHES_THRESHOLD_TEXT="${_safe_text[2]-}"
FUNCTIONS_THRESHOLD_TEXT="${_safe_text[3]-}"
STATEMENTS_THRESHOLD_TEXT="${_safe_text[4]-}"
SAFE_REPORT_URL="$(printf '%s' "$REPORT_URL" | comment_sanitize url)"

# Threshold column cell: the percentage, or - for none.
threshold_cell() {
	if [[ -n "$1" ]]; then
		printf '%s%%' "$1"
	else
		printf -- '-'
	fi
}
LINES_THRESHOLD_CELL="$(threshold_cell "$LINES_THRESHOLD_TEXT")"
BRANCHES_THRESHOLD_CELL="$(threshold_cell "$BRANCHES_THRESHOLD_TEXT")"
FUNCTIONS_THRESHOLD_CELL="$(threshold_cell "$FUNCTIONS_THRESHOLD_TEXT")"
STATEMENTS_THRESHOLD_CELL="$(threshold_cell "$STATEMENTS_THRESHOLD_TEXT")"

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
	echo "::warning::Coverage file not found at $COVERAGE_FILE"
	# Without a report no metric has a value: with strict thresholds the
	# comment says so and the percentage outputs stay empty, never 0 (#1775).
	MISSING_CELL="0%"
	MISSING_COVERAGE="⚪ 0%"
	MISSING_VALUE="0"
	if [[ "$STRICT_THRESHOLDS" == "true" ]]; then
		MISSING_CELL="⚠️ missing"
		MISSING_COVERAGE="⚠️ missing"
		MISSING_VALUE=""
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
| **Lines** | ${MISSING_CELL} | ${LINES_THRESHOLD_CELL} |
| **Branches** | ${MISSING_CELL} | ${BRANCHES_THRESHOLD_CELL} |
| **Functions** | ${MISSING_CELL} | ${FUNCTIONS_THRESHOLD_CELL} |
| **Statements** | ${MISSING_CELL} | ${STATEMENTS_THRESHOLD_CELL} |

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

# Extract coverage (raw float values) through the reader the gate uses
# (#1775). A percentage the file does not hold as a number (absent, null, a
# string such as "n/a" or "Unknown", or a file that is not JSON) is
# unreadable (#1676), never 0, and so is one outside 0 to 100 (#1692). The
# legacy reading keeps the stand-ins this comment used before #1775.
READ_MODE="legacy"
[[ "$STRICT_THRESHOLDS" == "true" ]] && READ_MODE="strict"
coverage_metrics_read "$COVERAGE_FILE" "$FORMAT" "$READ_MODE" || exit 1
LINES_RAW=$COVERAGE_METRIC_LINES
BRANCHES_RAW=$COVERAGE_METRIC_BRANCHES
FUNCTIONS_RAW=$COVERAGE_METRIC_FUNCTIONS
STATEMENTS_RAW=$COVERAGE_METRIC_STATEMENTS

# A metric the coverage file does not measure (line-only LCOV has no branch or
# function totals) is reported as n/a and never shown as 0% (#1078). With the
# legacy thresholds it neither passes nor fails its threshold; with strict
# thresholds a threshold on it fails as unavailable (#1775).
NOT_MEASURED="${COVERAGE_NOT_MEASURED:-n/a}"
is_measured() { [[ "$1" != "$NOT_MEASURED" ]]; }

# The percentages come from the coverage file (#1676): a measured value that
# is not a plain non-negative number is unreadable, fails the check and is
# shown as unreadable.
comment_read_decimal LINES_RAW "line coverage" "$LINES_RAW" "$NOT_MEASURED"
comment_read_decimal BRANCHES_RAW "branch coverage" "$BRANCHES_RAW" "$NOT_MEASURED"
comment_read_decimal FUNCTIONS_RAW "function coverage" "$FUNCTIONS_RAW" "$NOT_MEASURED"
comment_read_decimal STATEMENTS_RAW "statement coverage" "$STATEMENTS_RAW" "$NOT_MEASURED"
unreadable() { [[ " ${COMMENT_UNREADABLE[*]} " == *" $1 "* ]]; }

# The same whole-report check the merge, the threshold check and the badge
# use (#1692): any metric extract.sh calls unreadable is unreadable here too,
# so the comment and the gate can never disagree about one file.
for _metric in "${COVERAGE_METRICS_UNREADABLE[@]}"; do
	case "$_metric" in
	lines) _label="line coverage" ;;
	branches) _label="branch coverage" ;;
	functions) _label="function coverage" ;;
	*) _label="statement coverage" ;;
	esac
	if ! unreadable "$_label"; then
		echo "::warning::The report's ${_label} value is not a number; the comment says so" >&2
		COMMENT_UNREADABLE+=("$_label")
	fi
done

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

UNREADABLE_CELL="⚠️ unreadable"

# Legacy thresholds: the comment's own check, as before #1775. Thresholds are
# compared as numbers on the raw float values (awk, POSIX), so rounding never
# turns a miss into a pass; the comment shows the sanitised *_THRESHOLD_TEXT
# copies.
legacy_verdicts() {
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
	# comment-safe: numeric comparison
	if [[ -n "$THRESHOLD_STATEMENTS" ]] && is_measured "$STATEMENTS_RAW"; then
		# comment-safe: numeric comparison
		awk -v val="$STATEMENTS_RAW" -v thresh="$THRESHOLD_STATEMENTS" 'BEGIN { exit !(val >= thresh) }' || PASSED=false
	fi
	# An unreadable percentage is never a pass.
	((${#COMMENT_UNREADABLE[@]} == 0)) || PASSED=false

	# score_emoji validates the threshold as a number and prints an emoji.
	COVERAGE_EMOJI=$(score_emoji "$LINES" "$THRESHOLD_LINES")           # comment-safe: emoji only
	LINES_CELL="$(metric_cell "$LINES" "$THRESHOLD_LINES")"             # comment-safe: emoji, checked number and %, or n/a
	BRANCHES_CELL="$(metric_cell "$BRANCHES" "$THRESHOLD_BRANCHES")"    # comment-safe: emoji, checked number and %, or n/a
	FUNCTIONS_CELL="$(metric_cell "$FUNCTIONS" "$THRESHOLD_FUNCTIONS")" # comment-safe: emoji, checked number and %, or n/a
	if [[ -n "$THRESHOLD_STATEMENTS" ]]; then
		STATEMENTS_CELL="$(metric_cell "$STATEMENTS" "$THRESHOLD_STATEMENTS")" # comment-safe: emoji, checked number and %, or n/a
	else
		STATEMENTS_CELL="$(is_measured "$STATEMENTS" && echo "${STATEMENTS}%" || echo "$NOT_MEASURED")"
	fi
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
		if [[ -n "$THRESHOLD_STATEMENTS" ]] && is_measured "$STATEMENTS_RAW"; then
			CHECKED+=", statements >= ${STATEMENTS_THRESHOLD_TEXT}%"
		fi
		COVERAGE_STATUS="Target met (${CHECKED})"
	else
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="BELOW TARGET"
		COVERAGE_STATUS="Coverage is below one or more thresholds."
	fi
}

# Table cell: emoji + percent for a measured metric, bare n/a otherwise
metric_cell() {
	local value="$1" threshold="$2"
	if is_measured "$value"; then
		echo "$(score_emoji "$value" "$threshold") ${value}%"
	else
		echo "$NOT_MEASURED"
	fi
}

# Strict thresholds (#1775): one cell per metric from the verdict the gate
# gives (coverage_metric_verdict), into STRICT_CELL; MET, BELOW and
# UNAVAILABLE collect the metric names. The emoji follows the verdict on the
# raw value, never the rounded one: green only when met, yellow within 10
# points below, red further below. THRESHOLD is only compared as a number;
# TEXT is its sanitised copy, the one the comment shows.
# Usage: strict_cell NAME LABEL RAW SHOWN THRESHOLD TEXT
strict_cell() {
	local name="$1" label="$2" raw="$3" shown="$4" threshold="$5" text="$6" emoji
	if unreadable "$label"; then
		STRICT_CELL="$UNREADABLE_CELL"
		return 0
	fi
	case "$(coverage_metric_verdict "$raw" "$threshold")" in
	met)
		STRICT_CELL="🟢 ${shown}%"
		MET+=("${name} >= ${text}%")
		;;
	below)
		emoji="🔴"
		awk -v v="$raw" -v t="$threshold" 'BEGIN { exit (v >= t - 10 ? 0 : 1) }' && emoji="🟡"
		STRICT_CELL="${emoji} ${shown}%"
		BELOW+=("$name")
		;;
	unavailable)
		STRICT_CELL="⚠️ unavailable"
		UNAVAILABLE+=("$name")
		;;
	*)
		STRICT_CELL="${shown}"
		if is_measured "$raw"; then
			STRICT_CELL+="%"
		fi
		;;
	esac
}

# Join the arguments with ", ".
join_names() {
	local IFS=","
	local joined="$*"
	printf '%s' "${joined//,/, }"
}

strict_verdicts() {
	MET=()
	BELOW=()
	UNAVAILABLE=()
	# comment-safe: the threshold is compared as a number; the cell shows the sanitised text
	strict_cell lines "line coverage" "$LINES_RAW" "$LINES" "$THRESHOLD_LINES" "$LINES_THRESHOLD_TEXT"
	LINES_CELL="$STRICT_CELL"
	# comment-safe: the threshold is compared as a number; the cell shows the sanitised text
	strict_cell branches "branch coverage" "$BRANCHES_RAW" "$BRANCHES" "$THRESHOLD_BRANCHES" "$BRANCHES_THRESHOLD_TEXT"
	BRANCHES_CELL="$STRICT_CELL"
	# comment-safe: the threshold is compared as a number; the cell shows the sanitised text
	strict_cell functions "function coverage" "$FUNCTIONS_RAW" "$FUNCTIONS" "$THRESHOLD_FUNCTIONS" "$FUNCTIONS_THRESHOLD_TEXT"
	FUNCTIONS_CELL="$STRICT_CELL"
	# comment-safe: the threshold is compared as a number; the cell shows the sanitised text
	strict_cell statements "statement coverage" "$STATEMENTS_RAW" "$STATEMENTS" "$THRESHOLD_STATEMENTS" "$STATEMENTS_THRESHOLD_TEXT"
	STATEMENTS_CELL="$STRICT_CELL"
	COVERAGE_LINE="$LINES_CELL"
	PASSED=true
	if ((${#COMMENT_UNREADABLE[@]} > 0)); then
		PASSED=false
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="UNREADABLE"
		COVERAGE_STATUS="The coverage report has values that are not numbers; see the job log."
	elif ((${#BELOW[@]} + ${#UNAVAILABLE[@]} > 0)); then
		PASSED=false
		STATUS_EMOJI="⚠️"
		STATUS_TEXT="BELOW TARGET"
		((${#BELOW[@]} > 0)) || STATUS_TEXT="UNAVAILABLE"
		COVERAGE_STATUS=""
		if ((${#BELOW[@]} > 0)); then
			COVERAGE_STATUS="Below target: $(join_names "${BELOW[@]}")."
		fi
		if ((${#UNAVAILABLE[@]} > 0)); then
			COVERAGE_STATUS+="${COVERAGE_STATUS:+ }Not measured by this report, so not met: $(join_names "${UNAVAILABLE[@]}")."
		fi
	elif ((${#MET[@]} > 0)); then
		STATUS_EMOJI="✅"
		STATUS_TEXT="PASSED"
		COVERAGE_STATUS="Target met ($(join_names "${MET[@]}"))"
	else
		STATUS_EMOJI="ℹ️"
		STATUS_TEXT="RECORDED"
		COVERAGE_STATUS="No coverage threshold is configured."
	fi
}

if [[ "$STRICT_THRESHOLDS" == "true" ]]; then
	strict_verdicts
else
	legacy_verdicts
fi

{
	echo "lines=$LINES"
	echo "branches=$BRANCHES"
	echo "functions=$FUNCTIONS"
	echo "statements=$STATEMENTS"
} >>"$GITHUB_OUTPUT"

# Output pass status (grouped with metrics above if needed)
{
	echo "passed=$PASSED"
} >>"$GITHUB_OUTPUT"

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
