#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the pytest-results action (#1834): its fail-closed checks
#          (scripts/ci/actions/pytest-results.sh), the whole step sequence on
#          tooling staged the way the action stages it, a golden of the
#          legacy run-pytest parse step it shares, and parity between the two.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/entrypoint_golden"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/pytest-results.sh"
DRIVER="${PROJECT_ROOT}/tests/helpers/pytest_results_action.sh"
GOLDEN="${PROJECT_ROOT}/tests/fixtures/pytest-results-golden/legacy-parse.main.txt"

setup() {
	setup_github_env
	WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK"
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/all-passing.json" "${WORK}/report.json"
	unset REPORT JUNIT COVERAGE EXIT_CODE MATRIX_KEY MATRIX_VALUE RESULTS_JSON RESULTS_OUTPUT
}

teardown() {
	teardown_github_env
}

# Run a command with NAME=VALUE pairs from the work directory (under run,
# a subshell, so the directory change stays there).
_in_work() {
	cd "$WORK" && env "$@"
}

# Run one step of the check script from the work directory.
_step() {
	local step="$1"
	shift
	run _in_work STEP="$step" "$@" bash "$SCRIPT"
}

# Stage the tooling the way the action's first step does and print SCRIPTS_DIR.
_stage() {
	env GITHUB_ACTION_PATH="${PROJECT_ROOT}/.github/actions/pytest-results" GITHUB_WORKSPACE="$WORK" \
		bash "${PROJECT_ROOT}/scripts/ci/actions/stage-action-tooling.sh" >/dev/null 2>&1
	sed -n 's/^SCRIPTS_DIR=//p' "$GITHUB_ENV" | tail -n 1
}

# The value of one output of the last run.
_output() {
	sed -n "s/^$1=//p" "$GITHUB_OUTPUT" | tail -n 1
}

# --- check -------------------------------------------------------------------

@test "pytest-results check: accepts a pytest-json-report document" {
	_step check REPORT=report.json
	assert_success
	assert_output --partial "pytest JSON report 'report.json' is usable"
}

@test "pytest-results check: an empty report input fails and says what to pass" {
	_step check REPORT=
	assert_failure
	assert_output --partial "::error title=pytest-results::the report input is empty"
	assert_output --partial "--json-report-file"
}

@test "pytest-results check: a missing report fails and names the file" {
	_step check REPORT=reports/none.json
	assert_failure
	assert_output --partial "::error title=pytest-results::pytest JSON report 'reports/none.json' does not exist"
}

@test "pytest-results check: a directory is not a report" {
	mkdir -p "${WORK}/reports"
	_step check REPORT=reports
	assert_failure
	assert_output --partial "pytest JSON report 'reports' is not a regular file"
}

@test "pytest-results check: a report that is not JSON fails and names the file" {
	printf 'not json\n' >"${WORK}/bad.json"
	_step check REPORT=bad.json
	assert_failure
	assert_output --partial "pytest JSON report 'bad.json' is not valid JSON"
}

@test "pytest-results check: an empty file is not valid JSON" {
	: >"${WORK}/empty.json"
	_step check REPORT=empty.json
	assert_failure
	assert_output --partial "pytest JSON report 'empty.json' is not valid JSON"
}

@test "pytest-results check: JSON that is not an object fails" {
	printf '[1, 2]\n' >"${WORK}/list.json"
	_step check REPORT=list.json
	assert_failure
	assert_output --partial "pytest JSON report 'list.json' is not a JSON object"
}

@test "pytest-results check: a JSON object without a summary is not a pytest report" {
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/coverage-standard.json" "${WORK}/coverage.json"
	_step check REPORT=coverage.json
	assert_failure
	assert_output --partial "pytest JSON report 'coverage.json' has no pytest-json-report summary object"
}

@test "pytest-results check: a tests entry that is not a list fails" {
	printf '{"summary": {"total": 0}, "tests": {}}\n' >"${WORK}/odd.json"
	_step check REPORT=odd.json
	assert_failure
	assert_output --partial "has a tests entry that is not a list"
}

