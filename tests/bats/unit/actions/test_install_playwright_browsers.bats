#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/install-playwright-browsers.sh (#1800):
#          the launcher is split without a shell and refused on any shell
#          metacharacter before anything runs; the cache key and the 26.04
#          check use the version the launcher reports; the install takes the
#          shared path (apt helper on Linux) and reports deps-fell-back.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/install-playwright-browsers.sh"
ACTION="${PROJECT_ROOT}/.github/actions/install-playwright-browsers/action.yml"
DEPS_FIXTURES="${PROJECT_ROOT}/tests/fixtures/playwright-deps"

setup() {
	setup_temp_dir
	save_path
	export WORK_DIR="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK_DIR"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	unset LAUNCHER INSTALL_BROWSERS CACHE_BROWSERS BROWSER_CACHE_HIT BROWSER_CACHE_PATH \
		BROWSER_INSTALL_MODE BROWSER_SYSTEM_DEPS PLAYWRIGHT_DEPS_FELL_BACK INIT_CWD XDG_CACHE_HOME
	unset INPUT_INSTALL_BUDGET_SECONDS INPUT_APT_CALL_TIMEOUT_SECONDS INPUT_APT_TOTAL_TIMEOUT_SECONDS \
		PLAYWRIGHT_INSTALL_BUDGET_SECONDS LGTM_CI_APT_CALL_TIMEOUT_SECONDS LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS
	export RUNNER_OS=Linux RUNNER_ARCH=X64 PLAYWRIGHT_BROWSERS_PATH=/nonexistent/ms-playwright
	# Never read the host os-release (a 26.04 runner would trigger the #1313 check).
	printf 'ID=ubuntu\nVERSION_ID="24.04"\n' >"${BATS_TEST_TMPDIR}/os-release"
	export OS_RELEASE_FILE="${BATS_TEST_TMPDIR}/os-release"
	_mock_tools
}

teardown() {
	restore_path
	teardown_temp_dir
}

# A Python-style launcher (`pipenv run playwright`) that records its argv and
# answers like the playwright PyPI package 1.65.3; python3 runs for real
# except the apt helper, which is recorded instead of running apt.
_mock_tools() {
	local bin="${BATS_TEST_TMPDIR}/bin" real_python
	real_python="$(command -v python3)"
	mkdir -p "$bin"
	cat >"${bin}/python3" <<MOCK
#!/usr/bin/env bash
if [[ "\$2" == */apt_helper.py ]]; then
	echo "\${*:3}" >>"${BATS_TEST_TMPDIR}/calls_apt"
	echo "\${LGTM_CI_APT_CALL_TIMEOUT_SECONDS:-unset} \$LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS" >>"${BATS_TEST_TMPDIR}/timeouts"
	exit 0
fi
exec "${real_python}" "\$@"
MOCK
	cat >"${bin}/pipenv" <<'MOCK'
#!/usr/bin/env bash
echo "$*" >>"${BATS_TEST_TMPDIR}/calls_pipenv"
case " $* " in
*" --version "*)
	if [[ -n "${MOCK_VERSION_OUTPUT+set}" ]]; then
		printf '%s' "$MOCK_VERSION_OUTPUT"
	else
		echo "Version ${MOCK_PW_VERSION:-1.65.3}"
	fi
	exit "${MOCK_VERSION_EXIT:-0}"
	;;
*" install-deps --dry-run "*)
	cat "${DRY_RUN_FILE:-/dev/null}"
	exit "${DRY_RUN_EXIT:-0}"
	;;
esac
exit 0
MOCK
	chmod +x "${bin}/python3" "${bin}/pipenv"
	: >"${BATS_TEST_TMPDIR}/calls_apt"
	: >"${BATS_TEST_TMPDIR}/calls_pipenv"
	PATH="${bin}:${PATH}"
}

_launcher_calls() { cat "${BATS_TEST_TMPDIR}/calls_pipenv"; }
_apt_calls() { cat "${BATS_TEST_TMPDIR}/calls_apt"; }

_github_output_value() {
	grep "^$1=" "$GITHUB_OUTPUT" | tail -1 | cut -d= -f2-
}

_run_step() {
	run env STEP="$1" WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="$2" bash "$SCRIPT"
}

