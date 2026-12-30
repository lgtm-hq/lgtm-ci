#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/docker/push.sh

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/docker/push.sh"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export SCRIPT
	export PUSH_RESULT="sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
	export REGISTRY="ghcr.io"
	export IMAGE_NAME="org/repo"
	unset TAGS || true
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

_mock_push() {
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$BATS_TEST_TMPDIR/mock_calls_docker"
printf '100733866dd2: Layer already exists\n'
if [[ "$2" == *:denied ]]; then echo denied >&2; exit 7; fi
digest="$PUSH_RESULT"
if [[ "$2" == *:second ]]; then digest="${digest%?}a"; fi
printf '%s: digest: %s size: 498\n' "${2##*:}" "$digest"
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "push.sh: pushes newline-separated tags" {
	export TAGS=$'ghcr.io/org/repo:main\nghcr.io/org/repo:sha-abc'
	_mock_push

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Push completed"
	assert_github_output push-digest "$PUSH_RESULT"
	run grep -Fx "push ghcr.io/org/repo:main" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
	run grep -Fx "push ghcr.io/org/repo:sha-abc" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
}

@test "push.sh: pushes comma-separated tags and skips blanks" {
	export TAGS="ghcr.io/org/repo:a, ,ghcr.io/org/repo:b"
	_mock_push

	run bash "$SCRIPT"
	assert_success
	run grep -Fx "push ghcr.io/org/repo:a" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
	run grep -Fx "push ghcr.io/org/repo:b" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
	# Only two push lines
	run bash -c "grep -c '^push ' '${BATS_TEST_TMPDIR}/mock_calls_docker'"
	assert_output "2"
}

@test "push.sh: succeeds with empty TAGS (no pushes)" {
	export TAGS=""
	mock_command_record "docker"

	run bash "$SCRIPT"
	assert_success
	run grep -F "push " "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_failure
}

@test "push.sh: retains the manifest receipt for a single unchanged private tag" {
	export TAGS="registry.example:5000/nested/team/image:release.1"
	_mock_push
	run bash "$SCRIPT"
	assert_success
	assert_github_output push-digest "$PUSH_RESULT"
}

@test "push.sh: rejects missing, wrong-tag, ambiguous or malformed receipts" {
	export TAGS="docker.io/org/repo:v1"
	local receipt="v1: digest: $PUSH_RESULT size: 498"
	for result in "" "other: digest: $PUSH_RESULT size: 498" "$receipt"$'\n'"$receipt" "v1: digest: sha256:abcd size: 498"; do
		mock_command_record docker "$result"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "$TAGS"
		assert_output --partial "tier 3"
		[[ ! -s "$GITHUB_OUTPUT" ]]
	done
}

@test "push.sh: rejects different digests across tags" {
	export TAGS="docker.io/org/repo:first,docker.io/org/repo:second"
	_mock_push
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "docker.io/org/repo:second"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "push.sh: ignores receipts from failed pushes and protects registry errors" {
	export TAGS="docker.io/org/repo:v1"
	mock_command_record docker "v1: digest: $PUSH_RESULT size: 498"$'\n::error::fake\ntoken=leaked' 7
	run bash "$SCRIPT"
	assert_failure
	assert_equal "$status" 7
	refute_output --partial $'\n::error::fake'
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "push.sh: shows progress but withholds secrets from registry errors" {
	export TAGS="docker.io/org/repo:v1"
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
echo "100733866dd2: Preparing"
printf 'denied: requested access\n::error::fake\ntoken=leaked\n' >&2
exit 1
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "100733866dd2: Preparing"
	assert_output --partial "denied: requested access"
	assert_output --partial "The registry denied access to this image."
	refute_output --partial $'\n::error::fake'
	refute_output --partial "leaked"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "push.sh: an untagged reference is pushed as latest, also with a registry port" {
	export TAGS="localhost:5000/org/repo"
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
echo "Using default tag: latest"
echo "latest: digest: $PUSH_RESULT size: 498"
echo "Note: only the available single-platform image was pushed" >&2
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
	run bash "$SCRIPT"
	assert_success
	assert_github_output push-digest "$PUSH_RESULT"
	assert_output --partial "only the available single-platform image was pushed"
}


@test "push.sh: a later denial names the published tag and original digest" {
	export TAGS="registry.example/a:1.0.0,other.example/b/a:1.0.0,registry.example/a:denied"
	_mock_push
	run bash "$SCRIPT"
	assert_failure
	assert_equal "$status" 7
	assert_output --partial "Published other.example/b/a:1.0.0"
	assert_output --partial "other.example/b/a@$PUSH_RESULT"
	assert_output --partial "Published registry.example/a:1.0.0"
	assert_output --partial "registry.example/a@$PUSH_RESULT"
	assert_output --partial "Docker push failed for registry.example/a:denied (exit 7)"
	assert_output --partial "tier 3"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}