@test "pytest-results check: negative, fractional, textual and oversized counts fail, each named" {
	printf '{"summary": {"passed": -1, "failed": 1.5, "skipped": "2", "total": 1000000000, "collected": 3}}\n' \
		>"${WORK}/counts.json"
	_step check REPORT=counts.json
	assert_failure
	assert_output --partial "pytest JSON report 'counts.json' has a summary count that is not a whole number"
	assert_output --partial "passed, failed, skipped, total"
	refute_output --partial "collected"
}

@test "pytest-results check: an empty summary fails and names the file" {
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/empty-summary.json" "${WORK}/empty-summary.json"
	_step check REPORT=empty-summary.json
	assert_failure
	assert_output --partial "::error title=pytest-results::pytest JSON report 'empty-summary.json' has no summary total"
}

@test "pytest-results check: a total that is not the sum of the outcome counts fails" {
	printf '{"summary": {"total": 2, "passed": 1}}\n' >"${WORK}/short.json"
	_step check REPORT=short.json
	assert_failure
	assert_output --partial "pytest JSON report 'short.json' has a summary total of 2 that is not the sum of its outcome counts (1:"
	printf '{"summary": {"total": 1, "passed": 1, "error": 1}}\n' >"${WORK}/over.json"
	_step check REPORT=over.json
	assert_failure
	assert_output --partial "pytest JSON report 'over.json' has a summary total of 1 that is not the sum of its outcome counts (2:"
}

@test "pytest-results check: a tests list that disagrees with the total fails" {
	printf '{"summary": {"total": 2, "passed": 2}, "tests": [{"nodeid": "t.py::a", "outcome": "passed"}]}\n' \
		>"${WORK}/listed.json"
	_step check REPORT=listed.json
	assert_failure
	assert_output --partial "pytest JSON report 'listed.json' lists 1 tests but has a summary total of 2"
}

@test "pytest-results check: an outcome a plugin adds (pytest-rerunfailures' rerun) fails" {
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/json-report-rerun.json" "${WORK}/rerun.json"
	_step check REPORT=rerun.json
	assert_failure
	assert_output --partial "pytest JSON report 'rerun.json' has summary entries the results document cannot count: rerun"
}

@test "pytest-results check: a file holding two report documents fails" {
	printf '{"summary": {"total": 0}} {"summary": {"total": 1, "failed": 1}}\n' >"${WORK}/two.json"
	_step check REPORT=two.json
	assert_failure
	assert_output --partial "pytest JSON report 'two.json' holds 2 JSON documents; a pytest JSON report is exactly one"
}

@test "pytest-results check: real pytest-json-report 1.5.0 reports pass (deselection, setup and teardown errors, no tests)" {
	local name
	for name in json-report-deselected-errors json-report-all-deselected json-report-no-tests; do
		cp "${PROJECT_ROOT}/tests/fixtures/pytest/${name}.json" "${WORK}/${name}.json"
		_step check REPORT="${name}.json"
		assert_success
		assert_output --partial "pytest JSON report '${name}.json' is usable"
	done
}

@test "pytest-results check: a missing JUnit report fails and names the file" {
	_step check REPORT=report.json JUNIT=junit.xml
	assert_failure
	assert_output --partial "JUnit report 'junit.xml' does not exist"
}

@test "pytest-results check: a missing coverage report fails and names the file" {
	_step check REPORT=report.json COVERAGE=coverage.json
	assert_failure
	assert_output --partial "coverage report 'coverage.json' does not exist"
}

@test "pytest-results check: a JUnit file the case reader cannot read fails and names the file" {
	printf '<html/>\n' >"${WORK}/page.xml"
	_step check REPORT=report.json JUNIT=page.xml
	assert_failure
	assert_output --partial "JUnit report 'page.xml' is not a usable JUnit report: root element <html> is not a test suite"
	printf 'not xml\n' >"${WORK}/junit.xml"
	_step check REPORT=report.json JUNIT=junit.xml
	assert_failure
	assert_output --partial "JUnit report 'junit.xml' is not a usable JUnit report: not well-formed XML"
}

@test "pytest-results check: a coverage file in no recorded format fails and names the file" {
	printf 'garbage\n' >"${WORK}/coverage.json"
	_step check REPORT=report.json COVERAGE=coverage.json
	assert_failure
	assert_output --partial "coverage report 'coverage.json' is not one coverage.py JSON document with totals.percent_covered"
	printf 'garbage\n' >"${WORK}/coverage.txt"
	_step check REPORT=report.json COVERAGE=coverage.txt
	assert_failure
	assert_output --partial "coverage report 'coverage.txt' is not coverage.py JSON, Cobertura XML or LCOV"
}

