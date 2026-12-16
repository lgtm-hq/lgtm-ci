#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Generate test summary markdown for reusable test workflows
#
# Environment variables expected:
#   TESTS_PASSED - Number of tests passed
#   TESTS_FAILED - Number of tests failed
#   TESTS_TOTAL - Total number of tests
#   TESTS_SKIPPED - Number of tests skipped (optional; digits only, anything
#     else is ignored with a warning). Any rest of the total beyond passed,
#     failed and skipped is shown as "Other" (#1684)
#   TESTS_XFAILED, TESTS_XPASSED - Expected failures and unexpected passes
#     (optional, #1685; digits only, handled as TESTS_SKIPPED). Each has its
#     own row when above 0, and Other shows only what the total holds beyond
#     them; unexpected passes add a line under the table
#   RESULTS_EXPECTED_FAILURES_FILE - A results.v1 expected_failures object
#     (optional, #1685): listed in a collapsed block under the table, grouped
#     by reason and then by file (#1831), test ids and reasons sanitised
#     (docs/comment-sanitize.md)
#   RESULTS_UNEXPECTED_PASSES_FILE - A results.v1 unexpected_passes object
#     (optional, #1831): the test ids listed under the unexpected-pass
#     warning, sanitised, within their own byte budget ("and N more"). Without
#     it the warning gives the count only
#
# Layout (#1831): the results heading states the verdict over the tests that
# ran (passed + failed), "85 of 85 run passed (100%)", "3 of 88 run failed"
# or "No tests ran"; the table lists the outcome rows and ends with Total,
# their sum.
#   RESULTS_PARSE_STATUS - ok (default) when the counts were parsed; any other
#     value (missing, invalid, error) omits the metrics table (#1371)
#   RESULTS_INCOMPLETE - Reason the run was cut short (optional, #1531): the
#     comment says the results are incomplete instead of showing totals or a
#     coverage percentage
#   RESULTS_UNAVAILABLE - Why no test results exist for this run (optional,
#     #1787): the comment shows no counts and no coverage percentage, only
#     this sanitised reason; the status still follows JOB_RESULT
#   RESULTS_DOCUMENT_STATUS, RESULTS_EXIT_CODE - The results.v1 document's
#     status and exit_code (optional, #1787). A document that says failed while
#     no test failed (a nonzero tool exit, for example) shows status RUN FAILED
#     and says so on the build line, whatever JOB_RESULT says, beside its
#     accurate counts
#   RESULTS_STATE_FILE - (optional, #1787) receives verdict=passed (readable
#     counts, at least one passed and none failed), failed (a failed count, or a
#     failed document) or none (anything else: no tests run, only skipped or
#     Other, unreadable or unavailable counts), appended for
#     compose-coverage-summary.sh. A total left empty while other counts are
#     given is their sum, not 0
#   RESULTS_UNREADABLE_REASON - Why the counts could not be read (optional,
#     #1853): shown, sanitised, in place of "No test counts were parsed" when
#     RESULTS_PARSE_STATUS is not ok; ignored otherwise
#   COVERAGE_ENABLED - Whether coverage was requested (true|false; default false)
#   COVERAGE_PERCENT - Coverage percentage (optional, numeric without %)
#   COVERAGE_THRESHOLD - The single line coverage threshold the run's coverage
#     gate took (optional; empty or 0: none, shown as -, never as 0%)
#   COVERAGE_THRESHOLD_LINES, COVERAGE_THRESHOLD_BRANCHES,
#   COVERAGE_THRESHOLD_FUNCTIONS, COVERAGE_THRESHOLD_STATEMENTS - The
#     per-metric thresholds the gate enforced (optional, #1775; empty: not
#     configured; 0: a threshold of 0%). COVERAGE_THRESHOLD_LINES, when set,
#     is the line threshold whatever COVERAGE_THRESHOLD says. This summary
#     carries line coverage only: it lists the other thresholds as checked by
#     the gate and never as met here. A threshold that is not a number from
#     0 to 100 fails the script, as it fails the gate
#   JOB_RESULT - Job result (success/failure)
#   GITHUB_RUN_ID - GitHub Actions run ID
#   GITHUB_REPOSITORY - Repository name
#   GITHUB_SERVER_URL - GitHub server URL
#   TEST_SUITE_NAME - Display name for the test suite (optional; inserted as
#     sanitised text, as is RESULTS_INCOMPLETE: docs/comment-sanitize.md)
#   COMMENT_OUTPUT - Path to write the comment body to (optional)
#
# Outputs (when GITHUB_OUTPUT is set):
#   history-summary - One-line totals for the comment's run history (#1346)

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# Source shared libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

if [[ -f "$LIB_DIR/github/format.sh" ]]; then
	# shellcheck source=../lib/github/format.sh
	source "$LIB_DIR/github/format.sh"
fi

# shellcheck source=../lib/github/output.sh
source "$LIB_DIR/github/output.sh"

# shellcheck source=../lib/github/comment_sanitize.sh
source "$LIB_DIR/github/comment_sanitize.sh"

# Thresholds are resolved and judged as the coverage gate does (#1775).
# shellcheck source=../lib/testing/coverage/threshold.sh
source "$LIB_DIR/testing/coverage/threshold.sh"

# Defaults. A total left empty is not a measured 0 (#1787): it becomes the sum
# of the other counts once they are read, so an omitted total never discards
# them as exceeding it. A given total that does not fit keeps the rules below.
TOTAL_OMITTED="false"
_given_total="${TESTS_TOTAL:-}"
[[ -z "${_given_total//[[:space:]]/}" ]] && TOTAL_OMITTED="true"
TESTS_PASSED="${TESTS_PASSED:-0}"
TESTS_FAILED="${TESTS_FAILED:-0}"
TESTS_TOTAL="${TESTS_TOTAL:-0}"
RESULTS_DOCUMENT_STATUS="${RESULTS_DOCUMENT_STATUS:-}"
RESULTS_EXIT_CODE="${RESULTS_EXIT_CODE:-}"
[[ "$RESULTS_EXIT_CODE" =~ ^-?[0-9]{1,6}$ ]] || RESULTS_EXIT_CODE=""
TESTS_SKIPPED="${TESTS_SKIPPED:-0}"
# tests-skipped (#1684) takes plain digits only: a sign, decimal point, space
# or letter would otherwise be stripped into a plausible wrong number. The
# value is never echoed; the tests it named fall into Other.
if [[ ! "$TESTS_SKIPPED" =~ ^[0-9]+$ ]]; then
	echo "::warning::tests-skipped is not a whole number of tests; it is ignored" >&2
	TESTS_SKIPPED=0
