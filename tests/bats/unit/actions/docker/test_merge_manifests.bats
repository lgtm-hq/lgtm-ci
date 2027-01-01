#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/docker/merge-manifests.sh

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"
load "../../../../helpers/fake_registry"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/docker/merge-manifests.sh"
IMAGE=ghcr.io/org/repo
AMD="sha256:$(printf '%064d' 1)"
ARM="sha256:$(printf '%064d' 2)"
OLD="sha256:$(printf '%064d' 3)"
NEWER="sha256:$(printf '%064d' 4)"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	install_fake_registry
	mock_command_record sleep
	require_bash4
	export SCRIPT REGISTRY=ghcr.io IMAGE_NAME=org/repo NEWER VERSION_TAG=1.0.0
	export MATRIX='[{"platform":"linux/amd64","slug":"linux-amd64"},{"platform":"linux/arm64","slug":"linux-arm64"}]'
	export TARGET_TAGS=$'ghcr.io/org/repo:sha-abc1234\nghcr.io/org/repo:1.0.0\nghcr.io/org/repo:main'
	export IMAGE_ID=abc DIGEST_DIR="$BATS_TEST_TMPDIR/digests"
	lay_out "$DIGEST_DIR" "staging-digest-abc-linux-amd64=$IMAGE@$AMD" "staging-digest-abc-linux-arm64=$IMAGE@$ARM"
	# 1.0.0 is a new tag, and main shows the image of the release before.
	set_tag "$IMAGE:main" "$OLD"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

setup_file() {
	if ! command -v jq >/dev/null 2>&1; then
		skip "jq not available — required by merge-manifests.sh"
	fi
}

# Every tag shows the joined image, and the output names exactly that one.
assert_joined() {
	local joined
	joined=$(get_github_output digest)
	assert_regex "$joined" '^sha256:[0-9a-f]{64}$'
	assert_equal "$(get_tag "$IMAGE:1.0.0") $(get_tag "$IMAGE:main")" "$joined $joined"
}

@test "merge-manifests.sh: joins the checked images by their digests and names the result" {
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Multi-arch manifest created"
	assert_joined
	run grep -e '--metadata-file' "$CALLS"
	assert_output --partial " --tag $IMAGE:sha-abc1234 --tag $IMAGE:1.0.0 --tag $IMAGE:main $IMAGE@$AMD $IMAGE@$ARM"
	# No tag was read: the digests come from the artifacts.
	run grep -c 'inspect' "$CALLS"
	assert_output 0
}

@test "merge-manifests.sh: one platform alone is joined from the one record in the folder" {
	# As classify makes it for one platform with a runner of its own.
	PLATFORMS=linux/arm64 PUSH=true RUNNER_MAP='{"linux/arm64":"ubuntu-24.04-arm"}' \
		run "$MODERN_BASH" "${SCRIPT%/*}/classify.sh"
	assert_success
	assert_github_output use-split true
	MATRIX=$(get_github_output matrix)
	assert_equal "$(jq length <<<"$MATRIX")" 1
	: >"$GITHUB_OUTPUT"
	lay_out "$DIGEST_DIR" "staging-digest-abc-linux-arm64=$IMAGE@$ARM"
	[[ -f "$DIGEST_DIR/digest.txt" ]]
	run bash "$SCRIPT"
	assert_success
	assert_joined
	run grep -e '--metadata-file' "$CALLS"
	assert_output --partial " --tag $IMAGE:main $IMAGE@$ARM"
	refute_output --partial "$AMD"
}

@test "merge-manifests.sh: one record is never enough for two platforms" {
	lay_out "$DIGEST_DIR" "staging-digest-abc-linux-amd64=$IMAGE@$AMD"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIGEST_FILE missing or empty"
	[[ ! -s "$CALLS" ]]
}

@test "merge-manifests.sh: what could not be read is read again, which writes nothing" {
	# First in the plan, then once more when Docker starts to join.
	export WRONG=2 WRITES="unread unread" SAYS="ERROR: $IMAGE@$AMD: not found"
	run bash "$SCRIPT"
	assert_success
	assert_joined
	assert_equal "$(writes)" 3
}

@test "merge-manifests.sh: a write that was done in spite of the error counts" {
	local says
	for says in "ERROR: unexpected status from PUT request to https://r.example/x: 502 Bad Gateway" \
		"ERROR: $IMAGE:1.0.0: not found" 'ERROR: Put "https://r.example/x": EOF'; do
		: >"$CALLS"
		: >"$GITHUB_OUTPUT"
		SAYS="$says" WRITES=done run bash "$SCRIPT"
		assert_success
		refute_output --partial "::error::"
		assert_joined
		assert_equal "$(writes)" 1
	done
}