@test "pytest-results check: a coverage file the readers cannot read whole fails and names the file" {
	printf 'SF:a.py\nLF:oops\nLH:1\nend_of_record\n' >"${WORK}/coverage.lcov"
	_step check REPORT=report.json COVERAGE=coverage.lcov
	assert_failure
	assert_output --partial "coverage report 'coverage.lcov' is unreadable (lines"
}

@test "pytest-results check: Cobertura XML and LCOV coverage pass" {
	printf '<coverage line-rate="0.5" branch-rate="0.25"><packages/></coverage>\n' >"${WORK}/coverage.xml"
	_step check REPORT=report.json COVERAGE=coverage.xml
	assert_success
	printf 'SF:a.py\nLF:2\nLH:1\nend_of_record\n' >"${WORK}/coverage.lcov"
	_step check REPORT=report.json COVERAGE=coverage.lcov
	assert_success
}

@test "pytest-results check: present JUnit and coverage reports pass" {
	cp "${PROJECT_ROOT}/tests/fixtures/junit/pytest-xfail.xml" "${WORK}/junit.xml"
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/coverage-standard.json" "${WORK}/coverage.json"
	_step check REPORT=report.json JUNIT=junit.xml COVERAGE=coverage.json
	assert_success
}

@test "pytest-results check: exit codes outside 0 to 255 fail" {
	local code
	for code in 256 -1 1x 0001 00 000 01 " "; do
		_step check REPORT=report.json EXIT_CODE="$code"
		assert_failure
		assert_output --partial "is not a whole number from 0 to 255 without leading zeros (report 'report.json')"
	done
	for code in 0 1 2 4 255; do
		_step check REPORT=report.json EXIT_CODE="$code"
		assert_success
	done
}

@test "pytest-results check: a zero-padded exit code is refused, not read as a failure" {
	_step check REPORT=report.json EXIT_CODE=00
	assert_failure
	assert_output --partial "exit-code '00' is not a whole number from 0 to 255 without leading zeros (report 'report.json')"
}

# --- check: how pytest ended (collection errors, #1834 review) ----------------

# Copy a fixture report into the work directory as report.json.
_report() {
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/$1.json" "${WORK}/report.json"
}

# Rewrite report.json with a jq filter.
_edit_report() {
	jq "$1" "${WORK}/report.json" >"${WORK}/report.tmp" && mv "${WORK}/report.tmp" "${WORK}/report.json"
}

@test "pytest-results check: a report exitcode that is not 0 to 255 fails and names the file" {
	local code
	for code in '"2"' -1 256 1.5 null true; do
		_report json-report-collection-error
		_edit_report ".exitcode = ${code}"
		_step check REPORT=report.json
		assert_failure
		assert_output --partial "pytest JSON report 'report.json' has an exitcode that is not a whole number from 0 to 255: ${code}"
	done
}

@test "pytest-results check: a collectors entry that is not a list fails" {
	_report json-report-collection-error
	_edit_report '.collectors = {}'
	_step check REPORT=report.json
	assert_failure
	assert_output --partial "pytest JSON report 'report.json' has a collectors entry that is not a list"
}

@test "pytest-results check: without exit-code, a failing report exitcode becomes the exit code" {
	local name
	for name in json-report-collection-error json-report-collection-error-summary; do
		_report "$name"
		: >"$GITHUB_OUTPUT"
		_step check REPORT=report.json
		assert_success
		assert_output --partial "records exitcode 2; the run is recorded as failed"
		[[ "$(_output exit-code)" == "2" ]]
	done
	_report json-report-partial-collection
	: >"$GITHUB_OUTPUT"
	_step check REPORT=report.json
	assert_success
	[[ "$(_output exit-code)" == "1" ]]
}

@test "pytest-results check: without exit-code, exitcode 0 or 5 and no exitcode leave the status to the counts" {
	local name
	# exitcode 5, 5, 0 with collectors, none (a summary-only report)
	for name in json-report-no-tests json-report-all-deselected xfail-over-cap all-passing; do
		_report "$name"
		: >"$GITHUB_OUTPUT"
		_step check REPORT=report.json
		assert_success
		run grep -c '^exit-code=$' "$GITHUB_OUTPUT"
		assert_output "1"
	done
}

