#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/run-pytest.sh setup/run steps (#1021):
#          every project-scoped uv invocation after the frozen install is
#          `uv run --frozen`, so no step re-locks the project and fetches
#          git sources of groups the job never installed. The run step
#          adds a JUnit report unless the caller asked for one (#1833).

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/run-pytest.sh"
PROBE="${PROJECT_ROOT}/scripts/ci/actions/../lib/testing/pytest_junit_probe.py"

setup() {
	setup_temp_dir
	save_path
	export WORK_DIR="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK_DIR"
	# results.v1 document (#1080) goes under the test tmpdir, never the repo root.
	export RESULTS_OUTPUT="${BATS_TEST_TMPDIR}/results/results.json"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	mkdir -p "$RUNNER_TEMP"
	unset TEST_PATH COVERAGE COVERAGE_FORMAT COVERAGE_SOURCE MARKERS EXTRA_ARGS JUNIT_FILE
	unset MOCK_PROBE MOCK_JSON MOCK_JUNIT MOCK_PYTEST_EXIT PYTEST_ADDOPTS
	export WORKING_DIRECTORY="$WORK_DIR"
	mock_command_record uv
}

teardown() {
	restore_path
	teardown_temp_dir
}

_uv_calls() {
	cat "${BATS_TEST_TMPDIR}/mock_calls_uv"
}

# uv mock that records calls and fails only for `uv run ...` (missing
# plugin / failing pytest); `uv pip install` still succeeds.
_mock_uv_run_fails() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	local calls_file="${BATS_TEST_TMPDIR}/mock_calls_uv"
	: >"$calls_file"
	cat >"${mock_bin}/uv" <<EOF
#!/usr/bin/env bash
echo "\$@" >>'${calls_file}'
[[ "\$1" == "run" ]] && exit 1
exit 0
EOF
	chmod +x "${mock_bin}/uv"
}

@test "run-pytest setup: probes with uv run --frozen and never a plain uv run" {
	run bash -c "STEP=setup COVERAGE=true bash '$SCRIPT'"
	assert_success
	run _uv_calls
	assert_line --index 0 "run --frozen python -c import pytest; import pytest_jsonreport"
	assert_line --index 1 "run --frozen python -c import pytest_cov"
	run grep -E '^run ' "${BATS_TEST_TMPDIR}/mock_calls_uv"
	refute_output --regexp '^run (python|pytest)'
}

@test "run-pytest setup: installs missing plugins with uv pip, still no plain uv run" {
	# uv exits 1 for the import probes, so both installs happen.
	_mock_uv_run_fails
	run bash -c "STEP=setup COVERAGE=true bash '$SCRIPT'"
	assert_success
	run _uv_calls
	assert_line --index 0 "run --frozen python -c import pytest; import pytest_jsonreport"
	assert_line --index 1 "pip install pytest pytest-json-report"
	assert_line --index 2 "run --frozen python -c import pytest_cov"
	assert_line --index 3 "pip install pytest-cov"
}

@test "run-pytest run: executes pytest through uv run --frozen" {
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_success
	run _uv_calls
	assert_line --index 0 --partial "run --frozen python -I ${PROBE} "
	assert_line --index 1 --partial "run --frozen pytest tests --json-report --json-report-file=pytest-results.json"
	run grep "^exit-code=" "$GITHUB_OUTPUT"
	assert_output "exit-code=0"
}

@test "run-pytest run: coverage and markers compose after --frozen" {
	run bash -c "STEP=run TEST_PATH=tests COVERAGE=true COVERAGE_FORMAT=xml MARKERS='not slow' bash '$SCRIPT'"
	assert_success
	run _uv_calls
	assert_line --index 1 --partial "run --frozen pytest tests"
	assert_line --index 1 --partial "--cov --cov-report=term --cov-report=xml:coverage.xml -m not slow"
}

@test "run-pytest run: pytest failure is recorded as exit-code and propagated" {
	# The workflow runs this step with continue-on-error and reads
	# exit-code from the outputs; the script itself exits with pytest's code.
	_mock_uv_run_fails
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 1
	run grep "^exit-code=" "$GITHUB_OUTPUT"
	assert_output "exit-code=1"
}

# =============================================================================
# JUnit report of the run (#1833)
# =============================================================================

# uv mock for the run step. The probe call writes MOCK_PROBE (its JSON
# answer) to the probe's OUT_FILE, or fails when MOCK_PROBE is "fail"; the
# pytest call copies MOCK_JSON to the JSON report, MOCK_JUNIT to the path of
# an added --junitxml, and exits MOCK_PYTEST_EXIT.
_mock_uv_pytest() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	export MOCK_CALLS="${BATS_TEST_TMPDIR}/mock_calls_uv"
	: >"$MOCK_CALLS"
	cat >"${mock_bin}/uv" <<'MOCK'
#!/usr/bin/env bash
echo "$@" >>"$MOCK_CALLS"
if [[ "$1 $2 $3 $4" == "run --frozen python -I" ]]; then
	[[ "$MOCK_PROBE" == "fail" ]] && exit 4
	printf '%s\n' "$MOCK_PROBE" >"$6"
	exit 0
fi
if [[ "$1 $2 $3" == "run --frozen pytest" ]]; then
	[[ -z "${MOCK_JSON:-}" ]] || cp "$MOCK_JSON" pytest-results.json
	for arg in "$@"; do
		if [[ "$arg" == --junitxml=* && -n "${MOCK_JUNIT:-}" ]]; then
			cp "$MOCK_JUNIT" "${arg#--junitxml=}"
		fi
	done
	exit "${MOCK_PYTEST_EXIT:-0}"
