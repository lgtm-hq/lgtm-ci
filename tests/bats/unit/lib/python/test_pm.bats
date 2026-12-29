#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/lib/python/pm.sh (#1972)
#
# Each helper runs against recording stubs of uv, Python and Pipenv
# (tests/helpers/python_pm_stubs.bash), so the assertions are on the exact
# commands and environment the helper uses. Nothing here touches a real
# package manager or the network; the one test that asks the real uv for
# an interpreter skips without it.

bats_require_minimum_version 1.5.0

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/python_pm_stubs"

PM_LIB="${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh"
REQUIREMENTS="${PROJECT_ROOT}/scripts/ci/python-tools/pipenv/requirements.txt"
FIND="python find --system --managed-python --no-config"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp" "${BATS_TEST_TMPDIR}/project"
	# Physical paths, as the helpers see them through pwd -P.
	RUNNER_TEMP="$(cd "${BATS_TEST_TMPDIR}/runner-temp" && pwd -P)"
	PROJECT_DIR="$(cd "${BATS_TEST_TMPDIR}/project" && pwd -P)"
	export RUNNER_TEMP PROJECT_DIR
	unset PYTHON_PACKAGE_MANAGER PACKAGE_MANAGER PYTHON_VERSION VIRTUAL_ENV LGTM_CI_PYTHON_PM_HOME
	unset FAKE_PY_VERSION FAKE_VENV_VERSION FAKE_PY_OLD FAKE_MODULES MOCK_VERIFY_EXIT
	unset FAKE_WINDOWS MOCK_PIPENV_VENV MOCK_PYTEST_EXIT MOCK_REDIRECT
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Run one helper in the project directory with pm.sh (default PM_LIB)
# sourced under `set -eo pipefail` (no -u: see
# tests/bats/unit/lib/node/test_pm.bats).
_pm() {
	(cd "$PROJECT_DIR" && bash -c 'set -eo pipefail; source "$1"; shift; "$@"' _ "$PM_LIB" "$@")
}

# Run one helper in directory DIR.
_pm_in() {
	local dir="$1"
	shift
	(cd "$dir" && bash -c 'set -eo pipefail; source "$1"; shift; "$@"' _ "$PM_LIB" "$@")
}

_lock() {
	touch "${1:-$PROJECT_DIR}/Pipfile" "${1:-$PROJECT_DIR}/Pipfile.lock"
}