@test "pytest-results check: an exit-code input wins over the report's exitcode" {
	_report json-report-collection-error
	_step check REPORT=report.json EXIT_CODE=3
	assert_success
	[[ "$(_output exit-code)" == "3" ]]
	_report json-report-no-tests
	: >"$GITHUB_OUTPUT"
	_step check REPORT=report.json EXIT_CODE=0
	assert_success
	[[ "$(_output exit-code)" == "0" ]]
}

@test "pytest-results check: exit-code 0 is refused when the report records a failure" {
	_report json-report-partial-collection
	_step check REPORT=report.json EXIT_CODE=0
	assert_failure
	assert_output --partial "exit-code is 0 but pytest JSON report 'report.json' lists collectors that failed: t/test_bad.py"
	_report json-report-collection-error-summary
	_step check REPORT=report.json EXIT_CODE=0
	assert_failure
	assert_output --partial "exit-code is 0 but pytest JSON report 'report.json' records exitcode 2"
}

@test "pytest-results check: a failed collector without a failing exitcode fails" {
	_report json-report-partial-collection
	_edit_report 'del(.exitcode)'
	_step check REPORT=report.json
	assert_failure
	assert_output --partial "lists collectors that failed (t/test_bad.py) but has no exitcode; pass pytest's exit code as exit-code"
	local code
	for code in 0 5; do
		_report json-report-collection-error
		_edit_report ".exitcode = ${code}"
		_step check REPORT=report.json
		assert_failure
		assert_output --partial "lists collectors that failed (t/test_bad.py) but records exitcode ${code}"
	done
}

@test "pytest-results check: exitcode 5 with tests in the total fails" {
	_report all-passing
	_edit_report '.exitcode = 5'
	_step check REPORT=report.json
	assert_failure
	assert_output --partial "records exitcode 5 (no tests collected) but a summary total of 25"
}

@test "pytest-results check: matrix-key and matrix-value go together" {
	_step check REPORT=report.json MATRIX_KEY=python-version
	assert_failure
	assert_output --partial "set matrix-key and matrix-value together, or neither"
	_step check REPORT=report.json MATRIX_VALUE=3.12
	assert_failure
	assert_output --partial "set matrix-key and matrix-value together, or neither"
	_step check REPORT=report.json MATRIX_KEY=python-version MATRIX_VALUE=3.12
	assert_success
}

@test "pytest-results check: a matrix value that is not one safe path segment fails" {
	local value
	for value in ../up a/b .hidden 'sp ace' $'a\nb'; do
		_step check REPORT=report.json MATRIX_KEY=leg MATRIX_VALUE="$value"
		assert_failure
		assert_output --partial "it names the document's directory"
	done
	_step check REPORT=report.json MATRIX_KEY='bad key' MATRIX_VALUE=1
	assert_failure
	assert_output --partial "matrix-key 'bad key' may hold only"
}

@test "pytest-results check: an existing report whose name holds LF or CR fails, in one annotation" {
	local name
	for name in $'a\n::warning::x.json' $'a\r::warning::x.json'; do
		cp "${WORK}/report.json" "${WORK}/${name}"
		_step check REPORT="$name"
		assert_failure
		assert_output --partial "::error title=pytest-results::pytest JSON report path 'a%0"
		assert_output --partial "::warning::x.json' contains a line break (CR or LF); rename the file"
		refute_line --regexp '^::warning::'
		refute_output --partial "is usable"
	done
}

@test "pytest-results check: existing JUnit and coverage files whose names hold a line break fail" {
	cp "${PROJECT_ROOT}/tests/fixtures/junit/pytest-xfail.xml" "${WORK}/"$'j\nunit.xml'
	_step check REPORT=report.json JUNIT=$'j\nunit.xml'
	assert_failure
	assert_output --partial "JUnit report path 'j%0Aunit.xml' contains a line break"
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/coverage-standard.json" "${WORK}/"$'cov\rerage.json'
	_step check REPORT=report.json COVERAGE=$'cov\rerage.json'
	assert_failure
	assert_output --partial "coverage report path 'cov%0Derage.json' contains a line break"
}

