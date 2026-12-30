#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for scripts/ci/release/calculate-version.sh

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

# =============================================================================
# Helper
# =============================================================================

# Run calculate-version.sh in the mock git repo
# Usage: run_calculate_version [MAX_BUMP]
run_calculate_version() {
	local max_bump="${1:-major}"
	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_OUTPUT='$GITHUB_OUTPUT'
		export MAX_BUMP='$max_bump'
		export FROM_REF=
		export TO_REF=HEAD
		'$PROJECT_ROOT/scripts/ci/release/calculate-version.sh' 2>&1
	"
}

# =============================================================================
# Floating tag tests
# =============================================================================

@test "calculate-version: skips floating tag and uses semver tag" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "v0.1.0"
		# Simulate floating tag created by update-floating-tag.sh
		git tag -fa "v0" "v0.1.0" -m "Release v0 (latest: v0.1.0)"
		git commit -q --allow-empty -m "feat: new feature"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=0.1.0"
	assert_line --partial "next-version=0.2.0"
	assert_line --partial "bump-type=minor"
	assert_line --partial "release-needed=true"
}

@test "calculate-version: handles multiple floating tags" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: first"
		git tag "v0.1.0"
		git tag -fa "v0" "v0.1.0" -m "Release v0 (latest: v0.1.0)"

		git commit -q --allow-empty -m "feat: second"
		git tag "v1.0.0"
		git tag -fa "v1" "v1.0.0" -m "Release v1 (latest: v1.0.0)"

		git commit -q --allow-empty -m "fix: bugfix"
	)

	run_calculate_version "major"
	assert_success
	assert_line --partial "current-version=1.0.0"
	assert_line --partial "next-version=1.0.1"
	assert_line --partial "bump-type=patch"
}

@test "calculate-version: works with no tags at all" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: first feature"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=0.0.0"
	assert_line --partial "next-version=0.1.0"
	assert_line --partial "bump-type=minor"
	assert_line --partial "release-needed=true"
}

@test "calculate-version: works with only semver tags (no floating)" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial"
		git tag "v1.0.0"
		git commit -q --allow-empty -m "feat: new feature"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=1.0.0"
	assert_line --partial "next-version=1.1.0"
	assert_line --partial "bump-type=minor"
	assert_line --partial "release-needed=true"
}

@test "calculate-version: skips a newer checkpoint prerelease tag and bumps from the stable one" {
	# A checkpoint tag (v0.1.1a4) sorts above v0.1.0 in git's version sort; the
	# next release must still be computed from the stable tag.
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "v0.1.0"
		git commit -q --allow-empty -m "ci(release): checkpoint prerelease 0.1.1a4"
		git tag "v0.1.1a4"
		git tag "v0.1.1rc1"
		git commit -q --allow-empty -m "fix: a bug"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=0.1.0"
	assert_line --partial "next-version=0.1.1"
	assert_line --partial "release-needed=true"
}

# =============================================================================
# Several tag families in one repository (#1870)
# =============================================================================
#
# The automatic calculation bumps from the newest stable vX.Y.Z (or bare
# X.Y.Z) tag whatever tag-prefix the caller sets: it follows a family's own
# tags only for the default prefix v. docs/reusable-workflows.md says so;
# these tests hold both halves of that sentence.

@test "calculate-version: CLI (v) tags beside a newer tag of another family: the CLI version comes from the v tags" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "v1.2.0"
		git commit -q --allow-empty -m "feat: an action"
		git tag "actions-v7.0.0"
		git commit -q --allow-empty -m "feat: a CLI feature"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=1.2.0"
	assert_line --partial "next-version=1.3.0"
	refute_output --partial "version=7."
}

@test "calculate-version: another family's tag after the last v tag does not shorten the CLI range" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "v1.2.0"
		git commit -q --allow-empty -m "fix: a CLI fix"
		# Tagged for the Actions family on the commit of the CLI fix.
		git tag "actions-v7.0.1"
		git commit -q --allow-empty -m "docs: nothing releasable"
	)

	# Read from actions-v7.0.1 the range would hold no releasable commit.
	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=1.2.0"
	assert_line --partial "next-version=1.2.1"
	assert_line --partial "release-needed=true"
}

@test "calculate-version: a custom tag prefix is not followed: the version is still computed from the v tags" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "v1.2.0"
		git tag "actions-v7.0.0"
		git commit -q --allow-empty -m "feat: an action"
	)

	# What a caller with tag-prefix: actions-v gets from the automatic bump,
	# with the prefix in the environment or not: 1.3.0, never 7.1.0.
	run bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_OUTPUT='$GITHUB_OUTPUT'
		export MAX_BUMP=minor FROM_REF= TO_REF=HEAD TAG_PREFIX=actions-v
		'$PROJECT_ROOT/scripts/ci/release/calculate-version.sh' 2>&1
	"
	assert_success
	assert_line --partial "current-version=1.2.0"
	assert_line --partial "next-version=1.3.0"
	refute_output --partial "7.1.0"
}

@test "calculate-version: with only another family's tags the automatic bump starts from 0.0.0" {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO"
		git commit -q --allow-empty -m "feat: initial feature"
		git tag "actions-v7.0.0"
		git commit -q --allow-empty -m "fix: a bug"
	)

	run_calculate_version "minor"
	assert_success
	assert_line --partial "current-version=0.0.0"
	refute_output --partial "next-version=7."
}

@test "calculate-version: an unreadable history fails, it is not 'nothing to release'" {
	setup_mock_git_repo
	run bash -c "cd '$MOCK_GIT_REPO' && FROM_REF=v9.9.9 \
		'$PROJECT_ROOT/scripts/ci/release/calculate-version.sh' 2>&1"
	assert_failure
	assert_output --partial "Could not read the commits"
	refute_output --partial "release-needed="
}


@test "calculate-version: git log failure after a readable range fails the run" {
	setup_mock_git_repo
	git -C "$MOCK_GIT_REPO" tag v1.0.0
	add_commit "feat: something to release"
	export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=log.date GIT_CONFIG_VALUE_0=bad-date-format
	run_calculate_version
	assert_failure
	assert_output --partial "git log"
	assert_output --partial "v1.0.0..HEAD"
	assert_output --partial "bad-date-format"
	refute_output --partial "fetch-depth: 0"
	refute_output --partial "release-needed="
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "calculate-version: a failed tag lookup cannot reset the release to zero" {
	setup_mock_git_repo
	add_commit "feat: new option"
	export GIT_DIR="$BATS_TEST_TMPDIR/missing"
	run_calculate_version
	assert_failure
	assert_output --partial "git tag"
	refute_output --partial "release-needed="
}
