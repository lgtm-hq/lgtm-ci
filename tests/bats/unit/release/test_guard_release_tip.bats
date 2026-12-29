#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the RELEASE_TIP_CHECK classification in
# scripts/ci/release/guard-release-commit.sh (#910), on real git history.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/guard-release-commit.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Sync the run's checkout to origin/main with tags, then run the guard.
run_guard_at_tip() {
	git -C "$RS_WORK" fetch -q --prune origin "+refs/heads/main:refs/remotes/origin/main" "+refs/tags/*:refs/tags/*"
	git -C "$RS_WORK" checkout -q --detach origin/main
	run bash -c 'cd "$RS_WORK" && RELEASE_TIP_CHECK=true TAG_PREFIX=v "$0" 2>&1' "$SCRIPT"
}

@test "case 6 release commit at the tip, untagged, the only one for its version: green skip" {
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0 (#12)"
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=true"
	assert_line "release-reason=release-pending"
	assert_output --partial "docs/contract/release-state.md#release-commit-without-a-tag"
}

@test "case 7 release commit at the tip, tag on that commit: green skip" {
	rs_land "chore(release): version 1.1.0"
	rs_land_tag v1.1.0
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=true"
	assert_line "release-reason=already-tagged"
}

@test "case 8 late duplicate release commit: does not skip, next version is computed from the tip" {
	rs_land "chore(release): version 1.1.0"
	rs_land_tag v1.1.0
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=false"
	assert_line "release-reason=late-duplicate"
	assert_output --partial "::notice title=late duplicate release commit::"
	run bash -c 'cd "$RS_WORK" && MAX_BUMP=minor "$0" 2>&1' "${PROJECT_ROOT}/scripts/ci/release/calculate-version.sh"
	assert_success
	assert_line "next-version=1.2.0"
}

@test "case 9 ambiguous release: two untagged release commits for one version fail red with the re-run instruction" {
	rs_land "chore(release): version 1.1.0"
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	run_guard_at_tip
	assert_failure
	assert_output --partial "::error title=ambiguous release::"
	# Fix round 1 (consumer point 2): "all jobs", so prepare recomputes.
	assert_output --partial "Re-run all jobs of this run once tag v1.1.0 exists"
	refute_output --partial "is-release-commit="
}

@test "case 9 recovery: re-running after the tag lands on the first release commit computes the next version" {
	rs_land "chore(release): version 1.1.0"
	local first
	first="$(rs_remote_tip)"
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	rs_land_tag v1.1.0 "$first"
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=false"
	assert_line "release-reason=late-duplicate"
}

@test "divergent release tag: a tag outside the tip's history fails red" {
	(cd "$RS_OTHER" && git checkout -q --detach v1.0.0 && git commit -q --allow-empty -m side &&
		git tag v1.1.0 && git push -q origin v1.1.0 && git checkout -q main)
	rs_land "chore(release): version 1.1.0"
	run_guard_at_tip
	assert_failure
	assert_output --partial "::error title=divergent release tag::"
}

@test "custom skip pattern that is not a version title keeps today's skip" {
	rs_land "chore(release): prepare 1.1.0"
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=true"
	assert_line "release-reason=skip-pattern"
}

@test "case 11 ordinary tip: no release-reason classification and no skip" {
	rs_land "docs: wording"
	run_guard_at_tip
	assert_success
	assert_line "is-release-commit=false"
	refute_output --partial "release-reason="
}

@test "without RELEASE_TIP_CHECK a late duplicate still skips as before" {
	rs_land "chore(release): version 1.1.0"
	rs_land_tag v1.1.0
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	git -C "$RS_WORK" fetch -q origin "+refs/heads/main:refs/remotes/origin/main" "+refs/tags/*:refs/tags/*"
	git -C "$RS_WORK" checkout -q --detach origin/main
	run bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
	assert_success
	assert_line "is-release-commit=true"
	refute_output --partial "release-reason="
}

# --- fix round 1 -------------------------------------------------------------

@test "fix round 1 (Sol 6): shallow history fails red instead of a green release-pending" {
	rs_land "chore(release): version 1.1.0"
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	git clone -q --depth 1 "file://${RS_REMOTE}" "${BATS_TEST_TMPDIR}/shallow"
	run bash -c 'cd "$BATS_TEST_TMPDIR/shallow" && RELEASE_TIP_CHECK=true TAG_PREFIX=v "$0" 2>&1' "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=history incomplete::"
	refute_output --partial "is-release-commit="
}

@test "fix round 1 (Sol 6): a release tag that does not point at a commit fails red" {
	(cd "$RS_OTHER" && git tag v1.1.0 "$(git hash-object -w file.txt)" && git push -q origin v1.1.0)
	rs_land "chore(release): version 1.1.0"
	run_guard_at_tip
	assert_failure
	assert_output --partial "::error title=release tag unreadable::"
}

@test "fix round 1 (Sol 6): a failing history read fails red, never 'no other release commit'" {
	rs_land "chore(release): version 1.1.0"
	git -C "$RS_WORK" fetch -q --prune origin "+refs/heads/main:refs/remotes/origin/main" "+refs/tags/*:refs/tags/*"
	git -C "$RS_WORK" checkout -q --detach origin/main
	mkdir -p "${BATS_TEST_TMPDIR}/shim"
	cat >"${BATS_TEST_TMPDIR}/shim/git" <<'SHIM'
#!/usr/bin/env bash
for arg in "$@"; do
	[[ "$arg" == "--format=%H %s" ]] && { echo "fatal: simulated history read error" >&2; exit 128; }
done
exec "$REAL_GIT" "$@"
SHIM
	chmod +x "${BATS_TEST_TMPDIR}/shim/git"
	run env REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/shim:$PATH" RELEASE_TIP_CHECK=true TAG_PREFIX=v \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=history unreadable::"
	refute_output --partial "release-pending"
}

@test "fix round 1 (merge DAG): an untagged release commit on a merged side branch makes the tip ambiguous" {
	rs_land_side_merge v1.0.0 "chore(release): version 1.1.0" >/dev/null
	rs_land "feat: change A"
	rs_land "chore(release): version 1.1.0"
	run_guard_at_tip
	assert_failure
	assert_output --partial "::error title=ambiguous release::"
	assert_output --partial "Re-run all jobs of this run once tag v1.1.0 exists"
}

@test "fix round 1: the release commit at the root of history is classified without error" {
	rm -rf "${BATS_TEST_TMPDIR}/root"
	git init -q "${BATS_TEST_TMPDIR}/root"
	git -C "${BATS_TEST_TMPDIR}/root" commit -q --allow-empty -m "chore(release): version 0.1.0"
	run bash -c 'cd "$BATS_TEST_TMPDIR/root" && RELEASE_TIP_CHECK=true TAG_PREFIX=v "$0" 2>&1' "$SCRIPT"
	assert_success
	assert_line "release-reason=release-pending"
}
