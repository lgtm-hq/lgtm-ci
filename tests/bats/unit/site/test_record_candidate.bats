#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/site/record-candidate.sh: the checked-out
#          commit becomes the step output `sha`, and nothing else does.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/site/record-candidate.sh"

setup() {
	setup_temp_dir
	save_path
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_mock_git() {
	printf '#!/usr/bin/env bash\nprintf "%%s\\n" "%s"\n' "$1" >"${BATS_TEST_TMPDIR}/bin/git"
	chmod +x "${BATS_TEST_TMPDIR}/bin/git"
}

@test "record-candidate: writes the HEAD commit as sha" {
	_mock_git "0123456789abcdef0123456789abcdef01234567"
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$GITHUB_OUTPUT")" "sha=0123456789abcdef0123456789abcdef01234567"
}

@test "record-candidate: refuses anything that is not a full SHA" {
	_mock_git "HEAD"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "no full commit SHA"
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
}
