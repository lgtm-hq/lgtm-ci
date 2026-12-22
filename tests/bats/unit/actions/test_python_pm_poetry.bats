#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: setup-python.sh and run-pytest.sh under
#          PYTHON_PACKAGE_MANAGER=poetry (#1972): validation and extras,
#          the Poetry download cache key and its exports, the deps step's
#          outputs and exports, and run-pytest's fail-closed plugin check
#          and run from the project's Poetry venv, never via uv.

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
	export PYTHON_PACKAGE_MANAGER=poetry
	export RESULTS_OUTPUT="${BATS_TEST_TMPDIR}/results/results.json"
	unset EXTRAS COVERAGE VIRTUAL_ENV PYTHON_VERSION FAKE_MODULES MOCK_CHECK_EXIT JUNIT_REASONS
	unset LGTM_CI_PYTHON_PM_HOME MOCK_PYTEST_EXIT CACHE CACHE_MODE INSTALL_DEPENDENCIES
	unset PLATFORM RESOLVED_PYTHON_VERSION POETRY_CACHE_DIR
	POETRY_VERSION="$(sed -n 's/^poetry==\([0-9.]*\).*/\1/p' \
		"${PROJECT_ROOT}/scripts/ci/python-tools/poetry/requirements.txt")"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_setup_step() {
	run bash -c "cd '$WORK_DIR' && STEP='$1' bash '$SETUP'"
}

_lock() {
	touch "${WORK_DIR}/pyproject.toml"
	printf '# lock %s\n' "${1:-abc}" >"${WORK_DIR}/poetry.lock"
}

_sha256() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | cut -d' ' -f1
	else
		shasum -a 256 "$1" | cut -d' ' -f1
	fi
}

