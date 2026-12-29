#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for scripts/ci/release/check-version-unchanged.sh

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"

setup() {
	setup_temp_dir
	setup_github_env
	setup_mock_git_repo
	export PROJECT_ROOT
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Usage: run_check <current> [previous] [VERSION_SOURCE]
run_check() {
	local current="$1"
	local previous="${2:-}"
	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_OUTPUT='$GITHUB_OUTPUT'
		export CURRENT_VERSION='$current'
		export PREVIOUS_VERSION='$previous'
		export TAG_PREFIX='${PREFIX-v}'
		export VERSION_SOURCE='${3:-commit}'
		'$PROJECT_ROOT/scripts/ci/release/check-version-unchanged.sh' 2>&1
	"
}

@test "check-version-unchanged: tags when no previous version exists" {
	run_check "1.0.0"
	assert_success
	assert_line --partial "should-tag=true"
	assert_line --partial "unchanged=false"
}

@test "check-version-unchanged: skips when versions match" {
	run_check "1.0.0" "1.0.0"
	assert_success
	assert_line --partial "should-tag=false"
	assert_line --partial "unchanged=true"
}

@test "check-version-unchanged: tags when versions differ" {
	run_check "1.1.0" "1.0.0"
	assert_success
	assert_line --partial "should-tag=true"
	assert_line --partial "unchanged=false"
}

@test "check-version-unchanged: skips when target tag already exists" {
	(
		cd "$MOCK_GIT_REPO"
		git tag "v1.2.0"
	)

	run_check "1.2.0" "1.0.0"
	assert_success
	assert_line --partial "should-tag=false"
	assert_line --partial "unchanged=false"
	assert_line --partial "tag-exists=true"
}

# --- #2064: a tag that already exists must be this release --------------------

# Commit Cargo.toml with version $1 under subject $2.
commit_cargo() {
	printf '[package]\nname = "demo"\nversion = "%s"\n' "$1" >"$MOCK_GIT_REPO/Cargo.toml"
	git -C "$MOCK_GIT_REPO" add Cargo.toml
	git -C "$MOCK_GIT_REPO" commit -q -m "$2"
}

# A refusal says what to do and never reports a skip.
assert_refused() {
	assert_failure
	assert_output --partial "::error title=existing tag refused::"
	assert_output --partial "Nothing was tagged or published"
	assert_output --partial "re-run"
	refute_output --partial "should-tag="
	run cat "$GITHUB_OUTPUT"
	refute_output --partial "should-tag="
}

@test "check-version-unchanged: skips a tag on an earlier release of the same version" {
	add_commit "chore(release): version 1.2.0 (#7)"
	tag_mock_repo "v1.2.0"
	add_commit "chore(release): version 1.2.0 (#9)"
	run_check "1.2.0" "1.2.0"
	assert_success
	assert_line --partial "should-tag=false"
	assert_line --partial "tag-exists=true"
}

@test "check-version-unchanged: refuses a tag outside this history" {
	git -C "$MOCK_GIT_REPO" checkout -q -b side
	add_commit "chore(release): version 1.2.0"
	tag_mock_repo "v1.2.0"
	git -C "$MOCK_GIT_REPO" checkout -q -
	add_commit "chore(release): version 1.2.0 (#9)"
	run_check "1.2.0" "1.0.0"
	assert_output --partial "not an ancestor of HEAD"
	assert_refused
}

@test "check-version-unchanged: refuses a tag on a commit that releases another version" {
	add_commit "chore(release): version 1.1.0"
	tag_mock_repo "cli/v1.2.0"
	add_commit "chore(release): version 1.2.0"
	PREFIX="cli/v" run_check "1.2.0" "1.2.0"
	assert_output --partial "cli/v1.2.0 is on commit"
	assert_output --partial "which releases 1.1.0"
	assert_refused
}

@test "check-version-unchanged: refuses a final tag on a prerelease commit" {
	add_commit "chore(release): version 1.2.0-rc.1"
	tag_mock_repo "v1.2.0"
	add_commit "chore(release): version 1.2.0"
	run_check "1.2.0" "1.1.0"
	assert_output --partial "which releases 1.2.0-rc.1"
	assert_refused
}

# Usage: assert_skipped (after run_check)
assert_skipped() {
	assert_success
	assert_line "should-tag=false"
	assert_line "tag-exists=true"
	refute_output --partial "::error"
}

@test "check-version-unchanged: an ordinary commit after the tagged release is a skip" {
	add_commit "chore(release): version 1.2.3 (#5)"
	tag_mock_repo "v1.2.3"
	add_commit "docs: later"
	local source
	for source in commit input; do
		run_check "1.2.3" "1.2.3" "$source"
		assert_skipped
	done
}

@test "check-version-unchanged: a tag commit that names no version is a skip, not proof against it" {
	add_commit "build: raise the package version"
	tag_mock_repo "v1.2.3"
	add_commit "chore(release): version 1.2.3"
	run_check "1.2.3" "1.2.3"
	assert_skipped
}

@test "check-version-unchanged: a version input is not judged by the tagged commit's subject" {
	add_commit "chore(release): version 7.0.0"
	tag_mock_repo "cli/v1.2.3"
	add_commit "docs: later"
	PREFIX="cli/v" run_check "1.2.3" "1.2.3" input
	assert_skipped
}

@test "check-version-unchanged: a cargo manifest that moved after the release is a skip" {
	mkdir "$MOCK_GIT_REPO/old"
	printf '[package]\nname = "demo"\nversion = "1.2.3"\n' >"$MOCK_GIT_REPO/old/Cargo.toml"
	git -C "$MOCK_GIT_REPO" add old/Cargo.toml
	add_commit "chore(release): version 1.2.3"
	tag_mock_repo "v1.2.3"
	git -C "$MOCK_GIT_REPO" mv old/Cargo.toml Cargo.toml
	add_commit "chore(release): move the manifest"
	run_check "1.2.3" "1.2.3" cargo
	assert_skipped
}

@test "check-version-unchanged: a git error is not an absent tag" {
	MOCK_GIT_REPO="${BATS_TEST_TMPDIR}/no-repository"
	mkdir "$MOCK_GIT_REPO"
	export GIT_CEILING_DIRECTORIES="$BATS_TEST_TMPDIR"
	run_check "1.2.0" "1.0.0"
	assert_output --partial "Could not read tag v1.2.0"
	assert_refused
}

@test "check-version-unchanged: refuses a tag that is not a commit" {
	git -C "$MOCK_GIT_REPO" tag -a v1.2.0 -m "tree" "HEAD^{tree}"
	run_check "1.2.0"
	assert_output --partial "does not point to a commit"
	assert_refused
}

@test "check-version-unchanged: refuses in a shallow clone that hides the ancestry" {
	add_commit "chore(release): version 1.2.0"
	tag_mock_repo "v1.2.0"
	add_commit "chore(release): version 1.2.0 (#9)"
	local shallow="${BATS_TEST_TMPDIR}/shallow"
	git clone -q --depth 1 "file://${MOCK_GIT_REPO}" "$shallow"
	git -C "$shallow" fetch -q --depth 1 origin "refs/tags/v1.2.0:refs/tags/v1.2.0"
	MOCK_GIT_REPO="$shallow"
	run_check "1.2.0"
	assert_output --partial "fetch-depth: 0"
	assert_refused
}

@test "check-version-unchanged: cargo compares the manifests, not the subjects" {
	commit_cargo "1.2.0" "build: set the version"
	tag_mock_repo "v1.2.0"
	add_commit "chore(release): notes"
	run_check "1.2.0" "1.2.0" cargo
	assert_success
	assert_line --partial "should-tag=false"

	commit_cargo "1.3.0" "chore(release): version 1.3.0"
	git -C "$MOCK_GIT_REPO" tag v1.3.0 "v1.2.0"
	: >"$GITHUB_OUTPUT"
	run_check "1.3.0" "1.2.0" cargo
	assert_output --partial "which releases 1.2.0"
	assert_refused
}
