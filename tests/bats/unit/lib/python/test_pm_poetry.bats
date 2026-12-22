#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for the poetry adapter of scripts/ci/lib/python/pm.sh
# (#1972)
#
# Each helper runs against the recording stubs of uv, Python and Poetry
# (tests/helpers/python_pm_stubs.bash), so the assertions are on the exact
# commands and environment pm.sh gives Poetry. Nothing here touches a real
# package manager or the network.

bats_require_minimum_version 1.5.0

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/python_pm_stubs"

PM_LIB="${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh"
REQUIREMENTS="${PROJECT_ROOT}/scripts/ci/python-tools/poetry/requirements.txt"
FIND="python find --system --managed-python --no-config"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp" "${BATS_TEST_TMPDIR}/project"
	RUNNER_TEMP="$(cd "${BATS_TEST_TMPDIR}/runner-temp" && pwd -P)"
	PROJECT_DIR="$(cd "${BATS_TEST_TMPDIR}/project" && pwd -P)"
	export RUNNER_TEMP PROJECT_DIR
	unset PYTHON_PACKAGE_MANAGER PYTHON_VERSION VIRTUAL_ENV LGTM_CI_PYTHON_PM_HOME
	unset FAKE_PY_VERSION FAKE_VENV_VERSION FAKE_PY_OLD FAKE_MODULES MOCK_CHECK_EXIT
	unset MOCK_POETRY_VENV MOCK_PYTEST_EXIT
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Run one helper in directory DIR with pm.sh sourced.
_pm_in() {
	local dir="$1"
	shift
	(cd "$dir" && bash -c 'set -eo pipefail; source "$1"; shift; "$@"' _ "$PM_LIB" "$@")
}

_lock() {
	touch "${1:-$PROJECT_DIR}/pyproject.toml" "${1:-$PROJECT_DIR}/poetry.lock"
}