fi
TESTS_XFAILED="${TESTS_XFAILED:-0}"
TESTS_XPASSED="${TESTS_XPASSED:-0}"
# tests-xfailed and tests-xpassed (#1685) follow the tests-skipped rule above.
if [[ ! "$TESTS_XFAILED" =~ ^[0-9]+$ ]]; then
	echo "::warning::tests-xfailed is not a whole number of tests; it is ignored" >&2
	TESTS_XFAILED=0
fi
if [[ ! "$TESTS_XPASSED" =~ ^[0-9]+$ ]]; then
	echo "::warning::tests-xpassed is not a whole number of tests; it is ignored" >&2
	TESTS_XPASSED=0
fi
RESULTS_EXPECTED_FAILURES_FILE="${RESULTS_EXPECTED_FAILURES_FILE:-}"
RESULTS_UNEXPECTED_PASSES_FILE="${RESULTS_UNEXPECTED_PASSES_FILE:-}"
COVERAGE_ENABLED="${COVERAGE_ENABLED:-false}"
COVERAGE_PERCENT="${COVERAGE_PERCENT:-}"
# The thresholds the gate enforced (#1775): COVERAGE_ENFORCED_LINES and its
# siblings are numbers from 0 to 100, or empty for a metric without one.
: "${COVERAGE_THRESHOLD:=}"
: "${COVERAGE_THRESHOLD_LINES:=}"
: "${COVERAGE_THRESHOLD_BRANCHES:=}"
: "${COVERAGE_THRESHOLD_FUNCTIONS:=}"
: "${COVERAGE_THRESHOLD_STATEMENTS:=}"
# comment-safe: checked as numbers from 0 to 100 or refused; never printed
coverage_thresholds_resolve "$COVERAGE_THRESHOLD" "$COVERAGE_THRESHOLD_LINES" "$COVERAGE_THRESHOLD_BRANCHES" "$COVERAGE_THRESHOLD_FUNCTIONS" "$COVERAGE_THRESHOLD_STATEMENTS" || exit 1
JOB_RESULT="${JOB_RESULT:-unknown}"
TEST_SUITE_NAME="${TEST_SUITE_NAME:-Shell Tests}"
RESULTS_PARSE_STATUS="${RESULTS_PARSE_STATUS:-ok}"
RESULTS_INCOMPLETE="${RESULTS_INCOMPLETE:-}"
RESULTS_UNAVAILABLE="${RESULTS_UNAVAILABLE:-}"
RESULTS_UNREADABLE_REASON="${RESULTS_UNREADABLE_REASON:-}"

# Untrusted text (#1676): the suite name is a caller input and the incomplete
# reason comes from a results document a test job wrote; the unavailable
# reason names a caller's artifact pattern. Only the sanitised copies are
# inserted into the comment.
mapfile -d '' _safe_text < <(printf '%s\0' "$TEST_SUITE_NAME" "$RESULTS_INCOMPLETE" "$RESULTS_UNAVAILABLE" \
	"$RESULTS_UNREADABLE_REASON" |
	comment_sanitize text --nul)
SUITE_NAME_TEXT="${_safe_text[0]-}"
INCOMPLETE_TEXT="${_safe_text[1]-}"
UNAVAILABLE_TEXT="${_safe_text[2]-}"
UNREADABLE_REASON_TEXT="${_safe_text[3]-}"

# Normalize COVERAGE_ENABLED to true|false (GitHub boolean inputs are strings)
case "${COVERAGE_ENABLED,,}" in
true | 1 | yes) COVERAGE_ENABLED="true" ;;
*) COVERAGE_ENABLED="false" ;;
esac

# Normalize numeric values to avoid arithmetic errors under set -euo pipefail
sanitize_int() {
	local value="$1"
	value="${value//[^0-9]/}"
	if [[ -z "$value" ]]; then
		echo "0"
	else
		echo "$value"
	fi
}

sanitize_decimal() {
	local value="$1"
	# Strip non-numeric/dot chars
	value="${value//[^0-9.]/}"
	# Extract first valid decimal pattern (e.g., "1.2.3" -> "1.2", ".." -> "0")
	if [[ "$value" =~ ^([0-9]*\.?[0-9]+) ]]; then
		echo "${BASH_REMATCH[1]}"
	else
		echo "0"
	fi
}