@test "install-playwright-browsers: a plain launcher is split on spaces into argv" {
	source "${PROJECT_ROOT}/scripts/ci/lib/testing/playwright_install_step.sh"
	playwright_parse_launcher "  python -m   playwright "
	assert_equal "${#PLAYWRIGHT_LAUNCHER_ARGV[@]}" "3"
	assert_equal "${PLAYWRIGHT_LAUNCHER_ARGV[*]}" "python -m playwright"
	playwright_parse_launcher "./.venv/bin/playwright"
	assert_equal "${PLAYWRIGHT_LAUNCHER_ARGV[*]}" "./.venv/bin/playwright"
	playwright_parse_launcher "uv run --with=playwright@1.65.3 playwright"
	assert_equal "${#PLAYWRIGHT_LAUNCHER_ARGV[@]}" "4"
}

@test "install-playwright-browsers: every shell metacharacter is refused before anything runs" {
	local bad launchers=(
		'pipenv run playwright; touch pwned'
		'pipenv run playwright | tee x'
		'pipenv run playwright && id'
		'pipenv run playwright & id'
		'pipenv run $PW'
		'pipenv run ${PW}'
		'pipenv run `id`'
		'pipenv run $(id)'
		'pipenv run playwright > out'
		'pipenv run playwright < in'
		"pipenv run 'playwright'"
		'pipenv run "playwright"'
		'pipenv run playwright*'
		'pipenv run playwrigh?'
		'pipenv run [p]laywright'
		'pipenv run ~/playwright'
		'pipenv run playwright # comment'
		'pipenv run \playwright'
		'pipenv run {a,b}'
		'pipenv run !!'
		$'pipenv run playwright\nid'
		$'pipenv\trun playwright'
	)
	for bad in "${launchers[@]}"; do
		for step in cache-key setup; do
			_run_step "$step" "$bad"
			assert_failure 2
			assert_output --partial "::error title=Playwright launcher::launcher must be a plain command"
		done
	done
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
	[[ ! -e "${WORK_DIR}/pwned" ]]
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
}

@test "install-playwright-browsers: the refusal names the refused characters, newline included" {
	_run_step setup $'pipenv run playwright;\nid'
	assert_failure 2
	assert_output --partial "(got \$';\\n')"
}

@test "install-playwright-browsers: an empty or blank launcher is required" {
	for launcher in "" "   "; do
		_run_step setup "$launcher"
		assert_failure 2
		assert_output --partial "launcher is required"
	done
	assert_equal "$(_launcher_calls)" ""
}

# A caller-supplied value with a line break must never reach the log as a
# line of its own, where the runner would read `::warning::x` as a workflow
# command (#1800).
_assert_no_injected_line() {
	run grep -cE '^::warning::x' <<<"$output"
	assert_output "0"
}

@test "install-playwright-browsers: an option value with a newline is shown on one line" {
	local bad=$'tiny\n::warning::x'
	for variable in BROWSER_INSTALL_MODE CACHE_BROWSERS BROWSER_SYSTEM_DEPS; do
		for step in cache-key setup; do
			[[ "$variable" == CACHE_BROWSERS && "$step" == setup ]] && continue
			[[ "$variable" == BROWSER_SYSTEM_DEPS && "$step" == cache-key ]] && continue
			run env STEP="$step" WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
				"$variable=$bad" bash "$SCRIPT"
			assert_failure
			assert_output --partial "${variable} must be one of:"
			assert_output --partial "(got \$'tiny\\n::warning::x')"
			_assert_no_injected_line
		done
	done
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers: browsers and the working directory with a newline stay on one line" {
	run env STEP=setup WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		INSTALL_BROWSERS=$'chromium;\n::warning::x' bash "$SCRIPT"
	assert_failure 2
	_assert_no_injected_line
	run env STEP=setup WORKING_DIRECTORY=$'/nonexistent\n::warning::x' \
		LAUNCHER="pipenv run playwright" bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "::error title=Playwright working directory::"
	_assert_no_injected_line
	assert_equal "$(_launcher_calls)" ""
}

