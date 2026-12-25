#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: setup-python.sh and run-pytest.sh under
#          PYTHON_PACKAGE_MANAGER=pipenv (#1972): the selector is checked
#          before any step, extras are refused, the deps step installs
#          through pm.sh and exports the venv and the job's private state
#          directory, and run-pytest validates coverage, fails closed on
#          missing plugins and runs pytest from this project's venv, never
#          via uv or an unrelated VIRTUAL_ENV.

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/python_pm_stubs"

SETUP="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
PYTEST="${PROJECT_ROOT}/scripts/ci/actions/run-pytest.sh"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp" "${BATS_TEST_TMPDIR}/project"
	RUNNER_TEMP="$(cd "${BATS_TEST_TMPDIR}/runner-temp" && pwd -P)"
	WORK_DIR="$(cd "${BATS_TEST_TMPDIR}/project" && pwd -P)"
	export RUNNER_TEMP WORK_DIR WORKING_DIRECTORY="$WORK_DIR"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output" GITHUB_ENV="${BATS_TEST_TMPDIR}/env"
	export GITHUB_PATH="${BATS_TEST_TMPDIR}/path"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_ENV"
	: >"$GITHUB_PATH"
	export PYTHON_PACKAGE_MANAGER=pipenv
	export RESULTS_OUTPUT="${BATS_TEST_TMPDIR}/results/results.json"
	unset EXTRAS COVERAGE VIRTUAL_ENV PYTHON_VERSION FAKE_MODULES MOCK_VERIFY_EXIT JUNIT_REASONS
	unset LGTM_CI_PYTHON_PM_HOME MOCK_PYTEST_EXIT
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

# Run setup-python's deps step for the project and carry its GITHUB_ENV
# lines into this test's environment, as the runner does for later steps.
_installed() {
	_lock
	_setup_step deps
	assert_success
	local line
	while IFS= read -r line; do
		export "${line?}"
	done <"$GITHUB_ENV"
	: >"${PYTHON_PM_CALLS}_uv"
	: >"$GITHUB_OUTPUT"
}

@test "setup-python pipenv: unknown, whitespace and auto selectors exit 2 before any step runs" {
	local m
	for m in auto POETRY ' '; do
		PYTHON_PACKAGE_MANAGER="$m" run bash -c "STEP=uv-version bash '$SETUP'"
		assert_failure 2
		run python_pm_calls uv
		assert_output ""
	done
}

@test "setup-python: an empty selector is uv, like unset" {
	PYTHON_PACKAGE_MANAGER="" run bash -c "STEP=uv-version bash '$SETUP'"
	assert_success
	run python_pm_calls uv
	assert_output "--version"
}

@test "setup-python pipenv: non-empty extras fail fast instead of being ignored" {
	_lock
	local step
	for step in deps pm-cache; do
		EXTRAS="dev" CACHE=true CACHE_MODE=read-write PLATFORM=Linux-X64-ubuntu24 \
			RESOLVED_PYTHON_VERSION=3.12.9 _setup_step "$step"
		assert_failure 2
		assert_output --partial "::error title=Extras not supported::package-manager: pipenv takes no extras"
		assert_output --partial "Declare the extra on the dependency's entry in the Pipfile"
	done
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
}

@test "setup-python pipenv: blank extras still fail; only an empty value passes" {
	_lock
	EXTRAS=" , " _setup_step deps
	assert_failure 2
	assert_output --partial "pipenv takes no extras"
	EXTRAS="" _setup_step deps
	assert_success
}

@test "pm.sh py_pm_install: pipenv with an extra returns 2 before any download" {
	_lock
	run bash -c "cd '$WORK_DIR' && source '${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh' && py_pm_install pipenv dev"
	assert_failure 2
	assert_output --partial "::error title=Extras not supported::"
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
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
	local homes=("$RUNNER_TEMP"/lgtm-ci-python-pm.*)
	local home="${homes[0]}"
	local venv="${home}/venvs/project-abc"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' package-manager=pipenv \
		"package-manager-version=$(sed -n 's/^pipenv==\([0-9.]*\).*/\1/p' \
			"${PROJECT_ROOT}/scripts/ci/python-tools/pipenv/requirements.txt")" \
		run-prefix= "venv-path=${venv}")"
	run cat "$GITHUB_ENV"
	assert_output "$(printf '%s\n' "LGTM_CI_PYTHON_PM_HOME=${home}" "VIRTUAL_ENV=${venv}" \
		PYTHON_PACKAGE_MANAGER=pipenv)"
	run cat "$GITHUB_PATH"
	assert_output "${venv}/bin"
}

