#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Validate lintro-summary.sh at the summary, output and annotation boundaries.

load "../../../helpers/common"
load "../../../helpers/mocks"

setup() {
	setup_temp_dir
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/outputs"
	IMAGE="ghcr.io/lgtm-hq/py-lintro@sha256:$(printf '%064d' 1)"
	source "$LIB_DIR/lintro-summary.sh"
}

teardown() {
	teardown_temp_dir
}

@test "lintro-summary: only older overrides emit a numeric version notice" {
	run lintro_summary_pypi 1.9.9 "caller override" 1.10.0
	assert_success
	assert_line "::notice::Lintro caller override 1.9.9 is older than workflow default 1.10.0"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.9.9 · caller override (workflow default 1.10.0)"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.9.9\nlintro-source=caller override'
	local version
	for version in 1.10.0 1.10.1 2.0.0; do
		run lintro_summary_pypi "$version" "caller override" 1.10.0
		assert_success
		refute_output --partial "::notice::"
	done
}

@test "lintro-summary: invalid sources cannot reach either file or annotations" {
	local source=$'caller override\n::error::injected'
	run lintro_summary_pypi 1.2.3 "$source" 1.2.4
	assert_success
	refute_output --partial injected
	run lintro_summary_image "$IMAGE" "$source"
	assert_success
	refute_output --partial injected
	[[ ! -s "$GITHUB_STEP_SUMMARY" && ! -s "$GITHUB_OUTPUT" ]]
}

@test "lintro-summary: unsafe workflow default cannot reach a notice or Markdown" {
	run lintro_summary_pypi 1.2.3 "caller override" $'1.2.4\r::notice::injected'
	assert_success
	refute_output --partial injected
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · caller override"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=caller override'
}

@test "lintro-summary: accepts a release OCI label without starting a container" {
	mock_command_record docker v1.2.3
	run lintro_summary_image "$IMAGE" "workflow default"
	assert_success
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · workflow default · $IMAGE"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=workflow default'
	run cat "$BATS_TEST_TMPDIR/mock_calls_docker"
	assert_output --partial org.opencontainers.image.version
	refute_output --partial "run --rm"
}

@test "lintro-summary: falls back from a commit label to the pinned image CLI" {
	mock_command_multi docker '
		"image inspect "*) echo sha-1234567 ;;
		"run --rm --init --name lintro-version-"*" --pull=never --network none $LINTRO_IMAGE lintro --version") echo "python -m lintro, version 1.2.3" ;;
		*) exit 1 ;;
	'
	export LINTRO_IMAGE="$IMAGE"
	run lintro_summary_image "$IMAGE" "caller override"
	assert_success
	refute_output --partial "::warning::"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · caller override · $IMAGE"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=caller override'
}

@test "lintro-summary: inspection failure or hostile output reports unknown with the validated digest" {
	local code
	for code in 0 124; do
		mock_command docker $'1.2.3\n::error::injected' "$code"
		: >"$GITHUB_STEP_SUMMARY"
		: >"$GITHUB_OUTPUT"
		run lintro_summary_image "$IMAGE" "caller override"
		assert_success
		assert_output --partial "::warning::"
		refute_output --partial injected
		assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro unknown · caller override · $IMAGE"
		assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=unknown\nlintro-source=caller override'
	done
}

@test "lintro-summary: never probes or prints noncanonical image names or malformed digests" {
	mock_command_record docker 1.2.3
	local image
	for image in "${IMAGE/ghcr.io/injected@ghcr.io}" "${IMAGE/py-lintro/injected}" \
		"$IMAGE?injected" "${IMAGE%?}" "${IMAGE%?}A" "$IMAGE"$'\n::error::injected'; do
		: >"$GITHUB_STEP_SUMMARY"
		: >"$GITHUB_OUTPUT"
		run lintro_summary_image "$image" "caller override"
		assert_success
		refute_output --partial injected
		assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro unknown · caller override · unknown"
		assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=unknown\nlintro-source=caller override'
	done
	[[ ! -s "$BATS_TEST_TMPDIR/mock_calls_docker" ]]
}