@test "install-playwright-browsers: a browsers path with a control character fails every step before the launcher runs" {
	local bad=$'/tmp/pw\n::warning::x' step cache
	for step in cache-key setup; do
		for cache in true false; do
			run env STEP="$step" WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
				CACHE_BROWSERS="$cache" PLAYWRIGHT_BROWSERS_PATH="$bad" bash "$SCRIPT"
			assert_failure 2
			assert_output --partial "::error title=Playwright browsers path::PLAYWRIGHT_BROWSERS_PATH $(printf '%q' "$bad") holds a control character"
			_assert_no_injected_line
		done
	done
	run env STEP=setup WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		PLAYWRIGHT_BROWSERS_PATH=$'/tmp/pw\t' bash "$SCRIPT"
	assert_failure 2
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
	# Only PLAYWRIGHT_BROWSERS_PATH is checked: the rest of the environment
	# the launcher reads is the caller's.
	run env -u PLAYWRIGHT_BROWSERS_PATH STEP=setup WORKING_DIRECTORY="$WORK_DIR" \
		LAUNCHER="pipenv run playwright" RUNNER_OS=macOS XDG_CACHE_HOME=$'/c\t' bash "$SCRIPT"
	assert_success
	# A literal backslash-n is kept, and shown so that no log helper turns it
	# into a line break.
	: >"$GITHUB_OUTPUT"
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		PLAYWRIGHT_BROWSERS_PATH='/tmp/pw\n::warning::x' bash "$SCRIPT"
	assert_success
	assert_equal "$(_github_output_value cache-path)" '/tmp/pw\n::warning::x'
	_assert_no_injected_line
}

@test "install-playwright-browsers: diagnostics with a caller value stay on one line under xpg_echo" {
	source "${PROJECT_ROOT}/scripts/ci/lib/testing/playwright_install_step.sh"
	shopt -s xpg_echo
	export PLAYWRIGHT_BROWSERS_PATH=$'/tmp/pw\n::warning::x'
	run playwright_refuse_control_browsers_path
	assert_failure 2
	assert_equal "${#lines[@]}" "1"
	_assert_no_injected_line
	export BROWSER_INSTALL_MODE=$'tiny\n::warning::x'
	run playwright_install_option BROWSER_INSTALL_MODE full full headless-shell
	assert_failure 2
	assert_equal "${#lines[@]}" "1"
	_assert_no_injected_line
	run playwright_parse_launcher $'pipenv\n::warning::x'
	assert_failure 2
	assert_equal "${#lines[@]}" "1"
	_assert_no_injected_line
	run playwright_step_cache_key chromium full $'1.0\n::warning::x'
	assert_success
	_assert_no_injected_line
	run env STEP=setup WORKING_DIRECTORY=$'/nonexistent\n::warning::x' \
		LAUNCHER="pipenv run playwright" bash -O xpg_echo "$SCRIPT"
	assert_failure 2
	_assert_no_injected_line
	shopt -u xpg_echo
}

@test "install-playwright-browsers: browsers on several lines are all installed and keyed" {
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		INSTALL_BROWSERS=$'chromium\nfirefox\n\twebkit\n' bash "$SCRIPT"
	assert_success
	assert_equal "$(_github_output_value cache-key)" \
		"playwright-browsers-linux-ubuntu24.04-x64-1.65.3-full-chromium-firefox-webkit"
	run env STEP=setup WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		RUNNER_OS=macOS INSTALL_BROWSERS=$'chromium\nfirefox' bash "$SCRIPT"
	assert_success
	assert_equal "$(_launcher_calls | tail -n 1)" "run playwright install --with-deps chromium firefox"
}

@test "install-playwright-browsers: every line of a multi-line browsers list is validated" {
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		INSTALL_BROWSERS=$'chromium\n--with-deps' bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "::error title=Playwright browsers::"
	assert_output --partial "(got --with-deps)"
	assert_equal "$(_launcher_calls)" ""
}

@test "install-playwright-browsers: the version comes from the Version line, not a banner" {
	MOCK_VERSION_OUTPUT=$'Loading .env environment variables...\nVersion 1.65.3\n' \
		_run_step cache-key "pipenv run playwright"
	assert_success
	assert_equal "$(_github_output_value cache-key)" \
		"playwright-browsers-linux-ubuntu24.04-x64-1.65.3-full-chromium"
	: >"$GITHUB_OUTPUT"
	MOCK_VERSION_OUTPUT=$'1.65.3\r\n' _run_step cache-key "pipenv run playwright"
	assert_equal "$(_github_output_value cache-key)" \
		"playwright-browsers-linux-ubuntu24.04-x64-1.65.3-full-chromium"
	: >"$GITHUB_OUTPUT"
	MOCK_VERSION_OUTPUT=$'Courtesy Notice: 2.0.0 is out\n' _run_step cache-key "pipenv run playwright"
	assert_success
	assert_equal "$(_github_output_value cache-key)" ""
}

