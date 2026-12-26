#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/update-floating-tag.sh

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

# Create an annotated release tag in the mock repo
# Usage: create_release_tag "v1.2.3"
create_release_tag() {
	local tag="$1"
	git -C "$MOCK_GIT_REPO" tag -a "$tag" -m "Release $tag"
}

run_update_floating_tag() {
	local tag="$1"
	shift
	(
		cd "$MOCK_GIT_REPO" || exit 1
		env TAG="$tag" PUSH=false "$@" \
			bash "${PROJECT_ROOT}/scripts/ci/release/update-floating-tag.sh"
	)
}

# Add a bare origin remote to the mock repo
# Usage: setup_bare_remote
setup_bare_remote() {
	BARE_REMOTE="${BATS_TEST_TMPDIR}/remote.git"
	git init -q --bare "$BARE_REMOTE"
	git -C "$MOCK_GIT_REPO" remote add origin "$BARE_REMOTE"
}

run_update_floating_tag_push() {
	local tag="$1"
	shift
	(
		cd "$MOCK_GIT_REPO" || exit 1
		env TAG="$tag" PUSH=true PUSH_RETRY_DELAY=0 "$@" \
			bash "${PROJECT_ROOT}/scripts/ci/release/update-floating-tag.sh"
	)
}

# Install a pre-receive hook on the bare remote that rejects the first
# N pushes, then accepts (simulates transient GitHub ref-update errors)
# Usage: fail_remote_pushes <count>
fail_remote_pushes() {
	local count="$1"
	local counter_file="${BATS_TEST_TMPDIR}/push-failures"
	echo 0 >"$counter_file"
	cat >"${BARE_REMOTE}/hooks/pre-receive" <<EOF
#!/usr/bin/env bash
n=\$(cat "$counter_file")
if [ "\$n" -lt "$count" ]; then
	echo \$((n + 1)) >"$counter_file"
	echo "fatal error in commit_refs" >&2
	exit 1
fi
exit 0
EOF
	chmod +x "${BARE_REMOTE}/hooks/pre-receive"
}

# Make another writer push <refspec...> to the remote after the script has read
# origin and before its own "git push" starts. A pre-push hook is too late: git
# has already read the remote refs, so even a plain --force would be rejected.
# Usage: race_before_push <refspec...>, then run with PATH="$RACE_PATH"
race_before_push() {
	local bin="${BATS_TEST_TMPDIR}/race-bin"
	local real_git
	real_git=$(command -v git)
	mkdir -p "$bin"
	cat >"${bin}/git" <<EOF
#!/usr/bin/env bash
if [[ "\${1:-}" == "push" && ! -e "${BATS_TEST_TMPDIR}/raced" ]]; then
	touch "${BATS_TEST_TMPDIR}/raced"
	"$real_git" push -q "$BARE_REMOTE" $* || exit 99
fi
exec "$real_git" "\$@"
EOF
	chmod +x "${bin}/git"
	RACE_PATH="${bin}:${PATH}"
}

@test "update-floating-tag: creates floating tag for release" {
	create_release_tag "v1.2.3"

	run run_update_floating_tag "v1.2.3"

	assert_success
	assert_output --partial "floating-tag=v1"
	assert_output --partial "source-tag=v1.2.3"
	git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/v1
}

@test "update-floating-tag: floating tag is annotated" {
	create_release_tag "v1.2.3"

	run run_update_floating_tag "v1.2.3"
	assert_success

	run git -C "$MOCK_GIT_REPO" cat-file -t refs/tags/v1
	assert_success
	assert_output "tag"
}

@test "update-floating-tag: floating tag points at commit, not nested tag" {
	create_release_tag "v1.2.3"

	run run_update_floating_tag "v1.2.3"
	assert_success

	# The immediate target of the annotated floating tag must be a commit,
	# not the release tag object (regression test for nested tags, #373)
	run bash -c "git -C '$MOCK_GIT_REPO' cat-file tag refs/tags/v1 | grep '^type '"
	assert_success
	assert_output "type commit"

	local target_type
	target_type=$(git -C "$MOCK_GIT_REPO" cat-file -t "$(git -C "$MOCK_GIT_REPO" rev-parse 'v1^{}')")
	assert_equal "commit" "$target_type"
}

@test "update-floating-tag: floating tag dereferences to release commit" {
	create_release_tag "v1.2.3"

	run run_update_floating_tag "v1.2.3"
	assert_success

	local floating_commit release_commit
	floating_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1^{}')
	release_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1.2.3^{}')
	assert_equal "$release_commit" "$floating_commit"
}

