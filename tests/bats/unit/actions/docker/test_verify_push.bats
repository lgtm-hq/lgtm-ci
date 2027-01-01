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
	mock_command_record sleep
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
if [[ "$4" == *:moved ]]; then INSPECT_RESULT="${INSPECT_RESULT%?}a"; fi
printf '%s\n' "$INSPECT_RESULT"
EOF
	chmod +x "$BATS_TEST_TMPDIR/bin/docker"
	export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

@test "verify-push.sh: verifies each distinct tag before returning one digest" {
	export BUILT_TAGS=$'ghcr.io/org/repo:sha-abc\nghcr.io/org/repo:main\nghcr.io/org/repo:sha-abc'
	_mock_imagetools_inspect "$VALID_DIGEST"

	run bash "$SCRIPT"
	assert_success
	assert_github_output "digest" "$VALID_DIGEST"
	assert_output --partial "Extracted digest"
	assert_equal "$(wc -l <"$CALLS" | tr -d ' ')" 2
	assert_equal "$(grep -c '^digest=' "$GITHUB_OUTPUT")" 1
	run grep -F "imagetools inspect ghcr.io/org/repo:main " "$CALLS"
	assert_success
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

@test "verify-push.sh: fails after five failed inspections without writing a digest" {
	export BUILT_TAGS="ghcr.io/org/repo:missing"
	_mock_imagetools_inspect "" 5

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
	assert_output "5"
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

@test "verify-push.sh: registry text cannot act as a command and never reaches the annotation" {
	export REGISTRY_ERROR=$'busy 90%\r\n::error::injected\n\f::warning::late\nAuthorization: Bearer leaked-value\n503 Service Unavailable'
	_mock_imagetools_inspect "" 5

	run bash "$SCRIPT"
	assert_failure
	assert_line --partial "busy 90%"
	assert_line --partial "server error"
	refute_line --regexp '^[[:space:]]*::(warning|error)::(late|injected)'
	refute_output --partial "leaked-value"
	run grep -c '^::error::' <<<"$output"
	assert_output 1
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
	assert_equal "${#lines[@]}" 2
	assert_line "buildx imagetools inspect docker.io/org/repo:v1 --format {{.Manifest.Digest}}"
	assert_line "buildx imagetools inspect docker.io/org/repo:main --format {{.Manifest.Digest}}"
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

@test "verify-push.sh: names a refused login without the authentication URL" {
	export REGISTRY_ERROR="failed to fetch anonymous token: unexpected status from GET request to https://registry.example/token?sig=leaked: 401 Unauthorized"
	_mock_imagetools_inspect "" 3
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "did not accept the login"
	refute_output --partial "leaked"
	refute_output --partial "sig="
	# Denied access is a clear answer: asked once.
	assert_equal "$(wc -l <"$CALLS" | tr -d ' ')" 1
}

@test "verify-push.sh: waits longer each time and has no fallback when the first tag is delayed" {
	export BUILT_TAGS=$'\n  registry.example:5000/org/repo:v1  \nregistry.example:5000/org/repo:other'
	_mock_imagetools_inspect "$VALID_DIGEST" 2
	run bash "$SCRIPT"
	assert_success
	assert_github_output digest "$VALID_DIGEST"
	run grep -c "imagetools inspect registry.example:5000/org/repo:v1 " "$CALLS"
	assert_output "3"
	run cat "$BATS_TEST_TMPDIR/mock_calls_sleep"
	assert_output $'2\n4'
}

@test "registry_reason: names the usual causes in fixed words" {
	# shellcheck source=../../../../../scripts/ci/actions/docker/push-lib.sh
	source "${SCRIPT%/*}/push-lib.sh"
	local text want
	while IFS='|' read -r text want; do
		printf '%s\n' "$text" >"$BATS_TEST_TMPDIR/err"
		run registry_reason "$BATS_TEST_TMPDIR/err"
		assert_output --partial "$want"
	done <<'EOF'
denied: permission_denied: The token provided does not match expected scopes.|may lack a scope
unauthorized: access token has insufficient scopes|may lack a scope
denied: requested access to the resource is denied|denied access to this image
denied: Your authorization token has expired. Reauthenticate and try again.|login has expired
error getting credentials - err: exec: "docker-credential-x": executable file not found in $PATH, out: ``|credential helper
tag does not exist: ghcr.io/org/app:v1|missing on the runner
tag invalid: The image tag 'v1' already exists in the 'auth-service' repository and cannot be overwritten because the tag is immutable.|tag to be replaced
error parsing HTTP 413 response body: <body bgcolor="white"> 413 Request Entity Too Large|upload of this size
denied: adding 1.2 GiB of storage resource, which when updated to current usage will exceed the configured upper limit of 1.0 GiB.|storage limit
manifest for registry.example/geofence:v1 went away|no known reason
toomanyrequests: Quota exceeded for quota metric 'Requests per project per region'|rate limit
open /home/runner/.docker/buildx/.lock: no space left on device|disk is full
manifest unknown: ghcr.io/org/quota-exceeded:build-413 not found|does not know this image
docker.io/org/immutable-tag:v1: not found|does not know this image
failed to copy: unexpected EOF|could not be reached
no basic auth credentials|did not accept the login
unauthorized: authentication required|did not accept the login
toomanyrequests: You have reached your pull rate limit|rate limit
manifest unknown: manifest unknown|does not know this image
Get "https://r.example/v2/": x509: certificate signed by unknown authority|secure connection
net/http: request canceled (Client.Timeout exceeded while awaiting headers)|answer in time
dial tcp: lookup r.example: no such host|could not be reached
received unexpected HTTP status: 502 Bad Gateway|server error
something new|no known reason
EOF
}

@test "registry_log: hides every line that may hold a credential and keeps the others" {
	# shellcheck source=../../../../../scripts/ci/actions/docker/push-lib.sh
	source "${SCRIPT%/*}/push-lib.sh"
	# Made up at run time, so that no scanner reads them as real secrets.
	local leak="LE""AK" key line commit
	commit="$(printf '0123abcd%.0s' {1..5})"
	local esc='\"'
	key="$(printf 'A1b2%.0s' {1..10})"
	for line in "{\"access_token\": \"$leak\"}" "token: $leak" "password = $leak" "\"Bearer $leak\"" "client_secret: $leak" \
		"X-Auth-Token: $leak" "https://u:p@${leak}@host/x" "https://u:p/${leak}@host" "{\"realm\":\"https://r.example\",\"access_token\":\"$leak\"}" \
		"{${esc}access_token${esc}:${esc}${leak}${esc}}" "\"auth\":\"$leak\"" "pass=$leak" "pwd=$leak" "blob https://s3.example/b?X-Amz=$leak"; do
		printf '%s\n' "$line" >"$BATS_TEST_TMPDIR/err"
		run registry_log "$BATS_TEST_TMPDIR/err"
		assert_success
		refute_output --partial "$leak"
	done
	printf 'opaque %s given\n' "$key" >"$BATS_TEST_TMPDIR/err"
	run registry_log "$BATS_TEST_TMPDIR/err"
	refute_output --partial "$key"

	printf '%s\n' "manifest unknown: ghcr.io/org/app:sha-$commit" "unexpected digest $VALID_DIGEST" \
		"Only the available single-platform image was pushed" >"$BATS_TEST_TMPDIR/err"
	run registry_log "$BATS_TEST_TMPDIR/err"
	assert_line "manifest unknown: ghcr.io/org/app:sha-$commit"
	assert_line "unexpected digest $VALID_DIGEST"
	assert_line "Only the available single-platform image was pushed"
}

@test "registry_log: very long registry output does not fail the step" {
	# A runner file also works under kcov, where bash -c loses BASH_SOURCE.
	cat >"$BATS_TEST_TMPDIR/runner.sh" <<'EOF'
set -euo pipefail
source "$1"
awk 'BEGIN { for (i = 0; i < 60000; i++) print "layer line" }' >"$2"
registry_log "$2"
EOF
	run bash "$BATS_TEST_TMPDIR/runner.sh" "${SCRIPT%/*}/push-lib.sh" "$BATS_TEST_TMPDIR/err"
	assert_success
	assert_equal "${#lines[@]}" 12
}

@test "verify-push.sh: a moved second tag leaves no signing digest" {
	export BUILT_TAGS="registry.example/a:1.0.0,registry.example/a:moved,other.example/b:stable"
	_mock_imagetools_inspect "$VALID_DIGEST"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "registry.example/a:moved"
	assert_output --partial "moved, probably by a newer run"
	refute_output --partial "Published registry.example/a:moved without"
	assert_equal "$(grep -c 'other.example/b:stable ' "$CALLS")" 1
	assert_output --partial "registry.example/a@$VALID_DIGEST"
	assert_equal "$(grep -c ':moved ' "$CALLS")" 5
	[[ ! -s "$GITHUB_OUTPUT" ]]
}
