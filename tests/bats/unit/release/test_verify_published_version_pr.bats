#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/verify-published-version-pr.sh (#910)
#
# Cases refer to the #910 consumer-side cases (after publishing, before
# review request and auto-merge).

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/verify-published-version-pr.sh"

setup() {
	setup_temp_dir
	setup_github_env
	rs_setup_world release
	BASE="$(rs_remote_tip)"
	HEAD_SHA="$(rs_push_release_branch 1.1.0 "$BASE")"
	rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" >"$RS_GH/pr-42.json"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_verify() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" EXPECTED_HEAD="${EXPECTED:-$HEAD_SHA}" NEXT_VERSION=1.1.0 \
		TAG_PREFIX=v BRANCH=release/v1.1.0 RELEASE_AUTHOR="$RS_BOT" PR_NUMBER=42 "$@" \
		bash -c 'cd "$RS_WORK" && "$0" 2>&1' "$SCRIPT"
}

gh_calls() {
	cat "$RS_GH/calls.log"
}

@test "case 26 own PR on the validated base, main unmoved, version not shipped: ready" {
	run_verify
	assert_success
	assert_line "ready=true"
	assert_line "outcome=ready"
	assert_line "pr-number=42"
	run gh_calls
	refute_output --partial "pr close"
	refute_output --partial "pr merge"
}

@test "case 27 tag landed after publication: own PR closed as a duplicate, green" {
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_success
	assert_line "ready=false"
	assert_line "outcome=closed-tagged"
	run gh_calls
	assert_output --partial "pr close 42 --repo ${RS_REPO} --comment"
}

@test "#2219 tag landed after publication: a draft is not closed, red" {
	rs_land_tag v1.1.0 "$BASE"
	jq '.draft = true' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR is a draft::version PR #42 is a draft"
	refute_output --partial "outcome=closed-tagged"
	run gh_calls
	refute_output --partial "pr close"
}

@test "case 28 release merge for the version landed after publication: own PR closed, green" {
	rs_land "chore(release): version 1.1.0 (#41)"
	run_verify
	assert_success
	assert_line "outcome=closed-released"
	run gh_calls
	assert_output --partial "pr close 42"
}

