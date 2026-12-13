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
	unset TEST_PATH COVERAGE COVERAGE_FORMAT COVERAGE_SOURCE MARKERS EXTRA_ARGS JUNIT_FILE JUNIT_REASONS
	unset MOCK_JSON MOCK_JUNIT MOCK_PYTEST_EXIT PYTEST_ADDOPTS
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
	# The run's own JUnit options (#1833) come first, then the caller's.
	assert_line --index 0 --regexp "^run --frozen pytest --junitxml=[^ ]+ -o junit_family=xunit1 tests --json-report --json-report-file=pytest-results\.json$"
	run grep "^exit-code=" "$GITHUB_OUTPUT"
	assert_output "exit-code=0"
}

@test "run-pytest run: coverage and markers compose after --frozen" {
	run bash -c "STEP=run TEST_PATH=tests COVERAGE=true COVERAGE_FORMAT=xml MARKERS='not slow' bash '$SCRIPT'"
	assert_success
	run _uv_calls
	assert_line --index 0 --regexp "^run --frozen pytest --junitxml=[^ ]+ -o junit_family=xunit1 tests "
	assert_line --index 0 --partial "--cov --cov-report=term --cov-report=xml:coverage.xml -m not slow"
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

# uv mock for the run step: the pytest call copies MOCK_JSON to the JSON
# report and MOCK_JUNIT to the path of every --junitxml=<path> argument, then
# exits MOCK_PYTEST_EXIT. The JUnit plan itself runs for real (python3 -I,
# text only).
_mock_uv_pytest() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	export MOCK_CALLS="${BATS_TEST_TMPDIR}/mock_calls_uv"
	: >"$MOCK_CALLS"
	cat >"${mock_bin}/uv" <<'MOCK'
#!/usr/bin/env bash
echo "$@" >>"$MOCK_CALLS"
if [[ "$1 $2 $3" == "run --frozen pytest" ]]; then
	[[ -z "${MOCK_JSON:-}" ]] || cp "$MOCK_JSON" pytest-results.json
	for arg in "$@"; do
		if [[ "$arg" == --junitxml=* && -n "${MOCK_JUNIT:-}" ]]; then
			mkdir -p "$(dirname "${arg#--junitxml=}")"
			cp "$MOCK_JUNIT" "${arg#--junitxml=}"
			# A coarse-timestamp filesystem: the fresh report carries an old time.
			[[ -z "${MOCK_JUNIT_TOUCH:-}" ]] || touch -t "$MOCK_JUNIT_TOUCH" "${arg#--junitxml=}"
		fi
	done
	exit "${MOCK_PYTEST_EXIT:-0}"
fi
exit 0
MOCK
	chmod +x "${mock_bin}/uv"
	export MOCK_JUNIT="${FIXTURES_DIR}/junit/pytest-mixed.xml"
}

_pytest_call() {
	grep '^run --frozen pytest ' "$MOCK_CALLS"
}

_output() {
	sed -n "s/^$1=//p" "$GITHUB_OUTPUT"
}

_no_junit_output() {
	run grep -c '^junit-file=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "run-pytest run: adds its own --junitxml in the xunit1 family when nothing mentions JUnit" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_success
	# One uv call: the plan runs no caller code and no project interpreter.
	run grep -c '' "$MOCK_CALLS"
	assert_output "1"
	run _pytest_call
	assert_output --regexp "^run --frozen pytest --junitxml=${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/ ]+/junit\.xml -o junit_family=xunit1 tests --json-report --json-report-file=pytest-results\.json$"
	local added="${output#*--junitxml=}"
	added="${added%% *}"
	run _output junit-file
	assert_output "$added"
	run cmp "$added" "$MOCK_JUNIT"
	assert_success
}

@test "run-pytest run: says in one line that it added the report and how to turn it off" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_success
	assert_line --regexp "^run-pytest: added --junitxml=${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/ ]+/junit\.xml to show expected-failure reasons \(set junit-reasons: false to turn this off\)$"
	refute_output --partial "no report at"
}

@test "run-pytest run: both JUnit path messages stay literal on one line" {
	_mock_uv_pytest
	local temp="$RUNNER_TEMP/"$'literal\\n\r\n::error::x'
	mkdir -p "$temp"
	run env STEP=run RUNNER_TEMP="$temp" MOCK_JUNIT= bash -O xpg_echo "$SCRIPT"
	assert_success
	assert_output --partial "added --junitxml=$RUNNER_TEMP/"'literal\n\r\n::error::x/'
	assert_output --partial "no report at $RUNNER_TEMP/"'literal\n\r\n::error::x/'
	refute_output --partial $'\n::error::'
}

