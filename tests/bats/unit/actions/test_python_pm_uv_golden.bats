#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Golden parity for the default uv package manager (#1972):
#          setup-python.sh and run-pytest.sh render byte for byte what
#          main's scripts rendered before the package-manager dispatch
#          (frozen sync, requirements.txt fallback, plugin probes, pytest
#          run, outputs, exit codes and the uv-v3 cache keys).

load "../../../helpers/common"
load "../../../helpers/python_pm_golden"

GOLDEN="${PROJECT_ROOT}/tests/fixtures/python-pm/uv-golden.main.txt"

setup() {
	setup_temp_dir
}

teardown() {
	teardown_temp_dir
}

@test "uv golden: default package manager renders main's output byte for byte" {
	python_pm_uv_golden_render "${BATS_TEST_TMPDIR}/work" >"${BATS_TEST_TMPDIR}/rendered.txt"
	run diff -u "$GOLDEN" "${BATS_TEST_TMPDIR}/rendered.txt"
	assert_success
	assert_output ""
}

@test "uv golden: PYTHON_PACKAGE_MANAGER=uv renders the same as leaving it unset" {
	python_pm_uv_golden_render "${BATS_TEST_TMPDIR}/unset" >"${BATS_TEST_TMPDIR}/unset.txt"
	PYTHON_PACKAGE_MANAGER=uv python_pm_uv_golden_render "${BATS_TEST_TMPDIR}/uv" >"${BATS_TEST_TMPDIR}/uv.txt"
	run diff -u "${BATS_TEST_TMPDIR}/unset.txt" "${BATS_TEST_TMPDIR}/uv.txt"
	assert_success
}

@test "uv golden: an empty PYTHON_PACKAGE_MANAGER renders main's output byte for byte" {
	PYTHON_PACKAGE_MANAGER="" python_pm_uv_golden_render "${BATS_TEST_TMPDIR}/empty" >"${BATS_TEST_TMPDIR}/empty.txt"
	run diff -u "$GOLDEN" "${BATS_TEST_TMPDIR}/empty.txt"
	assert_success
	assert_output ""
}

@test "uv golden: a Node PACKAGE_MANAGER in the job environment does not reach the Python scripts" {
	PACKAGE_MANAGER=npm python_pm_uv_golden_render "${BATS_TEST_TMPDIR}/npm" >"${BATS_TEST_TMPDIR}/npm.txt"
	run diff -u "$GOLDEN" "${BATS_TEST_TMPDIR}/npm.txt"
	assert_success
}
