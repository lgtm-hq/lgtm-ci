#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Verify the registry-backed health check validates records before pull.

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"
load "../../../../helpers/health_mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/docker/health-check.sh"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	_install_health_mocks
	export REGISTRY=registry.example:5000 IMAGE_NAME=org/api PLATFORM=linux/arm64
	export HEALTH_CHECK_CMD=true HEALTH_CHECK_PORT=8080
	export DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	DIGEST="sha256:$(printf '%064d' 1)"
	CALLS="$BATS_TEST_TMPDIR/mock_calls_docker"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

@test "health-check: pulls and starts the recorded immutable image" {
	printf '%s@%s\n' "$REGISTRY/$IMAGE_NAME" "$DIGEST" >"$DIGEST_FILE"
	run bash "$SCRIPT"
	assert_success
	run cat "$CALLS"
	assert_line "pull --platform $PLATFORM $REGISTRY/$IMAGE_NAME@$DIGEST"
	assert_line "run -d -p 127.0.0.1:8080:8080 --platform $PLATFORM $REGISTRY/$IMAGE_NAME@$DIGEST"
}

@test "health-check: names both images and never pulls a swapped record" {
	local other
	for other in "$REGISTRY/org/web" "registry.example:5001/$IMAGE_NAME"; do
		printf '%s@%s\n' "$other" "$DIGEST" >"$DIGEST_FILE"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "expected $REGISTRY/$IMAGE_NAME"
		assert_output --partial "recorded $other"
		[[ ! -s "$CALLS" ]]
	done
}

@test "health-check: malformed records cannot inject runner commands or trigger a pull" {
	local record
	for record in "" "$DIGEST" "$REGISTRY/$IMAGE_NAME@sha256:123" \
		"$REGISTRY/$IMAGE_NAME@$DIGEST"$'\n::error::extra' \
		$'bad\r##[error]%0A\033'"@$DIGEST"; do
		printf '%s\n' "$record" >"$DIGEST_FILE"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "$REGISTRY/$IMAGE_NAME"
		refute_output --partial "::error::extra"
		refute_output --partial "##[error]"
		refute_output --partial "%0A"
		[[ ! -s "$CALLS" ]]
	done
}