# Run the pm-cache step with the action's read-write defaults.
_cache_step() {
	export CACHE="${CACHE-true}" CACHE_MODE="${CACHE_MODE-read-write}"
	export INSTALL_DEPENDENCIES="${INSTALL_DEPENDENCIES-true}" PLATFORM="${PLATFORM-Linux-X64-ubuntu24}"
	export RESOLVED_PYTHON_VERSION="${RESOLVED_PYTHON_VERSION-3.12.9}"
	_setup_step pm-cache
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

@test "setup-python poetry validate: poetry passes, cache modes are allowed, extras are not" {
	local mode extras
	for mode in read-write restore-only off; do
		: >"$GITHUB_OUTPUT"
		CACHE_MODE="$mode" EXTRAS="" _setup_step validate
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=poetry"
	done
	for extras in dev " , " " " ","; do
		: >"$GITHUB_OUTPUT"
		CACHE_MODE=read-write EXTRAS="$extras" _setup_step validate
		assert_failure 2
		assert_output --partial "install-extras is uv-only; with package-manager: poetry"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
}

@test "setup-python poetry: blank extras fail the deps step before any install" {
	_lock
	EXTRAS=" , " _setup_step deps
	assert_failure 2
	assert_output --partial "install-extras is uv-only"
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls poetry
	assert_output ""
}

@test "setup-python poetry: deps installs with check --lock then sync and exports the venv" {
	_lock
	touch "${WORK_DIR}/uv.lock" "${WORK_DIR}/Pipfile" "${WORK_DIR}/Pipfile.lock"
	_setup_step deps
	assert_success
	run grep -E -o '(check --lock|sync)$' "${PYTHON_PM_CALLS}_poetry"
	assert_output "$(printf '%s\n' "check --lock" sync)"
	# No uv or Pipenv project install alongside, even with their files present.
	run grep -E '^(sync|lock|pip install -r [^ ]*/pipenv/)' "${PYTHON_PM_CALLS}_uv"
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
	local homes=("$RUNNER_TEMP"/lgtm-ci-python-pm.*)
	local home="${homes[0]}"
	local venv="${home}/venvs/project-abc-py3.12"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' package-manager=poetry "package-manager-version=${POETRY_VERSION}" \
		run-prefix= "venv-path=${venv}")"
	run cat "$GITHUB_ENV"
	assert_output "$(printf '%s\n' "LGTM_CI_PYTHON_PM_HOME=${home}" "VIRTUAL_ENV=${venv}" \
		PYTHON_PACKAGE_MANAGER=poetry)"
	run cat "$GITHUB_PATH"
	assert_output "${venv}/bin"
	[[ -n "$POETRY_VERSION" ]]
}

@test "setup-python poetry: a missing poetry.lock fails naming the files found" {
	touch "${WORK_DIR}/pyproject.toml" "${WORK_DIR}/uv.lock"
	_setup_step deps
	assert_failure 2
	assert_output --partial "missing poetry.lock. Found uv.lock there instead"
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
}

@test "setup-python poetry: a stale lock fails the deps step with nothing exported" {
	_lock
	MOCK_CHECK_EXIT=1 _setup_step deps
	assert_failure 1
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
}

@test "setup-python poetry pm-cache: key is poetry-v1-platform-poetry-python-sha256(poetry.lock)" {
	_lock
	_cache_step
	assert_success
	local cache="${RUNNER_TEMP}/lgtm-ci-poetry-cache"
	local prefix="poetry-v1-Linux-X64-ubuntu24-${POETRY_VERSION}-3.12.9-"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' "path=${cache}" "key=${prefix}$(_sha256 "${WORK_DIR}/poetry.lock")" \
		"restore-keys=${prefix}" save=true)"
	run cat "$GITHUB_ENV"
	assert_output "POETRY_CACHE_DIR=${cache}"
	[[ -d "${cache}/artifacts" && -d "${cache}/cache" ]]
}

@test "setup-python poetry pm-cache: the key follows poetry.lock and nothing else" {
	_lock one
	touch "${WORK_DIR}/uv.lock" "${WORK_DIR}/Pipfile.lock"
	_cache_step
	local first
	first="$(grep '^key=' "$GITHUB_OUTPUT")"
	: >"$GITHUB_OUTPUT"
	echo changed >"${WORK_DIR}/uv.lock"
	echo changed >"${WORK_DIR}/Pipfile.lock"
	echo changed >"${WORK_DIR}/pyproject.toml"
	_cache_step
	assert_equal "$(grep '^key=' "$GITHUB_OUTPUT")" "$first"
	: >"$GITHUB_OUTPUT"
	_lock two
	_cache_step
	refute [ "$(grep '^key=' "$GITHUB_OUTPUT")" = "$first" ]
}

@test "setup-python poetry pm-cache: restore-only never saves; off, no lock or cache false skip" {
	_lock
	CACHE_MODE=restore-only _cache_step
	assert_success
	run grep -E '^(restore-keys|save)=' "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' restore-keys= save=false)"
	local case
	for case in CACHE=false CACHE_MODE=off; do
		: >"$GITHUB_OUTPUT"
		(export "${case?}" && _cache_step && [[ "$status" -eq 0 ]])
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
	rm "${WORK_DIR}/poetry.lock"
	: >"$GITHUB_OUTPUT"
	_cache_step
	assert_success
	assert_output --partial "::warning title=poetry cache skipped::No poetry.lock in working-directory"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "setup-python poetry pm-cache: a symlink at the cache root or a child fails before any output" {
	_lock
	local cache="${RUNNER_TEMP}/lgtm-ci-poetry-cache" sub
	for sub in "" /artifacts /cache; do
		rm -rf "$cache" "${BATS_TEST_TMPDIR}/elsewhere"
		mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
		[[ -z "$sub" ]] || mkdir -p "$cache"
		ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${cache}${sub}"
		: >"$GITHUB_OUTPUT"
		: >"$GITHUB_ENV"
		_cache_step
		assert_failure 1
		assert_output --partial "::error title=Untrusted Poetry cache::${cache}${sub} is a symlink"
		run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
		assert_output ""
	done
}

@test "run-pytest poetry setup: fails closed naming every missing locked package, installs nothing" {
	_installed
	FAKE_MODULES="pytest" COVERAGE=true run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 1
	assert_output --partial "Missing from the poetry environment: pytest-json-report pytest-cov."
	FAKE_MODULES="pytest pytest_jsonreport pytest_cov" COVERAGE=true run bash -c "STEP=setup bash '$PYTEST'"
	assert_success
	run python_pm_calls uv
	assert_output ""
}

@test "run-pytest poetry run: pytest runs from the Poetry venv with the same exit status" {
	_installed
	: >"${PYTHON_PM_CALLS}_poetry"
	MOCK_PYTEST_EXIT=3 run bash -c "STEP=run TEST_PATH=tests bash '$PYTEST'"
	assert_failure 3
	assert_output --partial "venv=${VIRTUAL_ENV}"
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output --partial "tests --json-report --json-report-file=pytest-results.json"
	run grep '^exit-code=' "$GITHUB_OUTPUT"
	assert_output "exit-code=3"
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls poetry
	assert_output ""
}

@test "run-pytest poetry: COVERAGE other than true or false exits 2" {
	_installed
	COVERAGE=yes FAKE_MODULES="pytest pytest_jsonreport" run bash -c "STEP=setup bash '$PYTEST'"
	assert_failure 2
	assert_output --partial "coverage must be true or false with package-manager: poetry"
}

@test "run-pytest: a package-manager other than the one setup-python used fails before pytest starts" {
	# The project holds both managers' files, as the self-test fixture does.
	touch "${WORK_DIR}/Pipfile" "${WORK_DIR}/Pipfile.lock"
	_installed
	local step
	for step in setup run; do
		PYTHON_PACKAGE_MANAGER=pipenv FAKE_MODULES="pytest pytest_jsonreport" \
			run bash -c "STEP=$step TEST_PATH=tests bash '$PYTEST'"
		assert_failure
		assert_output --partial "::error title=No Python environment::No pipenv environment for ${WORK_DIR}"
	done
	[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]

	# And the reverse: Pipenv's environment is not one for Poetry.
	rm -rf "${RUNNER_TEMP:?}"/*
	unset LGTM_CI_PYTHON_PM_HOME VIRTUAL_ENV
	: >"$GITHUB_ENV"
	PYTHON_PACKAGE_MANAGER=pipenv _setup_step deps
	assert_success
	local line
	while IFS= read -r line; do
		export "${line?}"
	done <"$GITHUB_ENV"
	for step in setup run; do
		PYTHON_PACKAGE_MANAGER=poetry FAKE_MODULES="pytest pytest_jsonreport" \
			run bash -c "STEP=$step TEST_PATH=tests bash '$PYTEST'"
		assert_failure
		assert_output --partial "::error title=No Python environment::No poetry environment for ${WORK_DIR}"
	done
	[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]
}