@test "setup-python pipenv: a .venv pointer file fails deps with nothing exported" {
	_lock
	printf 'local/myenv\n' >"${WORK_DIR}/.venv"
	_setup_step deps
	assert_failure 2
	assert_output --partial ".venv is a file or symlink"
	[[ ! -e "${WORK_DIR}/local" ]]
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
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

@test "setup-python pipenv: python-version reports the uv-managed interpreter deps installs with, never a venv" {
	PYTHON_VERSION=3.13 VIRTUAL_ENV=/elsewhere _setup_step python-version
	assert_success
	run python_pm_calls uv
	assert_output "python find --system --managed-python --no-config 3.13"
	run cat "$GITHUB_OUTPUT"
	assert_output "version=3.12.9"
	# deps asks uv the same question.
	: >"${PYTHON_PM_CALLS}_uv"
	_lock
	PYTHON_VERSION=3.13 VIRTUAL_ENV=/elsewhere _setup_step deps
	assert_success
	run python_pm_calls uv
	assert_line --index 0 "python find --system --managed-python --no-config 3.13"
}

@test "setup-python pipenv: python-version ignores a project .venv and an active VIRTUAL_ENV on another Python (real uv)" {
	restore_path
	command -v uv >/dev/null 2>&1 || skip "uv is not installed"
	local -a minors
	mapfile -t minors < <(cd / && uv python list --only-installed --managed-python --no-config 2>/dev/null |
		sed -n 's/^cpython-\(3\.[0-9]*\)\..*/\1/p' | sort -u)
	((${#minors[@]} >= 2)) || skip "needs two uv-managed Python minor versions"
	local venv_minor="${minors[0]}" want_minor="${minors[1]}" want got_venv
	want="$(cd / && "$(uv python find --system --managed-python --no-config "$want_minor")" -I -c \
		'import platform; print(platform.python_version())')"
	(cd "$WORK_DIR" && uv venv --quiet --no-config --python "$venv_minor" .venv) || skip "uv venv failed"
	got_venv="$("${WORK_DIR}/.venv/bin/python" -I -c 'import platform; print(platform.python_version())')"
	[[ "$got_venv" != "$want" ]]
	PYTHON_VERSION="$want_minor" VIRTUAL_ENV="${WORK_DIR}/.venv" _setup_step python-version
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "version=${want}"
}

@test "run-pytest pipenv setup: present plugins pass without any install" {
	_installed
	FAKE_MODULES="pytest pytest_jsonreport pytest_cov" COVERAGE=true \
		run bash -c "STEP=setup bash '$PYTEST'"
	assert_success
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv setup: fails closed naming every missing locked package" {
	_installed
	FAKE_MODULES="pytest" COVERAGE=true run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "Missing from the pipenv environment: pytest-json-report pytest-cov."
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv setup: pytest-cov is only required with coverage" {
	_installed
	FAKE_MODULES="pytest_jsonreport" run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "Missing from the pipenv environment: pytest."
	refute_output --partial "pytest-cov"
}

@test "run-pytest pipenv: COVERAGE other than true or false exits 2 in setup and run" {
	_installed
	local value step
	for value in '' ' ' yes TRUE; do
		for step in setup run; do
			: >"${PYTHON_PM_CALLS}_venv_pytest"
			COVERAGE="$value" FAKE_MODULES="pytest pytest_jsonreport" \
				run bash -c "STEP=$step bash '$PYTEST'"
			assert_failure 2
			assert_output --partial "coverage must be true or false with package-manager: pipenv"
			run cat "${PYTHON_PM_CALLS}_venv_pytest"
			assert_output ""
		done
	done
}

@test "run-pytest pipenv run: pytest runs from the venv with the same arguments and exit status" {
	_installed
	MOCK_PYTEST_EXIT=3 run bash -c "STEP=run TEST_PATH=tests MARKERS='not slow' bash '$PYTEST'"
	assert_failure 3
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output --regexp "^--junitxml=[^ ]+ -o junit_family=xunit1 tests --json-report --json-report-file=pytest-results\.json -m not slow$"
	run grep '^exit-code=' "$GITHUB_OUTPUT"
	assert_output "exit-code=3"
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest pipenv run: an exported VIRTUAL_ENV of another project is not used" {
	_installed
	local other="${BATS_TEST_TMPDIR}/other-venv"
	mkdir -p "${other}/bin"
	printf '#!/usr/bin/env bash\necho other >"%s"\n' "${BATS_TEST_TMPDIR}/other-ran" >"${other}/bin/pytest"
	chmod +x "${other}/bin/pytest"
	VIRTUAL_ENV="$other" run bash -c "STEP=run TEST_PATH=tests bash '$PYTEST'"
	assert_success
	[[ ! -e "${BATS_TEST_TMPDIR}/other-ran" ]]
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output --partial "tests --json-report"
}

@test "run-pytest pipenv setup: without a Pipenv environment it says to run setup-python once" {
	export VIRTUAL_ENV="${BATS_TEST_TMPDIR}/unrelated"
	mkdir -p "${VIRTUAL_ENV}/bin"
	cp "$PYTHON_PM_FAKEPY" "${VIRTUAL_ENV}/bin/python"
	FAKE_MODULES="pytest pytest_jsonreport" run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "run setup-python with package-manager: pipenv and this working-directory first"
	refute_output --partial "Missing from the pipenv environment"
}