@test "case 29 ordinary change landed: auto-merge turned off and verified off, PR left open, red" {
	rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	rs_land "feat: landed after publication"
	run_verify
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	assert_output --partial "Auto-merge is off and no review was requested"
	refute_output --partial "ready=true"
	run gh_calls
	assert_output --partial "pr merge 42 --repo ${RS_REPO} --disable-auto"
	refute_output --partial "pr close"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "case 29 auto-merge stays on after turning it off: red with its own reason" {
	rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	touch "$RS_GH/sticky-auto"
	rs_land "feat: landed after publication"
	run_verify
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
}

@test "case 30 PR by another author: never closed or changed, reported in the summary, red" {
	rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" "octo-human" >"$RS_GH/pr-42.json"
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	run gh_calls
	refute_output --partial "pr close"
	refute_output --partial "pr merge"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "is not this workflow's own version PR"
}

@test "case 30 fork head, other base or other head branch: never touched" {
	local spec
	for spec in "someone/widget main release/v1.1.0" "${RS_REPO} develop release/v1.1.0" "${RS_REPO} main feature/x"; do
		read -r repo base ref <<<"$spec"
		rs_pr_json 42 "$ref" "$HEAD_SHA" "$RS_BOT" "$repo" "$base" on >"$RS_GH/pr-42.json"
		run_verify
		assert_failure
		assert_output --partial "::error title=not the workflow's own PR::"
	done
	run gh_calls
	refute_output --partial "pr close"
	refute_output --partial "pr merge"
}

@test "case 31 release branch missing after publication: red" {
	git -C "$RS_REMOTE" update-ref -d refs/heads/release/v1.1.0
	run_verify
	assert_failure
	assert_output --partial "::error title=release branch missing::"
}

@test "case 24 published commit's parent is not the validated base: red, auto-merge off" {
	local other
	other="$(rs_push_release_branch 1.1.0 v1.0.0)"
	rs_pr_json 42 release/v1.1.0 "$other" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	EXPECTED="$other" run_verify
	assert_failure
	assert_output --partial "::error title=version PR on wrong base::"
	run gh_calls
	assert_output --partial "--disable-auto"
}

@test "release branch moved away from the PR head: red" {
	rs_pr_json 42 release/v1.1.0 "$BASE" >"$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=release branch moved::"
}

@test "case 32 the PR cannot be read: red before any result is written" {
	rm "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
	refute_output --partial "ready="
}

@test "case 32 malformed PR reply: red" {
	echo '{"number":42,"user":{}}' >"$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
}

@test "case 32 closing the shipped PR fails: red" {
	echo 1 >"$RS_GH/close.rc"
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR close failed::"
}

@test "closed or merged PR is not handed on: red" {
	jq '.state = "closed"' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR not open::"
}

@test "missing PR number: red" {
	run_verify PR_NUMBER=
	assert_failure
	assert_output --partial "::error title=version PR unknown::"
}

# --- fix round 1 -------------------------------------------------------------

auto_on() {
	jq '.auto_merge = {merge_method: "squash"}' "$RS_GH/pr-42.json" >"$RS_GH/tmp" &&
		mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
}

@test "fix round 1 (Sol 3): a tag on an earlier commit without the base does not close the PR; red, auto-merge off" {
	auto_on
	rs_land_tag v1.1.0 v1.0.0
	run_verify
	assert_failure
	assert_output --partial "::error title=version tagged elsewhere::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr close"
	assert_output --partial "--disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 1 (Sol 3): a divergent tag does not close the PR; red" {
	(cd "$RS_OTHER" && git checkout -q --detach v1.0.0 && git commit -q --allow-empty -m side &&
		git tag v1.1.0 && git push -q origin v1.1.0 && git checkout -q main)
	run_verify
	assert_failure
	assert_output --partial "::error title=version tagged elsewhere::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr close"
}

@test "fix round 1 (Sol 4, Opus M2): a merged side-branch release commit without the base does not close the PR" {
	rs_land_side_merge v1.0.0 "chore(release): version 1.1.0" >/dev/null
	run_verify
	assert_failure
	assert_output --partial "::error title=default branch moved::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr close"
}

@test "fix round 1 (Sol 1): an unreadable remote after ownership is known leaves auto-merge off" {
	auto_on
	git -C "$RS_WORK" remote set-url origin "${BATS_TEST_TMPDIR}/missing.git"
	run_verify
	assert_failure
	assert_output --partial "::error title=remote unreadable::"
	run cat "$RS_GH/calls.log"
	assert_output --partial "pr merge 42 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 1 (Sol 1): a missing release branch leaves auto-merge off" {
	auto_on
	git -C "$RS_REMOTE" update-ref -d refs/heads/release/v1.1.0
	run_verify
	assert_failure
	assert_output --partial "::error title=release branch missing::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 1 (Opus S4): a PR head other than the commit this run published is red, auto-merge off" {
	auto_on
	EXPECTED="$BASE" run_verify
	assert_failure
	assert_output --partial "::error title=release branch moved::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "fix round 1 (decision 1): ready reports the verified head for the auto-merge binding" {
	run_verify
	assert_success
	assert_line "ready=true"
	assert_line "head-sha=${HEAD_SHA}"
}

@test "fix round 1 (Opus S5): an own PR that already merged at the expected head is green" {
	jq '.state = "closed" | .merged = true' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_success
	assert_line "outcome=merged"
}

@test "fix round 1 (Opus S5): an own PR that merged at another head is red" {
	jq '.state = "closed" | .merged = true' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	EXPECTED="$BASE" run_verify
	assert_failure
	assert_output --partial "::error title=version PR not open::"
}

@test "fix round 1 (decision 4): a missing auto_merge field or a malformed head SHA is unreadable, not 'off'" {
	jq 'del(.auto_merge)' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
	rs_pr_json 42 release/v1.1.0 "not-a-sha" >"$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
}

@test "fix round 1 (Opus nit): a decoy ref ending in the branch name does not confuse the listing" {
	(cd "$RS_OTHER" && git push -q origin "${BASE}:refs/heads/a/refs/heads/release/v1.1.0")
	run_verify
	assert_success
	assert_line "ready=true"
}

@test "fix round 1 (Opus S3): gh warnings on stderr are not parsed" {
	touch "$RS_GH/stderr-noise"
	run_verify
	assert_success
	assert_line "ready=true"
}

@test "fix round 1 (Sol 3): a tag that contains the base still closes the PR as a duplicate" {
	rs_land "feat: later"
	rs_land_tag v1.1.0
	run_verify
	assert_success
	assert_line "outcome=closed-tagged"
}

# --- fix round 2 (Sol C) -----------------------------------------------------

@test "fix round 2 (Sol C): retargeted between the ownership read and the close: not closed, not changed, red" {
	auto_on
	jq '.base.ref = "develop"' "$RS_GH/pr-42.json" >"$RS_GH/pr-42.next.json"
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr close"
	refute_output --partial "--disable-auto"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-42.json")" "squash"
}

@test "fix round 2 (Sol C): retargeted before the failure hold: the hold leaves it untouched" {
	auto_on
	jq '.base.ref = "develop"' "$RS_GH/pr-42.json" >"$RS_GH/pr-42.next.json"
	git -C "$RS_WORK" remote set-url origin "${BATS_TEST_TMPDIR}/missing.git"
	run_verify
	assert_failure
	run cat "$RS_GH/calls.log"
	refute_output --partial "--disable-auto"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-42.json")" "squash"
}

@test "fix round 2 (Sol follow-up): a detail reply with two JSON documents is unreadable" {
	{ cat "$RS_GH/pr-42.json"; rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" octo-human; } >"$RS_GH/tmp"
	mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
}

@test "fix round 2 (Sol follow-up): a detail reply for another number is unreadable" {
	jq '.number = 43' "$RS_GH/pr-42.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pr-42.json"
	run_verify
	assert_failure
	assert_output --partial "::error title=version PR unreadable::"
}

@test "fix round 2 (Opus S1): a TERM during the check still turns auto-merge off" {
	auto_on
	mkdir -p "${BATS_TEST_TMPDIR}/slow"
	cat >"${BATS_TEST_TMPDIR}/slow/git" <<'SLOW'
#!/usr/bin/env bash
for arg in "$@"; do
	if [[ "$arg" == "ls-remote" ]]; then
		touch "$BATS_TEST_TMPDIR/in-ls-remote"
		sleep 30
	fi
done
exec "$REAL_GIT" "$@"
SLOW
	chmod +x "${BATS_TEST_TMPDIR}/slow/git"
	(
		cd "$RS_WORK" &&
			exec env REPO="$RS_REPO" DEFAULT_BRANCH=main BASE_SHA="$BASE" EXPECTED_HEAD="$HEAD_SHA" \
				NEXT_VERSION=1.1.0 TAG_PREFIX=v BRANCH=release/v1.1.0 RELEASE_AUTHOR="$RS_BOT" PR_NUMBER=42 \
				REAL_GIT="$(command -v git)" PATH="${BATS_TEST_TMPDIR}/slow:$PATH" "$SCRIPT"
	) >"${BATS_TEST_TMPDIR}/verify.log" 2>&1 &
	local pid=$! i
	for i in $(seq 1 100); do
		[[ -f "${BATS_TEST_TMPDIR}/in-ls-remote" ]] && break
		sleep 0.1
	done
	assert_file_exists "${BATS_TEST_TMPDIR}/in-ls-remote"
	# A cancel signals the step's process group: the children and the script.
	pkill -TERM -P "$pid" 2>/dev/null || true
	kill -TERM "$pid" 2>/dev/null || true
	wait "$pid" || true
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

# --- final fixes ---------------------------------------------------------------

@test "final fixes (item 7): verify keeps the original reason when its trap's hold fails" {
	auto_on
	touch "$RS_GH/sticky-auto"
	rs_land "feat: landed after publication"
	run_verify
	assert_failure
	assert_equal "$(sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1)" "default-branch-moved, then auto-merge-still-on"
}

@test "final fixes (Opus T1): retargeted after the hold's read but before the close: the close's own re-read refuses it" {
	# Reads: 1 ownership, 2 the hold (auto-merge already off), 3 the close.
	jq '.base.ref = "develop"' "$RS_GH/pr-42.json" >"$RS_GH/pr-42.next.json"
	echo 2 >"$RS_GH/pr-42.swap-after"
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr close"
}

@test "#2219 a person's push right before the close: the released PR stays open, red" {
	local released theirs="5555555555555555555555555555555555555555"
	for released in tagged merged; do
		rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" >"$RS_GH/pr-42.json"
		rs_pr_json 42 release/v1.1.0 "$theirs" >"$RS_GH/pr-42.next.json"
		rm -f "$RS_GH/pr-42.reads"
		echo 2 >"$RS_GH/pr-42.swap-after"
		if [[ "$released" == tagged ]]; then
			rs_land_tag v1.1.0 "$BASE"
		else
			git -C "$RS_REMOTE" tag -d v1.1.0
			rs_land "chore(release): version 1.1.0 (#41)"
		fi
		run_verify
		assert_failure
		assert_output --partial "::error title=release branch moved::version PR #42 is now open (merged=false) at ${theirs}, not open at ${HEAD_SHA}"
		assert_equal "$(jq -r .state "$RS_GH/pr-42.json")" "open"
		run grep -c "^pr close" "$RS_GH/calls.log"
		assert_output "0"
	done
}

# --- #1870: ready needs GitHub's verified signature ---------------------------

# The commit list of PR 42 as GitHub would report it.
# Usage: pr_commits <verification json or "absent"> [author] [committer]
pr_commits() {
	local verification="$1"
	jq -n --arg sha "$HEAD_SHA" --arg author "${2:-$RS_BOT}" --arg committer "${3:-$RS_BOT}" \
		--arg absent "$([[ "$verification" == absent ]] && echo yes || echo no)" \
		--argjson verification "$([[ "$verification" == absent ]] && echo null || echo "$verification")" '[{
			sha: $sha, author: {login: $author, id: 4242}, committer: {login: $committer, id: 4242},
			commit: ({message: "chore(release): version 1.1.0"}
				+ (if $absent == "yes" then {} else {verification: $verification} end))
		}]' >"$RS_GH/commits-42.json"
}

# Red, not ready, and auto-merge turned off on the PR.
assert_not_ready() {
	assert_failure
	refute_output --partial "ready=true"
	refute_output --partial "outcome=ready"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
	assert_equal "$(grep -c -- 'pr merge 42 --repo .* --disable-auto' "$RS_GH/calls.log")" "1"
}

auto_merge_on() {
	rs_pr_json 42 release/v1.1.0 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
}

@test "#1870 signed: the one release commit with GitHub's verified signature for the App is ready" {
	run_verify
	assert_success
	assert_line "ready=true"
	assert_line "head-sha=${HEAD_SHA}"
	run gh_calls
	assert_output --partial "api --paginate repos/${RS_REPO}/pulls/42/commits"
}

@test "#1870 signed: an unsigned head is never ready on github.com, and auto-merge is turned off" {
	auto_merge_on
	touch "$RS_GH/unsigned"
	run_verify
	assert_output --partial "::error title=version PR modified::"
	assert_output --partial "verified false, signature unsigned"
	assert_equal "$(sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1)" "version-pr-modified"
	assert_not_ready
}

@test "#2219 a server that does not sign: the bot's commit is ready, and one line says why" {
	touch "$RS_GH/unsigned"
	run_verify GITHUB_SERVER_URL=https://ghe.example.test
	assert_success
	assert_line "ready=true"
	assert_output --partial "This server does not sign the release App's commits"
	run grep -c "This server does not sign the release App's commits" "$GITHUB_STEP_SUMMARY"
	assert_output "1"
	# A signed commit there, and any commit on github.com, has no such line.
	rm "$RS_GH/unsigned"
	run_verify GITHUB_SERVER_URL=https://ghe.example.test
	assert_success
	refute_output --partial "does not sign"
}

@test "#1870 signed: a commit GitHub reports no verification for is never ready" {
	auto_merge_on
	pr_commits absent
	run_verify
	assert_output --partial "verified false, signature not-reported"
	assert_not_ready
}

@test "#1870 signed: a verified signature that is not the App's is never ready" {
	auto_merge_on
	pr_commits '{"verified": true, "reason": "valid"}' "$RS_BOT" mallory
	run_verify
	assert_output --partial "::error title=version PR modified::"
	assert_not_ready
}

@test "#1870 signed: a commit list that cannot be read is red, not ready" {
	auto_merge_on
	echo 1 >"$RS_GH/commits-42.rc"
	run_verify
	assert_output --partial "::error title=version PR unreadable::"
	assert_not_ready
}

@test "#1870 signed: a malformed commit list is red, not ready" {
	auto_merge_on
	echo '[{"sha": "nope"}]' >"$RS_GH/commits-42.json"
	run_verify
	assert_output --partial "::error title=version PR unreadable::"
	assert_not_ready
}

@test "#1870 signed: a second commit on the published PR is never ready" {
	auto_merge_on
	jq -n --arg sha "$HEAD_SHA" --arg bot "$RS_BOT" '[
		{sha: $sha, author: {login: $bot}, committer: {login: $bot},
			commit: {message: "chore(release): version 1.1.0", verification: {verified: true, reason: "valid"}}},
		{sha: "1111111111111111111111111111111111111111", author: {login: "mallory"}, committer: {login: "mallory"},
			commit: {message: "fix: by hand", verification: {verified: true, reason: "valid"}}}
	]' >"$RS_GH/commits-42.json"
	run_verify
	assert_output --partial "holds 2 commits"
	assert_not_ready
}

@test "#1870 signed: a tag that landed meanwhile still closes the own PR green, signature or not" {
	touch "$RS_GH/unsigned"
	rs_land_tag v1.1.0 "$BASE"
	run_verify
	assert_success
	assert_line "outcome=closed-tagged"
}

@test "#2064 runs 51944202904 and 52360033545: after publication hand over with no review or auto-merge" {
	rs_land "feat: merged after publication"
	local n
	for n in 2062 587; do
		rs_pr_json "$n" release/v1.1.0 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-$n.json"
		run_verify PR_NUMBER="$n"
		assert_failure
		assert_output --partial "main moved from $BASE to $(rs_remote_tip) after version PR #$n was published. Auto-merge is off and no review was requested. Re-run all jobs of this run (not only the failed jobs) to refresh it on the current main tip."
	done
	rs_newer_push "$BASE"
	auto_on
	rs_set_pulls "$(cat "$RS_GH/pr-42.json")"
	run_verify
	assert_success
	assert_line "ready=false"
	assert_line "outcome=handover"
	assert_output --partial "/actions/runs/12346"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" null
	assert_equal "$(grep -c 'api graphql' "$RS_GH/calls.log")" 2
}

@test "#2064 auto-merge on, unknown queue or entering the queue during the hold prevents handover" {
	rs_land "fix: concurrent change"
	rs_newer_push "$BASE"
	auto_on
	rs_set_pulls "$(cat "$RS_GH/pr-42.json")"
	touch "$RS_GH/sticky-auto"
	run_verify
	assert_failure
	rm "$RS_GH/sticky-auto"
	echo '{}' >"$RS_GH/queue-42.json"
	run_verify
	assert_failure
	rm "$RS_GH/queue-42.json"
	auto_on
	echo '{"data":{"repository":{"pullRequest":{"number":42,"mergeQueueEntry":{}}}}}' >"$RS_GH/queue-42.next.json"
	run_verify
	assert_failure
	assert_output --partial "version PR queued"
	refute_output --partial "ready=true"
}

@test "#2064 run 51859046543: previous PR head catches up only when origin already has the published commit" {
	local old=718bb3dfbf3cad905159db3fbaffdfe6527ea19b new=38387f23204370eb006a88d27751cb0d81d63ea2
	rs_pr_json 2029 release/v1.1.0 "$old" >"$RS_GH/pr-2029.json"
	EXPECTED="$new" run_verify PR_NUMBER=2029 PREVIOUS_HEAD="$old"
	assert_failure
	assert_output --partial "version PR #2029 is at $old, not the commit this run published ($new). Auto-merge is off and no review was requested. Re-run all jobs of this run (not only the failed jobs) to refresh it on the current main tip."
	assert_equal "$(cat "$RS_GH/pr-2029.reads")" 2
	mv "$RS_GH/pr-42.json" "$RS_GH/pr-42.next.json"
	rs_pr_json 42 release/v1.1.0 "$old" >"$RS_GH/pr-42.json"
	echo 2 >"$RS_GH/pr-42.swap-after"
	run_verify PREVIOUS_HEAD="$old" RS_RETRY_DELAY=0
	assert_success
	assert_line "ready=true"
	assert_equal "$(cat "$RS_GH/pr-42.reads")" 3
}

@test "#2064 stale reads are bounded and any other commit stops retries immediately" {
	rs_pr_json 42 release/v1.1.0 "$BASE" >"$RS_GH/pr-42.json"
	run_verify PREVIOUS_HEAD="$BASE" RS_RETRY_DELAY=0
	assert_failure
	assert_output --partial "release branch moved"
	# Initial read, three retries, one failure hold.
	assert_equal "$(cat "$RS_GH/pr-42.reads")" 5
	rm "$RS_GH/pr-42.reads"
	run_verify PREVIOUS_HEAD="$(git -C "$RS_WORK" rev-parse v1.0.0)" RS_RETRY_DELAY=0
	assert_failure
	assert_equal "$(cat "$RS_GH/pr-42.reads")" 2
}
