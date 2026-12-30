#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for scripts/ci/release/detect-previous-tag-version.sh

load "../../helpers/common"
load "../../helpers/mocks"
load "../../helpers/github_env"

setup() {
	setup_temp_dir
	save_path
	setup_github_env
	export LIB_DIR
	export BATS_TEST_TMPDIR
	export PROJECT_ROOT
}

teardown() {
	restore_path
	teardown_github_env
	teardown_temp_dir
}

run_detect() {
	local tag_prefix="${1:-v}"
	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_OUTPUT='$GITHUB_OUTPUT'
		export TAG_PREFIX='$tag_prefix'
		'$PROJECT_ROOT/scripts/ci/release/detect-previous-tag-version.sh' 2>&1
	"
}

@test "detect-previous-tag-version: extracts version from latest tag" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git tag "v1.2.3"
	)

	run_detect
	assert_success
	assert_line --partial "version=1.2.3"
	assert_line --partial "found=true"
}

@test "detect-previous-tag-version: reports not found when no tags exist" {
	setup_mock_git_repo

	run_detect
	assert_success
	assert_line --partial "found=false"
}

@test "detect-previous-tag-version: strips custom tag prefix" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git tag "release-2.0.0"
	)

	run_detect "release-"
	assert_success
	assert_line --partial "version=2.0.0"
	assert_line --partial "found=true"
}

@test "detect-previous-tag-version: selects highest semver, not git describe order" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git tag "v1.0.0"
		git tag "v1.2.0"
		git tag "v1.2.1"
	)

	run_detect
	assert_success
	assert_line --partial "version=1.2.1"
	assert_line --partial "found=true"
}

@test "detect-previous-tag-version: ignores unreachable higher semver tags" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git tag "v1.2.1"
		git checkout -q -b release/2.0
		echo "release" >>README.md
		git add README.md
		git commit -q -m "Release prep"
		git tag "v2.0.0-rc.1"
		git checkout -q -
	)

	run_detect
	assert_success
	assert_line --partial "version=1.2.1"
	assert_line --partial "found=true"
}

@test "detect-previous-tag-version: skips a newer prerelease tag" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git tag "v1.2.3"
		git commit -q --allow-empty -m "ci(release): checkpoint prerelease 1.2.4a2"
		git tag "v1.2.4a2"
	)
	run_detect
	assert_success
	assert_output --partial "version=1.2.3"
	assert_output --partial "found=true"
}


@test "detect-previous-tag-version: a failed tag lookup is not a first release" {
	setup_mock_git_repo
	export GIT_DIR="$BATS_TEST_TMPDIR/missing"
	run_detect
	assert_failure
	assert_output --partial "git tag"
	refute_output --partial "found=false"
}