@test "update-floating-tag: force-updates existing floating tag to new release" {
	create_release_tag "v1.2.3"
	run run_update_floating_tag "v1.2.3"
	assert_success

	# New commit and new release tag
	(
		cd "$MOCK_GIT_REPO" || exit 1
		echo "update" >>README.md
		git add README.md
		git commit -q -m "feat: another change"
	)
	create_release_tag "v1.3.0"

	run run_update_floating_tag "v1.3.0"
	assert_success

	local floating_commit release_commit
	floating_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1^{}')
	release_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1.3.0^{}')
	assert_equal "$release_commit" "$floating_commit"

	run bash -c "git -C '$MOCK_GIT_REPO' cat-file tag refs/tags/v1 | grep '^type '"
	assert_success
	assert_output "type commit"
}

@test "update-floating-tag: fails on invalid semver tag" {
	run run_update_floating_tag "not-a-version"

	assert_failure
	assert_output --partial "Invalid semver tag"
}

@test "update-floating-tag: pushes floating tag to origin" {
	setup_bare_remote
	create_release_tag "v1.2.3"

	run run_update_floating_tag_push "v1.2.3"

	assert_success
	assert_output --partial "Pushed floating tag: v1"

	local remote_commit release_commit
	remote_commit=$(git -C "$BARE_REMOTE" rev-parse 'v1^{}')
	release_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1.2.3^{}')
	assert_equal "$release_commit" "$remote_commit"
}

@test "update-floating-tag: skips push when remote floating tag already current (rerun)" {
	setup_bare_remote
	create_release_tag "v1.2.3"

	run run_update_floating_tag_push "v1.2.3"
	assert_success

	run run_update_floating_tag_push "v1.2.3"
	assert_success
	assert_output --partial "skipping push"
}

@test "update-floating-tag: retries transient push failure then succeeds" {
	setup_bare_remote
	create_release_tag "v1.2.3"
	fail_remote_pushes 2

	run run_update_floating_tag_push "v1.2.3"

	assert_success
	assert_output --partial "retrying"
	assert_output --partial "Pushed floating tag: v1"

	local remote_commit release_commit
	remote_commit=$(git -C "$BARE_REMOTE" rev-parse 'v1^{}')
	release_commit=$(git -C "$MOCK_GIT_REPO" rev-parse 'v1.2.3^{}')
	assert_equal "$release_commit" "$remote_commit"
}

@test "update-floating-tag: fails after exhausting push attempts" {
	setup_bare_remote
	create_release_tag "v1.2.3"
	fail_remote_pushes 99

	run run_update_floating_tag_push "v1.2.3" PUSH_MAX_ATTEMPTS=3

	assert_failure
	assert_output --partial "after 3 attempts"
}

@test "update-floating-tag: writes GitHub Actions outputs" {
	create_release_tag "v2.0.0"

	run run_update_floating_tag "v2.0.0"

	assert_success
	assert_file_contains "$GITHUB_OUTPUT" "floating-tag=v2"
	assert_file_contains "$GITHUB_OUTPUT" "source-tag=v2.0.0"
}

# =============================================================================
# Tests: the floating tag never moves backwards (#2052)
# =============================================================================

# Add a commit and tag it as a release
# Usage: add_release "v1.3.0"
add_release() {
	git -C "$MOCK_GIT_REPO" commit -q --allow-empty -m "release $1"
	create_release_tag "$1"
}

# Print the commit a tag dereferences to
# Usage: tag_commit <repo> <tag>
tag_commit() {
	git -C "$1" rev-parse "refs/tags/$2^{commit}"
}

@test "update-floating-tag: rerun of an older release keeps the newer floating tag" {
	create_release_tag "v1.2.3"
	add_release "v1.3.0"
	run run_update_floating_tag "v1.3.0"
	assert_success

	run run_update_floating_tag "v1.2.3"

	assert_success
	assert_output --partial "the newer release v1.3.0 exists"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.3.0)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