fi
exit 0
MOCK
	chmod +x "${mock_bin}/uv"
}

_pytest_call() {
	grep '^run --frozen pytest ' "$MOCK_CALLS"
}

_output() {
	sed -n "s/^$1=//p" "$GITHUB_OUTPUT"
}

@test "run-pytest run: the probe sees exactly the arguments of the real run" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"none"}'
	run bash -c "STEP=run TEST_PATH=tests MARKERS='not slow' EXTRA_ARGS='-x -q' bash '$SCRIPT'"
	assert_success
	run grep -c '' "$MOCK_CALLS"
	assert_output "2"
	run sed -n '1p' "$MOCK_CALLS"
	assert_output --regexp "^run --frozen python -I ${PROBE} ${RUNNER_TEMP}/lgtm-ci-pytest-probe\.[^ ]+ tests --json-report --json-report-file=pytest-results\.json -m not slow -x -q$"
	# The probe's answer file is removed.
	run compgen -G "${RUNNER_TEMP}/lgtm-ci-pytest-probe.*"
	assert_failure
}

@test "run-pytest run: adds a --junitxml under RUNNER_TEMP when the caller asked for none" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"none"}' MOCK_JUNIT="${FIXTURES_DIR}/junit/pytest-mixed.xml"
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_success
	run _pytest_call
	assert_output --regexp " --junitxml=${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/ ]+/junit\.xml$"
	local added="${output##*--junitxml=}"
	run _output junit-file
	assert_output "$added"
	run cmp "$added" "$MOCK_JUNIT"
	assert_success
	run _output exit-code
	assert_output "0"
}

@test "run-pytest run: the caller's own --junitxml is kept and read, never repeated" {
	_mock_uv_pytest
	local mine="${WORK_DIR}/reports/mine.xml"
	mkdir -p "${WORK_DIR}/reports"
	: >"$mine"
	export MOCK_PROBE="{\"state\":\"caller\",\"path\":\"${mine}\"}"
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	assert_output --partial "pytest already writes a JUnit report"
	run _pytest_call
	assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json --junitxml=reports/mine.xml"
	run _output junit-file
	assert_output "$mine"
}

@test "run-pytest run: a caller path that cannot be a step output is not passed on" {
	_mock_uv_pytest
	local path
	for path in 'reports/relative.xml' '/w/a\nb.xml' '/w/a\rb.xml'; do
		: >"$GITHUB_OUTPUT"
		export MOCK_PROBE="{\"state\":\"caller\",\"path\":\"${path}\"}"
		run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
		assert_success
		run grep -c '^junit-file=' "$GITHUB_OUTPUT"
		assert_output "0"
	done
	run _pytest_call
	refute_output --partial "--junitxml"
}

@test "run-pytest run: a disabled junitxml plugin adds no option" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"unavailable"}'
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='-p no:junitxml' bash '$SCRIPT'"
	assert_success
	assert_output --partial "junitxml plugin is disabled"
	run _pytest_call
	refute_output --partial "--junitxml"
	run grep -c '^junit-file=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "run-pytest run: a failed or unreadable probe warns, adds nothing, leaves the exit status to pytest" {
	_mock_uv_pytest
	local answer
	for answer in fail '' 'not json' '{"state":"other"}'; do
		: >"$GITHUB_OUTPUT"
		export MOCK_PROBE="$answer" MOCK_PYTEST_EXIT=4
		run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
		assert_failure 4
		assert_output --partial "Could not read pytest's options before the run"
		run _output exit-code
		assert_output "4"
	done
	run _pytest_call
	refute_output --partial "--junitxml"
}

@test "run-pytest run: a failing run keeps its exit status with the JUnit report added" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"none"}' MOCK_JUNIT="${FIXTURES_DIR}/junit/pytest-mixed.xml" MOCK_PYTEST_EXIT=1
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 1
	run _output exit-code
	assert_output "1"
	run _output junit-file
	assert_output --regexp "^${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/]+/junit\.xml$"
}

@test "run-pytest run: no junit-file output when pytest wrote no report" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"none"}' MOCK_PYTEST_EXIT=2
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 2
	run grep -c '^junit-file=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "run-pytest run then parse: the added report gives the marker reasons, the JSON report is unchanged" {
	_mock_uv_pytest
	export MOCK_PROBE='{"state":"none"}' MOCK_JSON="${FIXTURES_DIR}/pytest/junit-pair.json"
	export MOCK_JUNIT="${FIXTURES_DIR}/junit/pytest-mixed.xml" MOCK_PYTEST_EXIT=1
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 1
	run cmp "$MOCK_JSON" "${WORK_DIR}/pytest-results.json"
	assert_success
	local junit
	junit="$(_output junit-file)"
	run bash -c "cd '$WORK_DIR' && STEP=parse JUNIT_FILE='$junit' EXIT_CODE=1 bash '$SCRIPT'"
	assert_success
	run jq -c '[.expected_failures.tests[].reason]' "$RESULTS_OUTPUT"
	assert_output '["TICKET-12 @org/team #1 <img src=x> [x](javascript:y) <!-- lgtm-ci:history:start -->","param reason","param reason"]'
	# Without the report the reasons are the exceptions the tests raised.
	run bash -c "cd '$WORK_DIR' && STEP=parse EXIT_CODE=1 bash '$SCRIPT'"
	assert_success
	run jq -c '[.expected_failures.tests[].reason]' "$RESULTS_OUTPUT"
	assert_output '["ValueError: boom","assert 1 == 0","assert 2 == 0"]'
}