@test "install-playwright-browsers: a launcher whose --version fails is not trusted" {
	MOCK_VERSION_EXIT=1 _run_step cache-key "pipenv run playwright"
	assert_success
	assert_equal "$(_github_output_value cache-key)" ""
	assert_output --partial "--version' failed or was not found; the browser cache is skipped"
	assert_equal "$(_launcher_calls)" "run playwright --version"
	: >"${BATS_TEST_TMPDIR}/calls_pipenv"
	MOCK_VERSION_EXIT=1 _run_step setup "pipenv run playwright"
	assert_failure 1
	assert_output --partial "::error title=Playwright launcher::'pipenv run playwright --version' failed"
	assert_equal "$(_launcher_calls | grep -c install || true)" "0"
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers action: every script path is shell-quoted" {
	run grep -cE '^ +run: bash "\$SCRIPTS_DIR/ci/actions/[a-z-]+\.sh"$' "$ACTION"
	[[ "$output" -ge 3 ]]
	run grep -nE '^ +run: .*SCRIPTS_DIR' "$ACTION"
	refute_output --regexp 'run: ("?)\$SCRIPTS_DIR'
}

@test "install-playwright-browsers: a browser name outside the allowed set is refused" {
	run env STEP=setup WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		INSTALL_BROWSERS='chromium --with-deps' bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "::error title=Playwright browsers::"
	assert_equal "$(_launcher_calls)" ""
}

@test "install-playwright-browsers cache-key: the key carries the version the launcher reports" {
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		INSTALL_BROWSERS="chromium" BROWSER_INSTALL_MODE=headless-shell bash "$SCRIPT"
	assert_success
	assert_equal "$(_github_output_value cache-key)" \
		"playwright-browsers-linux-ubuntu24.04-x64-1.65.3-headless-shell-chromium"
	assert_equal "$(_github_output_value cache-path)" "/nonexistent/ms-playwright"
	assert_equal "$(_launcher_calls)" "run playwright --version"
}

@test "install-playwright-browsers cache-key: a launcher that reports no version skips the cache" {
	_run_step cache-key "missing-launcher playwright"
	assert_success
	assert_equal "$(_github_output_value cache-key)" ""
	assert_equal "$(_github_output_value cache-path)" ""
	assert_output --partial "the browser cache is skipped"
}

@test "install-playwright-browsers cache-key: cache-browsers false writes an empty key and runs nothing" {
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		CACHE_BROWSERS=false bash "$SCRIPT"
	assert_success
	assert_equal "$(_github_output_value cache-key)" ""
	assert_equal "$(_launcher_calls)" ""
}

@test "install-playwright-browsers cache-key: an unknown install mode or cache-browsers fails" {
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		BROWSER_INSTALL_MODE=tiny bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "BROWSER_INSTALL_MODE must be one of: full headless-shell"
	run env STEP=cache-key WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		CACHE_BROWSERS=yes bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "CACHE_BROWSERS must be one of: true false"
}

@test "install-playwright-browsers setup: Python 1.65 dry run installs the packages through the apt helper" {
	export DRY_RUN_FILE="${DEPS_FIXTURES}/dry-run-1.65.3-python-missing.txt" DRY_RUN_EXIT=1
	_run_step setup "pipenv run playwright"
	assert_success
	refute_output --partial "::warning"
	assert_output --partial "remaining of 1380s install budget"
	assert_equal "$(cat "$BATS_TEST_TMPDIR/timeouts")" $'unset 300\nunset 300'
	run _apt_calls
	assert_line --index 0 "update"
	assert_line --index 1 --regexp '^install --no-update --no-install-recommends fonts-freefont-ttf .* xvfb$'
	run _launcher_calls
	assert_line --index 0 "run playwright --version"
	assert_line --index 1 "run playwright install-deps --dry-run chromium"
	assert_line --index 2 "run playwright install chromium"
	refute_output --partial "--with-deps"
	assert_equal "$(_github_output_value deps-fell-back)" "0"
	assert_equal "$(_github_output_value browsers-ready)" "false"
}

@test "install-playwright-browsers setup: an unrecognised dry run reports the fallback" {
	printf 'Error: something unexpected\n' >"${BATS_TEST_TMPDIR}/odd.txt"
	export DRY_RUN_FILE="${BATS_TEST_TMPDIR}/odd.txt" DRY_RUN_EXIT=1
	_run_step setup "pipenv run playwright"
	assert_success
	assert_equal "$(_github_output_value deps-fell-back)" "1"
	assert_equal "$(_launcher_calls | tail -n 1)" "run playwright install --with-deps chromium"
}

