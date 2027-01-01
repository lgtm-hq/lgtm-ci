#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: The name of an image that comes from the repository's name (#2223).

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"
load "../../../../helpers/health_mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/build-docker.sh"
DIGEST="sha256:$(printf '%064d' 1)"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	_install_health_mocks
	export GITHUB_REPOSITORY=Some-Org/App REGISTRY=ghcr.io
	CALLS="$BATS_TEST_TMPDIR/mock_calls_docker"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

@test "image-name: every name is turned into lower case, and the log says so" {
	local given name
	while IFS='|' read -r given name; do
		: >"$GITHUB_OUTPUT"
		STEP=image-name IMAGE_NAME="$given" run bash "$SCRIPT"
		assert_success
		assert_github_output name "$name"
		assert_output --partial "Names of images are in lower case, so ${given:-Some-Org/App} is $name"
		refute_output --partial "::"
	done <<'EOF'
|some-org/app
Some-Org/App|some-org/app
Other/App|other/app
mine/APP_2.x-y|mine/app_2.x-y
EOF
}

@test "image-name: a name in lower case stays as it is, without a word" {
	STEP=image-name IMAGE_NAME=other/app_2.x-y run bash "$SCRIPT"
	assert_success
	assert_output ""
	assert_github_output name other/app_2.x-y
}

# Once with the name of the repository, and once with a name that the caller wrote.
each_step_uses() {
	local lower="$2"
	export IMAGE_NAME="$1" DIGEST PLATFORM=linux/amd64 SMOKE_TEST=--version
	export DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	STEP=record-digest run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$DIGEST_FILE")" "ghcr.io/$lower@$DIGEST"
	STEP=smoke-test run bash "$SCRIPT"
	assert_success
	STEP=health-check HEALTH_CHECK_CMD=true HEALTH_CHECK_PORT=8080 run bash "$SCRIPT"
	assert_success
	PLATFORMS=linux/amd64 STEP=build run bash "$SCRIPT"
	assert_success
	mock_command_record cosign
	STEP=sign-image run bash "$SCRIPT"
	assert_success
	run cat "$CALLS" "$BATS_TEST_TMPDIR/mock_calls_cosign"
	assert_output --partial "pull --platform linux/amd64 ghcr.io/$lower@$DIGEST"
	assert_output --partial "--tag ghcr.io/$lower:"
	assert_output --partial "sign --yes ghcr.io/$lower@$DIGEST"
	# The address of the repository keeps its capitals.
	assert_output --partial "image.source=https://github.com/Some-Org/App"
	refute_output --partial "ghcr.io/$1"
}

@test "image-name: each step uses the repository's name in lower case" {
	each_step_uses Some-Org/App some-org/app
}

@test "image-name: each step uses the caller's name in lower case" {
	each_step_uses Mine/Tool mine/tool
}

@test "image-name: the summary names the image once, and in lower case" {
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary.md"
	local registry
	for registry in ghcr.io registry.example:5000; do
		: >"$GITHUB_STEP_SUMMARY"
		STEP=summary REGISTRY="$registry" IMAGE_NAME=Some-Org/App TAGS="$registry/some-org/app:StableRC" \
			PLATFORMS=linux/amd64 PUSH=true run bash "$SCRIPT"
		assert_success
		run cat "$GITHUB_STEP_SUMMARY"
		assert_output --partial "$registry/some-org/app"
		refute_output --partial "$registry/$registry"
		refute_output --partial "Some-Org"
		# A tag keeps its capitals.
		assert_output --partial "StableRC"
	done
	run grep -A9 'STEP: summary' "$PROJECT_ROOT/.github/actions/build-docker/action.yml"
	assert_output --partial 'REGISTRY: ${{ inputs.registry }}'
	assert_output --partial 'IMAGE_NAME: ${{ inputs.image-name }}'
}

@test "image-name: a variable of the caller's job does not reach a step that sets no name" {
	STEP=setup IMAGE_NAME=MyApp run bash "$SCRIPT"
	assert_success
	STEP=parse-tags IMAGE_NAME=MyApp INPUT_TAGS=v1 run bash "$SCRIPT"
	assert_success
}