@test "merge-manifests.sh: an error that names a write is never followed by another one" {
	# As if Docker's lines of progress were lost.
	sed -i.bak '/pushing/d' "$BATS_TEST_TMPDIR/bin/docker"
	local says how
	while IFS= read -r says; do
		for how in "done" lost; do
			rm -f "$REG"/*
			: >"$CALLS"
			: >"$GITHUB_OUTPUT"
			SAYS="$says" WRITES="$how" run bash "$SCRIPT"
			if [[ "$how" == "done" ]]; then assert_success; else assert_failure; fi
			assert_equal "$says: $(writes)" "$says: 1"
		done
	done <<'EOF'
ERROR: unexpected status from PUT request to https://r.example/v2/a/manifests/x: 502 Bad Gateway
ERROR: failed commit on ref "x": unexpected status from POST request to https://r.example/x: 503
ERROR: Put "https://r.example/v2/a/manifests/x": EOF
ERROR: failed to push ghcr.io/org/repo:1.0.0: not found
ERROR: publishing: 500 Internal Server Error
EOF
	# The name of an image is no such word.
	export IMAGE_NAME=org/push-put TARGET_TAGS=ghcr.io/org/push-put:1.0.0
	lay_out "$DIGEST_DIR" "staging-digest-abc-linux-amd64=ghcr.io/org/push-put@$AMD" \
		"staging-digest-abc-linux-arm64=ghcr.io/org/push-put@$ARM"
	: >"$CALLS"
	WRITES=unread run bash "$SCRIPT"
	assert_success
	assert_equal "$(writes)" 2
}

@test "merge-manifests.sh: the version's own tag is enough, whatever became of the others" {
	export WRITES=done AFTER_WRITE='echo "$NEWER" >"$REG/ghcr.io_org_repo_main"; rm -f "$REG/ghcr.io_org_repo_sha-abc1234"'
	run bash "$SCRIPT"
	assert_success
	assert_equal "$(get_github_output digest)" "$(get_tag "$IMAGE:1.0.0")"
	assert_equal "$(get_tag "$IMAGE:main")" "$NEWER"
	assert_equal "$(writes)" 1
}

@test "merge-manifests.sh: a write that is not confirmed fails and is never repeated" {
	local how
	for how in lost partly; do
		rm -f "$REG"/*
		set_tag "$IMAGE:main" "$OLD"
		# The tag of this version is there from an earlier attempt, with another image.
		if [[ "$how" == lost ]]; then set_tag "$IMAGE:1.0.0" "$OLD"; fi
		: >"$CALLS"
		: >"$GITHUB_OUTPUT"
		WRITES="$how" run bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error::The registry did not confirm the joined image: $IMAGE:1.0.0 does not show $IMAGE@sha256:"
		assert_output --partial "Start this job again within a day of the build."
		assert_equal "$(writes)" 1
		assert_equal "$(get_tag "$IMAGE:main")" "$OLD"
		[[ ! -s "$GITHUB_OUTPUT" ]]
	done
}

@test "merge-manifests.sh: a build without a version looks at the tag of its commit" {
	export VERSION_TAG="" TARGET_TAGS=$'ghcr.io/org/repo:main\nghcr.io/org/repo:sha-abc1234'
	WRITES=done AFTER_WRITE='echo "$NEWER" >"$REG/ghcr.io_org_repo_main"' run bash "$SCRIPT"
	assert_success
	assert_equal "$(get_github_output digest)" "$(get_tag "$IMAGE:sha-abc1234")"
}

@test "merge-manifests.sh: a refused write fails at once" {
	export WRITES=lost SAYS="denied: requested access to the resource is denied"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error::Could not join the images (exit 1). The registry denied access to this image."
	assert_equal "$(writes)" 1
	[[ ! -s "$GITHUB_OUTPUT" && ! -s "$BATS_TEST_TMPDIR/mock_calls_sleep" ]]
}

@test "merge-manifests.sh: Docker's receipt counts when it differs from the plan" {
	PLAN="the same in another order" run bash "$SCRIPT"
	assert_success
	assert_joined
	# A receipt without a digest is no receipt.
	: >"$GITHUB_OUTPUT"
	RECEIPT=null run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Docker did not report a valid digest"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "merge-manifests.sh: only the line feed of the printer is taken off" {
	# An image may end with a line feed of its own.
	export PLAN=$'{"an": "index"}\n' WRITES=done
	expected="sha256:$(printf '{"an": "index"}\n' | { sha256sum 2>/dev/null || shasum -a 256; } | cut -d' ' -f1)"
	export AFTER_WRITE="echo $expected >\"\$REG/ghcr.io_org_repo_1.0.0\""
	run bash "$SCRIPT"
	assert_success
	assert_github_output digest "$expected"
}

@test "merge-manifests.sh: an artifact that is missing or names another image joins nothing" {
	echo "ghcr.io/org/other@$ARM" >"$DIGEST_DIR/staging-digest-abc-linux-arm64/digest.txt"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Staging image mismatch"
	rm "$DIGEST_DIR/staging-digest-abc-linux-arm64/digest.txt"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "DIGEST_FILE missing or empty"
	[[ ! -s "$CALLS" ]]
}

@test "merge-manifests.sh: fails when TARGET_TAGS is whitespace only" {
	export TARGET_TAGS=$'  \n\t'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "No valid tags found in TARGET_TAGS"
}

@test "merge-manifests.sh: fails when MATRIX is unset or names no platform" {
	export MATRIX='[]'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "MATRIX names no platform"
	unset MATRIX || true
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "MATRIX is required"
}
