#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail-closed checks of the pytest-results action around the shared
# parse step of run-pytest.sh (#1834)
#
# The pytest-results action turns a pytest JSON report that the caller wrote
# into a validated results.v1 document. The document itself is written by
# `run-pytest.sh` with STEP=parse, the same code path the run-pytest action
# and reusable-test-python.yml use, so their output stays byte-identical.
# That parse step only warns about a missing file and records the run as
# `error`; this action must fail instead. The two steps here run before and
# after it:
#
#   check  - every input names a usable file: the report is exactly one JSON
#            object with a pytest-json-report `summary` whose counts are whole
#            numbers and whose `total` is the sum of its outcome counts; the
#            optional JUnit report is a JUnit file the case reader can read;
#            the optional coverage report is coverage.py JSON, Cobertura XML
#            or LCOV that the coverage readers can read whole. No path holds a
#            line break. Also checks EXIT_CODE and the matrix coordinate (used
#            as a path segment of the document), and sets the `exit-code`
#            output the parse step records (see resolve_exit_code), so a
#            collection error never publishes as `no-tests` or `passed`.
#   verify - the written document does not carry status `error`, so a report
#            the parser could not use never passes as a published result.
#            A run with failing tests (status `failed`) passes: publishing it
#            is the point of the action. A report that records a collection
#            error or a failing pytest exit code must yield status `failed`.
#
# Every failure names the file it is about.
#
# Required environment variables:
#   STEP   - check | verify
#   REPORT - path of the pytest JSON report (pytest-json-report)
#
# Optional environment variables (check):
#   JUNIT        - pytest JUnit report of the same run
#   COVERAGE     - coverage report (coverage.py JSON, Cobertura XML or LCOV)
#   EXIT_CODE    - pytest's exit code, 0 to 255, without leading zeros
#   MATRIX_KEY   - matrix field name; set together with MATRIX_VALUE
#   MATRIX_VALUE - matrix value; letters, digits, '.', '_' and '-'
#
# Outputs (check):
#   exit-code - the exit code the parse step records: EXIT_CODE when given,
#               else the report's own `exitcode` unless that is 0 or 5 (no
#               tests collected), else empty (the status comes from counts)
#
# Required environment variables (verify):
#   RESULTS_JSON - path of the results.v1 document the parse step wrote

set -euo pipefail

: "${STEP:?STEP is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/annotation.sh
source "$SCRIPT_DIR/../lib/annotation.sh"
# The readers the parse step uses for coverage (#1692), so the check accepts
# exactly what the parse step can record.
# shellcheck source=../lib/testing/coverage/extract.sh
source "$SCRIPT_DIR/../lib/testing/coverage/extract.sh"

# The case-level JUnit reader the parse step uses for marker reasons (#1686):
# standard library only, run as python3 -I.
JUNIT_READER="$SCRIPT_DIR/../lib/testing/junit_reader.py"

# Report one problem and stop. github_annotation escapes line breaks, so a
# file name cannot start a second workflow command.
fail() {
	github_annotation "::error title=pytest-results::$*"
	exit 1
}

# Fail unless $2 names a readable regular file; $1 says which input it is.
# A line break is refused before anything else: the parse step records the
# report and coverage paths as newline-separated artifact entries, so one
# name could add a second entry (#1834 review).
require_file() {
	local what="$1" path="$2"
	if [[ "$path" == *$'\n'* || "$path" == *$'\r'* ]]; then
		fail "${what} path '${path}' contains a line break (CR or LF); rename the file"
	fi
	if [[ ! -e "$path" ]]; then
		fail "${what} '${path}' does not exist"
	fi
	if [[ ! -f "$path" ]]; then
		fail "${what} '${path}' is not a regular file"
	fi
	if [[ ! -r "$path" ]]; then
		fail "${what} '${path}' is not readable"
	fi
}