@test "run-pytest run: junit-reasons false adds nothing, so the run is main's run" {
	_mock_uv_pytest
	export MOCK_JSON="${FIXTURES_DIR}/pytest/junit-pair.json"
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS=false bash '$SCRIPT'"
	assert_success
	assert_output --partial "[INFO] No JUnit report is added (junit-reasons: false)"
	refute_output --partial "run-pytest: added"
	# The command and the outputs are exactly those of the run before #1833.
	run _pytest_call
	assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf 'exit-code=0\nresults-file=pytest-results.json')"
	# The parse step then reads the JSON report's reasons.
	run bash -c "cd '$WORK_DIR' && STEP=parse EXIT_CODE=0 bash '$SCRIPT'"
	assert_success
	run jq -c '[.expected_failures.tests[].reason]' "$RESULTS_OUTPUT"
	assert_output '["ValueError: boom","assert 1 == 0","assert 2 == 0"]'
}

@test "run-pytest run: junit-reasons false still reads the caller's own plain report" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS=false EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	run _pytest_call
	assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json --junitxml=reports/mine.xml"
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/reports/mine.xml"
}

@test "run-pytest run: a junit-reasons value other than true or false warns and adds nothing" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS=yes bash '$SCRIPT'"
	assert_success
	assert_output --partial "junit-reasons must be true or false"
	run _pytest_call
	refute_output --partial "--junitxml"
	_no_junit_output
}

@test "run-pytest run: the log names the junit-reasons value given, reduced to safe characters" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS='no' bash '$SCRIPT'"
	assert_success
	assert_output --partial "junit-reasons must be true or false; 'no' is treated as false"
	assert_output --partial "[INFO] No JUnit report is added (junit-reasons: 'no', treated as false)"
	refute_output --partial "(junit-reasons: false)"
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS='a b;\$(x)' bash '$SCRIPT'"
	assert_output --partial "'a?b???x?' is treated as false"
}

@test "run-pytest run: an unwritable RUNNER_TEMP adds no report and still records the exit status" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests RUNNER_TEMP='${BATS_TEST_TMPDIR}/missing/dir' bash '$SCRIPT'"
	assert_success
	assert_output --partial "[INFO] No JUnit report is added (no temporary directory could be created under RUNNER_TEMP)"
	run _pytest_call
	assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json"
	run _output exit-code
	assert_output "0"
	_no_junit_output
}

@test "run-pytest run: an unwritable RUNNER_TEMP does not read a caller's existing report" {
	_mock_uv_pytest
	mkdir -p "${WORK_DIR}/reports"
	: >"${WORK_DIR}/reports/mine.xml"
	run bash -c "STEP=run TEST_PATH=tests RUNNER_TEMP='${BATS_TEST_TMPDIR}/missing/dir' EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	assert_output --partial "cannot be checked for freshness"
	run _output exit-code
	assert_output "0"
	_no_junit_output
}

@test "run-pytest run: temporary file errors name TMPDIR when RUNNER_TEMP is empty" {
	_mock_uv_pytest
	local missing="${BATS_TEST_TMPDIR}/missing/dir"
	run env STEP=run RUNNER_TEMP= TMPDIR="$missing" bash "$SCRIPT"
	assert_success
	assert_output --partial "no temporary directory could be created under TMPDIR"
	: >"$WORK_DIR/c.xml"
	run env STEP=run RUNNER_TEMP= TMPDIR="$missing" EXTRA_ARGS=--junitxml=c.xml bash "$SCRIPT"
	assert_success
	assert_output --partial "no temporary file under TMPDIR"
	_no_junit_output
}

@test "run-pytest run: a junit-reasons value other than true or false warns whatever the plan" {
	_mock_uv_pytest
	# The caller's own report: the plan is not "add", the value is still checked.
	run bash -c "STEP=run TEST_PATH=tests JUNIT_REASONS=off EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	assert_output --partial "junit-reasons must be true or false"
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/reports/mine.xml"
}

@test "run-pytest run: the added options come before a caller's -- so pytest reads them as options" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='-- tests/odd-path' bash '$SCRIPT'"
	assert_success
	run _pytest_call
	assert_output --regexp "^run --frozen pytest --junitxml=${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/ ]+/junit\.xml -o junit_family=xunit1 tests --json-report --json-report-file=pytest-results\.json -- tests/odd-path$"
	run _output junit-file
	assert_output --regexp "^${RUNNER_TEMP}/lgtm-ci-pytest-junit\."
}

@test "run-pytest run: a caller's report that did not exist before is read whatever its timestamp" {
	_mock_uv_pytest
	# The fresh report's time is not newer than the start of the run (coarse
	# timestamps, a fast suite); it did not exist before, so it is this run's.
	export MOCK_JUNIT_TOUCH=202001010000
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/reports/mine.xml"
}

@test "run-pytest run: a caller's existing report rewritten by the run is read" {
	_mock_uv_pytest
	mkdir -p "${WORK_DIR}/reports"
	: >"${WORK_DIR}/reports/mine.xml"
	touch -t 202001010000 "${WORK_DIR}/reports/mine.xml"
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/reports/mine.xml"
	run compgen -G "${RUNNER_TEMP}/lgtm-ci-pytest-start.*"
	assert_failure
}

