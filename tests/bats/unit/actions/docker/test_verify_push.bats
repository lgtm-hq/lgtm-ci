#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/docker/verify-push.sh

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/docker/verify-push.sh"
VALID_DIGEST="sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export SCRIPT
	export REGISTRY="ghcr.io"
	export IMAGE_NAME="org/repo"
	export PUSH_DIGEST="$VALID_DIGEST"
	export DIGEST_RETRY_DELAY=0
	unset BUILT_TAGS || true
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

_mock_imagetools_inspect() {
	export INSPECT_RESULT="$1" FAIL_COUNT="${2:-0}"
	export CALLS="${BATS_TEST_TMPDIR}/mock_calls_docker"
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	: >"$CALLS"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$CALLS"
[[ "$*" == "buildx imagetools inspect $4 --format {{.Manifest.Digest}}" ]] || exit 2
if (( $(wc -l <"$CALLS") <= FAIL_COUNT )); then
	printf '%s\n' "${REGISTRY_ERROR:-registry unavailable}" >&2
	printf '%s\n' "$PUSH_DIGEST"
	exit 1
fi
printf '%s\n' "$INSPECT_RESULT"
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "verify-push.sh: extracts digest from first built tag" {
	export BUILT_TAGS=$'ghcr.io/org/repo:sha-abc\nghcr.io/org/repo:main'
	_mock_imagetools_inspect "$VALID_DIGEST"

	run bash "$SCRIPT"
	assert_success
	assert_github_output "digest" "$VALID_DIGEST"
	assert_output --partial "Extracted digest"
	assert_equal "$(wc -l <"$CALLS" | tr -d ' ')" 1
	run grep -F "imagetools inspect ghcr.io/org/repo:sha-abc" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
}

@test "verify-push.sh: falls back to image:latest when BUILT_TAGS empty" {
	export BUILT_TAGS=""
	_mock_imagetools_inspect "$VALID_DIGEST"

	run bash "$SCRIPT"
	assert_success
	assert_github_output "digest" "$VALID_DIGEST"
	run grep -F "imagetools inspect ghcr.io/org/repo:latest" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_success
}

@test "verify-push.sh: fails after three failed inspections without writing a digest" {
	export BUILT_TAGS="ghcr.io/org/repo:missing"
	_mock_imagetools_inspect "" 3

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "$BUILT_TAGS"
	assert_output --partial "registry unavailable"
	assert_output --partial "$VALID_DIGEST"
	assert_output --partial "signature"
	assert_output --partial "attestation"
	assert_output --partial "tier 3"
	assert_output --partial "new patch version"
	[[ ! -s "$GITHUB_OUTPUT" ]]
	run grep -c "imagetools inspect $BUILT_TAGS" "${BATS_TEST_TMPDIR}/mock_calls_docker"
	assert_output "3"
}

@test "verify-push.sh: transient failure then match signs the original digest" {
	export REGISTRY="registry.example:5000"
	export BUILT_TAGS="$REGISTRY/$IMAGE_NAME:v1"
	_mock_imagetools_inspect "$VALID_DIGEST" 1
	mock_command_record cosign

	run env STEP=verify-push bash "$PROJECT_ROOT/scripts/ci/actions/build-docker.sh"
	assert_success
	assert_github_output digest "$VALID_DIGEST"
	run grep -c "imagetools inspect $BUILT_TAGS" "$CALLS"
	assert_output "2"
	run env DIGEST="$(get_github_output digest)" bash "${SCRIPT%/*}/sign-image.sh"
	assert_success
	run cat "$BATS_TEST_TMPDIR/mock_calls_cosign"
	assert_output "sign --yes $REGISTRY/$IMAGE_NAME@$VALID_DIGEST"
}

@test "verify-push.sh: escapes registry messages and withholds credentials" {
	export REGISTRY_ERROR=$'busy 90%\r\n::error::injected\nAuthorization: Bearer private-token\nhttps://user:pass@example.org/v2/?sig=hidden\npassword=secret'
	_mock_imagetools_inspect "" 3

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "busy 90%25%0A: :error::injected"
	refute_output --partial $'\n::error::injected'
	refute_output --partial "private-token"
	refute_output --partial "user:pass"
	refute_output --partial "hidden"
	refute_output --partial "secret"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "verify-push.sh: rejects empty, short, non-hex and multiline registry replies" {
	for result in "" sha256:abc "${VALID_DIGEST%?}g" "$VALID_DIGEST"$'\ndigest=bad'; do
		_mock_imagetools_inspect "$result"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "invalid digest"
		[[ ! -s "$GITHUB_OUTPUT" ]]
	done
}

@test "verify-push.sh: a stale registry answer is asked again" {
	mkdir -p "$BATS_TEST_TMPDIR/bin"
	export CALLS="$BATS_TEST_TMPDIR/calls"
	: >"$CALLS"
	cat >"$BATS_TEST_TMPDIR/bin/docker" <<'EOF'
#!/usr/bin/env bash
echo call >>"$CALLS"
if (($(wc -l <"$CALLS") == 1)); then echo "${PUSH_DIGEST%?}a"; else echo "$PUSH_DIGEST"; fi
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
	run bash "$SCRIPT"
	assert_success
	assert_github_output digest "$VALID_DIGEST"
}

@test "verify-push.sh: a moved tag is never signed and the original is named for recovery" {
	export BUILT_TAGS=$'docker.io/org/repo:v1\ndocker.io/org/repo:main'
	_mock_imagetools_inspect "${VALID_DIGEST%?}a"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "docker.io/org/repo:v1"
	assert_output --partial "docker.io/org/repo@$VALID_DIGEST"
	assert_output --partial "points to another image"
	assert_output --partial "tier 3"
	[[ ! -s "$GITHUB_OUTPUT" ]]
	run sort -u "$CALLS"
	assert_output "buildx imagetools inspect docker.io/org/repo:v1 --format {{.Manifest.Digest}}"
}

@test "verify-push.sh: cannot substitute a registry digest for missing or invalid push evidence" {
	_mock_imagetools_inspect "$VALID_DIGEST"
	unset PUSH_DIGEST
	run bash "$SCRIPT"
	assert_failure
	export PUSH_DIGEST="sha256:123"
	run bash "$SCRIPT"
	assert_failure
	[[ ! -s "$CALLS" && ! -s "$GITHUB_OUTPUT" ]]
}

@test "verify-push.sh: reports registry status without the authentication URL" {
	export REGISTRY_ERROR="failed to fetch anonymous token: unexpected status from GET request to https://registry.example/token?sig=hidden: 401 Unauthorized"
	_mock_imagetools_inspect "" 3
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "401 Unauthorized"
	refute_output --partial "hidden"
}

@test "verify-push.sh: two default waits and no fallback when the first tag is delayed" {
	unset DIGEST_RETRY_DELAY
	export BUILT_TAGS=$'\n  registry.example:5000/org/repo:v1  \nregistry.example:5000/org/repo:other'
	_mock_imagetools_inspect "$VALID_DIGEST" 2
	mock_command_record sleep
	run bash "$SCRIPT"
	assert_success
	assert_github_output digest "$VALID_DIGEST"
	run grep -c "imagetools inspect registry.example:5000/org/repo:v1 " "$CALLS"
	assert_output "3"
	run cat "$BATS_TEST_TMPDIR/mock_calls_sleep"
	assert_output $'3\n3'
}

@test "registry_diagnostic: keeps the cause and hides only the secret values" {
	# shellcheck source=../../../../../scripts/ci/actions/docker/push-lib.sh
	source "${SCRIPT%/*}/push-lib.sh"
	local hex=0123456789abcdef0123456789abcdef01234567
	# Made up at run time, so that no scanner reads them as real secrets.
	local pass="hun""ter2" key
	key="$(printf 'A1b2%.0s' {1..10})"
	cat >"$BATS_TEST_TMPDIR/err" <<EOF
denied: permission_denied: The token provided does not match expected scopes.
manifest unknown: ghcr.io/org/app:sha-$hex
unexpected digest $VALID_DIGEST
Get "https://user:${pass}@registry.example/v2/app?sig=abcdef&x=1": 401 Unauthorized
failed to fetch anonymous token: unexpected status: 403 Forbidden
Authorization: Bearer abc.def.ghi
{"access_token":"s3cr3t-value"}
password=${pass} retry later
bad credential ${key} given
::error::injected
EOF
	run registry_diagnostic "$BATS_TEST_TMPDIR/err"
	assert_success
	assert_line "denied: permission_denied: The token provided does not match expected scopes."
	assert_line "manifest unknown: ghcr.io/org/app:sha-$hex"
	assert_line "unexpected digest $VALID_DIGEST"
	assert_line --partial "401 Unauthorized"
	assert_line "failed to fetch anonymous token: unexpected status: 403 Forbidden"
	assert_line "password=[redacted] retry later"
	refute_line "::error::injected"
	local hidden
	for hidden in "$pass" abcdef\&x abc.def.ghi s3cr3t "$key"; do
		refute_output --partial "$hidden"
	done
}