# jq program over the one report document: the reason it is not a
# pytest-json-report document, or nothing.
#
# pytest-json-report 1.5.0 gives every test one outcome (an error in setup or
# teardown makes it `error`, whatever the call did) and writes the summary as
# one count per outcome present, `total` (always, the number of tests run,
# their sum), `collected` (always) and `deselected` (when any were). A run
# that runs no test still writes {"total": 0, "collected": N}. So:
#   - every count is a whole number of at most nine digits, the bound the
#     results.v1 builder holds counts to;
#   - `total` is present: an empty summary is not a report;
#   - no other key: an outcome a plugin adds (pytest-rerunfailures' `rerun`)
#     would sit in `total` and in no count the document records;
#   - `total` is the sum of the outcome counts, and the number of `tests`
#     entries when the report lists them;
#   - the top-level `exitcode`, when present, is pytest's exit code (a whole
#     number from 0 to 255), and `collectors`, when present, is a list. A
#     summary-only report (--json-report-summary) has no collectors.
# shellcheck disable=SC2016 # jq program, not shell expansion
read -r -d '' REPORT_PROBLEM <<'JQ' || true
def outcomes: ["passed", "failed", "error", "skipped", "xfailed", "xpassed"];
def counts: outcomes + ["total", "collected", "deselected"];
def whole: type == "number" and . >= 0 and . == floor and . <= 999999999;
if type != "object" then "is not a JSON object"
elif (.summary | type) != "object" then "has no pytest-json-report summary object"
elif (has("tests") and (.tests | type) != "array") then "has a tests entry that is not a list"
elif (has("collectors") and (.collectors | type) != "array") then "has a collectors entry that is not a list"
elif (has("exitcode") and (.exitcode | whole and . <= 255 | not)) then
  "has an exitcode that is not a whole number from 0 to 255: \(.exitcode | tojson)"
else
  .summary as $summary
  | [counts[] | select(. as $key | $summary | has($key)) | select(. as $key | $summary[$key] | whole | not)] as $bad
  | [$summary | keys_unsorted[] | select(. as $key | counts | any(. == $key) | not)] as $other
  | if ($bad | length) > 0 then
      "has a summary count that is not a whole number from 0 to 999999999: \($bad | join(", "))"
    elif ($summary | has("total") | not) then
      "has no summary total: pytest-json-report always writes one, also for a run of no tests"
    elif ($other | length) > 0 then
      "has summary entries the results document cannot count: \($other | join(", ")) (outcomes a plugin such as pytest-rerunfailures adds)"
    else
      ([outcomes[] as $key | $summary[$key] // 0] | add) as $sum
      | if $sum != $summary.total then
          "has a summary total of \($summary.total) that is not the sum of its outcome counts (\($sum): passed, failed, error, skipped, xfailed and xpassed)"
        elif has("tests") and (.tests | length) != $summary.total then
          "lists \(.tests | length) tests but has a summary total of \($summary.total)"
        else empty end
    end
end
JQ

check_report() {
	local report="$1" documents problem
	require_file "pytest JSON report" "$report"
	# jq reads a stream of documents one by one; slurping counts them, so a
	# file holding two reports is refused rather than read twice.
	documents="$(jq -s 'length' "$report" 2>/dev/null)" ||
		fail "pytest JSON report '${report}' is not valid JSON"
	case "$documents" in
	1) ;;
	0) fail "pytest JSON report '${report}' is not valid JSON: it holds no JSON value" ;;
	*) fail "pytest JSON report '${report}' holds ${documents} JSON documents; a pytest JSON report is exactly one" ;;
	esac
	problem="$(jq -rs '.[0] | '"$REPORT_PROBLEM" "$report")"
	if [[ -n "$problem" ]]; then
		fail "pytest JSON report '${report}' ${problem}"
	fi
}

# The JUnit report must be one the case reader reads whole: the parse step
# reads it for marker reasons only when the run has expected failures, and
# then falls back silently, so an unusable file is caught here for every run.
check_junit() {
	local junit="$1" answer reason
	require_file "JUnit report" "$junit"
	command -v python3 >/dev/null 2>&1 ||
		fail "JUnit report '${junit}' cannot be checked: python3 is not on the runner"
	answer="$(python3 -I "$JUNIT_READER" reasons "$junit" 2>/dev/null)" || answer=""
	if jq -e '.status == "ok"' <<<"$answer" >/dev/null 2>&1; then
		return 0
	fi
	reason="$(jq -r '.reason // empty' <<<"$answer" 2>/dev/null || true)"
	fail "JUnit report '${junit}' is not a usable JUnit report: ${reason:-the reader gave no answer}"
}

