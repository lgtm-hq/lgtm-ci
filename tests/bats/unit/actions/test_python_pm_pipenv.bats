#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: setup-python.sh and run-pytest.sh under
#          PYTHON_PACKAGE_MANAGER=pipenv (#1972): the selector is checked
#          before any step, extras are refused, the deps step installs
#          through pm.sh and exports the venv, and run-pytest fails closed
#          on missing plugins and runs pytest from the venv, never via uv.

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/python_pm_stubs"

SETUP="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
PYTEST="${PROJECT_ROOT}/scripts/ci/actions/run-pytest.sh"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	mkdir -p "$RUNNER_TEMP" "${BATS_TEST_TMPDIR}/project"
	WORK_DIR="$(cd "${BATS_TEST_TMPDIR}/project" && pwd -P)"
	export WORK_DIR WORKING_DIRECTORY="$WORK_DIR"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output" GITHUB_ENV="${BATS_TEST_TMPDIR}/env"
	export GITHUB_PATH="${BATS_TEST_TMPDIR}/path"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_ENV"
	: >"$GITHUB_PATH"
	export PYTHON_PACKAGE_MANAGER=pipenv
	export RESULTS_OUTPUT="${BATS_TEST_TMPDIR}/results/results.json"
	unset EXTRAS COVERAGE VIRTUAL_ENV PYTHON_VERSION FAKE_MODULES MOCK_VERIFY_EXIT JUNIT_REASONS
}

teardown() {
	restore_path
	teardown_temp_dir
}

_setup_step() {
	run bash -c "cd '$WORK_DIR' && STEP='$1' bash '$SETUP'"
}

_lock() {
	touch "${WORK_DIR}/Pipfile" "${WORK_DIR}/Pipfile.lock"
}

_venv() {
	local venv="${BATS_TEST_TMPDIR}/venv"
	mkdir -p "${venv}/bin"
	cp "$PYTHON_PM_FAKEPY" "${venv}/bin/python"
	cat >"${venv}/bin/pytest" <<'EOF'
#!/usr/bin/env bash
echo "$*" >"${PYTHON_PM_CALLS}_venv_pytest"
exit "${MOCK_PYTEST_EXIT:-0}"
EOF
	chmod +x "${venv}/bin/pytest"
	export VIRTUAL_ENV="$venv"
}

@test "setup-python pipenv: unknown and auto selectors exit 2 before any step runs" {
	local m
	for m in auto poetry ''; do
		PYTHON_PACKAGE_MANAGER="$m" run bash -c "STEP=uv-version bash '$SETUP'"
		assert_failure 2
		run python_pm_calls uv
		assert_output ""
	done
}

@test "setup-python pipenv: non-empty extras fail fast instead of being ignored" {
	_lock
	EXTRAS="dev" _setup_step deps
	assert_failure 2
	assert_output --partial "install-extras is uv-only"
	run python_pm_calls uv
	assert_output ""
}

@test "setup-python pipenv: blank extras are not extras" {
	_lock
	EXTRAS=" , " _setup_step deps
	assert_success
}

@test "setup-python pipenv: deps installs with verify then sync --dev and exports the venv" {
	_lock
	touch "${WORK_DIR}/pyproject.toml" "${WORK_DIR}/uv.lock"
	_setup_step deps
	assert_success
	run grep -v '^  env' "${PYTHON_PM_CALLS}_pipenv"
	assert_output "$(printf '%s\n' verify "sync --dev --python ${PYTHON_PM_FAKEPY}" --venv)"
	# No uv project install alongside, even with uv files present.
	run grep -E '^(sync|lock|pip install -r)' "${PYTHON_PM_CALLS}_uv"
	assert_output ""
	local venv="${RUNNER_TEMP}/lgtm-ci-python-pm/venvs/project-abc"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' package-manager=pipenv \
		"package-manager-version=$(sed -n 's/^pipenv==\([0-9.]*\).*/\1/p' \
			"${PROJECT_ROOT}/scripts/ci/python-tools/pipenv/requirements.txt")" \
		run-prefix= "venv-path=${venv}")"
	run cat "$GITHUB_ENV"
	assert_output "VIRTUAL_ENV=${venv}"
	run cat "$GITHUB_PATH"
	assert_output "${venv}/bin"
}

@test "setup-python pipenv: a missing Pipfile.lock fails naming the uv files found" {
	touch "${WORK_DIR}/Pipfile" "${WORK_DIR}/pyproject.toml"
	_setup_step deps
	assert_failure 2
	assert_output --partial "missing Pipfile.lock. Found pyproject.toml there instead"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "setup-python pipenv: a stale lock fails the deps step with no outputs" {
	_lock
	MOCK_VERIFY_EXIT=1 _setup_step deps
	assert_failure 1
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
}

@test "setup-python pipenv: interpreter steps stay on uv" {
	_setup_step python-version
	assert_success
	run python_pm_calls uv
	assert_output "python find"
}

@test "run-pytest pipenv setup: present plugins pass without any install" {
	_venv
	FAKE_MODULES="pytest pytest_jsonreport pytest_cov" COVERAGE=true \
		run bash -c "STEP=setup bash '$PYTEST'"
	assert_success
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv setup: fails closed naming every missing locked package" {
	_venv
	FAKE_MODULES="pytest" COVERAGE=true run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "Missing from the pipenv environment: pytest-json-report pytest-cov."
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv setup: pytest-cov is only required with coverage" {
	_venv
	FAKE_MODULES="pytest_jsonreport" run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "Missing from the pipenv environment: pytest."
	refute_output --partial "pytest-cov"
}

@test "run-pytest pipenv run: pytest runs from the venv with the same arguments and exit status" {
	_venv
	MOCK_PYTEST_EXIT=3 run bash -c "STEP=run TEST_PATH=tests MARKERS='not slow' bash '$PYTEST'"
	assert_failure 3
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output --regexp "^--junitxml=[^ ]+ -o junit_family=xunit1 tests --json-report --json-report-file=pytest-results\.json -m not slow$"
	run grep '^exit-code=' "$GITHUB_OUTPUT"
	assert_output "exit-code=3"
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv setup: without a Pipenv environment it says to run setup-python once" {
	run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "run setup-python with package-manager: pipenv first"
	refute_output --partial "Missing from the pipenv environment"
}