@test "pytest-results: an unknown step fails" {
	_step nonsense REPORT=report.json
	assert_failure
}

# --- verify ------------------------------------------------------------------

@test "pytest-results verify: passed, failed and no-tests documents pass" {
	# Not "status": bats's run sets that variable.
	local verdict
	for verdict in passed failed no-tests; do
		printf '{"status": "%s"}\n' "$verdict" >"${WORK}/results.json"
		_step verify REPORT=report.json RESULTS_JSON=results.json
		assert_success
		assert_output --partial "(status ${verdict})"
	done
}

@test "pytest-results verify: an error document fails and names the report" {
	printf '{"status": "error"}\n' >"${WORK}/results.json"
	_step verify REPORT=report.json RESULTS_JSON=results.json
	assert_failure
	assert_output --partial "pytest JSON report 'report.json' could not be turned into results"
	assert_output --partial "status 'error'"
}

@test "pytest-results verify: no document fails and names the report" {
	_step verify REPORT=report.json RESULTS_JSON=
	assert_failure
	assert_output --partial "no results.v1 document was written for pytest JSON report 'report.json'"
	_step verify REPORT=report.json RESULTS_JSON=gone.json
	assert_failure
	_step verify REPORT=report.json RESULTS_JSON=report.json
	assert_failure
	assert_output --partial "status ''"
}

@test "pytest-results verify: a report recording a failed run must yield status failed" {
	local name verdict
	for name in json-report-collection-error json-report-collection-error-summary json-report-partial-collection; do
		_report "$name"
		for verdict in passed no-tests; do
			printf '{"status": "%s"}\n' "$verdict" >"${WORK}/results.json"
			_step verify REPORT=report.json RESULTS_JSON=results.json
			assert_failure
			assert_output --partial "records a failed run"
			assert_output --partial "has status '${verdict}'"
		done
		printf '{"status": "failed"}\n' >"${WORK}/results.json"
		_step verify REPORT=report.json RESULTS_JSON=results.json
		assert_success
	done
}

@test "pytest-results verify: a genuine empty run (exitcode 5) may be no-tests" {
	_report json-report-no-tests
	printf '{"status": "no-tests"}\n' >"${WORK}/results.json"
	_step verify REPORT=report.json RESULTS_JSON=results.json
	assert_success
}

# --- the whole action on staged tooling -----------------------------------------

@test "pytest-results action: leading-dash paths reach all readers as files" {
	local scripts
	scripts="$(_stage)"
	mv "$WORK/report.json" "$WORK/-report.json"
	cp "$PROJECT_ROOT/tests/fixtures/pytest/coverage-standard.json" "$WORK/-coverage.json"
	printf '<testsuite><testcase name="t"/></testsuite>\n' >"$WORK/-junit.xml"
	run _in_work INPUT_REPORT=-report.json INPUT_JUNIT=-junit.xml INPUT_COVERAGE=-coverage.json \
		bash "$DRIVER" "$scripts"
	assert_success
	[[ "$(_output status)" == "passed" ]]
	[[ -n "$(_output coverage-percent)" ]]
}

@test "pytest-results action: unnamed failed collectors block publication and verification" {
	local scripts collector
	scripts="$(_stage)"
	printf '{"status":"no-tests"}\n' >"$WORK/results.json"
	for collector in '{"nodeid":"","outcome":"failed"}' '{"outcome":"failed"}'; do
		printf '{"summary":{"total":0},"collectors":[%s]}\n' "$collector" >"$WORK/report.json"
		run _in_work INPUT_REPORT=report.json bash "$DRIVER" "$scripts"
		assert_failure
		assert_output --partial "lists collectors that failed"
		[[ ! -e "$WORK/results" ]]
		_step verify REPORT=report.json RESULTS_JSON=results.json
		assert_failure
		assert_output --partial "records a failed run"
	done
}

