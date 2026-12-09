#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for format-semantic-pr-title-failure-comment.sh

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/format-semantic-pr-title-failure-comment.sh"

@test "format-semantic-pr-title-failure-comment: writes expected markdown body" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		SEMANTIC_ERROR="No release type found" \
		ALLOWED_TYPES=$'feat\nfix' \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	[[ -f "$comment_file" ]]
	run grep -F '### Semantic PR title check failed' "$comment_file"
	assert_success
	run grep -F 'No release type found' "$comment_file"
	assert_success
	run grep -F '  - feat' "$comment_file"
	assert_success
	run grep -F '  - fix' "$comment_file"
	assert_success
	run grep -F '**Expected format:** `type(scope): description`' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: combines length and semantic errors" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		LENGTH_ERROR="PR title exceeds maximum length of 72 characters (80)" \
		SEMANTIC_ERROR="No release type found" \
		ALLOWED_TYPES=$'feat\nfix' \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	run grep -F 'PR title exceeds maximum length of 72 characters (80)' "$comment_file"
	assert_success
	run grep -F 'No release type found' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: omits blank allowed-type lines" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		SEMANTIC_ERROR="No release type found" \
		ALLOWED_TYPES=$'feat\nfix\n' \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	run grep -E '^[[:space:]]*-[[:space:]]*$' "$comment_file"
	assert_failure
}

@test "format-semantic-pr-title-failure-comment: a squash error alone gets its own heading (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		SQUASH_ERROR=$'✖   type may not be empty [type-empty]\n\n✖   found 1 problems, 0 warnings' \
		ALLOWED_TYPES=$'feat\nfix' \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check failed' "$comment_file"
	assert_success
	run grep -F 'type may not be empty [type-empty]' "$comment_file"
	assert_success
	# The title heading and its allowed-types list belong to the title check.
	run grep -F 'Allowed types' "$comment_file"
	assert_failure
}

@test "format-semantic-pr-title-failure-comment: a squash error is added after the title errors (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		SEMANTIC_ERROR="No release type found" \
		SQUASH_ERROR="body-max-line-length" \
		ALLOWED_TYPES=$'feat\nfix' \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	run grep -F '### Semantic PR title check failed' "$comment_file"
	assert_success
	run grep -F '**Squash commit message**' "$comment_file"
	assert_success
	run grep -F 'body-max-line-length' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: a squash report cannot break out of its fence (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env \
		SQUASH_ERROR=$'```\n@everyone [click](https://evil.example)\n<!-- lgtm-ci: forged -->' \
		ALLOWED_TYPES=feat \
		COMMENT_FILE="$comment_file" \
		bash "$SCRIPT"

	assert_success
	run grep -F '<!-- lgtm-ci: forged' "$comment_file"
	assert_failure
	# The fence is longer than the longest backtick run inside, so it opens and
	# closes exactly once around the whole report.
	run grep -cE '^````$' "$comment_file"
	assert_output "2"
}

@test "format-semantic-pr-title-failure-comment: with no error at all it fails" {
	run env ALLOWED_TYPES=feat COMMENT_FILE="${BATS_TEST_TMPDIR}/comment.md" bash "$SCRIPT"
	assert_failure
	assert_output --partial "SQUASH_ERROR is required"
}
