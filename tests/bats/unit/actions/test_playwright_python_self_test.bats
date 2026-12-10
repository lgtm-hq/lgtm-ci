#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/playwright-python-self-test.sh (#1800):
#          the step dispatch, the assert step's check of deps-fell-back, and
#          the venv and launch steps' commands (python3 and the venv stubbed).

load "../../../helpers/common"
load "../../../helpers/mocks"

bats_require_minimum_version 1.5.0

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/playwright-python-self-test.sh"
FIXTURE_DIR="${PROJECT_ROOT}/tests/fixtures/playwright-python"

setup() {
	setup_temp_dir
	save_path
	unset DEPS_FELL_BACK
	export WORK_DIR="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK_DIR"
	_stub_python
}

teardown() {
	restore_path
	teardown_temp_dir
}

# python3 records its argv and, for `-m venv <dir>`, creates <dir>/bin/python,
# which records its own argv; neither installs or launches anything.
_stub_python() {
	local bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$bin"
	cat >"${bin}/python3" <<STUB
#!/usr/bin/env bash
echo "python3 \$*" >>"${BATS_TEST_TMPDIR}/calls"
if [[ "\$1 \$2" == "-m venv" ]]; then
	mkdir -p "\$3/bin"
	cat >"\$3/bin/python" <<'VENV'
#!/usr/bin/env bash
echo "venv-python \$*" >>"${BATS_TEST_TMPDIR}/calls"
VENV
	chmod +x "\$3/bin/python"
fi
STUB
	chmod +x "${bin}/python3"
	: >"${BATS_TEST_TMPDIR}/calls"
	PATH="${bin}:${PATH}"
}

_calls() { cat "${BATS_TEST_TMPDIR}/calls"; }

_run_step() {
	run bash -c 'cd "$1" && shift && exec env "$@" bash "$0"' "$SCRIPT" "$WORK_DIR" "$@"
}

@test "playwright-python-self-test: STEP is required" {
	run env -u STEP bash "$SCRIPT"
	assert_failure
	assert_output --partial "STEP is required"
}

@test "playwright-python-self-test: an unknown step fails" {
	_run_step STEP=bogus
	assert_failure 1
	assert_output --partial "Unknown step: bogus"
	assert_equal "$(_calls)" ""
}

@test "playwright-python-self-test assert: deps-fell-back 0 passes" {
	_run_step STEP=assert DEPS_FELL_BACK=0
	assert_success
	assert_output --partial "went through the shared apt helper (PLAYWRIGHT_DEPS_FELL_BACK=0)"
}

@test "playwright-python-self-test assert: a fallback or no system package step fails" {
	local value
	for value in 1 2 ""; do
		_run_step STEP=assert DEPS_FELL_BACK="$value"
		assert_failure 1
		assert_output --partial "::error title=Playwright system packages::expected PLAYWRIGHT_DEPS_FELL_BACK=0"
		assert_output --partial "got '${value}'"
	done
	_run_step STEP=assert
	assert_failure 1
	assert_output --partial "got ''"
}

@test "playwright-python-self-test venv: creates .venv and installs the hash-pinned requirements" {
	_run_step STEP=venv
	assert_success
	[[ -x "${WORK_DIR}/.venv/bin/python" ]]
	run _calls
	assert_line --index 0 "python3 -m venv .venv"
	assert_line --index 1 "venv-python -m pip install --disable-pip-version-check --no-input --require-hashes --only-binary=:all: -r ${FIXTURE_DIR}/requirements.txt"
	assert_line --index 2 "venv-python -m playwright --version"
}

@test "playwright-python-self-test venv: a failing install stops the step" {
	printf '#!/usr/bin/env bash\necho "venv-python $*" >>"%s/calls"\nexit 3\n' "$BATS_TEST_TMPDIR" \
		>"${BATS_TEST_TMPDIR}/failing-python"
	chmod +x "${BATS_TEST_TMPDIR}/failing-python"
	cat >"${BATS_TEST_TMPDIR}/bin/python3" <<STUB
#!/usr/bin/env bash
mkdir -p "\$3/bin"
cp "${BATS_TEST_TMPDIR}/failing-python" "\$3/bin/python"
STUB
	_run_step STEP=venv
	assert_failure 3
	run _calls
	assert_output --partial "-m pip install"
	refute_output --partial "-m playwright --version"
}

@test "playwright-python-self-test launch: runs the launch fixture with the venv interpreter" {
	_run_step STEP=venv
	: >"${BATS_TEST_TMPDIR}/calls"
	_run_step STEP=launch
	assert_success
	assert_equal "$(_calls)" "venv-python ${FIXTURE_DIR}/launch_chromium.py"
}

@test "playwright-python-self-test launch: no virtual environment fails" {
	run -127 bash -c 'cd "$1" && exec env STEP=launch bash "$0"' "$SCRIPT" "$WORK_DIR"
	assert_output --partial ".venv/bin/python"
	assert_equal "$(_calls)" ""
}
