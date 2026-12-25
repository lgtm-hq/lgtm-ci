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

@test "setup-python poetry validate: poetry passes with every cache mode and with extra names" {
	local mode extras
	for mode in read-write restore-only off; do
		: >"$GITHUB_OUTPUT"
		CACHE_MODE="$mode" EXTRAS="" _setup_step validate
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=poetry"
	done
	for extras in dev "dev,test" " dev , test " "A1" "postgres-binary,my_extra,v1.2"; do
		: >"$GITHUB_OUTPUT"
		CACHE_MODE=read-write EXTRAS="$extras" _setup_step validate
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=poetry"
	done
	run python_pm_calls uv
	assert_output ""
}

# Every value Poetry must never see: an empty element, a flag, a name with a
# character outside extra names (a non-ASCII letter included), or one that
# does not start and end with a letter or digit.
# shellcheck disable=SC2016 # the command substitution is data, never expanded
BAD_EXTRAS=(" , " " " "," "dev," ",dev" "dev,,test" "-E" "--all-extras"
	"--directory=/tmp" "dev,-x" "dev test" "dev;id" 'dev$(id)' "dev/../x" "dev=1"
	".dev" "dev." "_dev" "dev-" "dev[x]" $'d\303\251v')

# One value per kind (flag, whitespace, empty element, metacharacter,
# non-ASCII) for the other steps: the validate test covers the whole table,
# and each extra spawn costs time under kcov.
# shellcheck disable=SC2016 # the command substitution is data, never expanded
BAD_EXTRAS_SAMPLE=("-E" "dev test" "dev,,test" 'dev$(id)' $'d\303\251v')

@test "setup-python poetry validate: an empty element, a flag or an invalid name exits 2 with no output" {
	local extras
	for extras in "${BAD_EXTRAS[@]}"; do
		: >"$GITHUB_OUTPUT"
		CACHE_MODE=read-write EXTRAS="$extras" _setup_step validate
		assert_failure 2
		assert_output --partial "::error title=Invalid extras::"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
	CACHE_MODE=read-write EXTRAS=$'dev\ntest' _setup_step validate
	assert_failure 2
	assert_output --partial "is not an extra name"
	CACHE_MODE=read-write EXTRAS="dev,," _setup_step validate
	assert_output --partial "extras has an empty element"
	assert_output --partial "with package-manager: poetry name each extra once"
	run python_pm_calls uv
	assert_output ""
}

@test "setup-python poetry: invalid extras fail the deps and pm-cache steps before any download" {
	_lock
	local extras step
	for extras in "${BAD_EXTRAS_SAMPLE[@]}"; do
		for step in deps pm-cache; do
			EXTRAS="$extras" CACHE=true CACHE_MODE=read-write PLATFORM=Linux-X64-ubuntu24 \
				RESOLVED_PYTHON_VERSION=3.12.9 _setup_step "$step"
			assert_failure 2
			assert_output --partial "::error title=Invalid extras::"
		done
	done
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls poetry
	assert_output ""
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
	[[ ! -e "${RUNNER_TEMP}/lgtm-ci-poetry-cache" ]]
}