# The coverage report must be in a format the parse step records and be
# readable as a whole (#1692); otherwise the parse step records 0% or fails
# without naming the file.
check_coverage() {
	local coverage="$1" format verdict=0 unreadable
	require_file "coverage report" "$coverage"
	format="$(detect_coverage_format "$coverage" 2>/dev/null)" || format="unknown"
	case "$format" in
	coverage-py | json)
		# The parse step reads totals.percent_covered of coverage.py JSON.
		jq -s -e 'length == 1 and (.[0].totals.percent_covered? | type) == "number"' \
			"$coverage" >/dev/null 2>&1 ||
			fail "coverage report '${coverage}' is not one coverage.py JSON document with totals.percent_covered"
		format="json"
		;;
	cobertura | lcov) ;;
	*)
		fail "coverage report '${coverage}' is not coverage.py JSON, Cobertura XML or LCOV"
		;;
	esac
	unreadable="$(coverage_report_readable "$coverage" "$format" 2>/dev/null)" || verdict=$?
	case "$verdict" in
	0) ;;
	1) fail "coverage report '${coverage}' is unreadable (${unreadable//$'\n'/, }: not a percentage from 0 to 100)" ;;
	*) fail "coverage report '${coverage}' could not be read as ${format}" ;;
	esac
}

# pytest's exit code as the parse step compares it: a plain decimal. A
# padded "00" would not equal "0" there and would record a passing run as
# failed, so it is refused.
check_exit_code() {
	local code="$1"
	[[ -n "$code" ]] || return 0
	if [[ ! "$code" =~ ^(0|[1-9][0-9]{0,2})$ ]] || ((code > 255)); then
		fail "exit-code '${code}' is not a whole number from 0 to 255 without leading zeros (report '${REPORT}')"
	fi
}

# Count failed collectors separately: a root collector may have no node id.
# The unit separator keeps empty fields distinct when read by Bash.
# shellcheck disable=SC2016 # jq program, not shell expansion
read -r -d '' REPORT_ENDING <<'JQ' || true
[.collectors[]? | select(type == "object" and .outcome == "failed")] as $failed
| [
  (if has("exitcode") then .exitcode | tostring else "" end),
  (.summary.total | tostring),
  ($failed | length | tostring),
  ($failed | map(.nodeid // "" | tostring | gsub("[\t\r\n\u001f]"; " ")
    | if . == "" then "<unnamed>" else . end) | join(", "))
] | join("\u001f")
JQ

read_ending() {
	local ending
	ending="$(jq -r "$REPORT_ENDING" "$1")" || return 1
	IFS=$'\x1f' read -r ended_code ended_total failed_count ended_failed <<<"$ending"
}

# The exit code the parse step records (#1834 review). A collection error
# leaves zero or only passing tests in the counts: pytest-json-report writes
# exitcode 2 (1 with --continue-on-collection-errors) and a collector whose
# outcome is `failed`, so a status taken from the counts alone would publish
# it as no-tests or passed. The rule:
#   - explicit 5 means no tests and is cleared after checking the report;
#   - other explicit codes win, but 0 is refused when the report lists a
#     failed collector or records a failing exitcode (neither 0 nor 5);
#   - otherwise the report's exitcode, unless it is 0 (the counts decide) or
#     5 (pytest collected no test: the counts give `no-tests`);
#   - a failed collector with exitcode 0, 5 or none fails the check: no
#     count records the failure, and no exit code can be taken from the
#     report.
# A summary-only report has no collectors; its exitcode alone carries a
# collection error. Sets the `exit-code` output.
resolve_exit_code() {
	local given="$1" effective=""
	read_ending "$REPORT"
	if [[ -n "$given" ]]; then
		if [[ ("$given" == "0" || "$given" == "5") && $failed_count -gt 0 ]]; then
			fail "exit-code is ${given} but pytest JSON report '${REPORT}' lists collectors that failed: ${ended_failed}"
		fi
		if [[ ("$given" == "0" || "$given" == "5") && -n "$ended_code" && "$ended_code" != "0" && "$ended_code" != "5" ]]; then
			fail "exit-code is ${given} but pytest JSON report '${REPORT}' records exitcode ${ended_code}"
		fi
		if [[ "$given" == "5" ]]; then
			[[ "$ended_total" == "0" ]] ||
				fail "exit-code is 5 (no tests collected) but pytest JSON report '${REPORT}' has a summary total of ${ended_total}"
		else
			effective="$given"
		fi
	elif [[ -n "$ended_code" ]]; then
		if [[ $failed_count -gt 0 && ("$ended_code" == "0" || "$ended_code" == "5") ]]; then
			fail "pytest JSON report '${REPORT}' lists collectors that failed (${ended_failed}) but records exitcode ${ended_code}"
		fi
		if [[ "$ended_code" == "5" && "$ended_total" != "0" ]]; then
			fail "pytest JSON report '${REPORT}' records exitcode 5 (no tests collected) but a summary total of ${ended_total}"
		fi
		if [[ "$ended_code" != "0" && "$ended_code" != "5" ]]; then
			effective="$ended_code"
			log_info "pytest JSON report '${REPORT}' records exitcode ${ended_code}; the run is recorded as failed"
		fi
	elif [[ $failed_count -gt 0 ]]; then
		fail "pytest JSON report '${REPORT}' lists collectors that failed (${ended_failed}) but has no exitcode; pass pytest's exit code as exit-code"
	fi
	set_github_output "exit-code" "$effective"
}