@test "install-playwright-browsers setup: off Linux no system package step runs and deps-fell-back is empty" {
	# An inherited PLAYWRIGHT_DEPS_FELL_BACK never passes for this install's.
	run env STEP=setup WORKING_DIRECTORY="$WORK_DIR" LAUNCHER="pipenv run playwright" \
		RUNNER_OS=macOS PLAYWRIGHT_DEPS_FELL_BACK=0 INSTALL_BROWSERS="firefox webkit" bash "$SCRIPT"
	assert_success
	assert_equal "$(_launcher_calls | tail -n 1)" "run playwright install --with-deps firefox webkit"
	assert_equal "$(_github_output_value deps-fell-back)" ""
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers setup: Ubuntu 26.04 below the minimum fails before installing" {
	printf 'ID=ubuntu\nVERSION_ID="26.04"\n' >"$OS_RELEASE_FILE"
	MOCK_PW_VERSION=1.55.0 _run_step setup "pipenv run playwright"
	assert_failure 1
	assert_output --partial "::error::Playwright '1.55.0' has no browser builds for Ubuntu 26.04"
	assert_output --partial "the playwright Python package"
	assert_equal "$(_launcher_calls)" "run playwright --version"
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers setup: Ubuntu 26.04 at a supported version installs" {
	printf 'ID=ubuntu\nVERSION_ID="26.04"\n' >"$OS_RELEASE_FILE"
	export DRY_RUN_FILE="${DEPS_FIXTURES}/dry-run-1.65.3-python-all-installed.txt" DRY_RUN_EXIT=0
	_run_step setup "pipenv run playwright"
	assert_success
	run _launcher_calls
	assert_line --index 0 "run playwright --version"
	assert_line --index 2 "run playwright install chromium"
	assert_equal "$(_apt_calls)" "update"
	assert_equal "$(_github_output_value deps-fell-back)" "0"
}

@test "install-playwright-browsers setup: the install budget bounds are the shared ones" {
	PLAYWRIGHT_INSTALL_BUDGET_SECONDS=abc _run_step setup "pipenv run playwright"
	assert_failure 2
	assert_output --partial "PLAYWRIGHT_INSTALL_BUDGET_SECONDS must be a positive integer"
}

@test "install-playwright-browsers: run-playwright and this action share the step functions" {
	# One call of each step function per script (comments aside).
	run grep -cE '^\s+playwright_step_(cache_key|setup) ' \
		"${PROJECT_ROOT}/scripts/ci/actions/run-playwright.sh"
	assert_output "2"
	run grep -cE '^\s+playwright_step_(cache_key|setup) ' "$SCRIPT"
	assert_output "2"
	run grep -nE '^[^#]*(playwright_install_browsers|apt_helper)' "$SCRIPT" \
		"${PROJECT_ROOT}/scripts/ci/actions/run-playwright.sh"
	assert_failure
}

@test "install-playwright-browsers action: the launcher reaches the scripts through env only" {
	run grep -F 'LAUNCHER: ${{ inputs.launcher }}' "$ACTION"
	assert_success
	assert_equal "$(grep -c 'LAUNCHER: ${{ inputs.launcher }}' "$ACTION")" "2"
	# Never interpolated into a run line.
	run grep -E '^ +run:.*inputs\.' "$ACTION"
	assert_failure
	# No toolchain, dependency install or test run.
	run grep -E 'setup-node|setup-python|setup-bun|pnpm/action-setup|setup-package-manager|run-playwright\.sh' "$ACTION"
	assert_failure
}

@test "install-playwright-browsers: explicit timeouts override the environment for both apt runs" {
	export DRY_RUN_FILE="${DEPS_FIXTURES}/dry-run-1.65.3-python-missing.txt" DRY_RUN_EXIT=1
	export PLAYWRIGHT_INSTALL_BUDGET_SECONDS=wrong LGTM_CI_APT_CALL_TIMEOUT_SECONDS=310 LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS=120
	export INPUT_INSTALL_BUDGET_SECONDS=540 INPUT_APT_CALL_TIMEOUT_SECONDS=60 INPUT_APT_TOTAL_TIMEOUT_SECONDS=180
	_run_step cache-key "pipenv run playwright"
	assert_success
	_run_step setup "pipenv run playwright"
	assert_success
	assert_output --partial "remaining of 540s install budget"
	assert_equal "$(cat "$BATS_TEST_TMPDIR/timeouts")" $'60 180\n60 180'
}