@test "setup-python poetry: extras reach poetry sync as one --extras argument per name" {
	_lock
	EXTRAS="postgres, my_extra,v1.2" _setup_step deps
	assert_success
	assert_output --partial "Installing dependencies with poetry sync --extras postgres --extras my_extra --extras v1.2..."
	run grep -E -o '(check --lock|sync.*)$' "${PYTHON_PM_CALLS}_poetry"
	assert_output "$(printf '%s\n' "check --lock" "sync --extras postgres --extras my_extra --extras v1.2")"
	# Each flag and each name is its own argument, none joined by a space.
	run grep -F '<sync>' "${PYTHON_PM_CALLS}_poetry_argv"
	assert_output "<--no-plugins><--no-ansi><--project><${WORK_DIR}><sync><--extras><postgres><--extras><my_extra><--extras><v1.2>"
	run grep -c '^venv-path=' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "setup-python poetry: without extras poetry sync takes no extras argument" {
	_lock
	local extras
	for extras in unset ""; do
		: >"${PYTHON_PM_CALLS}_poetry_argv"
		if [[ "$extras" == unset ]]; then
			_setup_step deps
		else
			EXTRAS="" _setup_step deps
		fi
		assert_success
		assert_output --partial "Installing dependencies with poetry sync..."
		run grep -F '<sync>' "${PYTHON_PM_CALLS}_poetry_argv"
		assert_output "<--no-plugins><--no-ansi><--project><${WORK_DIR}><sync>"
	done
}

@test "pm.sh py_pm_install: a bad extra returns 2 before any download, whoever calls it" {
	_lock
	local name
	for name in "-E" "--all-extras" "" "a b" "a,b"; do
		run bash -c "cd '$WORK_DIR' && source '${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh' && py_pm_install poetry dev \"\$1\"" _ "$name"
		assert_failure 2
		assert_output --partial "::error title=Invalid extras::"
	done
	run python_pm_calls uv
	assert_output ""
	run python_pm_calls poetry
	assert_output ""
}

@test "pm.sh py_pm_extras: uv keeps its split, poetry is strict, pipenv refuses" {
	local lib="${PROJECT_ROOT}/scripts/ci/lib/python/pm.sh"
	# shellcheck disable=SC2016 # expanded by the inner shell
	local show='source "$0" && py_pm_extras "$1" "$2" && for e in ${PY_PM_EXTRAS[@]+"${PY_PM_EXTRAS[@]}"}; do printf "<%s>" "$e"; done'
	run bash -c "$show" "$lib" uv "dev, full,,"
	assert_success
	assert_output "<dev><full>"
	run bash -c "$show" "$lib" uv " , "
	assert_success
	assert_output ""
	run bash -c "$show" "$lib" poetry " dev , full "
	assert_success
	assert_output "<dev><full>"
	run bash -c "$show" "$lib" poetry ""
	assert_success
	assert_output ""
	run bash -c "$show" "$lib" poetry "dev, full,,"
	assert_failure 2
	run bash -c "$show" "$lib" uv "dev,-x"
	assert_failure 2
	assert_output --partial "::error title=Invalid extras::-x is not an extra name"
	run bash -c "$show" "$lib" pipenv "dev"
	assert_failure 2
	assert_output --partial "::error title=Extras not supported::"
	run bash -c "$show" "$lib" pip "dev"
	assert_failure 2
	assert_output --partial "Unsupported Python package manager"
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

# Print the key and restore-keys the pm-cache step writes for EXTRAS=$1.
_keys_for() {
	: >"$GITHUB_OUTPUT"
	EXTRAS="$1" _cache_step
	[[ "$status" -eq 0 ]] || return 1
	grep -E '^(key|restore-keys)=' "$GITHUB_OUTPUT"
}

@test "setup-python poetry pm-cache: an empty extras value leaves the key byte for byte as it was" {
	_lock
	local prefix="poetry-v1-Linux-X64-ubuntu24-${POETRY_VERSION}-3.12.9-"
	local want
	want="$(printf '%s\n' "key=${prefix}$(_sha256 "${WORK_DIR}/poetry.lock")" "restore-keys=${prefix}")"
	_cache_step
	assert_success
	assert_equal "$(grep -E '^(key|restore-keys)=' "$GITHUB_OUTPUT")" "$want"
	assert_equal "$(_keys_for "")" "$want"
}

@test "setup-python poetry pm-cache: extras are part of the key and of restore-keys" {
	_lock
	local lock default one two digest
	lock="$(_sha256 "${WORK_DIR}/poetry.lock")"
	default="$(_keys_for "")"
	one="$(_keys_for "postgres")"
	two="$(_keys_for "postgres,redis")"
	refute [ "$one" = "$default" ]
	refute [ "$two" = "$default" ]
	refute [ "$one" = "$two" ]
	# The names are hashed in normalised form, one per line, sorted.
	digest="$(printf 'postgres\nredis\n' >"${BATS_TEST_TMPDIR}/names" && _sha256 "${BATS_TEST_TMPDIR}/names")"
	local base="poetry-v1-Linux-X64-ubuntu24-${POETRY_VERSION}-3.12.9"
	assert_equal "$two" "$(printf '%s\n' "key=${base}_extras-${digest}-${lock}" "restore-keys=${base}_extras-${digest}-")"
	# The default restore prefix ends in "-" after the Python version, so it
	# never matches an entry saved with extras, and the reverse.
	[[ "${two#key=}" != "${base}-"* ]]
	[[ "${default#key=}" != "${base}_extras-"* ]]
}

@test "setup-python poetry pm-cache: one set of extras has one key, whatever its order or spelling" {
	_lock
	local want
	want="$(_keys_for "my-extra,postgres")"
	local extras
	for extras in "postgres,my-extra" " postgres , my-extra " "Postgres,My_Extra" \
		"my.extra,postgres,MY--EXTRA"; do
		assert_equal "$(_keys_for "$extras")" "$want"
	done
	refute [ "$(_keys_for "my-extra")" = "$want" ]
	refute [ "$(_keys_for "myextra,postgres")" = "$want" ]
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
