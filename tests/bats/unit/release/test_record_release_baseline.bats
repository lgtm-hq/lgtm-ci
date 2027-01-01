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

@test "another tag prefix reads its own family, slash included, when the version is given (bump: explicit)" {
	rs_land_tag cli/v2.3.0
	rs_sync_work
	run_record TAG_PREFIX=cli/v BUMP_MODE=explicit
	assert_success
	assert_line "baseline=cli/v2.3.0@$(rs_remote_tip)"
}

# --- the tag the automatic version is computed from ---------------------------
#
# calculate-version.sh starts at the newest stable tag named vX.Y.Z or bare
# X.Y.Z, whatever tag-prefix is. The baseline is that tag only when it is
# also the family's newest; any other combination is refused.

failure_reason() {
	sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
}

# The tag calculate-version.sh starts from in the run's checkout, by its own
# function.
calculation_tag() {
	(cd "$RS_WORK" && bash -c 'source "$0/log.sh"; source "$0/github.sh"; source "$0/release.sh"; latest_stable_tag HEAD' \
		"${PROJECT_ROOT}/scripts/ci/lib")
}

@test "the default prefix with v tags: the baseline is the tag the calculation starts from" {
	run_record
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
	assert_equal "$(calculation_tag)" "v1.0.0"
}

@test "custom prefix beside v tags with the automatic bump: refused, never assumed to match" {
	rs_land_tag cli/v2.3.0
	rs_sync_work
	run_record TAG_PREFIX=cli/v
	assert_failure
	assert_output --partial "::error title=release baseline unsupported::the automatic version is computed from v1.0.0@${FIRST}"
	assert_output --partial "the newest release tag with tag-prefix 'cli/v' is cli/v2.3.0@$(rs_remote_tip)"
	assert_output --partial "bump: explicit"
	refute_output --partial "baseline="
	assert_equal "$(failure_reason)" "release-baseline-unsupported"
	# The calculation would indeed have started from the other family's tag.
	assert_equal "$(calculation_tag)" "v1.0.0"
}

@test "custom prefix with no tag of its own beside v tags: refused, not recorded as none" {
	run_record TAG_PREFIX=actions-v
	assert_failure
	assert_output --partial "::error title=release baseline unsupported::"
	assert_output --partial "tag-prefix 'actions-v' is none"
	refute_output --partial "baseline="
}

@test "custom prefix in a repository without any version tag: none for both, recorded" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_sync_work
	run_record TAG_PREFIX=cli/v
	assert_success
	assert_line "baseline=none"
	assert_equal "$(calculation_tag)" ""
}

@test "the default prefix where the only version tag is bare: refused, not recorded as none" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_land_tag 1.0.0 "$FIRST"
	rs_sync_work
	run_record
	assert_failure
	assert_output --partial "::error title=release baseline unsupported::the automatic version is computed from 1.0.0@${FIRST}"
	assert_output --partial "tag-prefix 'v' is none"
	refute_output --partial "baseline="
	assert_equal "$(calculation_tag)" "1.0.0"
}

@test "the default prefix with a bare tag beside v tags: the calculation starts from the v tag, and so does the baseline" {
	# A bare tag with a higher version does not win: v names sort first.
	rs_land_tag 7.0.0
	rs_sync_work
	assert_equal "$(calculation_tag)" "v1.0.0"
	run_record
	assert_success
	assert_line "baseline=v1.0.0@${FIRST}"
}

@test "an empty prefix (bare tags) with bare tags only: the baseline is the bare tag the calculation starts from" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_land_tag 1.0.0 "$FIRST"
	rs_sync_work
	run_record TAG_PREFIX=
	assert_success
	assert_line "baseline=1.0.0@${FIRST}"
	assert_equal "$(calculation_tag)" "1.0.0"
}

@test "an empty prefix beside v tags: the calculation starts from the v tag: refused" {
	rs_land_tag 1.5.0
	rs_sync_work
	run_record TAG_PREFIX=
	assert_failure
	assert_output --partial "::error title=release baseline unsupported::the automatic version is computed from v1.0.0@${FIRST}"
	assert_output --partial "tag-prefix '' is 1.5.0@$(rs_remote_tip)"
}

@test "bump: explicit reads no calculation tag: a bare-only repository with the default prefix records none" {
	git -C "$RS_REMOTE" tag -d v1.0.0 >/dev/null
	rs_land_tag 1.0.0 "$FIRST"
	rs_sync_work
	run_record BUMP_MODE=explicit
	assert_success
	assert_line "baseline=none"
	# Never empty: the workflow takes that for tooling older than itself.
	assert_line "calculation=none"
}

@test "an unknown bump mode is refused" {
	run_record BUMP_MODE=guess
	assert_failure
	assert_output --partial "::error title=bump mode unknown::bump 'guess' is not supported"
	refute_output --partial "baseline="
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

@test "#2219 with two tags that differ each is recorded, and nothing is refused" {
	rs_land_tag cli-v3.0.0
	rs_sync_work
	run_record TAG_PREFIX=cli-v ONE_TAG=false
	assert_success
	assert_line "baseline=cli-v3.0.0@$(rs_remote_tip)"
	assert_line "calculation=v1.0.0@${FIRST}"
	# The same with a release window or supersede is refused, as before.
	run_record TAG_PREFIX=cli-v
	assert_failure
	assert_output --partial "::error title=release baseline unsupported::"
}

@test "#2219 the tag the version starts at has moved on since prepare computed: red" {
	rs_land_tag cli-v3.0.0
	rs_land_tag v1.4.0
	rs_sync_work
	run_record TAG_PREFIX=cli-v ONE_TAG=false EXPECTED_BASELINE="cli-v3.0.0@$(rs_remote_tip)" EXPECTED_CALCULATION="v1.0.0@${FIRST}"
	assert_failure
	assert_output --partial "::error title=release baseline changed::the tag the version starts at was v1.0.0@${FIRST} when the prepare job computed the version and is v1.4.0@$(rs_remote_tip) now"
}
