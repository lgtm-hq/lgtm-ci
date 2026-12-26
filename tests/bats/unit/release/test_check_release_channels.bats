#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: The release channel wrapper keeps exit codes 0, 1 and 2 apart (#1937)

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/check-release-channels.sh"

# A python3 that answers the version probe with $1 and otherwise exits with $2.
fake_python() {
	local bin="$BATS_TEST_TMPDIR/python3"
	cat >"$bin" <<SH
#!/usr/bin/env bash
if [[ "\$2" == -c ]]; then
	printf '%s' "$1"
	exit 0
fi
printf 'ran %s\n' "\$*"
exit $2
SH
	chmod +x "$bin"
	export PYTHON="$bin"
}

@test "check-release-channels: runs the checker isolated and keeps its verdicts" {
	local code
	for code in 0 1 2; do
		fake_python 3.13.0 "$code"
		run bash "$SCRIPT"
		assert_equal "$status" "$code"
		assert_output "ran -I ${PROJECT_ROOT}/scripts/ci/release/check-release-channels.py"
	done
}

@test "check-release-channels: any other status is no verdict, never skew" {
	fake_python 3.13.0 139
	run bash "$SCRIPT"
	assert_equal "$status" 2
}

@test "check-release-channels: an old Python is no verdict, never skew" {
	fake_python 3.10.12 0
	run bash "$SCRIPT"
	assert_equal "$status" 2
	assert_output --partial "too old"
}

@test "check-release-channels: the real checker loads its modules under -I" {
	unset PYTHON
	run env CHECK_MODE=audit GITHUB_REPOSITORY=example/tool bash "$SCRIPT"
	assert_equal "$status" 2
	assert_output --partial "no channel is configured"
}
