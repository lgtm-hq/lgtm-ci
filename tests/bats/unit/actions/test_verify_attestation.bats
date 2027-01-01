#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/verify-attestation.sh

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/github_env"

SCRIPT="scripts/ci/actions/verify-attestation.sh"

setup() {
	setup_temp_dir
	setup_github_env

	TARGET_FILE="${BATS_TEST_TMPDIR}/artifact.tar.gz"
	echo "data" >"$TARGET_FILE"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

@test "verify-attestation: fails without STEP" {
	run env -u STEP bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "STEP is required"
}

@test "verify-attestation: fails on unknown step" {
	STEP="bogus" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Unknown step"
}

@test "verify-attestation: verify fails without OWNER" {
	STEP="verify" TARGET="$TARGET_FILE" OWNER="" GITHUB_REPOSITORY_OWNER="" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "OWNER is required"
}

@test "verify-attestation: verify fails when target file is missing" {
	STEP="verify" TARGET="${BATS_TEST_TMPDIR}/missing.bin" OWNER="test-org" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "File not found"
}

@test "verify-attestation: verify fails on unsupported target type" {
	STEP="verify" TARGET="$TARGET_FILE" TARGET_TYPE="floppy" OWNER="test-org" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Unsupported target type"
}

@test "verify-attestation: verify succeeds and parses signer identity" {
	mock_command_record "gh" '[{"verificationResult":{"signature":{"certificate":{"subjectAlternativeName":"https://github.com/test-org/repo/.github/workflows/release.yml@refs/heads/main"}}}}]'

	STEP="verify" TARGET="$TARGET_FILE" OWNER="test-org" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Attestation verified successfully"

	grep -qF -- "attestation verify $TARGET_FILE --owner test-org --format json" \
		"${BATS_TEST_TMPDIR}/mock_calls_gh"

	assert_file_contains "$GITHUB_OUTPUT" "verified=true"
	assert_file_contains "$GITHUB_OUTPUT" "signer-identity=https://github.com/test-org/repo"
}

# gh refuses the two together, as this stand-in does (#2220).
mock_gh_one_signer() {
	mock_command_multi gh '
*--owner*--repo* | *--repo*--owner*)
	echo "if any flags in the group [owner repo] are set none of the others can be" >&2
	exit 1
	;;
*) echo "$*" >"'"${BATS_TEST_TMPDIR}"'/call"; echo "[]" ;;'
}

@test "verify-attestation: names the repository or the owner, never both" {
	mock_gh_one_signer
	export STEP=verify TARGET="$TARGET_FILE" GITHUB_REPOSITORY_OWNER=own-org
	local owner repo expected
	while read -r owner repo expected; do
		OWNER="${owner#-}" REPO="${repo#-}" run bash "${PROJECT_ROOT}/${SCRIPT}"
		assert_success
		run cat "${BATS_TEST_TMPDIR}/call"
		assert_output "attestation verify $TARGET_FILE $expected --format json"
	done <<'EOF'
- - --owner own-org
test-org - --owner test-org
- test-org/repo --repo test-org/repo
test-org test-org/repo --repo test-org/repo
Test-Org test-org/repo --repo test-org/repo
EOF
}

@test "verify-attestation: refuses a repo without its owner, and two owners" {
	mock_gh_one_signer
	export STEP=verify TARGET="$TARGET_FILE" GITHUB_REPOSITORY_OWNER=own-org
	local repo
	for repo in repo test-org/ /repo test-org/repo/x "test-org/a b" "https://github.com/test-org/repo"; do
		REPO="$repo" run bash "${PROJECT_ROOT}/${SCRIPT}"
		assert_failure
		# What may name another server is refused by the check that all scripts share.
		assert_output --regexp 'repo has to be owner/name, got: |REPO is not a plain repository'
	done
	OWNER="other*" REPO="other-org/repo" run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "leave owner out, or name the same one"
	assert_file_not_exists "${BATS_TEST_TMPDIR}/call"
}

@test "verify-attestation: a changed file is refused, and the log says what gh said" {
	mock_command_multi gh '*) echo "Error: no attestations found" >&2; exit 1 ;;'
	export STEP=verify TARGET="$TARGET_FILE" GITHUB_REPOSITORY_OWNER=own-org
	local given
	for given in "" "OWNER=test-org" "REPO=test-org/repo"; do
		: >"$GITHUB_OUTPUT"
		run env ${given:+"$given"} bash "${PROJECT_ROOT}/${SCRIPT}"
		assert_failure
		assert_output --partial "no attestations found"
		assert_file_contains "$GITHUB_OUTPUT" "verified=false"
	done
}

@test "verify-attestation: the action leaves the default owner to the script" {
	run grep -c "github.repository_owner" "${PROJECT_ROOT}/.github/actions/verify-attestation/action.yml"
	assert_output 0
}

@test "verify-attestation: verify propagates gh failure" {
	mock_command_multi gh '*) echo "verification failed https://cdn.invalid/a?sig=hidden" >&2; exit 1 ;;'
	export VERIFICATION_OUTPUT="$BATS_TEST_TMPDIR/verification.json"

	STEP="verify" TARGET="$TARGET_FILE" OWNER="test-org" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_failure
	assert_output --partial "Attestation verification failed"
	refute_output --partial "sig=hidden"
	assert_file_contains "$GITHUB_OUTPUT" "verified=false"
}

@test "verify-attestation: parse warns when verification output is missing" {
	STEP="parse" VERIFICATION_OUTPUT="${BATS_TEST_TMPDIR}/missing.json" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Verification output not found"
}

@test "verify-attestation: parse prints attestation details" {
	local verification="${BATS_TEST_TMPDIR}/verification.json"
	cat >"$verification" <<'EOF'
[{"verificationResult":{"statement":{"subject":[{"name":"artifact.tar.gz","digest":{"sha256":"abc123"}}],"predicateType":"https://slsa.dev/provenance/v1"},"signature":{"certificate":{"subjectAlternativeName":"https://github.com/test-org"}}}}]
EOF

	STEP="parse" VERIFICATION_OUTPUT="$verification" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success
	assert_output --partial "Subject: artifact.tar.gz"
	assert_output --partial "Digest: abc123"
}

@test "verify-attestation: summary reports verified state" {
	STEP="summary" VERIFIED="true" TARGET="artifact.tar.gz" \
		SIGNER_IDENTITY="https://github.com/test-org" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	run get_github_step_summary
	assert_output --partial "Attestation Verified"
	assert_output --partial "https://github.com/test-org"
}

@test "verify-attestation: summary reports failed state" {
	STEP="summary" VERIFIED="false" TARGET="artifact.tar.gz" \
		run bash "${PROJECT_ROOT}/${SCRIPT}"
	assert_success

	run get_github_step_summary
	assert_output --partial "Attestation Verification Failed"
}