@test "run-pytest run: the caller's own --junitxml is kept, never repeated, and read when this run wrote it" {
	_mock_uv_pytest
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_success
	assert_output --partial "pytest already writes a JUnit report"
	run _pytest_call
	assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json --junitxml=reports/mine.xml"
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/reports/mine.xml"
	# The start marker is removed.
	run compgen -G "${RUNNER_TEMP}/lgtm-ci-pytest-start.*"
	assert_failure
}

@test "run-pytest run: a caller's report left by an earlier run is not read" {
	_mock_uv_pytest
	mkdir -p "${WORK_DIR}/reports"
	cp "$MOCK_JUNIT" "${WORK_DIR}/reports/mine.xml"
	touch -t 202001010000 "${WORK_DIR}/reports/mine.xml"
	# pytest stops before it writes the report (killed, crashed).
	export MOCK_JUNIT="" MOCK_PYTEST_EXIT=3
	run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='--junitxml=reports/mine.xml' bash '$SCRIPT'"
	assert_failure 3
	assert_output --partial "The caller's JUnit report was not written by this run"
	_no_junit_output
	run _output exit-code
	assert_output "3"
}

@test "run-pytest run: a symlink is read only when its report was rewritten" {
	_mock_uv_pytest
	touch -t 202001010000 "$WORK_DIR/old.xml"
	ln -s old.xml "$WORK_DIR/c.xml"
	export EXTRA_ARGS=--junitxml=c.xml
	run env STEP=run MOCK_JUNIT= bash "$SCRIPT"
	assert_success
	_no_junit_output
	run env STEP=run bash "$SCRIPT"
	assert_success
	run _output junit-file
	assert_output "$(cd "$WORK_DIR" && pwd -P)/c.xml"
}

@test "run-pytest run: directories and dangling links are never reports" {
	_mock_uv_pytest
	ln -s missing "$WORK_DIR/dangling"
	mkdir "$WORK_DIR/directory"
	local name
	for name in dangling directory; do
		run env STEP=run MOCK_JUNIT= EXTRA_ARGS="--junitxml=$name" bash "$SCRIPT"
		assert_success
		_no_junit_output
	done
}

@test "run-pytest run: JUnit settings in a configuration file add nothing and say why" {
	_mock_uv_pytest
	mkdir -p "${WORK_DIR}/tests"
	printf '[tool.pytest.ini_options]\naddopts = "--junitxml=reports/cfg.xml"\n' >"${WORK_DIR}/pyproject.toml"
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_success
	assert_output --partial "[INFO] No JUnit report is added (JUnit settings in "
	assert_output --partial "/pyproject.toml); expected failures keep the JSON report's reasons"
	run _pytest_call
	refute_output --partial "--junitxml"
	refute_output --partial "junit_family"
	_no_junit_output
}

@test "run-pytest run: a junit_family choice or a disabled plugin adds nothing" {
	_mock_uv_pytest
	local extra
	for extra in '-o junit_family=xunit2' '-p no:junitxml'; do
		: >"$GITHUB_OUTPUT"
		: >"$MOCK_CALLS"
		run bash -c "STEP=run TEST_PATH=tests EXTRA_ARGS='$extra' bash '$SCRIPT'"
		assert_success
		assert_output --partial "No JUnit report is added (JUnit settings in the arguments)"
		run _pytest_call
		assert_output "run --frozen pytest tests --json-report --json-report-file=pytest-results.json $extra"
		_no_junit_output
	done
}

@test "run-pytest run: a plan that cannot run warns, adds nothing and leaves the exit status to pytest" {
	_mock_uv_pytest
	printf '#!/usr/bin/env bash\nexit 1\n' >"${BATS_TEST_TMPDIR}/bin/python3"
	chmod +x "${BATS_TEST_TMPDIR}/bin/python3"
	export MOCK_PYTEST_EXIT=4
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 4
	assert_output --partial "Could not check pytest's options for a JUnit report"
	run _pytest_call
	refute_output --partial "--junitxml"
	run _output exit-code
	assert_output "4"
}

@test "run-pytest run: a failing run keeps its exit status with the JUnit report added" {
	_mock_uv_pytest
	export MOCK_PYTEST_EXIT=1
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 1
	run _output exit-code
	assert_output "1"
	run _output junit-file
	assert_output --regexp "^${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/]+/junit\.xml$"
}

@test "run-pytest run: no junit-file output when pytest wrote no report" {
	_mock_uv_pytest
	export MOCK_JUNIT="" MOCK_PYTEST_EXIT=2
	run bash -c "STEP=run TEST_PATH=tests bash '$SCRIPT'"
	assert_failure 2
	# One line says the added report is missing and why that may be.
	assert_line --regexp "^run-pytest: no report at ${RUNNER_TEMP}/lgtm-ci-pytest-junit\.[^/ ]+/junit\.xml; the project's own JUnit setting took over or pytest stopped early, so expected failures keep the JSON report's reasons$"
	_no_junit_output
	run _output exit-code
	assert_output "2"
}

@test "run-pytest run then parse: the added report gives the marker reasons, the JSON report is unchanged" {
	_mock_uv_pytest
	export MOCK_JSON="${FIXTURES_DIR}/pytest/junit-pair.json" MOCK_PYTEST_EXIT=1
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
