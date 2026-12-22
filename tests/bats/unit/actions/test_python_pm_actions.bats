#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: The package-manager steps the setup-python, run-pytest and
#          run-tests actions add (#1982): validation before any download,
#          the Pipenv download cache key and its runner-owned directory, and
#          run-tests' python-package-manager and single entry into
#          WORKING_DIRECTORY.

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/python_pm_stubs"

SETUP="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
RUN_TESTS="${PROJECT_ROOT}/scripts/ci/actions/run-tests.sh"

setup() {
	setup_temp_dir
	save_path
	python_pm_stubs
	mkdir -p "${BATS_TEST_TMPDIR}/runner-temp" "${BATS_TEST_TMPDIR}/repo/project"
	RUNNER_TEMP="$(cd "${BATS_TEST_TMPDIR}/runner-temp" && pwd -P)"
	WORK_DIR="$(cd "${BATS_TEST_TMPDIR}/repo/project" && pwd -P)"
	export RUNNER_TEMP WORK_DIR
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output" GITHUB_ENV="${BATS_TEST_TMPDIR}/env"
	export GITHUB_PATH="${BATS_TEST_TMPDIR}/path"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_ENV"
	: >"$GITHUB_PATH"
	unset EXTRAS CACHE CACHE_MODE INSTALL_DEPENDENCIES PLATFORM RESOLVED_PYTHON_VERSION
	unset PYTHON_PACKAGE_MANAGER PACKAGE_MANAGER COVERAGE VIRTUAL_ENV PYTHON_VERSION
	unset LGTM_CI_PYTHON_PM_HOME PIP_CACHE_DIR PIPENV_CACHE_DIR WORKING_DIRECTORY
	PIPENV_VERSION="$(sed -n 's/^pipenv==\([0-9.]*\).*/\1/p' \
		"${PROJECT_ROOT}/scripts/ci/python-tools/pipenv/requirements.txt")"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_step() {
	run bash -c "cd '$WORK_DIR' && STEP='$1' bash '$SETUP'"
}

_lock() {
	touch "${WORK_DIR}/Pipfile"
	printf '{"_meta": {"hash": {"sha256": "%s"}}}\n' "${1:-abc}" >"${WORK_DIR}/Pipfile.lock"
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
	export PYTHON_PACKAGE_MANAGER=pipenv CACHE="${CACHE-true}" CACHE_MODE="${CACHE_MODE-read-write}"
	export INSTALL_DEPENDENCIES="${INSTALL_DEPENDENCIES-true}" PLATFORM="${PLATFORM-Linux-X64-ubuntu24}"
	export RESOLVED_PYTHON_VERSION="${RESOLVED_PYTHON_VERSION-3.12.9}"
	_step pm-cache
}

@test "setup-python validate: unknown, whitespace, auto and miscased selectors exit 2 with no output" {
	local m
	for m in auto POETRY pip ' ' ' uv' 'pipenv ' PIPENV Uv; do
		: >"$GITHUB_OUTPUT"
		PYTHON_PACKAGE_MANAGER="$m" _step validate
		assert_failure 2
		assert_output --partial "::error title=Unsupported package manager::"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
	run python_pm_calls uv
	assert_output ""
}

@test "setup-python validate: empty and unset mean uv; uv and pipenv are written back" {
	local m want
	for m in "" uv pipenv; do
		: >"$GITHUB_OUTPUT"
		want="${m:-uv}"
		PYTHON_PACKAGE_MANAGER="$m" CACHE_MODE=read-write _step validate
		assert_success
		run cat "$GITHUB_OUTPUT"
		assert_output "package-manager=${want}"
	done
	: >"$GITHUB_OUTPUT"
	_step validate
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "package-manager=uv"
}

@test "setup-python validate: a Node PACKAGE_MANAGER never selects the Python manager" {
	PACKAGE_MANAGER=pipenv _step validate
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output "package-manager=uv"
	PACKAGE_MANAGER=npm PYTHON_PACKAGE_MANAGER=pipenv _step validate
	assert_success
}

@test "setup-python validate: extras with pipenv exit 2 before any install; uv keeps them" {
	local extras
	for extras in dev "dev,test" " , dev" " , " " " "," "-E"; do
		PYTHON_PACKAGE_MANAGER=pipenv EXTRAS="$extras" _step validate
		assert_failure 2
		assert_output --partial "::error title=Extras not supported::package-manager: pipenv takes no extras"
		assert_output --partial "Declare the extra on the dependency's entry in the Pipfile"
	done
	PYTHON_PACKAGE_MANAGER=pipenv EXTRAS="" _step validate
	assert_success
	# uv reads the value as it always did: blank elements are skipped.
	for extras in "dev,test" " , " "dev, full,," " "; do
		PYTHON_PACKAGE_MANAGER=uv EXTRAS="$extras" _step validate
		assert_success
	done
	run python_pm_calls uv
	assert_output ""
}

@test "setup-python validate: uv extras that are not extra names exit 2 before any download" {
	local extras
	# shellcheck disable=SC2016 # the command substitution is data, never expanded
	for extras in "-E" "--index-url=https://example.invalid" "dev,--no-build" "dev;id" \
		'dev$(id)' ".dev" "dev." "dev/x"; do
		: >"$GITHUB_OUTPUT"
		PYTHON_PACKAGE_MANAGER=uv EXTRAS="$extras" _step validate
		assert_failure 2
		assert_output --partial "::error title=Invalid extras::"
		assert_output --partial "is not an extra name"
		run cat "$GITHUB_OUTPUT"
		assert_output ""
		touch "${WORK_DIR}/pyproject.toml" "${WORK_DIR}/uv.lock"
		PYTHON_PACKAGE_MANAGER=uv EXTRAS="$extras" _step deps
		assert_failure 2
	done
	run python_pm_calls uv
	assert_output ""
}

@test "setup-python validate: cache-mode must be read-write, restore-only or off" {
	local mode
	for mode in "" " " READ-WRITE rw save; do
		PYTHON_PACKAGE_MANAGER=pipenv CACHE_MODE="$mode" _step validate
		assert_failure 2
		assert_output --partial "cache-mode must be read-write, restore-only or off"
	done
	for mode in read-write restore-only off; do
		PYTHON_PACKAGE_MANAGER=pipenv CACHE_MODE="$mode" _step validate
		assert_success
	done
}

@test "setup-python validate: uv rejects the Pipenv-only cache modes" {
	local mode
	for mode in restore-only off; do
		PYTHON_PACKAGE_MANAGER=uv CACHE_MODE="$mode" _step validate
		assert_failure 2
		assert_output --partial "needs package-manager pipenv or poetry; use cache: false for uv"
	done
}

@test "setup-python pm-cache: key is pipenv-v1-platform-pipenv-python-sha256(Pipfile.lock)" {
	_lock
	_cache_step
	assert_success
	local prefix="pipenv-v1-Linux-X64-ubuntu24-${PIPENV_VERSION}-3.12.9-"
	run cat "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' "path=${RUNNER_TEMP}/lgtm-ci-pipenv-cache" \
		"key=${prefix}$(_sha256 "${WORK_DIR}/Pipfile.lock")" "restore-keys=${prefix}" save=true)"
	[[ -n "$PIPENV_VERSION" ]]
}

@test "setup-python pm-cache: the key follows Pipfile.lock and nothing else" {
	_lock one
	touch "${WORK_DIR}/uv.lock" "${WORK_DIR}/pyproject.toml"
	_cache_step
	local first
	first="$(grep '^key=' "$GITHUB_OUTPUT")"
	: >"$GITHUB_OUTPUT"
	echo changed >"${WORK_DIR}/uv.lock"
	_cache_step
	assert_equal "$(grep '^key=' "$GITHUB_OUTPUT")" "$first"
	: >"$GITHUB_OUTPUT"
	_lock two
	_cache_step
	refute [ "$(grep '^key=' "$GITHUB_OUTPUT")" = "$first" ]
}

@test "setup-python pm-cache: restore-only reads one exact key and never saves" {
	_lock
	CACHE_MODE=restore-only _cache_step
	assert_success
	run grep -E '^(restore-keys|save)=' "$GITHUB_OUTPUT"
	assert_output "$(printf '%s\n' restore-keys= save=false)"
}

@test "setup-python pm-cache: without install-dependencies nothing is saved" {
	_lock
	INSTALL_DEPENDENCIES=false _cache_step
	assert_success
	run grep '^save=' "$GITHUB_OUTPUT"
	assert_output "save=false"
}

@test "setup-python pm-cache: cache false, cache-mode off, no platform or Python skip the cache" {
	_lock
	local case
	for case in CACHE=false CACHE_MODE=off PLATFORM= RESOLVED_PYTHON_VERSION= \
		'RESOLVED_PYTHON_VERSION=3.12$(id)' 'RESOLVED_PYTHON_VERSION=../x'; do
		: >"$GITHUB_OUTPUT"
		(export "${case?}" && _cache_step && [[ "$status" -eq 0 ]])
		run cat "$GITHUB_OUTPUT"
		assert_output ""
	done
}

@test "setup-python pm-cache: an empty lockfile hash skips the cache with a warning" {
	touch "${WORK_DIR}/Pipfile"
	_cache_step
	assert_success
	assert_output --partial "::warning title=pipenv cache skipped::No Pipfile.lock in working-directory"
	run cat "$GITHUB_OUTPUT"
	assert_output ""
	ln -s /etc/hosts "${WORK_DIR}/Pipfile.lock"
	_cache_step
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output ""
}

@test "setup-python pm-cache: a symlink at the cache root or either child fails before any restore output" {
	_lock
	local cache="${RUNNER_TEMP}/lgtm-ci-pipenv-cache" sub mode
	for mode in read-write restore-only; do
		for sub in "" /pip /pipenv; do
			rm -rf "$cache" "${BATS_TEST_TMPDIR}/elsewhere"
			mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
			[[ -z "$sub" ]] || mkdir -p "$cache"
			ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${cache}${sub}"
			: >"$GITHUB_OUTPUT"
			: >"$GITHUB_ENV"
			INSTALL_DEPENDENCIES=false CACHE_MODE="$mode" _cache_step
			assert_failure 1
			assert_output --partial "::error title=Untrusted Pipenv cache::${cache}${sub} is a symlink"
			run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
			assert_output ""
			run ls -A "${BATS_TEST_TMPDIR}/elsewhere"
			assert_output ""
		done
	done
}

@test "setup-python pm-cache: a restored cache exports its pip and Pipenv paths for a later install" {
	_lock
	local cache="${RUNNER_TEMP}/lgtm-ci-pipenv-cache" mode
	for mode in read-write restore-only; do
		rm -rf "$cache"
		: >"$GITHUB_OUTPUT"
		: >"$GITHUB_ENV"
		INSTALL_DEPENDENCIES=false CACHE_MODE="$mode" _cache_step
		assert_success
		run grep '^path=' "$GITHUB_OUTPUT"
		assert_output "path=${cache}"
		run cat "$GITHUB_ENV"
		assert_output "$(printf '%s\n' "PIP_CACHE_DIR=${cache}/pip" "PIPENV_CACHE_DIR=${cache}/pipenv")"
		[[ -d "${cache}/pip" && ! -L "${cache}/pip" && -d "${cache}/pipenv" && ! -L "${cache}/pipenv" ]]
	done
}

@test "setup-python pm-cache: a skipped cache exports nothing" {
	local case
	touch "${WORK_DIR}/Pipfile"
	: >"$GITHUB_ENV"
	INSTALL_DEPENDENCIES=false _cache_step
	assert_success
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
	assert_output ""
	_lock
	for case in CACHE=false CACHE_MODE=off PLATFORM=; do
		: >"$GITHUB_OUTPUT"
		(export "${case?}" INSTALL_DEPENDENCIES=false && _cache_step && [[ "$status" -eq 0 ]])
		run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
		assert_output ""
	done
	[[ ! -e "${RUNNER_TEMP}/lgtm-ci-pipenv-cache" ]]
}

@test "setup-python pm-cache: the uv selector is refused" {
	_lock
	export CACHE=true CACHE_MODE=read-write PLATFORM=p RESOLVED_PYTHON_VERSION=3.12.9
	PYTHON_PACKAGE_MANAGER=uv _step pm-cache
	assert_failure 2
}

@test "setup-python pipenv deps: pip and Pipenv caches are pinned under RUNNER_TEMP whatever the job sets" {
	_lock
	PYTHON_PACKAGE_MANAGER=pipenv PIP_CACHE_DIR="${WORK_DIR}/.venv-cache" \
		PIPENV_CACHE_DIR="${WORK_DIR}/cache" _step deps
	assert_success
	local cache="${RUNNER_TEMP}/lgtm-ci-pipenv-cache"
	run grep -c "^  env PIP_CACHE_DIR=${cache}/pip PIPENV_CACHE_DIR=${cache}/pipenv$" \
		"${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
	run grep -c '^  env PIP_CACHE_DIR=' "${PYTHON_PM_CALLS}_pipenv"
	assert_output "3"
	[[ -d "${cache}/pip" && -d "${cache}/pipenv" ]]
	[[ ! -e "${WORK_DIR}/.venv-cache" && ! -e "${WORK_DIR}/cache" ]]
}

@test "setup-python pipenv deps: a symlinked cache directory fails closed before Pipenv runs" {
	_lock
	mkdir -p "${BATS_TEST_TMPDIR}/elsewhere"
	ln -s "${BATS_TEST_TMPDIR}/elsewhere" "${RUNNER_TEMP}/lgtm-ci-pipenv-cache"
	PYTHON_PACKAGE_MANAGER=pipenv _step deps
	assert_failure 1
	assert_output --partial "Untrusted Pipenv cache"
	run cat "${PYTHON_PM_CALLS}_pipenv"
	assert_output ""
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV" "$GITHUB_PATH"
	assert_output ""
}

@test "run-tests validate: python-package-manager exits 2 on auto, whitespace and unknown values" {
	local m
	for m in auto ' ' ' pipenv' POETRY npm; do
		PYTHON_PACKAGE_MANAGER="$m" run env STEP=validate bash "$RUN_TESTS"
		assert_failure 2
		assert_output --partial "::error title=Unsupported package manager::"
	done
	for m in "" uv pipenv poetry; do
		PYTHON_PACKAGE_MANAGER="$m" PACKAGE_MANAGER=bun run env STEP=validate bash "$RUN_TESTS"
		assert_success
	done
}

@test "run-tests run: pytest under pipenv enters a relative working-directory once" {
	_lock
	PYTHON_PACKAGE_MANAGER=pipenv _step deps
	assert_success
	local line
	while IFS= read -r line; do
		export "${line?}"
	done <"$GITHUB_ENV"
	: >"$GITHUB_OUTPUT"
	run bash -c "cd '${WORK_DIR%/*}' && STEP=run RUNNER=pytest WORKING_DIRECTORY=project \
		PYTHON_PACKAGE_MANAGER=pipenv PACKAGE_MANAGER=npm TEST_PATH=tests bash '$RUN_TESTS'"
	assert_success
	run cat "${PYTHON_PM_CALLS}_venv_pytest"
	assert_output --partial "tests --json-report --json-report-file=pytest-results.json"
	# run-pytest.sh and run-tests.sh both write exit-code; both must be 0.
	run grep -E '^(exit-code|runner)=' "$GITHUB_OUTPUT"
	assert_line "runner=pytest"
	assert_line "exit-code=0"
	refute_line --regexp '^exit-code=[^0]'
	run grep -E '^(sync|lock|run|pip install -r)' "${PYTHON_PM_CALLS}_uv"
	assert_output ""
}

# Stand-in runners that record where they start and what they are told.
_stub_runners() {
	local ci="${BATS_TEST_TMPDIR}/ci" name
	mkdir -p "${ci}/actions"
	ln -s "${PROJECT_ROOT}/scripts/ci/lib" "${ci}/lib"
	cp "$RUN_TESTS" "${ci}/actions/run-tests.sh"
	for name in run-pytest run-vitest run-playwright; do
		cat >"${ci}/actions/${name}.sh" <<EOF
#!/usr/bin/env bash
set -euo pipefail
cd "\$WORKING_DIRECTORY"
echo "${name} \$STEP pwd=\$(pwd -P) wd=\$WORKING_DIRECTORY py=\${PYTHON_PACKAGE_MANAGER-} node=\${PACKAGE_MANAGER-}" \
	>>"${BATS_TEST_TMPDIR}/runner-calls"
EOF
		chmod +x "${ci}/actions/${name}.sh"
	done
	STUB_RUN_TESTS="${ci}/actions/run-tests.sh"
}

@test "run-tests: every runner starts in WORKING_DIRECTORY for run and parse, never a nested copy" {
	_stub_runners
	local runner step
	for runner in pytest vitest playwright; do
		for step in run parse; do
			: >"${BATS_TEST_TMPDIR}/runner-calls"
			run bash -c "cd '${WORK_DIR%/*}' && STEP=$step RUNNER=$runner WORKING_DIRECTORY=project \
				PYTHON_PACKAGE_MANAGER=pipenv PACKAGE_MANAGER=npm bash '$STUB_RUN_TESTS'"
			assert_success
			run cat "${BATS_TEST_TMPDIR}/runner-calls"
			assert_output "run-${runner} ${step} pwd=${WORK_DIR} wd=. py=pipenv node=npm"
		done
	done
}