@test "pytest-results action: a failing but valid run is published with its counts" {
	local scripts
	scripts="$(_stage)"
	[[ "$scripts" == "${WORK}/.lgtm-ci-tooling/scripts" ]]
	[[ -f "${WORK}/.lgtm-ci-tooling/schemas/results.v1.json" ]]
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/all-outcomes.json" "${WORK}/pytest.json"
	run _in_work INPUT_REPORT=pytest.json INPUT_EXIT_CODE=1 INPUT_MATRIX_KEY=python-version \
		INPUT_MATRIX_VALUE=3.12 bash "$DRIVER" "$scripts"
	assert_success
	[[ "$(_output results-json)" == "results/pytest/3.12/results.json" ]]
	[[ "$(_output status)" == "failed" ]]
	[[ "$(_output tests-failed)" == "5" ]]
	[[ "$(_output tests-passed)" == "2" ]]
	[[ "$(_output tests-total)" == "10" ]]
	run jq -r '.source.runner, .tool, .status, .matrix.key, .matrix.value, .exit_code' \
		"${WORK}/results/pytest/3.12/results.json"
	assert_output "$(printf '%s\n' pytest-results pytest failed python-version 3.12 1)"
}

@test "pytest-results action: a missing report stops before any document is written" {
	local scripts
	scripts="$(_stage)"
	run _in_work INPUT_REPORT=pytest.json bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "pytest JSON report 'pytest.json' does not exist"
	[[ ! -e "${WORK}/results" ]]
	run grep -c . "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "pytest-results action: an invalid report stops before any document is written" {
	local scripts
	scripts="$(_stage)"
	printf '{"summary": ' >"${WORK}/pytest.json"
	run _in_work INPUT_REPORT=pytest.json bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "pytest JSON report 'pytest.json' is not valid JSON"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: a line break in an existing report name stops before any document" {
	local scripts name=$'pytest.json\ncoverage=other.json'
	scripts="$(_stage)"
	cp "${WORK}/report.json" "${WORK}/${name}"
	run _in_work INPUT_REPORT="$name" bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "contains a line break"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: two report documents in one file stop before any document" {
	local scripts
	scripts="$(_stage)"
	cat "${WORK}/report.json" "${WORK}/report.json" >"${WORK}/pytest.json"
	run _in_work INPUT_REPORT=pytest.json bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "pytest JSON report 'pytest.json' holds 2 JSON documents"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: an unusable JUnit file fails a passing run without expected failures" {
	local scripts
	scripts="$(_stage)"
	printf '<testsuite tests="2"><testcase name="t"/></testsuite>\n' >"${WORK}/junit.xml"
	run _in_work INPUT_REPORT=report.json INPUT_JUNIT=junit.xml bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "JUnit report 'junit.xml' is not a usable JUnit report: tests=2 but the report holds 1 test(s)"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: a real report with deselection and setup and teardown errors publishes its counts" {
	local scripts
	scripts="$(_stage)"
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/json-report-deselected-errors.json" "${WORK}/pytest.json"
	run _in_work INPUT_REPORT=pytest.json INPUT_EXIT_CODE=1 bash "$DRIVER" "$scripts"
	assert_success
	[[ "$(_output status)" == "failed" ]]
	[[ "$(_output tests-passed)" == "1" ]]
	[[ "$(_output tests-failed)" == "4" ]]
	[[ "$(_output tests-skipped)" == "1" ]]
	[[ "$(_output tests-xfailed)" == "1" ]]
	[[ "$(_output tests-xpassed)" == "1" ]]
	[[ "$(_output tests-total)" == "8" ]]
}

@test "pytest-results action: a real run of no tests publishes status no-tests" {
	local scripts name
	scripts="$(_stage)"
	for name in json-report-no-tests json-report-all-deselected; do
		cp "${PROJECT_ROOT}/tests/fixtures/pytest/${name}.json" "${WORK}/pytest.json"
		: >"$GITHUB_OUTPUT"
		run _in_work INPUT_REPORT=pytest.json bash "$DRIVER" "$scripts"
		assert_success
		[[ "$(_output status)" == "no-tests" ]]
		[[ "$(_output tests-total)" == "0" ]]
		run jq -r '.status, .exit_code' "${WORK}/results/pytest/default/results.json"
		assert_output "$(printf '%s\n' no-tests null)"
	done
}

# Run the action on a fixture report copied to pytest.json; extra NAME=VALUE
# inputs follow. Leaves the driver's run in $status and $output.
_action_on() {
	local scripts="$1" name="$2"
	shift 2
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/${name}.json" "${WORK}/pytest.json"
	: >"$GITHUB_OUTPUT"
	rm -rf "${WORK}/results"
	run _in_work INPUT_REPORT=pytest.json "$@" bash "$DRIVER" "$scripts"
}