@test "update-floating-tag: a newer release known only to origin blocks the push" {
	setup_bare_remote
	create_release_tag "v1.2.3"
	add_release "v1.3.0"
	run run_update_floating_tag_push "v1.3.0"
	assert_success
	git -C "$MOCK_GIT_REPO" push -q origin refs/tags/v1.3.0
	git -C "$MOCK_GIT_REPO" tag -d v1 v1.3.0

	run run_update_floating_tag_push "v1.2.3"

	assert_success
	assert_output --partial "the newer release v1.3.0 exists"
	refute_output --partial "Pushed floating tag"
	assert_equal "$(tag_commit "$BARE_REMOTE" v1.3.0)" "$(tag_commit "$BARE_REMOTE" v1)"
	run git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/v1
	assert_failure
}

@test "update-floating-tag: versions are compared numerically" {
	create_release_tag "v1.9.0"
	add_release "v1.10.0"

	run run_update_floating_tag "v1.9.0"
	assert_success
	assert_output --partial "the newer release v1.10.0 exists"

	run run_update_floating_tag "v1.10.0"
	assert_success
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.10.0)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

@test "update-floating-tag: other majors, prereleases and prefixes do not block" {
	create_release_tag "v1.2.3"
	local tag
	for tag in v2.0.0 v10.0.0 v1.3.0-rc.1 v1.4.0rc1 v1.5 pkg-v1.9.0; do
		add_release "$tag"
	done

	run run_update_floating_tag "v1.2.3"

	assert_success
	refute_output --partial "not moved"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.2.3)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

@test "update-floating-tag: a newer release with build metadata blocks" {
	create_release_tag "v1.2.3"
	add_release "v1.3.0+build.1"

	run run_update_floating_tag "v1.2.3"

	assert_success
	assert_output --partial "the newer release v1.3.0+build.1 exists"
	run git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/v1
	assert_failure
}

@test "update-floating-tag: a custom prefix compares only its own releases" {
	create_release_tag "pkg-v1.2.3"
	add_release "v1.9.0"

	run run_update_floating_tag "pkg-v1.2.3" TAG_PREFIX=pkg-v
	assert_success
	refute_output --partial "not moved"

	add_release "pkg-v1.3.0"
	run run_update_floating_tag "pkg-v1.2.3" TAG_PREFIX=pkg-v
	assert_success
	assert_output --partial "the newer release pkg-v1.3.0 exists"
}

@test "update-floating-tag: a concurrent newer release is not overwritten" {
	setup_bare_remote
	create_release_tag "v1.2.3"
	git -C "$MOCK_GIT_REPO" commit -q --allow-empty -m "release v1.3.0"
	git -C "$MOCK_GIT_REPO" tag next
	race_before_push next:refs/tags/v1.3.0 next:refs/tags/v1

	run run_update_floating_tag_push "v1.2.3" PATH="$RACE_PATH"

	assert_success
	assert_output --partial "retrying"
	assert_output --partial "the newer release v1.3.0 exists"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" next)" "$(tag_commit "$BARE_REMOTE" v1)"
}

@test "update-floating-tag: fails when origin cannot be read" {
	git -C "$MOCK_GIT_REPO" remote add origin "${BATS_TEST_TMPDIR}/missing.git"
	create_release_tag "v1.2.3"

	run run_update_floating_tag_push "v1.2.3" PUSH_MAX_ATTEMPTS=2

	assert_failure
	assert_output --partial "after 2 attempts"
	run git -C "$MOCK_GIT_REPO" rev-parse --verify refs/tags/v1
	assert_failure
}

@test "update-floating-tag: versions with leading zeros are not releases" {
	create_release_tag "v1.2.3"
	local tag
	for tag in v1.03.0 v1.3.00 v01.3.0; do
		add_release "$tag"
	done

	run run_update_floating_tag "v1.2.3"

	assert_success
	refute_output --partial "not moved"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.2.3)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

# =============================================================================
# Tests: prereleases follow SemVer precedence and never replace a stable release
# =============================================================================

@test "update-floating-tag: rerun of rc.1 does not overwrite rc.2" {
	setup_bare_remote
	create_release_tag "v1.3.0-rc.1"
	add_release "v1.3.0-rc.2"
	run run_update_floating_tag_push "v1.3.0-rc.2"
	assert_success
	git -C "$MOCK_GIT_REPO" push -q origin refs/tags/v1.3.0-rc.2
	git -C "$MOCK_GIT_REPO" tag -d v1 v1.3.0-rc.2

	run run_update_floating_tag_push "v1.3.0-rc.1"

	assert_success
	assert_output --partial "the newer release v1.3.0-rc.2 exists"
	refute_output --partial "Pushed floating tag"
	assert_equal "$(tag_commit "$BARE_REMOTE" v1.3.0-rc.2)" "$(tag_commit "$BARE_REMOTE" v1)"
}

