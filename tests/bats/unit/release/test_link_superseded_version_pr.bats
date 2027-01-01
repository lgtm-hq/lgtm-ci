#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/link-superseded-version-pr.sh (#1870)
#
# The closing comment of the retired version PR names its replacement. The step is
# never red: a failure is a warning, because the retirement and the
# publication already passed their own checks.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/link-superseded-version-pr.sh"
HEAD_SHA="1111111111111111111111111111111111111111"

setup() {
	setup_temp_dir
	setup_github_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH RS_REPO RS_BOT
	rs_stub_gh
	# The retired PR as GitHub reports it after the close.
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" | jq '.state = "closed"' >"$RS_GH/pr-41.json"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_link() {
	local stub_path="$PATH"
	[[ -d "${BATS_TEST_TMPDIR}/stubs" ]] && stub_path="${BATS_TEST_TMPDIR}/stubs:${stub_path}"
	run env PATH="$stub_path" GH_TOKEN=release-app REPO="$RS_REPO" DEFAULT_BRANCH=main BRANCH_PREFIX=release/v RELEASE_AUTHOR="$RS_BOT" \
		SUPERSEDED_PR=41 SUPERSEDED_VERSION=1.0.1 PR_NUMBER=43 NEXT_VERSION=1.1.0 "$@" \
		bash -c '"$0" 2>&1' "$SCRIPT"
}

# Each comment written or changed after the close.
comments() {
	grep -E '^api -X (POST|PATCH)' "$RS_GH/calls.log" || true
}

# Close the retired PR as revalidate-version-pr.sh does; its branch is at its head.
close_it() {
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" >"$RS_GH/pr-41.json"
	run bash -c 'for lib in log github release_state release_prs; do source "$0/$lib.sh"; done
		rs_remote_branch_head() { echo "$live"; }
		live="$7" rs_close_own_pr "$@"' \
		"${PROJECT_ROOT}/scripts/ci/lib" "$RS_REPO" 41 "$RS_BOT" release/v1.0.1 main \
		"Superseded. Its replacement is published from a branch." "$HEAD_SHA" "$HEAD_SHA"
	assert_success
	: >"$RS_GH/calls.log"
}

MARK="<!-- lgtm-ci:version-pr-closed -->"
SAID="Replaced by #43, the version PR for 1.1.0: the changes on \`main\` need a higher bump than 1.0.1, so this pull request must not merge. Auto-merge was turned off before it was closed."

@test "the closing comment of the retired PR names its replacement, and it is the only one (#2241)" {
	close_it
	run_link
	assert_success
	assert_line "linked=true"
	assert_equal "$(jq -r 'map(.body) | join("\n==\n")' "$RS_GH/comments-41.json")" "$MARK"$'\n'"$SAID"
	# A second run of the step changes nothing more.
	run_link
	assert_line "linked=true"
	assert_equal "$(jq length "$RS_GH/comments-41.json")" 1
}

@test "a PR that GitHub left behind gets the reason that is true of it (#2219, #2241)" {
	rs_pr_json 41 release/v1.1.0 "$HEAD_SHA" | jq '.state = "closed"' >"$RS_GH/pr-41.json"
	jq -n --arg bot "$RS_BOT" --arg body "$MARK"$'\n'"Out of date: GitHub missed a push." \
		'[{id: 901, user: {login: $bot, id: 77}, body: $body}]' >"$RS_GH/comments-41.json"
	run_link SUPERSEDED_VERSION=1.1.0
	assert_success
	assert_line "linked=true"
	assert_equal "$(jq length "$RS_GH/comments-41.json")" 1
	run jq -r '.[0].body' "$RS_GH/comments-41.json"
	assert_line "Replaced by #43, the version PR for 1.1.0: GitHub missed a push to its branch \`release/v1.1.0\`, so this pull request must not merge. Auto-merge was turned off before it was closed."
}

# Stand in for a tool of the script, isolated in stubs/ so it never shadows
# tools used by bats itself (such as rm during teardown_temp_dir).
stand_in() {
	local real
	real="$(command -v "$1")"
	mkdir -p "${BATS_TEST_TMPDIR}/stubs"
	{
		echo '#!/usr/bin/env bash'
		cat
		printf 'exec "%s" "$@"\n' "$real"
	} >"${BATS_TEST_TMPDIR}/stubs/$1"
	chmod +x "${BATS_TEST_TMPDIR}/stubs/$1"
}