# Export the private state directory the last install made, as
# setup-python's GITHUB_ENV line does for later steps.
_adopt_home() {
	local homes=("$RUNNER_TEMP"/lgtm-ci-python-pm.*)
	[[ ${#homes[@]} -eq 1 && -d "${homes[0]}" ]]
	export LGTM_CI_PYTHON_PM_HOME="${homes[0]}"
}

# Install the project at DIR (default the test project) and adopt the job
# directory, as setup-python and then run-pytest would.
_installed() {
	local dir="${1:-$PROJECT_DIR}"
	_lock "$dir"
	_pm_in "$dir" py_pm_install pipenv >/dev/null
	_adopt_home
}

_sha256() {
	shasum -a 256 "$1" | awk '{print $1}'
}

# =============================================================================
# py_pm_validate
# =============================================================================

@test "py_pm_validate: unset means uv" {
	run _pm py_pm_validate
	assert_success
	assert_output "uv"
}

@test "py_pm_validate: empty means uv, like unset" {
	PYTHON_PACKAGE_MANAGER="" run _pm py_pm_validate
	assert_success
	assert_output "uv"
	run _pm py_pm_validate ""
	assert_success
	assert_output "uv"
}

@test "py_pm_validate: uv, pipenv and poetry pass through" {
	local m
	for m in uv pipenv poetry; do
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

@test "py_pm_validate: whitespace, miscased and unknown values exit 2 naming the value" {
	local m
	for m in ' ' $'\t' ' uv' ' poetry' POETRY pip UV 'uv;id'; do
		PYTHON_PACKAGE_MANAGER="$m" run _pm py_pm_validate
		assert_failure 2
		assert_output --partial "Unsupported Python package manager"
		assert_output --partial "(expected uv, pipenv, poetry)"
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
	run _pm py_pm_lockfile poetry
	assert_output "poetry.lock"
	run _pm py_pm_cache_prefix poetry
	assert_output "poetry-v1"
	run _pm py_pm_cache_prefix pip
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

@test "py_pm_install: pipenv installs hash-locked into a fresh private directory, then verify and sync --dev" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	local home="$LGTM_CI_PYTHON_PM_HOME" tool
	tool="${LGTM_CI_PYTHON_PM_HOME}/tools/pipenv-$(_sha256 "$REQUIREMENTS")"
	[[ "$home" == "${RUNNER_TEMP}/lgtm-ci-python-pm."* ]]
	run ls -ld "$home"
	assert_output --regexp "^drwx------"
	run python_pm_calls uv
	assert_line --index 0 "$FIND"
	assert_line --index 1 "venv --quiet --no-config --clear --python ${PYTHON_PM_FAKEPY} ${tool}"
	assert_line --index 2 "pip install --quiet --no-config --python ${tool}/bin/python --require-hashes --only-binary :all: -r ${PROJECT_ROOT}/scripts/ci/lib/python/../../python-tools/pipenv/requirements.txt"
	run grep -v '^  env' "${PYTHON_PM_CALLS}_pipenv"
	assert_output "$(printf '%s\n' verify "sync --dev --python ${PYTHON_PM_FAKEPY}" --venv)"
	run python_pm_calls pipenv_exe
	assert_output "$(printf '%s\n' "${tool}/bin/pipenv" "${tool}/bin/pipenv" "${tool}/bin/pipenv")"
}

@test "py_pm_install: every pipenv call runs with the fixed environment" {
	_lock
	export VIRTUALENV_TRY_FIRST_WITH=/elsewhere/python VIRTUALENV_CONFIG_FILE=/elsewhere/config
	export VIRTUAL_ENV=/elsewhere PIPENV_SYSTEM=1 PIPENV_VENV_IN_PROJECT=1 PIPENV_DONT_LOAD_ENV=0
	run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	run grep -c "^  env DONT_LOAD_ENV=1 IGNORE_VIRTUALENVS=1 NOSPIN=1 VENV_IN_PROJECT=0 SYSTEM= VIRTUAL_ENV=$" "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
	run grep -c "^  env PIPFILE=${PROJECT_DIR}/Pipfile WORKON_HOME=${LGTM_CI_PYTHON_PM_HOME}/venvs$" "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
	local dir="${LGTM_CI_PYTHON_PM_HOME}/pipenv"
	run grep -Fxc "  env VIRTUALENV_APP_DATA=${dir}/virtualenv VIRTUALENV_CONFIG_FILE=${dir}/virtualenv.ini" "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
}

@test "py_pm_install: a symlink in Pipenv virtualenv state fails before verify" {
	_installed
	local dir="${LGTM_CI_PYTHON_PM_HOME}/pipenv" target
	: >"${PYTHON_PM_CALLS}_pipenv"
	for target in "$dir/virtualenv.ini" "$dir/virtualenv" "$dir"; do
		rm -rf "$target"
		ln -s "$PROJECT_DIR" "$target"
		run _pm py_pm_install pipenv
		assert_failure
		assert_output --partial "Untrusted Pipenv state"
		rm "$target"
	done
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_install: the interpreter is the uv-managed one for PYTHON_VERSION, never a venv" {
	_lock
	PYTHON_VERSION=3.13 VIRTUAL_ENV=/elsewhere run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_line --index 0 "$FIND 3.13"
}

@test "_py_pm_python: a project .venv and an active VIRTUAL_ENV are not picked (real uv)" {
	restore_path
	command -v uv >/dev/null 2>&1 || skip "uv is not installed"
	local managed version
	managed="$(cd / && uv python find --system --managed-python --no-config 2>/dev/null)" ||
		skip "no uv-managed Python is installed"
	version="$("$managed" -I -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
	(cd "$PROJECT_DIR" && uv venv --quiet --no-config --python "$managed" .venv) || skip "uv venv failed"
	VIRTUAL_ENV="${PROJECT_DIR}/.venv" run _pm _py_pm_python "$version"
	assert_success
	refute_output --partial "${PROJECT_DIR}/.venv"
	[[ -x "$output" ]]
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
	assert_line --index 2 "$FIND 3.12"
}

@test "py_pm_install: within one job's private directory the same lock is installed once" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	: >"${PYTHON_PM_CALLS}_uv"
	run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls uv
	assert_output "$FIND"
	# One private state directory, beside the fixed Pipenv cache directory.
	run ls "$RUNNER_TEMP"
	assert_output --regexp $'^lgtm-ci-pipenv-cache\nlgtm-ci-python-pm\\.[A-Za-z0-9]+$'
}

@test "py_pm_install: a pre-made pipenv at a predictable path is never run" {
	_lock
	local fake
	for fake in "${RUNNER_TEMP}/lgtm-ci-python-pm/pipenv-tool/bin" "${RUNNER_TEMP}/lgtm-ci-python-pm/pipenv-tool/Scripts"; do
		mkdir -p "$fake"
		printf '#!/usr/bin/env bash\necho planted >>"%s"\n' "${BATS_TEST_TMPDIR}/planted" >"${fake}/pipenv"
		chmod +x "${fake}/pipenv"
	done
	ln -s /usr/bin/true "${RUNNER_TEMP}/lgtm-ci-python-pm/pipenv-tool/bin/python"
	run _pm py_pm_install pipenv
	assert_success
	[[ ! -e "${BATS_TEST_TMPDIR}/planted" ]]
	run grep -c -- "--require-hashes --only-binary :all:" "${PYTHON_PM_CALLS}_uv"
	assert_output "1"
	run python_pm_calls pipenv_exe
	refute_output --partial "${RUNNER_TEMP}/lgtm-ci-python-pm/"
}

@test "py_pm_install: an install left unfinished in the job directory is redone" {
	_lock
	run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	rm "$LGTM_CI_PYTHON_PM_HOME"/tools/pipenv-*/.lgtm-ci-installed
	: >"${PYTHON_PM_CALLS}_uv"
	run _pm py_pm_install pipenv
	assert_success
	run grep -c -- "--require-hashes" "${PYTHON_PM_CALLS}_uv"
	assert_output "1"
}

@test "py_pm_install: a changed pin installs the new lock, even in the same job" {
	_lock
	# A copy of the library tree, so the test can change its lock.
	local tree="${BATS_TEST_TMPDIR}/tree"
	mkdir -p "${tree}/lib/python" "${tree}/python-tools/pipenv"
	cp "$PM_LIB" "${tree}/lib/python/pm.sh"
	cp "$REQUIREMENTS" "${tree}/python-tools/pipenv/requirements.txt"
	PM_LIB="${tree}/lib/python/pm.sh"
	run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	sed -i.bak 's/^pipenv==[0-9.]*/pipenv==2099.1.1/' "${tree}/python-tools/pipenv/requirements.txt"
	run _pm py_pm_install pipenv
	assert_success
	run python_pm_calls pipenv_pin
	assert_line --index 1 --regexp "^pipenv==2099\.1\.1 "
	run grep -c -- "--require-hashes" "${PYTHON_PM_CALLS}_uv"
	assert_output "2"
	run python_pm_calls pipenv_exe
	assert_line --index 3 "${LGTM_CI_PYTHON_PM_HOME}/tools/pipenv-$(_sha256 "${tree}/python-tools/pipenv/requirements.txt")/bin/pipenv"
}

@test "py_pm_install: a state directory from the environment that is not private fails closed" {
	_lock
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere" "${RUNNER_TEMP}/lgtm-ci-python-pm.open"
	chmod 777 "${RUNNER_TEMP}/lgtm-ci-python-pm.open"
	mkdir -m 700 "${BATS_TEST_TMPDIR}/lgtm-ci-python-pm.target"
	ln -s "${BATS_TEST_TMPDIR}/lgtm-ci-python-pm.target" "${RUNNER_TEMP}/lgtm-ci-python-pm.link"
	local bad
	for bad in "${BATS_TEST_TMPDIR}/elsewhere" "${RUNNER_TEMP}/lgtm-ci-python-pm.open" \
		"${RUNNER_TEMP}/lgtm-ci-python-pm.link" "${RUNNER_TEMP}/lgtm-ci-python-pm.missing"; do
		LGTM_CI_PYTHON_PM_HOME="$bad" run _pm py_pm_install pipenv
		assert_failure 1
		assert_output --partial "Untrusted Pipenv state"
	done
	run python_pm_calls uv
	assert_output ""
}

@test "py_pm_install: Windows venvs get their executables from Scripts/ once created" {
	_lock
	FAKE_WINDOWS=1 run _pm py_pm_install pipenv
	assert_success
	_adopt_home
	local tool
	tool="${LGTM_CI_PYTHON_PM_HOME}/tools/pipenv-$(_sha256 "$REQUIREMENTS")"
	run python_pm_calls uv
	assert_line --index 2 --partial "pip install --quiet --no-config --python ${tool}/Scripts/python.exe "
	run python_pm_calls pipenv_exe
	assert_line --index 0 "${tool}/Scripts/pipenv.exe"
}

@test "py_pm_install: a .venv file or symlink in the project fails before Pipenv runs" {
	_lock
	printf 'local/myenv\n' >"${PROJECT_DIR}/.venv"
	run _pm py_pm_install pipenv
	assert_failure 2
	assert_output --partial "${PROJECT_DIR}/.venv is a file or symlink"
	rm "${PROJECT_DIR}/.venv"
	mkdir -p "${BATS_TEST_TMPDIR}/other"
	ln -s "${BATS_TEST_TMPDIR}/other" "${PROJECT_DIR}/.venv"
	run _pm py_pm_install pipenv
	assert_failure 2
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
	[[ ! -e "${PROJECT_DIR}/local" ]]
}

@test "py_pm_install: a pointer added between installs is refused even for a job environment" {
	_installed
	local other="${BATS_TEST_TMPDIR}/other"
	mkdir "$other"
	_installed "$other"
	: >"${PYTHON_PM_CALLS}_pipenv"
	local target
	for target in "$LGTM_CI_PYTHON_PM_HOME/venvs/"*; do
		printf '%s\n' "$target" >"$PROJECT_DIR/.venv"
		run _pm py_pm_install pipenv
		assert_failure 2
		run cat "$PROJECT_DIR/.venv"
		assert_output "$target"
	done
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_install: untrusted redirects left by sync stop the install before --venv" {
	_installed
	local outside="${BATS_TEST_TMPDIR}/outside" pointer="$PROJECT_DIR/.venv" kind
	mkdir "$outside"
	for kind in outside symlink extra unrecorded other; do
		: >"${PYTHON_PM_CALLS}_pipenv"
		MOCK_REDIRECT="$kind" MOCK_OUTSIDE="$outside" run _pm py_pm_install pipenv
		assert_failure 1
		assert_output --partial "Untrusted Pipenv redirect"
		run grep -v '^  env' "${PYTHON_PM_CALLS}_pipenv"
		assert_output "$(printf '%s\n' verify "sync --dev --python ${PYTHON_PM_FAKEPY}")"
		if [[ "$kind" == symlink ]]; then
			[[ -L "$pointer" && "$(readlink "$pointer")" == "$outside" ]]
		else
			[[ -f "$pointer" ]]
			cmp "$pointer" "${PYTHON_PM_CALLS}_redirect"
		fi
		rm "$pointer"
	done
	run ls -A "$outside"
	assert_output ""
}

@test "py_pm_install: a redirect disagreeing with the reported environment is left untouched" {
	_installed
	local other="$LGTM_CI_PYTHON_PM_HOME/venvs/other"
	mkdir -p "$other/bin"
	MOCK_REDIRECT=owned MOCK_PIPENV_VENV="$other" run _pm py_pm_install pipenv
	assert_failure 1
	assert_output --partial "Untrusted Pipenv redirect"
	cmp "$PROJECT_DIR/.venv" "${PYTHON_PM_CALLS}_redirect"
}

@test "py_pm_install: replacing the redirect with identical content prevents cleanup" {
	_lock
	MOCK_REDIRECT=replaced run _pm py_pm_install pipenv
	assert_failure 1
	assert_output --partial "Untrusted Pipenv redirect"
	cmp "$PROJECT_DIR/.venv" "${PYTHON_PM_CALLS}_redirect"
}

@test "py_pm_install: a failed sync cleans up its own redirect without recording a success" {
	_lock
	MOCK_REDIRECT=failed run _pm py_pm_install pipenv
	assert_failure 1
	[[ ! -e "$PROJECT_DIR/.venv" ]]
	run find "$RUNNER_TEMP" -path '*/projects/*' -type f
	assert_output ""
}

@test "py_pm_install: a .venv directory is left alone (PIPENV_VENV_IN_PROJECT=0)" {
	_lock
	mkdir "${PROJECT_DIR}/.venv"
	touch "${PROJECT_DIR}/.venv/keep"
	run _pm py_pm_install pipenv
	assert_success
	[[ -f "${PROJECT_DIR}/.venv/keep" ]]
}

@test "py_pm_install: a .venv directory made during sync is left alone" {
	_lock
	MOCK_REDIRECT=directory run _pm py_pm_install pipenv
	assert_success
	[[ -f "${PROJECT_DIR}/.venv/keep" ]]
}

@test "py_pm_install: a project reached through a symlink still gets its redirect removed" {
	_lock
	local link="${BATS_TEST_TMPDIR}/linked"
	ln -s "$PROJECT_DIR" "$link"
	PROJECT_DIR="$link" MOCK_REDIRECT=owned run _pm py_pm_install pipenv
	assert_success
	[[ ! -e "${PROJECT_DIR}/.venv" ]]
}

@test "py_pm_install: an environment Pipenv reports outside the job directory is refused" {
	_lock
	local outside
	for outside in "${PROJECT_DIR}/local/myenv" "${BATS_TEST_TMPDIR}/elsewhere"; do
		mkdir -p "$outside"
		MOCK_PIPENV_VENV="$outside" run _pm py_pm_install pipenv
		assert_failure 1
		assert_output --partial "is not an environment lgtm-ci created under"
	done
	run find "$RUNNER_TEMP" -path '*/projects/*' -type f
	assert_output ""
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

@test "py_pm_exec: pipenv runs the venv's executable directly and keeps its exit status" {
	_installed
	: >"${PYTHON_PM_CALLS}_uv"
	: >"${PYTHON_PM_CALLS}_pipenv"
	MOCK_PYTEST_EXIT=5 run _pm py_pm_exec pipenv pytest -q tests
	assert_failure 5
	assert_output "venv=${LGTM_CI_PYTHON_PM_HOME}/venvs/project-abc"
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output "-q tests"
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_exec: an executable missing from the venv exits 127 naming it" {
	_installed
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
	_installed
	FAKE_MODULES="pytest pytest_jsonreport" run _pm py_pm_has pipenv pytest_jsonreport
	assert_success
	FAKE_MODULES="pytest" run _pm py_pm_has pipenv pytest_cov
	assert_failure 1
}

@test "py_pm_has: a name that is not a module exits 2" {
	_installed
	run _pm py_pm_has pipenv 'os; import sys'
	assert_failure 2
}

@test "py_pm_has: uv probes with uv run --frozen" {
	run _pm py_pm_has uv pytest_cov
	assert_success
	run python_pm_calls uv
	assert_output "run --frozen python -c import pytest_cov"
}

@test "py_pm_venv: without a setup-python install it says to run setup-python" {
	run _pm py_pm_venv pipenv
	assert_failure 1
	assert_output --partial "run setup-python with package-manager: pipenv and this working-directory first"
}

@test "py_pm_venv: an unrelated VIRTUAL_ENV is never used" {
	mkdir -p "${BATS_TEST_TMPDIR}/unrelated/bin"
	cp "$PYTHON_PM_FAKEPY" "${BATS_TEST_TMPDIR}/unrelated/bin/python"
	VIRTUAL_ENV="${BATS_TEST_TMPDIR}/unrelated" run _pm py_pm_venv pipenv
	assert_failure 1
	FAKE_MODULES="pytest" VIRTUAL_ENV="${BATS_TEST_TMPDIR}/unrelated" run _pm py_pm_has pipenv pytest
	assert_failure 2
	_installed
	VIRTUAL_ENV="${BATS_TEST_TMPDIR}/unrelated" run _pm py_pm_venv pipenv
	assert_success
	assert_output "${LGTM_CI_PYTHON_PM_HOME}/venvs/project-abc"
}

@test "py_pm_venv: two projects in one job each get their own environment" {
	mkdir -p "${BATS_TEST_TMPDIR}/alpha/tests" "${BATS_TEST_TMPDIR}/beta"
	local a b
	a="$(cd "${BATS_TEST_TMPDIR}/alpha" && pwd -P)"
	b="$(cd "${BATS_TEST_TMPDIR}/beta" && pwd -P)"
	_installed "$a"
	_installed "$b"
	# setup-python for beta ran last and exported its venv.
	export VIRTUAL_ENV="${LGTM_CI_PYTHON_PM_HOME}/venvs/beta-abc"
	run _pm_in "$a" py_pm_venv pipenv
	assert_success
	assert_output "${LGTM_CI_PYTHON_PM_HOME}/venvs/alpha-abc"
	# Below the project, the nearest Pipfile upwards decides, as in Pipenv.
	run _pm_in "$a/tests" py_pm_venv pipenv
	assert_output "${LGTM_CI_PYTHON_PM_HOME}/venvs/alpha-abc"
	run _pm_in "$b" py_pm_venv pipenv
	assert_output "${LGTM_CI_PYTHON_PM_HOME}/venvs/beta-abc"
}

@test "py_pm_venv: a project setup-python did not install is refused" {
	_installed
	mkdir -p "${BATS_TEST_TMPDIR}/other"
	_lock "${BATS_TEST_TMPDIR}/other"
	run _pm_in "${BATS_TEST_TMPDIR}/other" py_pm_venv pipenv
	assert_failure 1
	assert_output --partial "No pipenv environment for"
}

@test "py_pm_venv: a record pointing outside the job directory is refused" {
	_installed
	local record
	record="$(ls "${LGTM_CI_PYTHON_PM_HOME}"/projects/*)"
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
	echo "${BATS_TEST_TMPDIR}/elsewhere" >"$record"
	run _pm py_pm_venv pipenv
	assert_failure 1
	assert_output --partial "is not an environment lgtm-ci created under"
}

@test "py_pm_venv: venvs/ or projects/ redirected outside the job directory fails closed" {
	local sub outside
	for sub in venvs projects; do
		_installed
		run _pm py_pm_venv pipenv
		assert_success
		# Move the state elsewhere and leave a symlink: the record and the
		# environment it names are intact, only reached through the link.
		outside="${BATS_TEST_TMPDIR}/outside-${sub}"
		mv "${LGTM_CI_PYTHON_PM_HOME}/${sub}" "$outside"
		ln -s "$outside" "${LGTM_CI_PYTHON_PM_HOME}/${sub}"
		run _pm py_pm_venv pipenv
		assert_failure 1
		assert_output --partial "Untrusted Pipenv state"
		FAKE_MODULES=pytest run _pm py_pm_has pipenv pytest
		assert_failure 2
		run _pm py_pm_exec pipenv pytest
		assert_failure 1
		[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]
		rm -rf "${RUNNER_TEMP:?}"/lgtm-ci-python-pm.* "$outside"
		unset LGTM_CI_PYTHON_PM_HOME
	done
}

@test "py_pm_venv: a bin/ or Scripts/ symlinked outside the environment fails closed" {
	local layout venv outside
	for layout in bin Scripts; do
		_installed
		venv="${LGTM_CI_PYTHON_PM_HOME}/venvs/project-abc"
		# A real Scripts/ (Windows layout) is accepted.
		[[ "$layout" == bin ]] || mv "${venv}/bin" "${venv}/Scripts"
		run _pm py_pm_venv pipenv
		assert_success
		# Move the executables elsewhere and leave a symlink in their place.
		outside="${BATS_TEST_TMPDIR}/outside-${layout}"
		mv "${venv}/${layout}" "$outside"
		ln -s "$outside" "${venv}/${layout}"
		run _pm py_pm_venv pipenv
		assert_failure 1
		assert_output --partial "${venv}/${layout} is not a real directory inside"
		FAKE_MODULES=pytest run _pm py_pm_has pipenv pytest
		assert_failure 2
		run _pm py_pm_exec pipenv pytest
		assert_failure 1
		[[ ! -e "${PYTHON_PM_CALLS}_venv_pytest" ]]
		# Neither a real bin/ nor a real Scripts/ fails closed too.
		rm "${venv}/${layout}"
		run _pm py_pm_venv pipenv
		assert_failure 1
		rm -rf "${RUNNER_TEMP:?}"/lgtm-ci-python-pm.* "$outside"
		unset LGTM_CI_PYTHON_PM_HOME
	done
}

@test "py_pm_install: tools/, venvs/ or projects/ redirected outside the job directory fails closed" {
	local sub outside
	for sub in tools venvs projects; do
		_installed
		outside="${BATS_TEST_TMPDIR}/outside-${sub}"
		mv "${LGTM_CI_PYTHON_PM_HOME}/${sub}" "$outside"
		ln -s "$outside" "${LGTM_CI_PYTHON_PM_HOME}/${sub}"
		: >"${PYTHON_PM_CALLS}_pipenv"
		run _pm py_pm_install pipenv
		assert_failure 1
		assert_output --partial "Untrusted Pipenv state"
		run python_pm_calls pipenv
		assert_output ""
		rm -rf "${RUNNER_TEMP:?}"/lgtm-ci-python-pm.* "$outside"
		unset LGTM_CI_PYTHON_PM_HOME
	done
}

@test "py_pm_install: a Pipenv tool directory or install marker behind a symlink is never reused" {
	_installed
	local tool outside="${BATS_TEST_TMPDIR}/outside-tool"
	tool="$(ls -d "${LGTM_CI_PYTHON_PM_HOME}"/tools/pipenv-*)"
	mv "$tool" "$outside"
	ln -s "$outside" "$tool"
	: >"${PYTHON_PM_CALLS}_pipenv"
	run _pm py_pm_install pipenv
	assert_failure 1
	assert_output --partial "Untrusted Pipenv state"
	run python_pm_calls pipenv
	assert_output ""
	# A real tool directory whose marker is a symlink to a matching file.
	rm "$tool"
	mv "$outside" "$tool"
	mv "${tool}/.lgtm-ci-installed" "${BATS_TEST_TMPDIR}/marker"
	ln -s "${BATS_TEST_TMPDIR}/marker" "${tool}/.lgtm-ci-installed"
	run _pm py_pm_install pipenv
	assert_failure 1
	assert_output --partial "Untrusted Pipenv state"
	run python_pm_calls pipenv
	assert_output ""
}

@test "py_pm_install: a symlink planted at the record's temporary name is not followed" {
	_installed
	local record
	record="$(ls "${LGTM_CI_PYTHON_PM_HOME}"/projects/*)"
	: >"${BATS_TEST_TMPDIR}/victim"
	ln -s "${BATS_TEST_TMPDIR}/victim" "${record}.tmp"
	run _pm py_pm_install pipenv
	assert_success
	run cat "${BATS_TEST_TMPDIR}/victim"
	assert_output ""
	run cat "$record"
	assert_output "${LGTM_CI_PYTHON_PM_HOME}/venvs/project-abc"
}

@test "py_pm_python: pipenv asks uv for the managed interpreter of PYTHON_VERSION; uv exits 2" {
	PYTHON_VERSION=3.11 VIRTUAL_ENV=/elsewhere run _pm py_pm_python pipenv
	assert_success
	assert_output "$PYTHON_PM_FAKEPY"
	run python_pm_calls uv
	assert_output "$FIND 3.11"
	run _pm py_pm_python uv
	assert_failure 2
}

@test "py_pm_venv: uv has no environment here" {
	run _pm py_pm_venv uv
	assert_failure 2
}

@test "py_pm_exec and py_pm_has: an unknown manager exits 2 before looking for a venv" {
	run _pm py_pm_exec pip pytest
	assert_failure 2
	run _pm py_pm_has pip pytest
	assert_failure 2
	refute_output --partial "No pip environment"
}