# The document's status, counts and exit code on one line.
_document() {
	jq -r '[.status, .counts.passed, .counts.failed, .counts.skipped, .counts.total, .exit_code] | map(tostring) | join(" ")' \
		"${WORK}/results/pytest/default/results.json"
}

@test "pytest-results action: a collection error with no tests (exitcode 2) publishes failed, not no-tests" {
	local scripts name
	scripts="$(_stage)"
	# Full report (a failed collector) and summary-only (no collectors).
	for name in json-report-collection-error json-report-collection-error-summary; do
		_action_on "$scripts" "$name"
		assert_success
		[[ "$(_output status)" == "failed" ]]
		[[ "$(_output tests-total)" == "0" ]]
		[[ "$(_output tests-failed)" == "0" ]]
		run _document
		assert_output "failed 0 0 0 0 2"
	done
}

@test "pytest-results action: a partial run with passing tests and a failed collector publishes failed" {
	local scripts
	scripts="$(_stage)"
	_action_on "$scripts" json-report-partial-collection
	assert_success
	[[ "$(_output status)" == "failed" ]]
	[[ "$(_output tests-passed)" == "1" ]]
	[[ "$(_output tests-failed)" == "0" ]]
	run _document
	assert_output "failed 1 0 0 1 1"
}

@test "pytest-results action: a failed collector without an exitcode stops before any document" {
	local scripts
	scripts="$(_stage)"
	cp "${PROJECT_ROOT}/tests/fixtures/pytest/json-report-partial-collection.json" "${WORK}/partial.json"
	jq 'del(.exitcode)' "${WORK}/partial.json" >"${WORK}/pytest.json"
	run _in_work INPUT_REPORT=pytest.json bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "but has no exitcode; pass pytest's exit code as exit-code"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: a report with no exitcode and no collectors keeps its status from the counts" {
	local scripts
	scripts="$(_stage)"
	_action_on "$scripts" all-passing
	assert_success
	run _document
	assert_output "passed 25 0 0 25 null"
	_action_on "$scripts" all-outcomes
	assert_success
	run _document
	assert_output "failed 2 5 1 10 null"
}

@test "pytest-results action: explicit exit 5 means no tests only for a clean empty run" {
	local scripts name
	scripts="$(_stage)"
	_action_on "$scripts" json-report-no-tests INPUT_EXIT_CODE=5
	assert_success
	run _document
	assert_output "no-tests 0 0 0 0 null"

	for name in all-passing json-report-collection-error json-report-collection-error-summary; do
		_action_on "$scripts" "$name" INPUT_EXIT_CODE=5
		assert_failure
		assert_output --partial "exit-code is 5"
		[[ ! -e "$WORK/results" ]]
	done
}

@test "pytest-results action: an exit-code input is recorded as given, and 0 cannot hide a collection error" {
	local scripts
	scripts="$(_stage)"
	_action_on "$scripts" all-passing INPUT_EXIT_CODE=3
	assert_success
	run _document
	assert_output "failed 25 0 0 25 3"
	_action_on "$scripts" json-report-collection-error INPUT_EXIT_CODE=2
	assert_success
	run _document
	assert_output "failed 0 0 0 0 2"
	_action_on "$scripts" json-report-no-tests INPUT_EXIT_CODE=0
	assert_success
	run _document
	assert_output "no-tests 0 0 0 0 0"
	_action_on "$scripts" json-report-collection-error INPUT_EXIT_CODE=0
	assert_failure
	assert_output --partial "exit-code is 0 but pytest JSON report 'pytest.json' lists collectors that failed"
	[[ ! -e "${WORK}/results" ]]
}

@test "pytest-results action: staged tooling without schemas fails instead of publishing" {
	local scripts
	scripts="$(_stage)"
	rm -rf "${WORK}/.lgtm-ci-tooling/schemas"
	run _in_work INPUT_REPORT=report.json bash "$DRIVER" "$scripts"
	assert_failure
	assert_output --partial "schema not found"
}

# --- legacy golden and parity ---------------------------------------------------

