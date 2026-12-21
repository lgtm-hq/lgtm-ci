#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Render setup-python.sh and run-pytest.sh under the default uv
# package manager for golden comparison (#1972)
#
# Every case runs one step of the two scripts against a recording uv stub
# and prints its exit status, stdout and stderr, the uv calls in order and
# the GITHUB_OUTPUT, GITHUB_ENV and GITHUB_PATH lines, with the work
# directory and temporary JUnit paths normalised. A last case prints the
# uv cache key lines of the setup-python and run-pytest actions and the
# reusable Python test workflow. tests/fixtures/python-pm/uv-golden.main.txt
# holds what main's scripts printed before the package-manager dispatch
# existed; the default uv path must render byte for byte the same.
#
# Usage: load "../../../helpers/python_pm_golden"
#        python_pm_uv_golden_render WORK_DIR   (prints the rendering)

# Internal: write the recording uv stub into BIN. `uv run` exits
# MOCK_UV_RUN_EXIT; `uv python find` prints FAKE_PYTHON.
# Usage: _python_pm_golden_stub BIN CALLS FAKE_PYTHON
_python_pm_golden_stub() {
	local bin="$1" calls="$2" fake="$3"
	mkdir -p "$bin"
	cat >"${bin}/uv" <<EOF
#!/usr/bin/env bash
echo "\$*" >>'${calls}'
case "\$1 \${2:-}" in
"--version ") echo "uv 0.14.0" ;;
"python find") echo '${fake}' ;;
"run "*) exit "\${MOCK_UV_RUN_EXIT:-0}" ;;
esac
exit 0
EOF
	chmod +x "${bin}/uv"
	printf '#!/usr/bin/env bash\necho "Python 3.12.9"\n' >"$fake"
	chmod +x "$fake"
}

# Internal: run one case in a fresh directory and print its record.
# Usage: _python_pm_golden_case NAME WORK SCRIPT SETUP -- NAME=VALUE...
_python_pm_golden_case() {
	local name="$1" work="$2" script="$3" setup="$4"
	shift 5
	local dir="${work}/case-${name}" status=0 out
	mkdir -p "${dir}/project" "${dir}/temp"
	_python_pm_golden_stub "${dir}/bin" "${dir}/uv-calls" "${dir}/fakepython"
	: >"${dir}/uv-calls"
	: >"${dir}/output"
	: >"${dir}/env"
	: >"${dir}/path"
	(cd "${dir}/project" && eval "$setup")
	# Only the selectors under test cross into the otherwise empty environment.
	local -a selectors=()
	[[ -z "${PYTHON_PACKAGE_MANAGER+set}" ]] || selectors+=("PYTHON_PACKAGE_MANAGER=${PYTHON_PACKAGE_MANAGER}")
	[[ -z "${PACKAGE_MANAGER+set}" ]] || selectors+=("PACKAGE_MANAGER=${PACKAGE_MANAGER}")
	out="$(cd "${dir}/project" && env -i HOME="$HOME" PATH="${dir}/bin:${PATH}" \
		GITHUB_OUTPUT="${dir}/output" GITHUB_ENV="${dir}/env" GITHUB_PATH="${dir}/path" \
		RUNNER_TEMP="${dir}/temp" OS_RELEASE_FILE="${dir}/missing" "${selectors[@]}" "$@" \
		bash "$script" 2>&1)" || status=$?
	{
		printf '=== %s\n--- status %s\n--- log\n%s\n--- uv\n' "$name" "$status" "$out"
		cat "${dir}/uv-calls"
		printf -- '--- output\n'
		cat "${dir}/output"
		printf -- '--- env\n'
		cat "${dir}/env"
		printf -- '--- path\n'
		cat "${dir}/path"
	} | sed -E -e "s|${dir}|<case>|g" -e 's|lgtm-ci-pytest-junit\.[A-Za-z0-9]+|<junit>|g'
}

# Render every uv case.
# Usage: python_pm_uv_golden_render WORK_DIR
python_pm_uv_golden_render() {
	local work="$1" setup_py="${PROJECT_ROOT}/scripts/ci/actions/setup-python.sh"
	local pytest="${PROJECT_ROOT}/scripts/ci/actions/run-pytest.sh"
	local lock='touch pyproject.toml uv.lock'
	_python_pm_golden_case uv-version "$work" "$setup_py" ':' -- STEP=uv-version
	_python_pm_golden_case python-install "$work" "$setup_py" ':' -- \
		STEP=python-install PYTHON_VERSION=3.12 CACHE_OS=Linux CACHE_ARCH=X64 ImageOS=ubuntu24
	_python_pm_golden_case python-version "$work" "$setup_py" ':' -- STEP=python-version
	_python_pm_golden_case deps-lock "$work" "$setup_py" "$lock" -- STEP=deps
	_python_pm_golden_case deps-extras "$work" "$setup_py" "$lock" -- STEP=deps 'EXTRAS=dev, full,,'
	_python_pm_golden_case deps-no-lock "$work" "$setup_py" 'touch pyproject.toml' -- STEP=deps
	_python_pm_golden_case deps-requirements "$work" "$setup_py" 'touch requirements.txt' -- STEP=deps
	_python_pm_golden_case deps-pipfile-only "$work" "$setup_py" 'touch Pipfile Pipfile.lock' -- STEP=deps
	_python_pm_golden_case deps-none "$work" "$setup_py" ':' -- STEP=deps
	_python_pm_golden_case prune "$work" "$setup_py" ':' -- STEP=prune CACHE_HIT=false
	_python_pm_golden_case unknown-step "$work" "$setup_py" ':' -- STEP=nope
	_python_pm_golden_case pytest-setup "$work" "$pytest" ':' -- STEP=setup COVERAGE=true
	_python_pm_golden_case pytest-setup-missing "$work" "$pytest" ':' -- \
		STEP=setup COVERAGE=true MOCK_UV_RUN_EXIT=1
	_python_pm_golden_case pytest-run "$work" "$pytest" ':' -- \
		STEP=run TEST_PATH=tests COVERAGE=true COVERAGE_FORMAT=xml 'MARKERS=not slow'
	_python_pm_golden_case pytest-run-fails "$work" "$pytest" ':' -- \
		STEP=run TEST_PATH=tests MOCK_UV_RUN_EXIT=1
	printf '=== cache keys\n'
	grep -h 'uv-v3-' "${PROJECT_ROOT}/.github/actions/setup-python/action.yml" \
		"${PROJECT_ROOT}/.github/actions/run-pytest/action.yml" \
		"${PROJECT_ROOT}/.github/workflows/reusable-test-python.yml"
}