@test "update-floating-tag: prerelease numbers beyond 64 bits do not wrap" {
	setup_bare_remote
	local older newer
	# 2^63 wraps negative and 2^64+1 wraps to 1 in Bash arithmetic.
	for pair in "1 9223372036854775808" "2 18446744073709551617"; do
		read -r older newer <<<"$pair"
		add_release "v1.3.0-rc.${older}"
		add_release "v1.3.0-rc.${newer}"
		run run_update_floating_tag_push "v1.3.0-rc.${newer}"
		assert_success

		run run_update_floating_tag_push "v1.3.0-rc.${older}"

		assert_success
		assert_output --partial "the newer release v1.3.0-rc.${newer} exists"
		refute_output --partial "Pushed floating tag"
		assert_equal "$(tag_commit "$MOCK_GIT_REPO" "v1.3.0-rc.${newer}")" \
			"$(tag_commit "$BARE_REMOTE" v1)"
	done
}

@test "update-floating-tag: a concurrent newer prerelease is not overwritten" {
	setup_bare_remote
	create_release_tag "v1.3.0-rc.1"
	git -C "$MOCK_GIT_REPO" commit -q --allow-empty -m "release v1.3.0-rc.2"
	git -C "$MOCK_GIT_REPO" tag next
	race_before_push next:refs/tags/v1.3.0-rc.2 next:refs/tags/v1

	run run_update_floating_tag_push "v1.3.0-rc.1" PATH="$RACE_PATH"

	assert_success
	assert_output --partial "retrying"
	assert_output --partial "the newer release v1.3.0-rc.2 exists"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" next)" "$(tag_commit "$BARE_REMOTE" v1)"
}

@test "update-floating-tag: newer prereleases move the floating tag in SemVer order" {
	local tag
	for tag in v1.3.0-alpha v1.3.0-rc.2 v1.3.0-rc.10 v1.4.0-alpha; do
		add_release "$tag"
		run run_update_floating_tag "$tag"
		assert_success
		assert_equal "$(tag_commit "$MOCK_GIT_REPO" "$tag")" "$(tag_commit "$MOCK_GIT_REPO" v1)"
	done

	run run_update_floating_tag "v1.3.0-rc.10"
	assert_success
	assert_output --partial "the newer release v1.4.0-alpha exists"
}

@test "update-floating-tag: a prerelease never replaces a stable release" {
	create_release_tag "v1.2.3"
	run run_update_floating_tag "v1.2.3"
	assert_success
	add_release "v1.3.0-rc.1"

	run run_update_floating_tag "v1.3.0-rc.1"

	assert_success
	assert_output --partial "the stable release v1.2.3 outranks a prerelease"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.2.3)" "$(tag_commit "$MOCK_GIT_REPO" v1)"

	add_release "v1.3.0"
	run run_update_floating_tag "v1.3.0-rc.1"

	assert_success
	assert_output --partial "the newer release v1.3.0 exists"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.2.3)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

@test "update-floating-tag: a stable release replaces a prerelease with a higher version" {
	add_release "v1.3.0-rc.1"
	run run_update_floating_tag "v1.3.0-rc.1"
	assert_success
	add_release "v1.2.4"

	run run_update_floating_tag "v1.2.4"

	assert_success
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.2.4)" "$(tag_commit "$MOCK_GIT_REPO" v1)"
}

@test "update-floating-tag: replaces an annotated floating tag after a stale lease" {
	setup_bare_remote
	create_release_tag "v1.2.3"
	run run_update_floating_tag_push "v1.2.3"
	assert_success
	git -C "$MOCK_GIT_REPO" commit -q --allow-empty -m "unreleased"
	git -C "$MOCK_GIT_REPO" tag -a other -m "other writer"
	add_release "v1.3.0"
	# Another writer re-annotates v1.
	race_before_push +refs/tags/other:refs/tags/v1

	run run_update_floating_tag_push "v1.3.0" PATH="$RACE_PATH"

	assert_success
	assert_output --partial "rejected"
	assert_output --partial "retrying"
	assert_output --partial "Pushed floating tag: v1"
	assert_equal "$(tag_commit "$MOCK_GIT_REPO" v1.3.0)" "$(tag_commit "$BARE_REMOTE" v1)"
	assert_equal "tag" "$(git -C "$BARE_REMOTE" cat-file -t refs/tags/v1)"
}