# Render the legacy run-pytest parse step on the parity cases.
# Usage: _legacy_render WORK_DIR
_legacy_render() {
	local work="$1" actions="${PROJECT_ROOT}/scripts/ci/actions"
	mkdir -p "$work"
	_entrypoint_golden_case legacy-all-passing "$work" pytest/all-passing.json:pytest-results.json -- \
		STEP=parse EXIT_CODE=0 bash "${actions}/run-pytest.sh"
	_entrypoint_golden_case legacy-failing-matrix "$work" pytest/all-outcomes.json:pytest-results.json -- \
		STEP=parse EXIT_CODE=1 MATRIX_KEY=python-version MATRIX_VALUE=3.12 bash "${actions}/run-pytest.sh"
	_entrypoint_golden_case legacy-coverage "$work" pytest/all-passing.json:pytest-results.json \
		pytest/coverage-standard.json:coverage.json -- \
		STEP=parse COVERAGE_FILE=coverage.json bash "${actions}/run-pytest.sh"
	_entrypoint_golden_case legacy-xfail-junit "$work" pytest/xfail-outcomes.json:pytest-results.json \
		junit/pytest-xfail.xml:junit.xml -- \
		STEP=parse EXIT_CODE=1 JUNIT_FILE=junit.xml bash "${actions}/run-pytest.sh"
	# Legacy callers keep warn-only behavior: a missing report still writes
	# an error document and the step succeeds (#1834 keeps it unchanged).
	_entrypoint_golden_case legacy-missing "$work" pytest/all-passing.json:other.json -- \
		STEP=parse bash "${actions}/run-pytest.sh"
}

# Render the action's steps on the same cases, recorded under the legacy names
# with the runner id mapped back, so the two renderings compare equal.
# Usage: _action_render WORK_DIR
_action_render() {
	local work="$1"
	mkdir -p "$work"
	_entrypoint_golden_case legacy-all-passing "$work" pytest/all-passing.json:pytest-results.json -- \
		INPUT_REPORT=pytest-results.json INPUT_EXIT_CODE=0 bash "$DRIVER" "${PROJECT_ROOT}/scripts"
	_entrypoint_golden_case legacy-failing-matrix "$work" pytest/all-outcomes.json:pytest-results.json -- \
		INPUT_REPORT=pytest-results.json INPUT_EXIT_CODE=1 INPUT_MATRIX_KEY=python-version \
		INPUT_MATRIX_VALUE=3.12 bash "$DRIVER" "${PROJECT_ROOT}/scripts"
	_entrypoint_golden_case legacy-coverage "$work" pytest/all-passing.json:pytest-results.json \
		pytest/coverage-standard.json:coverage.json -- \
		INPUT_REPORT=pytest-results.json INPUT_COVERAGE=coverage.json bash "$DRIVER" "${PROJECT_ROOT}/scripts"
	_entrypoint_golden_case legacy-xfail-junit "$work" pytest/xfail-outcomes.json:pytest-results.json \
		junit/pytest-xfail.xml:junit.xml -- \
		INPUT_REPORT=pytest-results.json INPUT_EXIT_CODE=1 INPUT_JUNIT=junit.xml bash "$DRIVER" "${PROJECT_ROOT}/scripts"
}

@test "run-pytest parse: legacy output includes measured branch coverage (golden, #1834, #1719)" {
	run golden_matches "$GOLDEN" _legacy_render "${BATS_TEST_TMPDIR}/golden"
	assert_success
}

@test "pytest-results action: writes the legacy parse step's document and outputs, runner id aside" {
	local legacy action
	legacy="${BATS_TEST_TMPDIR}/legacy.txt"
	action="${BATS_TEST_TMPDIR}/action.txt"
	golden_capture "$legacy" _legacy_render "${BATS_TEST_TMPDIR}/legacy"
	golden_capture "$action" _action_render "${BATS_TEST_TMPDIR}/action"
	# The action stops on a missing report, so the legacy-only case is cut.
	sed -i.bak '/^=== legacy-missing$/,$d' "$legacy"
	run grep -c '"runner": "pytest-results"' "$action"
	assert_output "4"
	sed -i.bak 's/"runner": "pytest-results"/"runner": "run-pytest"/' "$action"
	run diff -u "$legacy" "$action"
	assert_success
}
