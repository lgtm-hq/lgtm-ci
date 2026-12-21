#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/python/pm.sh (#1972)
#
# Each helper runs against recording stubs of uv, Python and Pipenv
# (tests/helpers/python_pm_stubs.bash), so the assertions are on the exact
# commands and environment the helper uses. Nothing here touches a real
# package manager or the network.

bats_require_minimum_version 1.5.0

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/python_pm_stubs"

PM_LIB="${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh"
REQUIREMENTS="${PROJECT_ROOT}/scripts/ci/python-tools/pipenv/requirements.txt"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	export RUNNER_TEMP="${BATS_TEST_TMPDIR}/runner-temp"
	mkdir -p "$RUNNER_TEMP" "${BATS_TEST_TMPDIR}/project"
	# The physical path, as the helpers see it through $PWD.
	PROJECT_DIR="$(cd "${BATS_TEST_TMPDIR}/project" && pwd -P)"
	export PROJECT_DIR
	unset PYTHON_PACKAGE_MANAGER PACKAGE_MANAGER PYTHON_VERSION VIRTUAL_ENV
	unset FAKE_PY_VERSION FAKE_VENV_VERSION FAKE_PY_OLD FAKE_MODULES MOCK_VERIFY_EXIT
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Run one helper in the project directory with pm.sh sourced under
# `set -eo pipefail` (no -u: see tests/bats/unit/lib/node/test_pm.bats).
_pm() {
	(cd "$PROJECT_DIR" && bash -c 'set -eo pipefail; source "$1"; shift; "$@"' _ "$PM_LIB" "$@")
}

_lock() {
	touch "${PROJECT_DIR}/Pipfile" "${PROJECT_DIR}/Pipfile.lock"
}

# =============================================================================
# py_pm_validate
# =============================================================================

@test "py_pm_validate: unset means uv" {
	run _pm py_pm_validate
	assert_success
	assert_output "uv"
}

@test "py_pm_validate: uv and pipenv pass through" {
	local m
	for m in uv pipenv; do
		PYTHON_PACKAGE_MANAGER="$m" run _pm py_pm_validate
		assert_success
		assert_output "$m"
	done
}

@test "py_pm_validate: auto is refused with exit 2" {
	PYTHON_PACKAGE_MANAGER=auto run _pm py_pm_validate
	assert_failure 2
	assert_output --partial "package-manager: auto is not supported"
}

@test "py_pm_validate: empty, poetry and unknown values exit 2 naming the value" {
	PYTHON_PACKAGE_MANAGER="" run _pm py_pm_validate
	assert_failure 2
	assert_output --partial "must not be empty"
	local m
	for m in poetry pip UV 'uv;id'; do
		PYTHON_PACKAGE_MANAGER="$m" run _pm py_pm_validate
		assert_failure 2
		assert_output --partial "Unsupported Python package manager"
		assert_output --partial "(expected uv, pipenv)"
	done
}

@test "py_pm_validate: the Node PACKAGE_MANAGER is never read" {
	PACKAGE_MANAGER=npm run _pm py_pm_validate
	assert_success
	assert_output "uv"
}

# =============================================================================
# py_pm_require
# =============================================================================

@test "py_pm_require: pipenv accepts Pipfile with Pipfile.lock" {
	_lock
	run _pm py_pm_require pipenv
	assert_success
	assert_output ""
}

@test "py_pm_require: pipenv without Pipfile.lock names the competing uv files" {
	touch "${PROJECT_DIR}/Pipfile" "${PROJECT_DIR}/pyproject.toml" "${PROJECT_DIR}/uv.lock"
	run _pm py_pm_require pipenv
	assert_failure 2
	assert_output --partial "needs Pipfile and Pipfile.lock in ${PROJECT_DIR}; missing Pipfile.lock."
	assert_output --partial "Found pyproject.toml uv.lock there instead"
}

@test "py_pm_require: pipenv with neither file says to commit them" {
	run _pm py_pm_require pipenv
	assert_failure 2
	assert_output --partial "missing Pipfile Pipfile.lock."
	assert_output --partial "Commit both (pipenv lock)"
}

@test "py_pm_require: uv checks nothing here; unknown managers exit 2" {
	run _pm py_pm_require uv
	assert_success
	run _pm py_pm_require poetry
	assert_failure 2
}

# =============================================================================
# Lockfile and cache metadata
# =============================================================================

@test "metadata: lockfile and cache prefix per manager, uv keeps uv-v3" {
	run _pm py_pm_lockfile uv
	assert_output "uv.lock"
	run _pm py_pm_lockfile pipenv
	assert_output "Pipfile.lock"
	run _pm py_pm_cache_prefix uv
	assert_output "uv-v3"
	run _pm py_pm_cache_prefix pipenv
	assert_output "pipenv-v1"
	run _pm py_pm_cache_prefix poetry
	assert_failure 2
}

@test "metadata: the pipenv version is the hash-locked pin" {
	local pin
	pin="$(sed -n 's/^pipenv==\([0-9.]*\).*/\1/p' "$REQUIREMENTS")"
	[[ -n "$pin" ]]
	run _pm py_pm_tool_version pipenv
	assert_success
	assert_output "$pin"
	run _pm py_pm_tool_version uv
	assert_output "0.14.0"
}

# =============================================================================
# py_pm_install
# =============================================================================