@test "without a temporary file the step warns and stays green (#2241)" {
	close_it
	local before
	before="$(cat "$RS_GH/comments-41.json")"
	# The pull request can be read; the next file is the one of this step.
	rm -f "$RS_GH/pr-41.reads"
	stand_in mktemp <<-'CODE'
		[[ ! -f "$RS_GH/pr-41.reads" ]] || exit 1
	CODE
	run_link
	assert_success
	assert_line "linked=false"
	assert_output --partial "::warning title=superseded PR not linked::there is no temporary file for the comment on #41."
	assert_equal "$(cat "$RS_GH/comments-41.json")" "$before"
}

@test "a temporary file that cannot be removed changes nothing, and it is always removed (#2241)" {
	close_it
	# Only the file with the answer of the posting script.
	stand_in rm <<-'CODE'
		for one; do
			[[ -f "$one" ]] && grep -q "^action-taken=" "$one" || continue
			echo "$one" >>"$RS_GH/removed"
			[[ ! -f "$RS_GH/rm.refused" ]] || exit 1
		done
	CODE
	touch "$RS_GH/rm.refused"
	run_link
	assert_success
	assert_line "linked=true"
	assert_equal "$(jq -r '.[0].body' "$RS_GH/comments-41.json")" "$MARK"$'\n'"$SAID"

	# Also when the step gives up.
	rm "$RS_GH/rm.refused" "$RS_GH/removed"
	touch "$RS_GH/viewer.refused"
	run_link
	assert_success
	assert_line "linked=false"
	assert_equal "$(wc -l <"$RS_GH/removed" | tr -d ' ')" 1
	[[ ! -e "$(cat "$RS_GH/removed")" ]]
}

@test "a comment of somebody else with the same first line is left alone (#2241)" {
	jq -n --arg body "$MARK"$'\nmine' '[{id: 5, user: {login: "someone", id: 6}, body: $body}]' >"$RS_GH/comments-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	assert_equal "$(jq -r 'map(.body) | join("==")' "$RS_GH/comments-41.json")" "$MARK"$'\nmine'
}

@test "without an edit of the closing comment nothing is called linked, and no second one is made (#2241)" {
	close_it
	local before case
	before="$(cat "$RS_GH/comments-41.json")"
	for case in viewer.refused comment.rc none; do
		rm -f "$RS_GH/viewer.refused" "$RS_GH/comment.rc"
		[[ "$case" == none ]] || echo 1 >"$RS_GH/$case"
		# The list of comments can be behind the close.
		[[ "$case" != none ]] || echo '[]' >"$RS_GH/comments-41.json"
		run_link
		assert_success
		assert_line "linked=false"
		refute_output --partial "Linked retired"
		assert_equal "$(grep -c '^::warning' <<<"$output")" 1
		refute_output --partial "::error"
		[[ "$case" == none ]] || assert_equal "$(cat "$RS_GH/comments-41.json")" "$before"
	done
	assert_equal "$(cat "$RS_GH/comments-41.json")" "[]"
}

@test "the retired PR is read again and must still be the workflow's own before the comment" {
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" mallory | jq '.state = "closed"' >"$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	assert_output --partial "::warning title=superseded PR not linked::"
	refute_output --partial "::error"
	assert_equal "$(comments)" ""
}

@test "a PR that was retargeted since is not commented on" {
	rs_pr_json 41 release/v1.0.1 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" develop >"$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	assert_equal "$(comments)" ""
}

@test "a failed comment is a warning: the run stays green and writes no failure reason" {
	echo 1 >"$RS_GH/comment.rc"
	run_link
	assert_success
	assert_line "linked=false"
	assert_output --partial "::warning title=superseded PR not linked::the comment on #41 could not be written."
	assert_output --partial "The closing comment of #41 still names the replacement's branch"
	refute_output --partial "::error"
	run grep -c '^failure-reason=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "an unreadable retired PR is a warning and nothing is written" {
	rm -f "$RS_GH/pr-41.json"
	run_link
	assert_success
	assert_line "linked=false"
	refute_output --partial "::error"
	assert_equal "$(comments)" ""
}

@test "malformed numbers or versions are refused before any call" {
	run_link SUPERSEDED_PR=abc
	assert_success
	assert_line "linked=false"
	run_link PR_NUMBER=
	assert_success
	assert_line "linked=false"
	run_link SUPERSEDED_VERSION='1.0.1; rm'
	assert_success
	assert_line "linked=false"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "the retired PR and its replacement cannot be the same pull request" {
	run_link PR_NUMBER=41
	assert_success
	assert_line "linked=false"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}