@test "lintro-summary: a failed append leaves outputs intact and does not change success" {
	GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR" run lintro_summary_pypi 1.2.3 "workflow default" 1.2.3
	assert_success
	assert_output --partial "::warning::"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=workflow default'
}

@test "lintro-summary: timeouts remove only the named probe and cleanup failure is advisory" {
	local code name previous="" calls="$BATS_TEST_TMPDIR/mock_calls_docker"
	for code in 124 137; do
		mock_command_record docker "untrusted diagnostic" "$code"
		run lintro_summary_image "$IMAGE" "workflow default"
		assert_success
		assert_output --partial "::warning::"
		refute_output --partial "untrusted diagnostic"
		name="$(awk '/^run / {print $5}' "$calls")"
		[[ "$name" =~ ^lintro-version-[a-f0-9]{32}$ && "$name" != "$previous" ]]
		previous="$name"
		assert_file_contains_literal "$calls" "run --rm --init --name $name --pull=never --network none $IMAGE lintro --version"
		assert_equal "$(grep '^rm ' "$calls")" "rm -f $name"
		assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-version=unknown"
	done
	mock_command_record docker "" 125
	run lintro_summary_image "$IMAGE" "caller override"
	assert_success
	run grep '^rm ' "$calls"
	assert_failure
}

@test "lintro-summary: a blank image is rejected before pulling or claiming a source" {
	mock_command_record docker ""
	run lintro_pull_image $' \t\r\n ' "$IMAGE"
	assert_failure
	assert_output --partial "lintro-image must not be blank"
	refute_output --partial "command not found"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro not run (blank image rejected)"
	[[ ! -s "$BATS_TEST_TMPDIR/mock_calls_docker" && ! -s "$GITHUB_OUTPUT" ]]
}

@test "lintro-summary: only a different effective image is a caller override" {
	mock_command_record docker 1.2.3
	run lintro_pull_image "$IMAGE" "$IMAGE"
	assert_success
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · workflow default · $IMAGE"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=workflow default'
	: >"$GITHUB_STEP_SUMMARY"
	: >"$GITHUB_OUTPUT"
	run lintro_pull_image "${IMAGE%?}2" "$IMAGE"
	assert_success
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro 1.2.3 · caller override · ${IMAGE%?}2"
	assert_equal "$(cat "$GITHUB_OUTPUT")" $'lintro-version=1.2.3\nlintro-source=caller override'
}

@test "lintro-summary: a busy registry gets three tries, and the default image shows the reason" {
	local tries="$BATS_TEST_TMPDIR/tries" waits="$BATS_TEST_TMPDIR/waits"
	sleep() { echo "$1" >>"$waits"; }
	docker() {
		[[ "$1" == pull ]] || return 1
		echo x >>"$tries"
		(($(grep -c x "$tries") > SUCCEED_AFTER)) && return 0
		printf 'Error response:\nGet "https://registry.invalid/v2/?token=FAKE_VALUE": timeout\n' >&2
		return 1
	}
	SUCCEED_AFTER=2
	run lintro_pull_image "$IMAGE" "$IMAGE"
	assert_success
	refute_output --partial "Failed to pull"
	assert_equal "$(cat "$waits")" $'5\n15'

	: >"$tries"
	SUCCEED_AFTER=9
	run lintro_pull_image "$IMAGE" "$IMAGE"
	assert_failure
	assert_equal "$(grep -c x "$tries")" 3
	assert_output --partial '(exit 1): Error response: Get "https://registry.invalid/…": timeout'
	run lintro_pull_image "${IMAGE%?}2" "$IMAGE"
	assert_failure
	refute_output --partial "registry.invalid"
}