@test "install-playwright-browsers: empty inputs keep each inherited timeout" {
	export DRY_RUN_FILE="${DEPS_FIXTURES}/dry-run-1.65.3-python-missing.txt" DRY_RUN_EXIT=1
	export PLAYWRIGHT_INSTALL_BUDGET_SECONDS=450 LGTM_CI_APT_CALL_TIMEOUT_SECONDS=9 LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS=90
	export INPUT_INSTALL_BUDGET_SECONDS="" INPUT_APT_CALL_TIMEOUT_SECONDS="" INPUT_APT_TOTAL_TIMEOUT_SECONDS=""
	_run_step setup "pipenv run playwright"
	assert_success
	assert_output --partial "remaining of 450s install budget"
	assert_equal "$(cat "$BATS_TEST_TMPDIR/timeouts")" $'9 90\n9 90'
}

@test "install-playwright-browsers: malformed seconds fail before any launcher or apt call" {
	local input bad step
	for input in INPUT_INSTALL_BUDGET_SECONDS INPUT_APT_CALL_TIMEOUT_SECONDS INPUT_APT_TOTAL_TIMEOUT_SECONDS; do
		for bad in 0 -1 +60 060 08 1.5 " " " 120" "120 " 120s x120 18446744073709551736 $'120\n::warning::unexpected'; do
			for step in cache-key setup; do
				run env STEP="$step" LAUNCHER="pipenv run playwright" "$input=$bad" bash "$SCRIPT"
				assert_failure 2
				assert_output --partial "::error::"
				assert_output --partial "must be a positive integer"
				refute_output --partial "unexpected"
			done
		done
	done
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers: invalid inherited timeouts fail even with caching disabled" {
	local name
	for name in PLAYWRIGHT_INSTALL_BUDGET_SECONDS LGTM_CI_APT_CALL_TIMEOUT_SECONDS LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS; do
		run env STEP=cache-key CACHE_BROWSERS=false LAUNCHER="pipenv run playwright" "$name= " bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "::error::"
		assert_output --partial "$name"
	done
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers: the effective apt call must fit the configured total" {
	INPUT_APT_CALL_TIMEOUT_SECONDS=301 _run_step cache-key "pipenv run playwright"
	assert_failure 2
	assert_output --partial "::error::apt-call-timeout-seconds must not exceed apt-total-timeout-seconds"
	INPUT_APT_TOTAL_TIMEOUT_SECONDS=99 _run_step setup "pipenv run playwright"
	assert_failure 2
	LGTM_CI_APT_CALL_TIMEOUT_SECONDS=140 INPUT_APT_TOTAL_TIMEOUT_SECONDS=120 _run_step setup "pipenv run playwright"
	assert_failure 2
	INPUT_APT_CALL_TIMEOUT_SECONDS=160 LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS=150 _run_step cache-key "pipenv run playwright"
	assert_failure 2
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
}

@test "install-playwright-browsers: mixed apt limits at the minimum reach the helper" {
	export LGTM_CI_APT_CALL_TIMEOUT_SECONDS=1 INPUT_APT_TOTAL_TIMEOUT_SECONDS=30
	export DRY_RUN_FILE="${DEPS_FIXTURES}/dry-run-1.65.3-python-all-installed.txt"
	_run_step setup "pipenv run playwright"
	assert_success
	assert_equal "$(cat "$BATS_TEST_TMPDIR/timeouts")" "1 30"
}

@test "install-playwright-browsers: oversized timeouts fail before any install budget cut" {
	local invalid
	for invalid in INPUT_INSTALL_BUDGET_SECONDS=21601 INPUT_APT_CALL_TIMEOUT_SECONDS=3601 \
		INPUT_APT_TOTAL_TIMEOUT_SECONDS=29 INPUT_APT_TOTAL_TIMEOUT_SECONDS=3601; do
		run env STEP=setup LAUNCHER="pipenv run playwright" "$invalid" bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "::error::"
		assert_output --partial "must be a positive integer"
	done
	assert_equal "$(_launcher_calls)" ""
	assert_equal "$(_apt_calls)" ""
}
