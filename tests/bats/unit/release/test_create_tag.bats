#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/create-tag.sh and the tag states of
#          scripts/ci/lib/release/existing_tag.sh

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/github_env"

setup() {
	setup_temp_dir
	setup_github_env
	setup_mock_git_repo
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_create_tag() {
	(
		cd "$MOCK_GIT_REPO" || exit 1
		bash "${PROJECT_ROOT}/scripts/ci/release/create-tag.sh"
	)
}

@test "create-tag: fails without VERSION" {
	run env -u VERSION bash "${PROJECT_ROOT}/scripts/ci/release/create-tag.sh"
	assert_failure
	assert_output --partial "VERSION is required"
}

@test "create-tag: creates annotated tag with v prefix" {
	add_commit "feat: add feature"

	VERSION="1.2.3" run run_create_tag
	assert_success
	assert_output --partial "tag-name=v1.2.3"

	run git -C "$MOCK_GIT_REPO" cat-file -t refs/tags/v1.2.3
	assert_success
	assert_output "tag"
}

@test "create-tag: strips existing v prefix from VERSION" {
	VERSION="v2.0.0" run run_create_tag
	assert_success
	assert_output --partial "tag-name=v2.0.0"
	git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/v2.0.0
}

@test "create-tag: honors custom TAG_PREFIX" {
	VERSION="1.0.0" TAG_PREFIX="release-" run run_create_tag
	assert_success
	assert_output --partial "tag-name=release-1.0.0"
	git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/release-1.0.0
}

@test "create-tag: succeeds when tag already exists at HEAD (rerun)" {
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"

	VERSION="1.2.3" run run_create_tag
	assert_success
	assert_output --partial "already exists"
	assert_output --partial "skipping creation"
	assert_output --partial "tag-name=v1.2.3"
	assert_file_contains "$GITHUB_OUTPUT" "tag-name=v1.2.3"
	assert_file_contains "$GITHUB_OUTPUT" "already-released=false"
}

@test "create-tag: fails when tag exists at a different commit" {
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	add_commit "feat: another change"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "already exists"
}

# Tag v1.2.3 on a commit with subject $1, then move HEAD past it.
release_then_advance() {
	add_commit "$1"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	TAGGED_SHA=$(git -C "$MOCK_GIT_REPO" rev-parse HEAD)
	add_commit "chore(release): version 1.2.3 (#9)"
}

# Commit a Cargo.toml carrying version $1, with subject $2.
commit_cargo_version() {
	printf '[package]\nname = "demo"\nversion = "%s"\n' "$1" >"$MOCK_GIT_REPO/Cargo.toml"
	git -C "$MOCK_GIT_REPO" add Cargo.toml
	git -C "$MOCK_GIT_REPO" commit -q --allow-empty -m "${2:-chore(release): bump}"
}

@test "create-tag: skips a same-version tag on an ancestor of HEAD" {
	release_then_advance "chore(release): version 1.2.3 (#7)"
	local tag_object
	tag_object=$(git -C "$MOCK_GIT_REPO" rev-parse refs/tags/v1.2.3)

	# PUSH=true with no origin: any push would fail the run.
	VERSION="1.2.3" PUSH="true" run run_create_tag
	assert_success
	assert_output --partial "::notice title=already released::"
	assert_output --partial "already-released=true"
	assert_file_contains "$GITHUB_STEP_SUMMARY" "Skipped: already released"
	assert_file_contains "$GITHUB_OUTPUT" "already-released=true"
	assert_file_contains "$GITHUB_OUTPUT" "tag-name=v1.2.3"
	assert_file_contains "$GITHUB_OUTPUT" "commit-sha=${TAGGED_SHA}"
	# The resolver run on the tag commit must not leak its step outputs.
	run grep -c '^found=' "$GITHUB_OUTPUT"
	assert_output "0"
	run git -C "$MOCK_GIT_REPO" rev-parse refs/tags/v1.2.3
	assert_output "$tag_object"
}

@test "create-tag: fails on a same-version tag that is not an ancestor" {
	git -C "$MOCK_GIT_REPO" checkout -q -b side
	add_commit "chore(release): version 1.2.3"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	git -C "$MOCK_GIT_REPO" checkout -q -
	add_commit "chore(release): version 1.2.3 (#9)"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "not an ancestor of HEAD"
}

@test "create-tag: fails when the tag commit releases another version" {
	release_then_advance "chore(release): version 1.2.2"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "the versions differ: 1.2.2 at the tag commit"
}

@test "create-tag: fails when the tag commit has no release version" {
	release_then_advance "feat: add feature"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "unresolved at the tag commit"
}

@test "create-tag: fails when the tag commit released a prerelease" {
	release_then_advance "chore(release): version 1.2.3-rc.1"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "unresolved at the tag commit"
}

@test "create-tag: fails when HEAD releases a prerelease of the tagged version" {
	release_then_advance "chore(release): version 1.2.3"
	add_commit "chore(release): version 1.2.3-rc.2"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "unresolved at HEAD"
}

@test "create-tag: fails when HEAD releases another version" {
	release_then_advance "chore(release): version 1.2.3"
	add_commit "chore(release): version 1.3.0"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "1.3.0 at HEAD, 1.2.3 requested"
}

@test "create-tag: fails on an explicit VERSION when HEAD is not a release commit" {
	release_then_advance "chore(release): version 1.2.3"
	add_commit "feat: next feature"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "unresolved at HEAD"
}

@test "create-tag: fails when the tag commit subject extends the version" {
	local suffix
	for suffix in ".1" "rc1" "+build.1"; do
		git -C "$MOCK_GIT_REPO" tag -d v1.2.3 >/dev/null 2>&1 || true
		release_then_advance "chore(release): version 1.2.3${suffix}"

		VERSION="1.2.3" run run_create_tag
		assert_failure
		assert_output --partial "unresolved at the tag commit"
	done
}

@test "create-tag: fails when the HEAD subject extends the version" {
	release_then_advance "chore(release): version 1.2.3"
	local suffix
	for suffix in ".1" "rc1"; do
		add_commit "chore(release): version 1.2.3${suffix}"

		VERSION="1.2.3" run run_create_tag
		assert_failure
		assert_output --partial "unresolved at HEAD"
	done
}

@test "create-tag: accepts a prerelease mentioned later in the subject" {
	release_then_advance "chore(release): version 1.2.3 (supersedes 1.2.3-rc.1)"
	add_commit "chore(release): version 1.2.3 (supersedes 1.2.3-rc.1)"

	VERSION="1.2.3" run run_create_tag
	assert_success
	assert_output --partial "already-released=true"
}

@test "create-tag: accepts the prepare release subject" {
	release_then_advance "chore(release): prepare v1.2.3 (#7)"
	add_commit "chore(release): prepare v1.2.3"

	VERSION="1.2.3" run run_create_tag
	assert_success
	assert_output --partial "already-released=true"
}

@test "create-tag: skips a lightweight tag on an ancestor of HEAD" {
	add_commit "chore(release): version 1.2.3"
	tag_mock_repo "v1.2.3"
	local tagged_sha
	tagged_sha=$(git -C "$MOCK_GIT_REPO" rev-parse HEAD)
	add_commit "chore(release): version 1.2.3 (#9)"

	VERSION="1.2.3" run run_create_tag
	assert_success
	assert_output --partial "already-released=true"
	assert_file_contains "$GITHUB_OUTPUT" "tag-sha=${tagged_sha}"
	assert_file_contains "$GITHUB_OUTPUT" "commit-sha=${tagged_sha}"
}

@test "create-tag: fails on a tag that does not point to a commit" {
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "tree" "HEAD^{tree}"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "does not point to a commit"
}

@test "create-tag: fails closed in a shallow clone" {
	release_then_advance "chore(release): version 1.2.3"
	local shallow="${BATS_TEST_TMPDIR}/shallow"
	git clone -q --depth 1 "file://${MOCK_GIT_REPO}" "$shallow"
	git -C "$shallow" fetch -q --depth 1 origin "refs/tags/v1.2.3:refs/tags/v1.2.3"
	MOCK_GIT_REPO="$shallow"

	VERSION="1.2.3" run run_create_tag
	assert_failure
	assert_output --partial "ancestry cannot be determined"
	refute_output --partial "already-released=true"
}

@test "create-tag: cargo source skips when the tag commit has the same version" {
	commit_cargo_version "1.2.3"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	add_commit "chore(release): notes"

	VERSION="1.2.3" VERSION_SOURCE="cargo" run run_create_tag
	assert_success
	assert_output --partial "already-released=true"
}

@test "create-tag: cargo source fails when the tag commit has another version" {
	commit_cargo_version "1.2.2"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	commit_cargo_version "1.2.3"

	VERSION="1.2.3" VERSION_SOURCE="cargo" run run_create_tag
	assert_failure
	assert_output --partial "the versions differ: 1.2.2 at the tag commit"
}

@test "create-tag: cargo source fails when HEAD has another version" {
	commit_cargo_version "1.2.3"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	commit_cargo_version "1.3.0" "chore(release): version 1.2.3"

	VERSION="1.2.3" VERSION_SOURCE="cargo" run run_create_tag
	assert_failure
	assert_output --partial "1.3.0 at HEAD, 1.2.3 requested"
}

@test "create-tag: cargo source ignores the commit subject" {
	commit_cargo_version "1.2.3" "chore(release): version 1.2.3-rc.1"
	git -C "$MOCK_GIT_REPO" tag -a v1.2.3 -m "existing"
	add_commit "chore(release): drop 1.2.3-rc.1"

	VERSION="1.2.3" VERSION_SOURCE="cargo" run run_create_tag
	assert_success
	assert_output --partial "already-released=true"
}

@test "create-tag: uses custom MESSAGE for tag annotation" {
	VERSION="1.2.3" MESSAGE="custom tag message" run run_create_tag
	assert_success

	run git -C "$MOCK_GIT_REPO" tag -l --format='%(contents:subject)' v1.2.3
	assert_success
	assert_output "custom tag message"
}

@test "create-tag: writes GitHub Actions outputs" {
	VERSION="1.2.3" run run_create_tag
	assert_success

	assert_file_contains "$GITHUB_OUTPUT" "already-released=false"
	assert_file_contains "$GITHUB_OUTPUT" "tag-name=v1.2.3"
	assert_file_contains "$GITHUB_OUTPUT" "version=1.2.3"
	assert_file_contains "$GITHUB_OUTPUT" "tag-sha="
	assert_file_contains "$GITHUB_OUTPUT" "commit-sha="
}

@test "create-tag: tag sha and commit sha match repo state" {
	VERSION="1.2.3" run run_create_tag
	assert_success

	local head_sha
	head_sha=$(git -C "$MOCK_GIT_REPO" rev-parse HEAD)
	assert_output --partial "commit-sha=${head_sha}"
}

@test "create-tag: an unknown start ref cannot produce a tag" {
	VERSION=1.0.0 FROM_REF=missing run run_create_tag
	assert_failure
	assert_output --partial "missing..HEAD"
	run git -C "$MOCK_GIT_REPO" tag -l
	assert_success
	assert_output ""
}