_home() {
	local homes=("$RUNNER_TEMP"/lgtm-ci-python-pm.*)
	[[ ${#homes[@]} -eq 1 && -d "${homes[0]}" ]]
	printf '%s\n' "${homes[0]}"
}

# Install the project at DIR (default the test project) and adopt the job
# directory, as setup-python and then run-pytest would.
_installed() {
	local dir="${1:-$PROJECT_DIR}"
	_lock "$dir"
	_pm_in "$dir" py_pm_install poetry >/dev/null
	LGTM_CI_PYTHON_PM_HOME="$(_home)"
	export LGTM_CI_PYTHON_PM_HOME
}

@test "poetry metadata: lockfile, cache prefix, cache directory and the hash-locked pin" {
	run _pm_in "$PROJECT_DIR" py_pm_lockfile poetry
	assert_output "poetry.lock"
	run _pm_in "$PROJECT_DIR" py_pm_cache_prefix poetry
	assert_output "poetry-v1"
	run _pm_in "$PROJECT_DIR" py_pm_cache_dir poetry
	assert_output "${RUNNER_TEMP}/lgtm-ci-poetry-cache"
	local pin
	pin="$(sed -n 's/^poetry==\([0-9.]*\) .*/\1/p' "$REQUIREMENTS")"
	[[ "$pin" == 2.* ]]
	run _pm_in "$PROJECT_DIR" py_pm_tool_version poetry
	assert_output "$pin"
}

@test "py_pm_require poetry: needs pyproject.toml and poetry.lock" {
	_lock
	run _pm_in "$PROJECT_DIR" py_pm_require poetry
	assert_success
}

@test "py_pm_require poetry: a missing poetry.lock names the other managers' files found" {
	touch "${PROJECT_DIR}/pyproject.toml" "${PROJECT_DIR}/uv.lock" "${PROJECT_DIR}/Pipfile.lock"
	run _pm_in "$PROJECT_DIR" py_pm_require poetry
	assert_failure 2
	assert_output --partial "::error title=Poetry lockfile missing::package-manager: poetry needs pyproject.toml and poetry.lock"
	assert_output --partial "missing poetry.lock. Found uv.lock Pipfile.lock there instead"
	assert_output --partial "(poetry lock)"
}

@test "py_pm_require poetry: with nothing there it says to commit both" {
	run _pm_in "$PROJECT_DIR" py_pm_require poetry
	assert_failure 2
	assert_output --partial "missing pyproject.toml poetry.lock. Commit both (poetry lock)"
}

@test "py_pm_install poetry: env use, check --lock, then sync, all at the project root" {
	_lock
	PYTHON_VERSION=3.12 run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	run grep -v '^  env' "${PYTHON_PM_CALLS}_poetry"
	local flags="--no-plugins --no-ansi --project ${PROJECT_DIR}"
	assert_output "$(printf '%s\n' "${flags} env use ${PYTHON_PM_FAKEPY}" "${flags} check --lock" \
		"${flags} sync" "${flags} env info --path")"
	run python_pm_calls uv
	assert_line --index 0 "$FIND 3.12"
	run grep -c -- "--require-hashes --only-binary :all: -r .*/python-tools/poetry/requirements.txt$" "${PYTHON_PM_CALLS}_uv"
	assert_output "1"
	run python_pm_calls poetry_pin
	assert_output --regexp '^poetry==2\.'
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_install poetry: the environment outranks the job's and the project's settings" {
	_lock
	printf '[virtualenvs]\ncreate = false\nin-project = true\n' >"${PROJECT_DIR}/poetry.toml"
	POETRY_VIRTUALENVS_IN_PROJECT=true POETRY_VIRTUALENVS_CREATE=false \
		POETRY_CACHE_DIR="${PROJECT_DIR}/.cache" POETRY_VIRTUALENVS_PATH="${PROJECT_DIR}/venvs" \
		VIRTUALENV_APP_DATA="${PROJECT_DIR}/app-data" VIRTUALENV_TRY_FIRST_WITH=/elsewhere/python \
		VIRTUALENV_CONFIG_FILE="${PROJECT_DIR}/virtualenv.ini" \
		VIRTUAL_ENV=/elsewhere run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	local home
	home="$(_home)"
	run grep '^  env' "${PYTHON_PM_CALLS}_poetry"
	assert_line --index 0 "  env NO_INTERACTION=1 CREATE=true IN_PROJECT=false SYSTEM_SITE=false KEYRING=false VIRTUAL_ENV="
	assert_line --index 1 "  env VIRTUALENVS_PATH=${home}/venvs CACHE_DIR=${RUNNER_TEMP}/lgtm-ci-poetry-cache"
	assert_line --index 2 "  env CONFIG_DIR=${home}/poetry/config DATA_DIR=${home}/poetry/data"
	# virtualenv's app data and config file are the job's own; no other
	# VIRTUALENV_* setting of the job reaches it.
	assert_line --index 3 "  env VIRTUALENV_APP_DATA=${home}/poetry/virtualenv VIRTUALENV_CONFIG_FILE=${home}/poetry/virtualenv.ini"
	[[ -d "${home}/poetry/virtualenv" && ! -e "${home}/poetry/virtualenv.ini" ]]
	[[ ! -e "${PROJECT_DIR}/.cache" && ! -e "${PROJECT_DIR}/venvs" && ! -e "${PROJECT_DIR}/.venv" ]]
	[[ ! -e "${PROJECT_DIR}/app-data" ]]
}

@test "py_pm_install poetry: a poetry.toml virtualenv option other than always-copy, no-pip or system-site-packages fails before Poetry runs" {
	_lock
	local toml
	local tomls=(
		$'[virtualenvs.options]\napp-data = "local-app-data"\n'
		$'[virtualenvs]\noptions = { extra-search-dir = "wheels", no-pip = true }\n'
		$'virtualenvs.options.try-first-with = "./python"\n'
		$'[virtualenvs.options.creator]\nname = "venv"\n'
		$'[virtualenvs]\noptions = "app-data"\n'
	)
	for toml in "${tomls[@]}"; do
		: >"${PYTHON_PM_CALLS}_poetry"
		printf '%s' "$toml" >"${PROJECT_DIR}/poetry.toml"
		run _pm_in "$PROJECT_DIR" py_pm_install poetry
		assert_failure 2
		assert_output --partial "::error title=Unsupported Poetry virtualenv options::${PROJECT_DIR}/poetry.toml sets virtualenvs.options "
		run python_pm_calls poetry
		assert_output ""
	done
	printf '%s' $'[virtualenvs.options]\napp-data = "a"\nextra-search-dir = "b"\n' >"${PROJECT_DIR}/poetry.toml"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_output --partial "sets virtualenvs.options 'app-data', 'extra-search-dir';"
	run ls -A "$PROJECT_DIR"
	assert_output "$(printf '%s\n' poetry.lock poetry.toml pyproject.toml)"
}

@test "py_pm_install poetry: an empty option key or a non-boolean allowed option fails before Poetry runs" {
	_lock
	local i
	local tomls=(
		$'[virtualenvs.options]\n"" = false\n'
		$'[virtualenvs.options]\n"" = true\n'
		$'[virtualenvs.options.always-copy]\napp-data = "local"\n'
	)
	local named=(
		"sets virtualenvs.options '';"
		"sets virtualenvs.options '';"
		"sets virtualenvs.options 'always-copy' (not true or false);"
	)
	for i in "${!tomls[@]}"; do
		: >"${PYTHON_PM_CALLS}_poetry"
		printf '%s' "${tomls[$i]}" >"${PROJECT_DIR}/poetry.toml"
		run _pm_in "$PROJECT_DIR" py_pm_install poetry
		assert_failure 2
		assert_output --partial "::error title=Unsupported Poetry virtualenv options::${PROJECT_DIR}/poetry.toml ${named[$i]}"
		run python_pm_calls poetry
		assert_output ""
	done
}

@test "py_pm_install poetry: the documented virtualenv options pass, an unreadable poetry.toml fails" {
	_lock
	printf '%s' $'[virtualenvs.options]\nalways-copy = true\nno-pip = true\nsystem-site-packages = true\n' \
		>"${PROJECT_DIR}/poetry.toml"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	: >"${PYTHON_PM_CALLS}_poetry"
	printf '%s' $'[virtualenvs.options\n' >"${PROJECT_DIR}/poetry.toml"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 2
	assert_output --partial "::error title=Unsupported Poetry virtualenv options::${PROJECT_DIR}/poetry.toml cannot be read"
	run python_pm_calls poetry
	assert_output ""
}

@test "py_pm_install poetry: a stale lock stops before sync" {
	_lock
	MOCK_CHECK_EXIT=1 run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 1
	run grep -c ' sync$' "${PYTHON_PM_CALLS}_poetry"
	assert_output "0"
}

@test "py_pm_install poetry: a missing lock fails before any tool install" {
	touch "${PROJECT_DIR}/pyproject.toml"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 2
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls poetry
	assert_output ""
}

@test "py_pm_install poetry: a checked-in .venv is left alone" {
	_lock
	mkdir "${PROJECT_DIR}/.venv"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	run ls -A "${PROJECT_DIR}/.venv"
	assert_output ""
}

@test "py_pm_install poetry: an environment reported outside the job directory is refused" {
	_lock
	mkdir -p "${BATS_TEST_TMPDIR}/outside/bin"
	MOCK_POETRY_VENV="${BATS_TEST_TMPDIR}/outside" run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 1
	assert_output --partial "::error title=Poetry environment outside the job directory::"
}

@test "py_pm_install poetry: an environment on another Python version fails" {
	_lock
	FAKE_VENV_VERSION=3.11.4 run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 1
	assert_output --partial "::error title=Poetry interpreter mismatch::The Poetry environment runs Python 3.11.4, not the requested 3.12.9"
}

@test "py_pm_install poetry: a symlinked poetry/ state directory fails closed" {
	_lock
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	LGTM_CI_PYTHON_PM_HOME="$(_home)"
	export LGTM_CI_PYTHON_PM_HOME
	rm -rf "${LGTM_CI_PYTHON_PM_HOME}/poetry"
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
	ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${LGTM_CI_PYTHON_PM_HOME}/poetry"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 1
	assert_output --partial "::error title=Untrusted Poetry state::"
	run ls -A "${BATS_TEST_TMPDIR}/elsewhere"
	assert_output ""
}

@test "py_pm_install poetry: a symlink at poetry/config, poetry/data or poetry/virtualenv fails closed" {
	_lock
	local sub home
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_success
	home="$(_home)"
	export LGTM_CI_PYTHON_PM_HOME="$home"
	for sub in config data virtualenv; do
		rm -rf "${home}/poetry" "${BATS_TEST_TMPDIR}/elsewhere"
		mkdir -p "${home}/poetry" "${BATS_TEST_TMPDIR}/elsewhere"
		ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${home}/poetry/${sub}"
		: >"${PYTHON_PM_CALLS}_poetry"
		run _pm_in "$PROJECT_DIR" py_pm_install poetry
		assert_failure 1
		assert_output --partial "::error title=Untrusted Poetry state::${home}/poetry/${sub} is a symlink"
		run python_pm_calls poetry
		assert_output ""
		run ls -A "${BATS_TEST_TMPDIR}/elsewhere"
		assert_output ""
	done
}

@test "py_pm_install poetry: a file at poetry/config fails closed" {
	_installed
	rm -rf "${LGTM_CI_PYTHON_PM_HOME}/poetry/config"
	touch "${LGTM_CI_PYTHON_PM_HOME}/poetry/config"
	: >"${PYTHON_PM_CALLS}_poetry"
	run _pm_in "$PROJECT_DIR" py_pm_install poetry
	assert_failure 1
	assert_output --partial "::error title=Untrusted Poetry state::${LGTM_CI_PYTHON_PM_HOME}/poetry/config is a symlink"
	run python_pm_calls poetry
	assert_output ""
}

@test "py_pm_venv: an environment Poetry set up is not one for Pipenv, and the reverse" {
	touch "${PROJECT_DIR}/Pipfile" "${PROJECT_DIR}/Pipfile.lock"
	_installed
	run _pm_in "$PROJECT_DIR" py_pm_venv pipenv
	assert_failure 1
	assert_output --partial "::error title=No Python environment::No pipenv environment for ${PROJECT_DIR}"
	run _pm_in "$PROJECT_DIR" py_pm_exec pipenv pytest tests
	assert_failure 1
	[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]
	run _pm_in "$PROJECT_DIR" py_pm_venv poetry
	assert_success

	rm -rf "${RUNNER_TEMP:?}"/*
	unset LGTM_CI_PYTHON_PM_HOME
	run _pm_in "$PROJECT_DIR" py_pm_install pipenv
	assert_success
	LGTM_CI_PYTHON_PM_HOME="$(_home)"
	export LGTM_CI_PYTHON_PM_HOME
	run _pm_in "$PROJECT_DIR" py_pm_venv poetry
	assert_failure 1
	assert_output --partial "::error title=No Python environment::No poetry environment for ${PROJECT_DIR}"
	run _pm_in "$PROJECT_DIR" py_pm_exec poetry pytest tests
	assert_failure 1
	[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]
	run _pm_in "$PROJECT_DIR" py_pm_venv pipenv
	assert_success
}

@test "py_pm_install poetry: a symlink in the cache directory fails closed" {
	_lock
	local sub cache="${RUNNER_TEMP}/lgtm-ci-poetry-cache"
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
	for sub in "" /artifacts /cache; do
		rm -rf "${RUNNER_TEMP:?}"/*
		[[ -z "$sub" ]] || mkdir "$cache"
		ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${RUNNER_TEMP}/lgtm-ci-poetry-cache${sub}"
		run _pm_in "$PROJECT_DIR" py_pm_install poetry
		assert_failure 1
		assert_output --partial "::error title=Untrusted Poetry cache::"
	done
	run python_pm_calls poetry
	assert_output ""
}

@test "py_pm_venv poetry: found from a subdirectory through the nearest pyproject.toml" {
	_installed
	mkdir -p "${PROJECT_DIR}/tests/unit"
	run _pm_in "${PROJECT_DIR}/tests/unit" py_pm_venv poetry
	assert_success
	assert_output "$(_home)/venvs/project-abc-py3.12"
}

@test "py_pm_venv poetry: without a pyproject.toml above it says to run setup-python" {
	_installed
	rm "${PROJECT_DIR}/pyproject.toml"
	run _pm_in "$PROJECT_DIR" py_pm_venv poetry
	assert_failure 1
	assert_output --partial "No pyproject.toml in ${PROJECT_DIR} or above; run setup-python with package-manager: poetry"
}

@test "py_pm_exec and py_pm_has poetry: run from the venv, never through poetry run or uv" {
	_installed
	: >"${PYTHON_PM_CALLS}_poetry"
	: >"${PYTHON_PM_CALLS}_uv"
	MOCK_PYTEST_EXIT=4 VIRTUAL_ENV=/elsewhere run _pm_in "$PROJECT_DIR" py_pm_exec poetry pytest -q tests
	assert_failure 4
	assert_output "venv=$(_home)/venvs/project-abc-py3.12"
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output "-q tests"
	FAKE_MODULES="pytest" run _pm_in "$PROJECT_DIR" py_pm_has poetry pytest
	assert_success
	FAKE_MODULES="pytest" run _pm_in "$PROJECT_DIR" py_pm_has poetry pytest_cov
	assert_failure 1
	run python_pm_calls poetry
	assert_output ""
	run python_pm_calls uv
	assert_output ""
}