# After the parse step: a report that records a collection error or a
# failing exit code must not be published as anything but failed.
verify_failure_recorded() {
	local status="$1"
	read_ending "$REPORT" 2>/dev/null || return 0
	if [[ $failed_count -gt 0 || (-n "$ended_code" && "$ended_code" != "0" && "$ended_code" != "5") ]]; then
		[[ "$status" == "failed" ]] ||
			fail "pytest JSON report '${REPORT}' records a failed run (exitcode ${ended_code:-none}, failed collectors: ${ended_failed:-none}) but document '${RESULTS_JSON}' has status '${status}'"
	fi
}

check_matrix() {
	local key="$1" value="$2"
	if [[ -z "$key" && -z "$value" ]]; then
		return 0
	fi
	if [[ -z "$key" || -z "$value" ]]; then
		fail "set matrix-key and matrix-value together, or neither (report '${REPORT}')"
	fi
	if [[ ! "$key" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
		fail "matrix-key '${key}' may hold only letters, digits, '.', '_' and '-' (report '${REPORT}')"
	fi
	if [[ ! "$value" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
		fail "matrix-value '${value}' may hold only letters, digits, '.', '_' and '-', and starts with a letter or digit; it names the document's directory (report '${REPORT}')"
	fi
}

: "${REPORT:=}"
[[ -n "$REPORT" ]] || fail "the report input is empty: pass the path of pytest's JSON report (pytest --json-report-file)"

# Give option-like filenames a path component before invoking any reader.
if [[ "$REPORT" == -* ]]; then REPORT="./$REPORT"; fi

case "$STEP" in
check)
	if [[ "${JUNIT:-}" == -* ]]; then JUNIT="./$JUNIT"; fi
	if [[ "${COVERAGE:-}" == -* ]]; then COVERAGE="./$COVERAGE"; fi
	check_report "$REPORT"
	if [[ -n "${JUNIT:-}" ]]; then
		check_junit "$JUNIT"
	fi
	if [[ -n "${COVERAGE:-}" ]]; then
		check_coverage "$COVERAGE"
	fi
	check_exit_code "${EXIT_CODE:-}"
	check_matrix "${MATRIX_KEY:-}" "${MATRIX_VALUE:-}"
	resolve_exit_code "${EXIT_CODE:-}"
	set_github_output "report" "$REPORT"
	set_github_output "junit" "${JUNIT:-}"
	set_github_output "coverage" "${COVERAGE:-}"
	log_info "pytest JSON report '${REPORT}' is usable"
	;;
verify)
	: "${RESULTS_JSON:=}"
	[[ -n "$RESULTS_JSON" && -f "$RESULTS_JSON" ]] ||
		fail "no results.v1 document was written for pytest JSON report '${REPORT}'"
	status="$(jq -r '.status // ""' "$RESULTS_JSON" 2>/dev/null || true)"
	case "$status" in
	passed | failed | no-tests)
		verify_failure_recorded "$status"
		log_info "results.v1 document '${RESULTS_JSON}' written (status ${status})"
		;;
	*)
		fail "pytest JSON report '${REPORT}' could not be turned into results (document '${RESULTS_JSON}' has status '${status}')"
		;;
	esac
	;;
*)
	die_unknown_step "$STEP"
	;;
esac
