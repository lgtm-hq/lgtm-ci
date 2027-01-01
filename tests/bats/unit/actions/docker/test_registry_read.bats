#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Every Docker step that reads from the registry asks again after a wrong
#          "not found", and only then (#2192).

load "../../../../helpers/common"
load "../../../../helpers/mocks"
load "../../../../helpers/github_env"
load "../../../../helpers/health_mocks"
load "../../../../helpers/fake_registry"

DIR="${PROJECT_ROOT}/scripts/ci/actions/docker"
STEPS="merge-manifests verify-push verify-published health-check smoke-test"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	_install_health_mocks
	mv "$BATS_TEST_TMPDIR/bin/docker" "$BATS_TEST_TMPDIR/bin/docker-local"
	install_fake_registry
	mock_command_record sleep
	export DIGEST="sha256:$(printf '%064d' 1)"
	export REGISTRY=ghcr.io IMAGE_NAME=org/app VERSION_TAG=main PLATFORM=linux/amd64
	export IMAGE_ID=abc DIGEST_DIR="$BATS_TEST_TMPDIR/digests"
	export MATRIX='[{"platform":"linux/amd64","slug":"linux-amd64"}]'
	export TARGET_TAGS=ghcr.io/org/app:main BUILT_TAGS=ghcr.io/org/app:main
	export PUSH_DIGEST="$DIGEST" SMOKE_TEST=--version
	export HEALTH_CHECK_CMD=true HEALTH_CHECK_PORT=8080
	export DIGEST_FILE="$BATS_TEST_TMPDIR/digest.txt"
	printf '%s@%s\n' "$REGISTRY/$IMAGE_NAME" "$DIGEST" >"$DIGEST_FILE"
	lay_out "$DIGEST_DIR" "staging-digest-abc-linux-amd64=$REGISTRY/$IMAGE_NAME@$DIGEST"
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

calls() { wc -l <"$CALLS" | tr -d ' '; }
waits() { tr '\n' ' ' <"$BATS_TEST_TMPDIR/mock_calls_sleep" 2>/dev/null || true; }
fresh() {
	set_tag ghcr.io/org/app:main "$DIGEST"
	: >"$CALLS"
	rm -f "$BATS_TEST_TMPDIR/mock_calls_sleep"
}

@test "registry reads: each step works when a later answer is right" {
	export WRONG=2 SAYS="ERROR: ghcr.io/org/app@$DIGEST: not found"
	local step
	for step in $STEPS; do
		fresh
		run bash "$DIR/$step.sh"
		assert_success
		assert_output --partial "does not know this image or tag. Asking again in 4s."
		refute_output --partial "::error::"
		assert_equal "$step: $(waits)" "$step: 2 4 "
	done
}

@test "registry reads: each step gives up after five answers and 30 seconds, and says the last one" {
	export WRONG=99 SAYS="ERROR: unexpected status from HEAD request to https://r.example/x: 502 Bad Gateway"
	local step
	for step in $STEPS; do
		fresh
		run bash "$DIR/$step.sh"
		assert_failure
		assert_output --partial "The registry reported a server error."
		assert_output --partial "502 Bad Gateway"
		assert_equal "$step: $(calls) $(waits)" "$step: 5 2 4 8 16 "
	done
}

@test "registry reads: no step asks again after any other answer" {
	export WRONG=99 SAYS
	local step
	for SAYS in "denied: requested access to the resource is denied" "401 Unauthorized" \
		"unexpected status from GET request to https://r.example/x: 403" \
		"toomanyrequests: rate limit" "x509: certificate signed by unknown authority" "something new"; do
		for step in $STEPS; do
			fresh
			run bash "$DIR/$step.sh"
			assert_failure
			assert_equal "$step: $SAYS: $(calls) $(waits)" "$step: $SAYS: 1 "
		done
	done
}

@test "registry_reason: a number alone names the cause, and no name of an image does" {
	# shellcheck source=../../../../../scripts/ci/actions/docker/push-lib.sh
	source "$DIR/push-lib.sh"
	local text want
	while IFS='|' read -r text want; do
		printf '%s\n' "$text" >"$BATS_TEST_TMPDIR/err"
		run registry_reason "$BATS_TEST_TMPDIR/err"
		assert_output --partial "$want"
	done <<'EOF'
received unexpected HTTP status: 500|server error
unexpected status from HEAD request to https://registry.example/repo: 503|server error
ERROR: unexpected status from PUT request to https://r.example/v2/a/manifests/503: 404|does not know this
unexpected status from GET request to https://r.example/token?x=500: 401|did not accept the login
unexpected status from GET request to https://r.example/x: 403|denied access
unexpected status from GET request to https://r.example/x: 429|rate limit
Get "https://registry.example": EOF|could not be reached
Post "https://registry.example/v2/org/eof/blobs": EOF|could not be reached
Get "https://registry.example/v2/": dial tcp 10.0.0.1:443: i/o timeout|answer in time
ERROR: ghcr.io/org/status-500:503 went away|no known reason
ERROR: ghcr.io/org/denied:forbidden: not found|does not know this
failed with exit status 1 after 5000 ms|no known reason
EOF
}
