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

@test "format-semantic-pr-title-failure-comment: a lint failure says the message does not pass and what to fix (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env SQUASH_STATUS=failed SQUASH_ERROR="x [type-empty]" ALLOWED_TYPES=feat \
		COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check failed' "$comment_file"
	assert_success
	run grep -F "does not pass" "$comment_file"
	assert_success
	run grep -F '**Details:**' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: a config error does not blame the title (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env SQUASH_STATUS=config-error SQUASH_ERROR="commitlint exited 1 before it could check" \
		ALLOWED_TYPES=feat COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check could not run' "$comment_file"
	assert_success
	run grep -F "could not load this repository's config" "$comment_file"
	assert_success
	run grep -F "This is not a verdict on the" "$comment_file"
	assert_success
	run grep -F "Why the check could not run" "$comment_file"
	assert_success
	# The lint-failure wording and its advice to fix the title must not appear.
	run grep -F "does not pass" "$comment_file"
	assert_failure
	run grep -F "check failed" "$comment_file"
	assert_failure
	run grep -F 'commitlint exited 1 before it could check' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: an image error says the image did not pull and to re-run (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env SQUASH_STATUS=image-error SQUASH_ERROR="The lintro image could not be pulled" \
		ALLOWED_TYPES=feat COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check could not run' "$comment_file"
	assert_success
	run grep -F "could not be pulled" "$comment_file"
	assert_success
	run grep -F "re-run the check" "$comment_file"
	assert_success
	run grep -F "egress-preset: github-packages" "$comment_file"
	assert_success
	run grep -F "does not pass" "$comment_file"
	assert_failure
}

@test "format-semantic-pr-title-failure-comment: no status is a lint failure, as before (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env SQUASH_STATUS="" SQUASH_ERROR="x [type-empty]" ALLOWED_TYPES=feat \
		COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check failed' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: a config error beside a title error is appended as not checked (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	run env SEMANTIC_ERROR="No release type found" SQUASH_STATUS=config-error \
		SQUASH_ERROR="commitlint exited 1 before it could check" \
		ALLOWED_TYPES=feat COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Semantic PR title check failed' "$comment_file"
	assert_success
	run grep -F '**Squash commit message not checked**' "$comment_file"
	assert_success
	run grep -F '**Squash commit message** (what the merge will commit' "$comment_file"
	assert_failure
	run grep -F 'commitlint exited 1 before it could check' "$comment_file"
	assert_success
}

@test "format-semantic-pr-title-failure-comment: the squash status text cannot be set from the report (#1797)" {
	local comment_file="${BATS_TEST_TMPDIR}/comment.md"

	# A report cannot pick the heading: only SQUASH_STATUS does, and an unknown value is a lint failure.
	run env SQUASH_STATUS='image-error; $(touch '"${BATS_TEST_TMPDIR}"'/pwned)' SQUASH_ERROR="x" ALLOWED_TYPES=feat \
		COMMENT_FILE="$comment_file" bash "$SCRIPT"

	assert_success
	run grep -F '### Squash commit message check failed' "$comment_file"
	assert_success
	[[ ! -e "${BATS_TEST_TMPDIR}/pwned" ]]
}
