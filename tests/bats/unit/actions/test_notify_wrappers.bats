#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Verify the shared interpreter gate and notification wrapper arguments.

load "../../../helpers/common"
load "../../../helpers/fake_python"

setup() {
	export PYTHON="$BATS_TEST_TMPDIR/python"
	export WEBHOOK_URL="https://example.invalid/"
}

@test "notification wrappers reject Python below 3.11 before invoking the CLI" {
	write_fake_python "$PYTHON" 'exit 1' 3.10.12
	for script in notify-slack.sh notify-discord.sh; do
		run bash "$PROJECT_ROOT/scripts/ci/actions/$script"
		assert_failure 69
		assert_output --partial "Python 3.10.12 at $PYTHON is too old"
	done
}

@test "notification wrappers pass only isolated mode, CLI and platform on argv" {
	write_fake_python "$PYTHON" 'printf "%s\n" "$@"'
	for platform in slack discord; do
		run bash "$PROJECT_ROOT/scripts/ci/actions/notify-$platform.sh"
		assert_success
		assert_equal "${#lines[@]}" 4
		assert_equal "${lines[0]}" "-I"
		assert_equal "${lines[1]}" "$PROJECT_ROOT/scripts/ci/actions/../notify/cli.py"
		assert_equal "${lines[2]}" "--platform"
		assert_equal "${lines[3]}" "$platform"
	done
}
