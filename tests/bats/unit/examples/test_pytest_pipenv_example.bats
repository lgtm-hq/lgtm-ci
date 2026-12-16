#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/examples/pytest-pipenv.sh, the project commands
#          of the examples/pytest-pipenv.yml starter (#1834). pipx, pipenv
#          and docker are stubs on PATH that log their arguments; the
#          pipenv stub writes no report unless told to.

load "../../../helpers/common"
load "../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/examples/pytest-pipenv.sh"

setup() {
	setup_github_env
	WORK="${BATS_TEST_TMPDIR}/work"
	STUBS="${BATS_TEST_TMPDIR}/bin"
	CALLS="${BATS_TEST_TMPDIR}/calls"
	mkdir -p "$WORK" "$STUBS"
	: >"$CALLS"
	local tool
	for tool in pipx pipenv docker; do
		printf '#!/usr/bin/env bash\nprintf "%%s %%s\\n" "%s" "$*" >>"%s"\nexit "${STUB_EXIT:-0}"\n' \
			"$tool" "$CALLS" >"${STUBS}/${tool}"
		chmod +x "${STUBS}/${tool}"
	done
	export PATH="${STUBS}:${PATH}"
	unset STEP STUB_EXIT
}

teardown() {
	teardown_github_env
}

# Run the script with NAME=VALUE pairs from the work directory.
_in_work() {
	cd "$WORK" && env "$@" bash "$SCRIPT"
}

@test "pytest-pipenv example: install installs pipenv and syncs the locked dev packages" {
	run _in_work STEP=install
	assert_success
	run cat "$CALLS"
	assert_output "$(printf '%s\n' 'pipx install pipenv' 'pipenv sync -d')"
}

@test "pytest-pipenv example: a failing install stops the step with its status" {
	run _in_work STEP=install STUB_EXIT=3
	assert_failure 3
}

@test "pytest-pipenv example: services starts the compose project and waits for health" {
	run _in_work STEP=services
	assert_success
	run cat "$CALLS"
	assert_output "docker compose up --detach --wait"
}

@test "pytest-pipenv example: test writes both reports where the action reads them" {
	run _in_work STEP=test
	assert_success
	[[ -d "${WORK}/reports" ]]
	run cat "$CALLS"
	assert_output "pipenv run pytest --json-report --json-report-file=reports/pytest.json --junitxml=reports/junit.xml"
	run cat "$GITHUB_OUTPUT"
	assert_output "exit-code=0"
}

@test "pytest-pipenv example: failing tests record pytest's exit code and fail the step" {
	run _in_work STEP=test STUB_EXIT=1
	assert_failure 1
	run cat "$GITHUB_OUTPUT"
	assert_output "exit-code=1"
}

@test "pytest-pipenv example: a pytest usage error (exit 4) is recorded and fails the step" {
	run _in_work STEP=test STUB_EXIT=4
	assert_failure 4
	run cat "$GITHUB_OUTPUT"
	assert_output "exit-code=4"
}

@test "pytest-pipenv example: test without GITHUB_OUTPUT fails instead of dropping the exit code" {
	run _in_work STEP=test GITHUB_OUTPUT=
	assert_failure
	assert_output --partial "GITHUB_OUTPUT is required"
}

@test "pytest-pipenv example: an unknown or missing STEP fails and names the steps" {
	run _in_work STEP=deploy
	assert_failure 2
	assert_output --partial "unknown STEP (install, services or test)"
	run _in_work
	assert_failure
	assert_output --partial "STEP is required"
	run cat "$CALLS"
	assert_output ""
}
