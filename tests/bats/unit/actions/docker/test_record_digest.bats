#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/docker/record-digest.sh

load "../../../../helpers/common"
load "../../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/docker/record-digest.sh"
VALID_DIGEST="sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

setup() {
	setup_temp_dir
	setup_github_env
	export REGISTRY=registry.example:5000 IMAGE_NAME=org/app
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

@test "record-digest.sh: fails without DIGEST" {
	run env -u DIGEST DIGEST_FILE="${BATS_TEST_TMPDIR}/d.txt" bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIGEST is required"
}

@test "record-digest.sh: fails without DIGEST_FILE" {
	run env -u DIGEST_FILE DIGEST="$VALID_DIGEST" bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIGEST_FILE is required"
}

@test "record-digest.sh: rejects invalid digest format" {
	run env \
		DIGEST="not-a-digest" \
		DIGEST_FILE="${BATS_TEST_TMPDIR}/nested/d.txt" \
		bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIGEST is not a valid sha256 digest"
}

@test "record-digest.sh: writes digest and creates parent dirs" {
	local out="${BATS_TEST_TMPDIR}/nested/out/digest.txt"
	run env DIGEST="$VALID_DIGEST" DIGEST_FILE="$out" bash "$SCRIPT"
	assert_success
	assert_output --partial "Recorded digest to ${out}"
	[[ -f "$out" ]]
	run cat "$out"
	assert_output "$REGISTRY/$IMAGE_NAME@$VALID_DIGEST"
}

@test "record-digest.sh: requires both parts of the image identity" {
	export DIGEST="$VALID_DIGEST" DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	run env -u REGISTRY bash "$SCRIPT"
	assert_failure
	assert_output --partial "REGISTRY is required"
	run env -u IMAGE_NAME bash "$SCRIPT"
	assert_failure
	assert_output --partial "IMAGE_NAME is required"
	[[ ! -e "$DIGEST_FILE" ]]
}

@test "record-digest.sh: rejects injected lines and digest separators" {
	export DIGEST="$VALID_DIGEST" DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	local name
	for name in $'org/app\nother' 'org/app@other'; do
		run env IMAGE_NAME="$name" bash "$SCRIPT"
		assert_failure
		[[ ! -e "$DIGEST_FILE" ]]
	done
}

@test "record-digest.sh: the registry is part of the artifact ID" {
	export DIGEST="$VALID_DIGEST" DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	run bash "$SCRIPT"
	assert_success
	local id
	id=$(get_github_output image-id)
	[[ "$id" =~ ^[0-9a-f]{64}$ ]]
	: >"$GITHUB_OUTPUT"
	run env REGISTRY=registry.example:5001 bash "$SCRIPT"
	assert_success
	[[ "$(get_github_output image-id)" != "$id" ]]
}
