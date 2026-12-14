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
#   check  - every input names a usable file: the report exists, is a JSON
#            object with a pytest-json-report `summary` whose counts are whole
#            numbers, and the optional JUnit and coverage files exist. Also
#            checks EXIT_CODE and the matrix coordinate (used as a path
#            segment of the document).
#   verify - the written document does not carry status `error`, so a report
#            the parser could not use never passes as a published result.
#            A run with failing tests (status `failed`) passes: publishing it
#            is the point of the action.
#
# Every failure names the file it is about.
#
# Required environment variables:
#   STEP   - check | verify
#   REPORT - path of the pytest JSON report (pytest-json-report)
#
# Optional environment variables (check):
#   JUNIT        - pytest JUnit report of the same run
#   COVERAGE     - coverage report (coverage.py JSON, XML or LCOV)
#   EXIT_CODE    - pytest's exit code, 0 to 255
#   MATRIX_KEY   - matrix field name; set together with MATRIX_VALUE
#   MATRIX_VALUE - matrix value; letters, digits, '.', '_' and '-'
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

# Report one problem and stop.
fail() {
	github_annotation "::error title=pytest-results::$*"
	exit 1
}

# Fail unless $2 names a readable regular file; $1 says which input it is.
require_file() {
	local what="$1" path="$2"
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

# jq program: the reason the report is not a pytest-json-report document, or
# nothing. Counts are the summary keys pytest-json-report writes; each one
# present must be a whole number of at most nine digits, the bound the
# results.v1 builder holds counts to.
# shellcheck disable=SC2016 # jq program, not shell expansion
read -r -d '' REPORT_PROBLEM <<'JQ' || true
if type != "object" then "is not a JSON object"
elif (.summary | type) != "object" then "has no pytest-json-report summary object"
elif (has("tests") and (.tests | type) != "array") then "has a tests entry that is not a list"
else
  [ "passed", "failed", "error", "skipped", "xfailed", "xpassed", "total", "collected", "deselected" ]
  | map(select(. as $key | ($report.summary | has($key))))
  | map(select(. as $key
      | ($report.summary[$key] | type) != "number"
        or $report.summary[$key] < 0
        or $report.summary[$key] != ($report.summary[$key] | floor)
        or $report.summary[$key] > 999999999))
  | if length > 0 then "has a summary count that is not a whole number from 0 to 999999999: \(join(", "))"
    else empty end
end
JQ

check_report() {
	local report="$1" problem
	require_file "pytest JSON report" "$report"
	if ! jq -e 'true' "$report" >/dev/null 2>&1; then
		fail "pytest JSON report '${report}' is not valid JSON"
	fi
	problem="$(jq -r '. as $report | '"$REPORT_PROBLEM" "$report")"
	if [[ -n "$problem" ]]; then
		fail "pytest JSON report '${report}' ${problem}"
	fi
}

check_exit_code() {
	local code="$1"
	[[ -n "$code" ]] || return 0
	if [[ ! "$code" =~ ^[0-9]{1,3}$ ]] || ((10#$code > 255)); then
		fail "exit-code '${code}' is not a whole number from 0 to 255 (report '${REPORT}')"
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

case "$STEP" in
check)
	check_report "$REPORT"
	if [[ -n "${JUNIT:-}" ]]; then
		require_file "JUnit report" "$JUNIT"
	fi
	if [[ -n "${COVERAGE:-}" ]]; then
		require_file "coverage report" "$COVERAGE"
	fi
	check_exit_code "${EXIT_CODE:-}"
	check_matrix "${MATRIX_KEY:-}" "${MATRIX_VALUE:-}"
	log_info "pytest JSON report '${REPORT}' is usable"
	;;
verify)
	: "${RESULTS_JSON:=}"
	[[ -n "$RESULTS_JSON" && -f "$RESULTS_JSON" ]] ||
		fail "no results.v1 document was written for pytest JSON report '${REPORT}'"
	status="$(jq -r '.status // ""' "$RESULTS_JSON" 2>/dev/null || true)"
	case "$status" in
	passed | failed | no-tests)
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
