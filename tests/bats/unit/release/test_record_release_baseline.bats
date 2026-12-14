#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for record-release-baseline.sh (#1870): the release tag and
# commit a version-PR run computes from, recorded so the revalidation can
# tell a release that was tagged in between.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/record-release-baseline.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
	FIRST="$(git -C "$RS_REMOTE" rev-parse 'v1.0.0^{commit}')"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_record() {
	run env "$@" bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

@test "records the newest stable tag reachable from the base and the commit it peels to" {
	run_record
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
	run grep -c "^baseline=v1.0.0@${FIRST}$" "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "an annotated tag is recorded by the commit it peels to, not by the tag object" {
	(
		cd "$RS_OTHER" || exit 1
		git tag -a -m "release" v1.1.0 origin/main
		git push -q origin v1.1.0
	)
	rs_sync_work
	run_record
	assert_success
	assert_line "baseline=v1.1.0@$(rs_remote_tip)"
}

@test "no release tag is recorded as none, not as an empty value" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_sync_work
	run_record
	assert_success
	assert_line "baseline=none"
}

@test "prerelease, floating and other families' tags are not the baseline" {
	rs_land_tag v1.1.0-rc.1
	rs_land_tag v1
	rs_land_tag actions-v9.0.0
	rs_sync_work
	run_record
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
}

@test "a tag on a commit the base does not contain is not the baseline" {
	(
		cd "$RS_OTHER" || exit 1
		git checkout -q -b elsewhere "$FIRST"
		git commit -q --allow-empty -m "feat: on another line"
		git tag v3.0.0
		git push -q origin v3.0.0
		git checkout -q main
	)
	rs_sync_work
	run_record
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
}

@test "another tag prefix reads its own family, slash included" {
	rs_land_tag cli/v2.3.0
	rs_sync_work
	run_record TAG_PREFIX=cli/v
	assert_success
	assert_line "baseline=cli/v2.3.0@$(rs_remote_tip)"
}

@test "the baseline prepare recorded still holds: recorded again, green" {
	run_record EXPECTED_BASELINE="v1.0.0@${FIRST}"
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
}

@test "a release tagged since prepare computed: red before anything is built" {
	rs_land "chore(release): version 1.0.1 (#41)"
	rs_land_tag v1.0.1
	rs_sync_work
	run_record EXPECTED_BASELINE="v1.0.0@${FIRST}"
	assert_failure
	assert_output --partial "::error title=release baseline changed::the newest v release tag was v1.0.0@${FIRST} when the prepare job computed the version and is v1.0.1@$(rs_remote_tip) now"
	assert_output --partial "Re-run all jobs of this run"
	refute_output --partial "baseline="
	run grep -c '^failure-reason=release-baseline-changed$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "prepare saw no tag and one exists now: red" {
	run_record EXPECTED_BASELINE=none
	assert_failure
	assert_output --partial "::error title=release baseline changed::the newest v release tag was none"
}

@test "a baseline handed over in another form is red" {
	run_record EXPECTED_BASELINE="v1.0.0"
	assert_failure
	assert_output --partial "::error title=release baseline unreadable::"
}

@test "a shallow checkout cannot tell which tags the base contains: red" {
	local shallow="${BATS_TEST_TMPDIR}/shallow"
	git clone -q --depth 1 "file://${RS_REMOTE}" "$shallow"
	run env bash -c 'cd "$1" && "$0" 2>&1' "$SCRIPT" "$shallow"
	assert_failure
	assert_output --partial "::error title=history incomplete::"
}

@test "it reads only: no ref on origin or in the checkout changes" {
	local before_remote before_local
	before_remote="$(git -C "$RS_REMOTE" for-each-ref)"
	before_local="$(git -C "$RS_WORK" for-each-ref)"
	run_record
	assert_success
	assert_equal "$(git -C "$RS_REMOTE" for-each-ref)" "$before_remote"
	assert_equal "$(git -C "$RS_WORK" for-each-ref)" "$before_local"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}