@test "py_pm_install: pipenv installs the tool hash-locked, then verify and sync --dev" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_line --index 0 "python find"
	assert_line --index 1 "venv --quiet --no-config --clear --python ${PYTHON_PM_FAKEPY} ${RUNNER_TEMP}/lgtm-ci-python-pm/pipenv-tool"
	assert_line --index 2 "pip install --quiet --no-config --python ${RUNNER_TEMP}/lgtm-ci-python-pm/pipenv-tool/bin/python --require-hashes --only-binary :all: -r ${PROJECT_ROOT}/scripts/ci/lib/python/../../python-tools/pipenv/requirements.txt"
	run grep -v '^  env' "${PYTHON_PM_CALLS}_pipenv"
	assert_output "$(printf '%s\n' verify "sync --dev --python ${PYTHON_PM_FAKEPY}" --venv)"
}

@test "py_pm_install: every pipenv call runs with the fixed environment" {
	_lock
	export VIRTUAL_ENV=/elsewhere PIPENV_SYSTEM=1 PIPENV_VENV_IN_PROJECT=1 PIPENV_DONT_LOAD_ENV=0
	run _pm py_pm_install pipenv
	assert_success
	run grep -c "^  env DONT_LOAD_ENV=1 IGNORE_VIRTUALENVS=1 NOSPIN=1 VENV_IN_PROJECT=0 SYSTEM= VIRTUAL_ENV=$" "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
	run grep -c "^  env PIPFILE=${PROJECT_DIR}/Pipfile WORKON_HOME=${RUNNER_TEMP}/lgtm-ci-python-pm/venvs$" "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
}

@test "py_pm_install: the interpreter is the one uv resolves for PYTHON_VERSION" {
	_lock
	PYTHON_VERSION=3.13 run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_line --index 0 "python find 3.13"
}

@test "py_pm_install: a stale lock stops at pipenv verify" {
	_lock
	MOCK_VERIFY_EXIT=1 run _pm py_pm_install pipenv
	assert_failure 1
	run grep -v '^  env' "${PYTHON_PM_CALLS}_pipenv"
	assert_output "verify"
}

@test "py_pm_install: a venv on another Python version fails naming both" {
	_lock
	FAKE_VENV_VERSION=3.11.4 run _pm py_pm_install pipenv
	assert_failure 1
	assert_output --partial "runs Python 3.11.4, not the requested 3.12.9"
}

@test "py_pm_install: a project interpreter older than 3.11 gets a uv-managed 3.12 for Pipenv" {
	_lock
	FAKE_PY_OLD=1 run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_line --index 1 "python install 3.12"
	assert_line --index 2 "python find 3.12"
}

@test "py_pm_install: a Pipenv already installed in this job is reused" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	: >"${PYTHON_PM_CALLS}_uv"
	run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_output "python find"
}

@test "py_pm_install: a missing lockfile fails before anything is installed" {
	touch "${PROJECT_DIR}/Pipfile"
	run _pm py_pm_install pipenv
	assert_failure 2
	run python_pm_calls uv
	assert_output ""
}

@test "py_pm_install: uv and unknown managers exit 2" {
	run _pm py_pm_install uv
	assert_failure 2
	assert_output --partial "uv installs through setup-python.sh"
	run _pm py_pm_install poetry
	assert_failure 2
}

# =============================================================================
# py_pm_exec, py_pm_has, py_pm_venv
# =============================================================================

_venv_with() {
	local venv="${BATS_TEST_TMPDIR}/venv"
	mkdir -p "${venv}/bin"
	cp "$PYTHON_PM_FAKEPY" "${venv}/bin/python"
	cat >"${venv}/bin/pytest" <<EOF
#!/usr/bin/env bash
echo "pytest \$* venv=\$VIRTUAL_ENV"
exit ${1:-0}
EOF
	chmod +x "${venv}/bin/pytest"
	export VIRTUAL_ENV="$venv"
}

@test "py_pm_exec: pipenv runs the venv's executable directly and keeps its exit status" {
	_venv_with 5
	run _pm py_pm_exec pipenv pytest -q tests
	assert_failure 5
	assert_output "pytest -q tests venv=${BATS_TEST_TMPDIR}/venv"
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_exec: an executable missing from the venv exits 127 naming it" {
	_venv_with
	run -127 _pm py_pm_exec pipenv coverage report
	assert_output --partial "coverage is not installed in the pipenv environment"
}

@test "py_pm_exec: uv goes through uv run --frozen" {
	run _pm py_pm_exec uv pytest -q
	assert_success
	run python_pm_calls uv
	assert_output "run --frozen pytest -q"
}

@test "py_pm_has: pipenv asks the venv interpreter, isolated, for the module" {
	_venv_with
	FAKE_MODULES="pytest pytest_jsonreport" run _pm py_pm_has pipenv pytest_jsonreport
	assert_success
	FAKE_MODULES="pytest" run _pm py_pm_has pipenv pytest_cov
	assert_failure 1
}

@test "py_pm_has: a name that is not a module exits 2" {
	_venv_with
	run _pm py_pm_has pipenv 'os; import sys'
	assert_failure 2
}

@test "py_pm_has: uv probes with uv run --frozen" {
	run _pm py_pm_has uv pytest_cov
	assert_success
	run python_pm_calls uv
	assert_output "run --frozen python -c import pytest_cov"
}

@test "py_pm_venv: without VIRTUAL_ENV or an installed Pipenv it says to run setup-python" {
	run _pm py_pm_venv pipenv
	assert_failure 1
	assert_output --partial "run setup-python with package-manager: pipenv first"
}

@test "py_pm_venv: without VIRTUAL_ENV it asks the installed Pipenv" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	run _pm py_pm_venv pipenv
	assert_success
	assert_output "${RUNNER_TEMP}/lgtm-ci-python-pm/venvs/project-abc"
}

@test "py_pm_exec and py_pm_has: an unknown manager exits 2 before looking for a venv" {
	run _pm py_pm_exec poetry pytest
	assert_failure 2
	run _pm py_pm_has poetry pytest
	assert_failure 2
	refute_output --partial "No poetry environment"
}