# A count that is not a plain whole number (surrounding spaces aside) is
# unreadable (#1676): no totals are shown, the status is never a pass, and
# the comment names the field.
comment_read_count TESTS_PASSED "passed" "${TESTS_PASSED//[[:space:]]/}"
comment_read_count TESTS_FAILED "failed" "${TESTS_FAILED//[[:space:]]/}"
comment_read_count TESTS_TOTAL "total" "${TESTS_TOTAL//[[:space:]]/}"
comment_read_count TESTS_SKIPPED "skipped" "${TESTS_SKIPPED//[[:space:]]/}"
comment_read_count TESTS_XFAILED "xfailed" "$TESTS_XFAILED"
comment_read_count TESTS_XPASSED "xpassed" "$TESTS_XPASSED"
COUNTS_UNREADABLE=${#COMMENT_UNREADABLE[@]}
COVERAGE_PROVIDED="true"
# "n/a" (lowercase) is the coverage-on-empty=not-applicable policy (#1373):
# no percent sign, no threshold verdict.
COVERAGE_NA="false"
if [[ "$COVERAGE_PERCENT" == "n/a" ]]; then
	COVERAGE_NA="true"
	COVERAGE_PERCENT=""
fi
if [[ -z "$COVERAGE_PERCENT" || "$COVERAGE_PERCENT" == "N/A" ]]; then
	COVERAGE_PROVIDED="false"
fi
COVERAGE_UNREADABLE="false"
if [[ "$COVERAGE_PROVIDED" == "true" ]]; then
	# A percentage that is not a plain number is unreadable, not 0% (#1676).
	comment_read_decimal COVERAGE_PERCENT "coverage" "${COVERAGE_PERCENT//[[:space:]]/}"
	if ((${#COMMENT_UNREADABLE[@]} > COUNTS_UNREADABLE)); then
		COVERAGE_PROVIDED="false"
		COVERAGE_UNREADABLE="true"
	elif ! awk -v p="$COVERAGE_PERCENT" 'BEGIN { exit !(p <= 100) }'; then
		# A number above 100 is no percentage: unreadable, never "Target met"
		# (#1692).
		echo "::warning::The report's coverage value is not a number; the comment says so" >&2
		COMMENT_UNREADABLE+=("coverage")
		COVERAGE_PROVIDED="false"
		COVERAGE_UNREADABLE="true"
	fi
fi
COVERAGE_PERCENT="$(sanitize_decimal "$COVERAGE_PERCENT")"
COVERAGE_DISPLAY="N/A"
if [[ "$COVERAGE_NA" == "true" ]]; then
	COVERAGE_DISPLAY="n/a"
fi
if [[ "$COVERAGE_PROVIDED" == "true" ]]; then
	COVERAGE_DISPLAY="${COVERAGE_PERCENT}%"
fi
if [[ "$COVERAGE_UNREADABLE" == "true" ]]; then
	COVERAGE_DISPLAY="unreadable"
fi
# #1531: a cut-short run has no trustworthy percentage, even a partial one.
if [[ -n "$RESULTS_INCOMPLETE" ]]; then
	COVERAGE_PROVIDED="false"
	COVERAGE_NA="false"
	COVERAGE_DISPLAY="incomplete"
fi
# #1787: no results at all means no percentage either.
if [[ -n "$RESULTS_UNAVAILABLE" ]]; then
	COVERAGE_PROVIDED="false"
	COVERAGE_NA="false"
	COVERAGE_DISPLAY="unavailable"
fi

# comment_read_count (above) leaves every count in plain decimal with at most
# nine digits (#1684, #1676): no later test reads 08 as octal, the comment
# shows 8, and the sums below cannot overflow. A longer or malformed count is
# unreadable there, which shows no totals at all.
COUNTS_BOUNDED="true"
if [[ "$TOTAL_OMITTED" == "true" ]] && ((COUNTS_UNREADABLE == 0)); then
	TESTS_TOTAL=$((TESTS_PASSED + TESTS_FAILED + TESTS_SKIPPED + TESTS_XFAILED + TESTS_XPASSED))
fi

# Expected failures and unexpected passes that do not fit in the total
# (#1702): passed + failed + skipped + xfailed + xpassed above total cannot be
# shown as rows that add up. The caller's total, passed, failed and skipped
# stay as given; the two new counts are ignored with one warning that names
# the inputs (never the values), and the rest of the total shows as Other,
# as an ignored tests-skipped does.
if ((COUNTS_UNREADABLE == 0 && TESTS_XFAILED + TESTS_XPASSED > 0)) &&
	((TESTS_PASSED + TESTS_FAILED + TESTS_SKIPPED + TESTS_XFAILED + TESTS_XPASSED > TESTS_TOTAL)); then
	echo "::warning::tests-xfailed and tests-xpassed add up to more than tests-total leaves after passed, failed and skipped; they are ignored" >&2
	TESTS_XFAILED=0
	TESTS_XPASSED=0
fi

# Counts are only trustworthy when the parser produced them (#1371). A parser
# that ran and found nothing on a green job is "no tests", not a pass. A
# cut-short run (#1531) counted only part of its tests. A run without any
# results (#1787) counted nothing.
COUNTS_AVAILABLE="true"
if [[ "$RESULTS_PARSE_STATUS" != "ok" || -n "$RESULTS_INCOMPLETE" || -n "$RESULTS_UNAVAILABLE" ]] ||
	((COUNTS_UNREADABLE > 0)); then
	COUNTS_AVAILABLE="false"
fi
# The verdict compose-coverage-summary.sh reads (#1787), from these same
# validated counts: a readable failed count is authoritative, as is a failed
# document; a pass needs readable counts with at least one passed test.
TEST_VERDICT="none"
if [[ " ${COMMENT_UNREADABLE[*]} " != *" failed "* ]] && ((TESTS_FAILED > 0)); then
	TEST_VERDICT="failed"
elif [[ "$RESULTS_DOCUMENT_STATUS" == "failed" ]]; then
	TEST_VERDICT="failed"
elif [[ "$COUNTS_AVAILABLE" == "true" ]] && ((TESTS_PASSED > 0 && TESTS_FAILED == 0)); then
	TEST_VERDICT="passed"
fi
if [[ -n "${RESULTS_STATE_FILE:-}" ]]; then
	printf 'verdict=%s\n' "$TEST_VERDICT" >>"$RESULTS_STATE_FILE"
fi
# A failed document with no failed test (#1787), e.g. a nonzero tool exit.
RUN_FAILED="false"
if [[ "$RESULTS_DOCUMENT_STATUS" == "failed" ]] && ((TESTS_FAILED == 0)); then
	RUN_FAILED="true"
fi

NO_TESTS="false"
if [[ "$COUNTS_AVAILABLE" == "true" && "$TESTS_TOTAL" -eq 0 &&
	"$TESTS_FAILED" -eq 0 && "$JOB_RESULT" == "success" ]]; then
	NO_TESTS="true"
fi

# Determine basic test status
if [[ -n "$RESULTS_UNAVAILABLE" ]]; then
	TEST_STATUS_TEXT="⚠️ Test results unavailable"
elif ((COUNTS_UNREADABLE > 0)); then
	TEST_STATUS_TEXT="⚠️ Test counts unreadable"
elif [[ "$TESTS_FAILED" -gt 0 ]]; then
	TEST_STATUS_TEXT="❌ Tests failed"
elif [[ "$RUN_FAILED" == "true" ]]; then
	TEST_STATUS_TEXT="❌ The test run failed${RESULTS_EXIT_CODE:+ (exit code ${RESULTS_EXIT_CODE})} with no failed test"
elif [[ -n "$RESULTS_INCOMPLETE" ]]; then
	TEST_STATUS_TEXT="⚠️ Test counts incomplete"
elif [[ "$TESTS_TOTAL" -gt 0 ]]; then
	TEST_STATUS_TEXT="✅ Tests passed"
elif [[ "$NO_TESTS" == "true" ]]; then
	TEST_STATUS_TEXT="⚠️ No tests ran"
elif [[ "$COUNTS_AVAILABLE" != "true" ]]; then
	TEST_STATUS_TEXT="⚠️ Test counts unavailable"
elif [[ "$JOB_RESULT" == "success" ]]; then
	TEST_STATUS_TEXT="✅ Tests passed"
else
	TEST_STATUS_TEXT="⚠️ Tests unknown"
fi

# Coverage status using shared library if available (only when coverage was requested)
COVERAGE_STATUS="Coverage unavailable"
COVERAGE_EMOJI="⚠️"
COVERAGE_BELOW_THRESHOLD="false"
if [[ "$COVERAGE_ENABLED" == "true" ]]; then
	if [[ "$COVERAGE_PROVIDED" == "true" ]]; then
		# Normalize coverage: strip decimals for comparison, defaulting to 0 if empty
		COVERAGE_NUMERIC="$(sanitize_int "${COVERAGE_PERCENT%.*}")"
		if [[ -n "$COVERAGE_ENFORCED_LINES" ]]; then
			# The gate's verdict (#1775): the percentage as reported against
			# the threshold as set, never truncated copies of either.
			COVERAGE_MET="false"
			COVERAGE_VERDICT="$(coverage_metric_verdict "$COVERAGE_PERCENT" "$COVERAGE_ENFORCED_LINES")"
			if [[ "$COVERAGE_VERDICT" == "met" ]]; then
				COVERAGE_MET="true"
			fi
			# The traffic light follows that verdict, compared as decimals:
			# no shell arithmetic reads a threshold or a percentage (a
			# zero-padded 085 is not octal), and a miss by a fraction is
			# never green. With the shared library, as score_emoji was.
			if declare -f score_emoji &>/dev/null; then
				COVERAGE_EMOJI="$(coverage_verdict_emoji "$COVERAGE_VERDICT" "$COVERAGE_PERCENT" "$COVERAGE_ENFORCED_LINES")"
			else
				# Fallback emoji logic
				if [[ "$COVERAGE_MET" == "true" ]]; then
					COVERAGE_EMOJI="✅"
				else
					COVERAGE_EMOJI="⚠️"
				fi
			fi

			if [[ "$COVERAGE_MET" == "true" ]]; then
				COVERAGE_STATUS="Target met (>=${COVERAGE_ENFORCED_LINES}%)"
			else
				COVERAGE_STATUS="Below target (<${COVERAGE_ENFORCED_LINES}%)"
				COVERAGE_BELOW_THRESHOLD="true"
			fi
		else
			COVERAGE_STATUS="Coverage recorded"
			COVERAGE_EMOJI="ℹ️"
		fi
	elif [[ -n "$RESULTS_UNAVAILABLE" ]]; then
		COVERAGE_STATUS="No percentage published: test results unavailable"
	elif [[ -n "$RESULTS_INCOMPLETE" ]]; then
		COVERAGE_STATUS="No percentage published: ${INCOMPLETE_TEXT}"
	elif [[ "$COVERAGE_NA" == "true" ]]; then
		COVERAGE_STATUS="Not applicable: no instrumented lines"
		COVERAGE_EMOJI="ℹ️"
	elif [[ "$TESTS_FAILED" -gt 0 ]]; then
		COVERAGE_STATUS="Unable to retrieve coverage: coverage collection was skipped because tests failed."
	else
		COVERAGE_STATUS="Unable to retrieve coverage: coverage report was not generated."
	fi
fi

# Determine overall status based on JOB_RESULT first, then tests/coverage
# JOB_RESULT may be "failure" due to coverage threshold even when tests pass
if [[ "$JOB_RESULT" == "cancelled" ]]; then
	STATUS_EMOJI="⏭️"
	STATUS_TEXT="CANCELLED"
elif [[ "$JOB_RESULT" == "skipped" ]]; then
	STATUS_EMOJI="⏭️"
	STATUS_TEXT="SKIPPED"
elif [[ "$JOB_RESULT" == "neutral" ]]; then
	STATUS_EMOJI="⏭️"
	STATUS_TEXT="NEUTRAL"
elif [[ "$JOB_RESULT" == "failure" && "$TESTS_FAILED" -eq 0 && "$COVERAGE_BELOW_THRESHOLD" == "true" ]]; then
	STATUS_EMOJI="⚠️"
	STATUS_TEXT="$COVERAGE_STATUS"
elif [[ "$JOB_RESULT" == "failure" ]] || [[ "$TESTS_FAILED" -gt 0 ]]; then
	STATUS_EMOJI="❌"
	STATUS_TEXT="FAILED"
elif [[ "$RUN_FAILED" == "true" ]]; then
	# The document's failed conclusion, shown apart from its counts (#1787).
	STATUS_EMOJI="❌"
	STATUS_TEXT="RUN FAILED"
elif [[ "$NO_TESTS" == "true" ]]; then
	STATUS_EMOJI="⚠️"
	STATUS_TEXT="NO TESTS"
elif [[ "$COUNTS_AVAILABLE" != "true" ]]; then
	# A green job whose counts could not be parsed is not a verified pass.
	STATUS_EMOJI="⚠️"
	STATUS_TEXT="NO COUNTS"
elif [[ "$TESTS_TOTAL" -gt 0 ]] && [[ "$TESTS_FAILED" -eq 0 ]]; then
	STATUS_EMOJI="✅"
	STATUS_TEXT="PASSED"
elif [[ "$JOB_RESULT" == "success" ]] && [[ "$TESTS_FAILED" -eq 0 ]]; then
	STATUS_EMOJI="✅"
	STATUS_TEXT="PASSED"
else
	STATUS_EMOJI="⚠️"
	STATUS_TEXT="UNKNOWN"
fi

# Build and commit metadata are best-effort when running outside GitHub Actions.
BUILD_URL=""
if declare -f get_github_actions_run_url &>/dev/null; then
	BUILD_URL=$(get_github_actions_run_url || true)
fi
COMMIT_LINE="- **Commit:** unknown"
if declare -f format_github_commit_line &>/dev/null; then
	COMMIT_LINE=$(format_github_commit_line)
fi
BUILD_LINK_BLOCK=""
if [[ -n "$BUILD_URL" ]]; then
	BUILD_LINK_BLOCK="

---

[View full build details](${BUILD_URL})"
fi

# Tests that ran are those that passed or failed (#1684); the heading states
# the verdict over them (#1831).
TESTS_RAN=0
PASS_RATE=0
TESTS_OTHER=0
TESTS_ROWS_TOTAL=0
if [[ "$COUNTS_BOUNDED" == "true" ]]; then
	TESTS_RAN=$((TESTS_PASSED + TESTS_FAILED))
	if [[ "$TESTS_RAN" -gt 0 ]]; then
		PASS_RATE=$((TESTS_PASSED * 100 / TESTS_RAN))
	fi
	# Tests the total counts that are neither passed, failed, skipped, an
	# expected failure nor an unexpected pass (#1685). Never negative.
	TESTS_OTHER=$((TESTS_TOTAL - TESTS_RAN - TESTS_SKIPPED - TESTS_XFAILED - TESTS_XPASSED))
	if [[ "$TESTS_OTHER" -lt 0 ]]; then
		TESTS_OTHER=0
	fi
	# The Total row is the sum of the rows above it (#1831): the caller's
	# total plus nothing, unless the rows hold more than it (a total that
	# leaves out skipped tests, tests-total-excludes-skipped).
	TESTS_ROWS_TOTAL=$((TESTS_RAN + TESTS_SKIPPED + TESTS_XFAILED + TESTS_XPASSED + TESTS_OTHER))
fi

# Expected failures with their reasons (#1685), from a results.v1 document.
# Test ids and reasons are untrusted: each goes through the sanitiser, ids as
# code spans and reasons as text. The list stays within the schema's 50
# entries even when the file does not, and within a size budget (#1702):
# sanitising expands text (`<` becomes `&lt;`, `@a` gains an entity), and a
# body over GitHub's limit (262,144 bytes) is replaced by a notice with no
# result (#1705). So the comment shows at most XFAIL_SHOW_CHARS of each
# file, test name and reason (the document keeps 500), and stops adding tests
# once the rendered list would pass XFAIL_BUDGET_BYTES, measured after
# sanitising; every entry not shown is counted in "and N more". The table,
# the status and the closing </details> are never cut.
#
# Grouping (#1831): the entries are grouped by exact reason, the largest
# group first (ties in report order), then by file (the id before its first
# "::") in report order. The directory prefix every file shares is dropped,
# and so is a parametrize id ("[...]" at the end) that two or more listed
# file-qualified tests all share. Bare ids are listed unchanged and excluded from the comparison.
XFAIL_LIST=""
XFAIL_MAX_TESTS=50
XFAIL_SHOW_CHARS=200
XFAIL_BUDGET_BYTES=20000
# Byte length of $1, through wc: bytes are the upper bound of the characters
# GitHub counts, and changing LC_ALL inside a function crashed bash 5.3 now
# and then (#1702).
_xfail_bytes() {
	printf '%s' "$1" | wc -c | tr -d ' '
}
# The listed entries in render order, as a JSON array of
# {group, count, reason, file, name}: group numbers the reason groups from 0
# and count is the size of the entry's group.
# shellcheck disable=SC2016 # jq program, $max is a jq variable
_XFAIL_GROUP_JQ='
def text: if type == "string" then gsub("\u0000"; "") else "" end;
def lcp: if length == 0 then "" else
	reduce .[1:][] as $s (.[0];
		. as $p
		| ([($p | length), ($s | length)] | min) as $n
		| (first(range(0; $n) | select($p[.:. + 1] != $s[.:. + 1])) // $n) as $k
		| $p[:$k])
	end;
[(.tests // [])[:$max][] | {id: (.id | text), reason: (.reason | text)}]
| to_entries
| map({order: .key, reason: .value.reason}
	+ (.value.id | if index("::") then {file: .[:index("::")], name: .[index("::") + 2:]}
		else {file: "", name: .} end))
| ([.[].file | select(. != "")] | lcp) as $common
| ($common | if rindex("/") then .[:rindex("/") + 1] else "" end) as $prefix
| [ .[] | select(.file != "") | .name
	| if index("[") and endswith("]") then .[index("["):] else null end ] as $params
| (if ($params | length) >= 2 and ($params | unique | length) == 1 then $params[0] // "" else "" end) as $param
| map(if .file != "" and ($prefix | length) > 0 and (.file | length) > ($prefix | length)
		then .file |= .[($prefix | length):] else . end
	| if .file != "" and $param != "" and (.name | endswith($param)) and (.name | length) > ($param | length)
		then .name |= .[:(length - ($param | length))] else . end)
| group_by(.reason)
| map({first: (map(.order) | min), count: length, entries: .})
| sort_by(-.count, .first)
| to_entries
| map(.key as $group | .value.count as $count
	| .value.entries
	| (map(.file) | reduce .[] as $f ([]; if index([$f]) then . else . + [$f] end)) as $files
	| sort_by(.file as $f | ($files | index($f)), .order)
	| map({group: $group, count: $count, reason, file, name}))
| add // []'
if [[ -n "$RESULTS_EXPECTED_FAILURES_FILE" && -f "$RESULTS_EXPECTED_FAILURES_FILE" ]]; then
	# A variable, not a file: the list reaches jq only through a pipe (#1702).
	XFAIL_ORDERED="$(jq -c --argjson max "$XFAIL_MAX_TESTS" "$_XFAIL_GROUP_JQ" \
		"$RESULTS_EXPECTED_FAILURES_FILE" 2>/dev/null)" || XFAIL_ORDERED='[]'
	mapfile -t XFAIL_GROUPS < <(jq -r '.[] | "\(.group) \(.count)"' <<<"$XFAIL_ORDERED")
	mapfile -d '' XFAIL_REASONS < <(jq -j '.[] | .reason + "\u0000"' <<<"$XFAIL_ORDERED" |
		comment_sanitize text --nul --max "$XFAIL_SHOW_CHARS")
	mapfile -d '' XFAIL_FILES < <(jq -j '.[] | .file + "\u0000"' <<<"$XFAIL_ORDERED")
	mapfile -d '' XFAIL_FILES_SHOWN < <(jq -j '.[] | .file + "\u0000"' <<<"$XFAIL_ORDERED" |
		comment_sanitize code --nul --max "$XFAIL_SHOW_CHARS")
	mapfile -d '' XFAIL_NAMES < <(jq -j '.[] | .name + "\u0000"' <<<"$XFAIL_ORDERED" |
		comment_sanitize code --nul --max "$XFAIL_SHOW_CHARS")
	XFAIL_LISTED=${#XFAIL_NAMES[@]}
	comment_read_count XFAIL_REASON_COUNT "expected_failures reasons" \
		"$(jq -r 'map(.group) | unique | length' <<<"$XFAIL_ORDERED")"
	comment_read_count XFAIL_OMITTED "expected_failures.omitted" \
		"$(jq -r --argjson max "$XFAIL_MAX_TESTS" '(.omitted // 0) + ([((.tests // []) | length) - $max, 0] | max)' \
			"$RESULTS_EXPECTED_FAILURES_FILE" 2>/dev/null)"
	if ((XFAIL_LISTED > 0 || XFAIL_OMITTED > 0)); then
		XFAIL_ENTRIES=$((XFAIL_LISTED + XFAIL_OMITTED))
		XFAIL_SUMMARY="Expected failures: ${XFAIL_ENTRIES} test"
		((XFAIL_ENTRIES == 1)) || XFAIL_SUMMARY+="s"
		if ((XFAIL_REASON_COUNT > 0)); then
			XFAIL_SUMMARY+=", ${XFAIL_REASON_COUNT} reason"
			((XFAIL_REASON_COUNT == 1)) || XFAIL_SUMMARY+="s"
			if ((XFAIL_OMITTED > 0)); then
				XFAIL_SUMMARY+=" in the ${XFAIL_LISTED} listed"
			fi
		fi
		XFAIL_LIST="<details>
<summary>${XFAIL_SUMMARY}</summary>
"
		XFAIL_USED=$(_xfail_bytes "$XFAIL_LIST")
		XFAIL_SHOWN=0
		XFAIL_LAST_GROUP=""
		XFAIL_LAST_FILE=""
		for ((i = 0; i < XFAIL_LISTED; i++)); do
			XFAIL_GROUP="${XFAIL_GROUPS[i]%% *}"
			XFAIL_PIECE=""
			if [[ "$XFAIL_GROUP" != "$XFAIL_LAST_GROUP" ]]; then
				XFAIL_REASON_SHOWN="*No reason given*"
				if [[ -n "${XFAIL_REASONS[i]-}" ]]; then
					XFAIL_REASON_SHOWN="**${XFAIL_REASONS[i]}**"
				fi
				comment_read_count XFAIL_GROUP_SIZE "expected_failures group size" "${XFAIL_GROUPS[i]#* }"
				XFAIL_PIECE+=$'\n'"- ${XFAIL_REASON_SHOWN} (${XFAIL_GROUP_SIZE})"
			fi
			if [[ "$XFAIL_GROUP" != "$XFAIL_LAST_GROUP" || "${XFAIL_FILES[i]-}" != "$XFAIL_LAST_FILE" ]]; then
				XFAIL_PIECE+=$'\n'"  - "
				if [[ -n "${XFAIL_FILES[i]-}" ]]; then
					XFAIL_PIECE+="${XFAIL_FILES_SHOWN[i]-}: "
				fi
			else
				XFAIL_PIECE+=", "
			fi
			XFAIL_PIECE+="${XFAIL_NAMES[i]-}"
			XFAIL_PIECE_BYTES=$(_xfail_bytes "$XFAIL_PIECE")
			if ((XFAIL_USED + XFAIL_PIECE_BYTES > XFAIL_BUDGET_BYTES)); then
				break
			fi
			XFAIL_LIST+="$XFAIL_PIECE"
			XFAIL_USED=$((XFAIL_USED + XFAIL_PIECE_BYTES))
			XFAIL_SHOWN=$((XFAIL_SHOWN + 1))
			XFAIL_LAST_GROUP="$XFAIL_GROUP"
			XFAIL_LAST_FILE="${XFAIL_FILES[i]-}"
		done
		XFAIL_MORE=$((XFAIL_OMITTED + XFAIL_LISTED - XFAIL_SHOWN))
		if ((XFAIL_MORE > 0)); then
			XFAIL_LIST+=$'\n'"- and ${XFAIL_MORE} more"
		fi
		# A matrix aggregate lists the same test (same id and reason) from
		# several legs once, so the list can hold fewer entries than the
		# Expected failures count (#1702).
		if ((XFAIL_LISTED + XFAIL_OMITTED < TESTS_XFAILED)); then
			XFAIL_LIST+=$'\n\n'"The same test failing as expected on several matrix legs is listed once."
		fi
		XFAIL_LIST+=$'\n\n'"</details>"
	fi
fi

# Unexpected passes by id (#1831), from a results.v1 document, listed under
# the warning. The ids are untrusted and are sanitised as code spans. As for
# the expected failures, at most the schema's 50 entries are read, each shown
# to XPASS_SHOW_CHARS, and the list stops before it passes XPASS_BUDGET_BYTES,
# measured after sanitising; every id not shown is counted in "and N more".
# Only shown with the warning (TESTS_XPASSED above 0).
XPASS_LIST=""
XPASS_MAX_TESTS=50
XPASS_SHOW_CHARS=200
XPASS_BUDGET_BYTES=10000
if [[ -n "$RESULTS_UNEXPECTED_PASSES_FILE" && -f "$RESULTS_UNEXPECTED_PASSES_FILE" ]] &&
	((TESTS_XPASSED > 0)); then
	mapfile -d '' XPASS_IDS < <(jq -j --argjson max "$XPASS_MAX_TESTS" '
		(.tests // [])[:$max][]
		| (.id | if type == "string" then gsub("\u0000"; "") else "" end)
		| select(length > 0) | . + "\u0000"' "$RESULTS_UNEXPECTED_PASSES_FILE" 2>/dev/null |
		comment_sanitize code --nul --max "$XPASS_SHOW_CHARS")
	XPASS_LISTED=${#XPASS_IDS[@]}
	comment_read_count XPASS_OMITTED "unexpected_passes.omitted" \
		"$(jq -r --argjson max "$XPASS_MAX_TESTS" \
			'(.omitted // 0) + ([((.tests // []) | length) - $max, 0] | max)' \
			"$RESULTS_UNEXPECTED_PASSES_FILE" 2>/dev/null)"
	if ((XPASS_LISTED > 0)); then
		XPASS_USED=0
		XPASS_SHOWN=0
		for ((i = 0; i < XPASS_LISTED; i++)); do
			XPASS_PIECE="- ${XPASS_IDS[i]}"$'\n'
			XPASS_PIECE_BYTES=$(_xfail_bytes "$XPASS_PIECE")
			if ((XPASS_USED + XPASS_PIECE_BYTES > XPASS_BUDGET_BYTES)); then
				break
			fi
			XPASS_LIST+="$XPASS_PIECE"
			XPASS_USED=$((XPASS_USED + XPASS_PIECE_BYTES))
			XPASS_SHOWN=$((XPASS_SHOWN + 1))
		done
		XPASS_MORE=$((XPASS_OMITTED + XPASS_LISTED - XPASS_SHOWN))
		if ((XPASS_MORE > 0)); then
			XPASS_LIST+="- and ${XPASS_MORE} more"$'\n'
		fi
		XPASS_LIST="${XPASS_LIST%$'\n'}"
		# Fewer named than counted: a matrix aggregate names a test that
		# passed on several legs once, and a leg whose report only counts
		# its unexpected passes names none.
		if ((XPASS_LISTED + XPASS_OMITTED < TESTS_XPASSED)); then
			XPASS_UNNAMED=$((TESTS_XPASSED - XPASS_LISTED - XPASS_OMITTED))
			XPASS_LIST+=$'\n\n'"${XPASS_UNNAMED} more counted but not listed: a test passing on several matrix legs is listed once, and a report that only counts them names none."
		fi
	fi
fi

# A metric without a threshold shows -, never 0% (#1775).
COVERAGE_THRESHOLD_DISPLAY="-"
if [[ -n "$COVERAGE_ENFORCED_LINES" ]]; then
	COVERAGE_THRESHOLD_DISPLAY="${COVERAGE_ENFORCED_LINES}%"
fi
if [[ "$COVERAGE_NA" == "true" ]]; then
	COVERAGE_THRESHOLD_DISPLAY="n/a"
fi
# The gate's other thresholds (#1775): this summary has line coverage only,
# so it names them and where they were checked, never claiming them met.
OTHER_THRESHOLDS=""
if [[ -n "$COVERAGE_ENFORCED_BRANCHES" ]]; then
	OTHER_THRESHOLDS+="branches >= ${COVERAGE_ENFORCED_BRANCHES}%"
fi
if [[ -n "$COVERAGE_ENFORCED_FUNCTIONS" ]]; then
	OTHER_THRESHOLDS+="${OTHER_THRESHOLDS:+, }functions >= ${COVERAGE_ENFORCED_FUNCTIONS}%"
fi
if [[ -n "$COVERAGE_ENFORCED_STATEMENTS" ]]; then
	OTHER_THRESHOLDS+="${OTHER_THRESHOLDS:+, }statements >= ${COVERAGE_ENFORCED_STATEMENTS}%"
fi
OTHER_THRESHOLDS_ROW=""
if [[ -n "$OTHER_THRESHOLDS" ]]; then
	OTHER_THRESHOLDS_ROW="
| **Other thresholds** | ${OTHER_THRESHOLDS}: checked by the test job's coverage gate, not shown in this summary |"
fi

# Results heading (#1831): the verdict over the tests that ran, or why there
# are no counts. The table is omitted without parsed counts.
if [[ -n "$RESULTS_UNAVAILABLE" ]]; then
	RESULTS_HEADING="Test results unavailable"
elif ((COUNTS_UNREADABLE > 0)); then
	RESULTS_HEADING="Test counts unreadable"
elif [[ -n "$RESULTS_INCOMPLETE" ]]; then
	RESULTS_HEADING="Test results incomplete"
elif [[ "$COUNTS_AVAILABLE" != "true" ]]; then
	RESULTS_HEADING="Test counts unavailable"
elif [[ "$TESTS_RAN" -eq 0 ]]; then
	RESULTS_HEADING="No tests ran"
elif [[ "$TESTS_FAILED" -gt 0 ]]; then
	RESULTS_HEADING="${TESTS_FAILED} of ${TESTS_RAN} run failed"
else
	RESULTS_HEADING="${TESTS_PASSED} of ${TESTS_RAN} run passed (${PASS_RATE}%)"
fi
if [[ -n "$RESULTS_UNAVAILABLE" ]]; then
	RESULTS_SECTION="No test results are available: ${UNAVAILABLE_TEXT}. No counts are shown (see the job log)"
elif [[ -n "$RESULTS_INCOMPLETE" ]]; then
	RESULTS_SECTION="No totals shown: ${INCOMPLETE_TEXT} (see the job log)"
elif [[ "$COUNTS_AVAILABLE" != "true" && -n "$UNREADABLE_REASON_TEXT" ]]; then
	RESULTS_SECTION="No test counts were parsed for this run: ${UNREADABLE_REASON_TEXT} (see the job log)"
elif [[ "$COUNTS_AVAILABLE" != "true" ]]; then
	RESULTS_SECTION="No test counts were parsed for this run (see the job log)"
else
	# Outcome rows, then Total as their sum (#1831). Passed, Failed and
	# Skipped always show; the others only when above 0.
	OPTIONAL_ROWS=""
	if [[ "$TESTS_XFAILED" -gt 0 ]]; then
		OPTIONAL_ROWS+=$'\n'"| Expected failures | ${TESTS_XFAILED} |"
	fi
	if [[ "$TESTS_XPASSED" -gt 0 ]]; then
		OPTIONAL_ROWS+=$'\n'"| Unexpected passes | ${TESTS_XPASSED} |"
	fi
	if [[ "$TESTS_OTHER" -gt 0 ]]; then
		OPTIONAL_ROWS+=$'\n'"| Other | ${TESTS_OTHER} |"
	fi
	RESULTS_SECTION="$(
		cat <<EOF
| Outcome | Tests |
|---------|-------|
| Passed | ${TESTS_PASSED} |
| Failed | ${TESTS_FAILED} |
| Skipped | ${TESTS_SKIPPED} |${OPTIONAL_ROWS}
| **Total** | **${TESTS_ROWS_TOTAL}** |
EOF
	)"
	if [[ "$TESTS_XPASSED" -eq 1 ]]; then
		RESULTS_SECTION+=$'\n\n'"⚠️ 1 test marked as an expected failure passed. If it passes consistently, remove its marker."
	elif [[ "$TESTS_XPASSED" -gt 1 ]]; then
		RESULTS_SECTION+=$'\n\n'"⚠️ ${TESTS_XPASSED} tests marked as expected failures passed. If one passes consistently, remove its marker."
	fi
	if [[ -n "$XPASS_LIST" ]]; then
		RESULTS_SECTION+=$'\n\n'"$XPASS_LIST"
	fi
	if [[ -n "$XFAIL_LIST" ]]; then
		RESULTS_SECTION+=$'\n\n'"$XFAIL_LIST"
	fi
fi
if ((${#COMMENT_UNREADABLE[@]} > 0)); then
	RESULTS_SECTION+=$'\n\n'"$(comment_unreadable_lines)"
fi

COVERAGE_SECTION=""
if [[ "$COVERAGE_ENABLED" == "true" ]]; then
	COVERAGE_SECTION="$(
		cat <<EOF


**Coverage:** ${COVERAGE_EMOJI} ${COVERAGE_DISPLAY}

**Status:** ${COVERAGE_STATUS}
EOF
	)"
	COVERAGE_TABLE_SECTION="$(
		cat <<EOF

### 📊 Code Coverage

| Metric | Value |
|--------|-------|
| **Line Coverage** | ${COVERAGE_DISPLAY} ${COVERAGE_EMOJI} |
| **Threshold** | ${COVERAGE_THRESHOLD_DISPLAY} |
| **Status** | ${COVERAGE_STATUS} |${OTHER_THRESHOLDS_ROW}

### 📋 Coverage Details
- **Generated:** $(date -u +%Y-%m-%d)
${COMMIT_LINE}
EOF
	)"
else
	# Soft guard for direct callers that pass a percent without opting in
	if [[ "$COVERAGE_PROVIDED" == "true" ]]; then
		msg="COVERAGE_PERCENT is set but COVERAGE_ENABLED=false; coverage sections omitted. Pass coverage-enabled: true to include them."
		if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
			github_annotation "::warning::${msg}"
		else
			echo "WARNING: ${msg}" >&2
		fi
	fi
	COVERAGE_TABLE_SECTION="$(
		cat <<EOF

### 📋 Run Details
- **Generated:** $(date -u +%Y-%m-%d)
${COMMIT_LINE}
EOF
	)"
fi

# Generate comment in py-lintro style
COMMENT_BODY="$(
	cat <<EOF
## 🧪 ${SUITE_NAME_TEXT} Report

This PR has been analyzed using **lgtm-ci** - our reusable test workflow.

### 📊 Status: ${STATUS_EMOJI} ${STATUS_TEXT}

**Build:** ${TEST_STATUS_TEXT}${COVERAGE_SECTION}

### 🧪 ${RESULTS_HEADING}

${RESULTS_SECTION}
${COVERAGE_TABLE_SECTION}
${BUILD_LINK_BLOCK}

<sub>Generated by ${SUITE_NAME_TEXT} workflow</sub>
EOF
)"

# Totals line shown on this run's entry once the comment archives it (#1346).
if [[ -n "$RESULTS_UNAVAILABLE" ]]; then
	HISTORY_SUMMARY="results unavailable"
elif [[ -n "$RESULTS_INCOMPLETE" ]]; then
	HISTORY_SUMMARY="incomplete"
elif [[ "$COUNTS_AVAILABLE" != "true" ]]; then
	HISTORY_SUMMARY="no counts"
elif [[ "$NO_TESTS" == "true" ]]; then
	HISTORY_SUMMARY="0 tests"
else
	HISTORY_SUMMARY="${TESTS_PASSED} passed, ${TESTS_FAILED} failed"
	if [[ "$TESTS_SKIPPED" -gt 0 ]]; then
		HISTORY_SUMMARY+=", ${TESTS_SKIPPED} skipped"
	fi
	if [[ "$TESTS_XFAILED" -eq 1 ]]; then
		HISTORY_SUMMARY+=", 1 expected failure"
	elif [[ "$TESTS_XFAILED" -gt 1 ]]; then
		HISTORY_SUMMARY+=", ${TESTS_XFAILED} expected failures"
	fi
	if [[ "$TESTS_XPASSED" -eq 1 ]]; then
		HISTORY_SUMMARY+=", 1 unexpected pass"
	elif [[ "$TESTS_XPASSED" -gt 1 ]]; then
		HISTORY_SUMMARY+=", ${TESTS_XPASSED} unexpected passes"
	fi
	if [[ "$TESTS_OTHER" -gt 0 ]]; then
		HISTORY_SUMMARY+=", ${TESTS_OTHER} other"
	fi
fi
if [[ "$COVERAGE_ENABLED" == "true" && "$COVERAGE_PROVIDED" == "true" ]]; then
	HISTORY_SUMMARY+=" · ${COVERAGE_DISPLAY} cov"
fi
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
	set_github_output history-summary "${HISTORY_SUMMARY}"
fi

if [[ -n "${COMMENT_OUTPUT:-}" ]]; then
	printf '%s\n' "$COMMENT_BODY" >"$COMMENT_OUTPUT"
else
	printf '%s\n' "$COMMENT_BODY"
fi
