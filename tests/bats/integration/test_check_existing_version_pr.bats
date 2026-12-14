#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Integration tests for scripts/ci/release/check-existing-version-pr.sh
#
# Since #910 only the release App's own PR from <prefix><version> in this
# repository into the default branch counts, and every API failure fails
# the step. Cases refer to the #910 consumer-side cases.

load "../../helpers/common"
load "../../helpers/github_env"
load "../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/check-existing-version-pr.sh"
SHA1="1111111111111111111111111111111111111111"
SHA2="2222222222222222222222222222222222222222"

setup() {
	setup_temp_dir
	setup_github_env
	rs_git_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH
	rs_stub_gh
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

run_check_pr() {
	run env GH_TOKEN=fake-token REPO="$RS_REPO" DEFAULT_BRANCH=main \
		RELEASE_AUTHOR="$RS_BOT" BRANCH_PREFIX=release/v NEXT_VERSION="${NEXT:-1.1.0}" "$@" \
		bash -c '"$0" 2>&1' "$SCRIPT"
}

@test "case 1 no version PR: pr-exists=false and no number" {
	run_check_pr
	assert_success
	assert_line "pr-exists=false"
	assert_line "pr-number="
	assert_equal "$(get_github_output pr-exists)" "false"
}

@test "case 17 own PR for the same version: kept as the PR to refresh, run not skipped" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
	run_check_pr
	assert_success
	assert_line "pr-exists=false"
	assert_line "pr-number=42"
	assert_line "pr-version=1.1.0"
	assert_line "pr-url=https://github.com/${RS_REPO}/pull/42"
}

@test "fix round 1 (Sol 8, consumer objection): own PR for another version fails red naming the PR, no green skip" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$SHA1")"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=other version PR open::version PR #42"
	# Fix round 2 (Opus M1): never "merge it first"; that ships the commits
	# since its base under its smaller version.
	assert_output --partial "close #42 and re-run all jobs of this run"
	refute_output --partial "Merge #42"
	refute_output --partial "pr-exists=true"
	assert_equal "$(get_github_output failure-reason)" "other-version-pr-open"
}

@test "fix round 1 (Sol 5, Opus M1): malformed PR entries fail red, never 'no PR'" {
	local reply
	for reply in '[{}]' '[{"user":[]}]' '["x"]' \
		"[$(rs_pr_json 7 release/v1.2.0 "$SHA1"),\"x\"]" \
		"[$(rs_pr_json 7 release/v1.2.0 not-a-sha)]" \
		"[$(rs_pr_json 7 release/v1.2.0 "$SHA1" | jq '.number = "7"')]" \
		"[$(rs_pr_json 7 release/v1.2.0 "$SHA1" | jq 'del(.base)')]"; do
		printf '%s\n' "$reply" >"$RS_GH/pulls.json"
		run_check_pr
		assert_failure
		assert_output --partial "::error title=pull request lookup unreadable::"
		refute_output --partial "pr-exists="
	done
}

@test "fix round 1 (Sol 5): a malformed entry on a later page fails red" {
	{
		rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
		cat "$RS_GH/pulls.json"
		echo '[{"number":43}]'
	} >"${BATS_TEST_TMPDIR}/pages.json"
	mv "${BATS_TEST_TMPDIR}/pages.json" "$RS_GH/pulls.json"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::"
}

@test "fix round 1 (Opus S3): a gh warning on stderr does not corrupt the reply" {
	touch "$RS_GH/stderr-noise"
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
	run_check_pr
	assert_success
	assert_line "pr-number=42"
}

@test "fix round 1 (decision 4): the base branch is URL-encoded in the query" {
	run env GH_TOKEN=fake-token REPO="$RS_REPO" DEFAULT_BRANCH="rel/2026&x=1" \
		RELEASE_AUTHOR="$RS_BOT" BRANCH_PREFIX=release/v NEXT_VERSION=1.1.0 \
		bash -c '"$0" 2>&1' "$SCRIPT"
	assert_success
	run cat "$RS_GH/calls.log"
	assert_output --partial "base=rel%2F2026%26x%3D1&per_page=100"
}

@test "case 18 PR from the release branch into another base is ignored" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" develop)"
	run_check_pr
	assert_success
	assert_line "pr-exists=false"
	assert_line "pr-number="
}

@test "case 18 fork PR with the same branch name is ignored" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "someone/widget")"
	run_check_pr
	assert_success
	assert_line "pr-number="
}

@test "case 18 a human PR titled like a version PR no longer suppresses the release" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1" "octo-human")"
	run_check_pr
	assert_success
	assert_line "pr-exists=false"
	assert_line "pr-number="
}

@test "case 19 more than one own version PR fails closed" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")" "$(rs_pr_json 43 release/v1.0.1 "$SHA2")"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
	assert_output --partial "#42 #43"
}

@test "case 20 API error fails red, never 'no PR'" {
	echo "HTTP 502" >"$RS_GH/pulls.json"
	echo 1 >"$RS_GH/pulls.rc"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "pr-exists="
}

@test "case 20 malformed API output fails red" {
	echo '{"message":"Bad credentials"}' >"$RS_GH/pulls.json"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::"
	echo 'not json' >"$RS_GH/pulls.json"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::"
	: >"$RS_GH/pulls.json"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::"
}

@test "case 20 own PR entry with an unexpected head branch fails closed" {
	rs_set_pulls "$(rs_pr_json 42 release/vnext "$SHA1")"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::"
}

@test "paginated output: matches across pages are counted" {
	{
		rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
		cat "$RS_GH/pulls.json"
		rs_set_pulls "$(rs_pr_json 43 release/v1.1.1 "$SHA2")"
		cat "$RS_GH/pulls.json"
	} >"${BATS_TEST_TMPDIR}/pages.json"
	mv "${BATS_TEST_TMPDIR}/pages.json" "$RS_GH/pulls.json"
	run_check_pr
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
}

@test "case 22 malformed next version is rejected" {
	NEXT="1.1" run_check_pr
	assert_failure
	assert_output --partial "::error title=malformed next version::"
}

@test "release identity unknown (empty App slug) fails closed" {
	run_check_pr RELEASE_AUTHOR="[bot]"
	assert_failure
	assert_output --partial "::error title=release identity unknown::"
}

# --- fix round 2 (Opus M1): the decision with the write token holds; prepare defers

@test "fix round 2 (Opus M1): with HOLD_AUTO_MERGE another-version PR is held off, then red with a close instruction" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1")"
	rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-43.json"
	run_check_pr HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "auto-merge was turned off on #43; close #43"
	refute_output --partial "Merge #43"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-43.json")" "null"
}

@test "fix round 2 (Opus M1): with HOLD_AUTO_MERGE several own PRs are all held off, then red" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")" "$(rs_pr_json 43 release/v1.0.1 "$SHA2")"
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	rs_pr_json 43 release/v1.0.1 "$SHA2" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-43.json"
	run_check_pr HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-43.json")" "null"
}

@test "fix round 2 (Opus M1): with DEFER_CONFLICTS (read-only prepare) a conflict is passed on, not decided" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1")"
	run_check_pr DEFER_CONFLICTS=true
	assert_success
	assert_line "pr-conflict=true"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
}

# =============================================================================
# #1870: bump-change: supersede
# =============================================================================

@test "#1870 supersede: an own PR for a lower version is named as obsolete, held off auto-merge and left open" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" main on)"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_success
	assert_line "pr-exists=false"
	assert_line "pr-number="
	assert_line "obsolete-pr-number=43"
	assert_line "obsolete-pr-version=1.0.1"
	refute_output --partial "pr-conflict"
	# It cannot merge under its lower version while the replacement is built.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
	# The retirement belongs to the revalidation: the hold is the only write.
	run grep -E '^pr ' "$RS_GH/calls.log"
	assert_success
	assert_output "pr merge 43 --repo ${RS_REPO} --disable-auto"
}

@test "#1870 supersede: auto-merge cannot be turned off on the obsolete PR: red, not named as obsolete" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" main on)"
	touch "$RS_GH/sticky-auto"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
	refute_output --partial "obsolete-pr-number="
}

@test "#1870 supersede in prepare (read-only token): no conflict is deferred, so the hook is built" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" main off)"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_success
	assert_line "obsolete-pr-number=43"
	refute_output --partial "pr-conflict=true"
	# No write token here: nothing is written, not even a hold.
	run grep -E '^pr ' "$RS_GH/calls.log"
	assert_failure
}

@test "#1870 supersede: an own PR for a HIGHER version is still refused and held" {
	rs_set_pulls "$(rs_pr_json 43 release/v2.0.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on)"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_output --partial "bump-change: supersede retires only a PR for a lower stable version"
	refute_output --partial "obsolete-pr-number"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-43.json")" "null"
}

@test "#1870 supersede: a prerelease on either side is refused, not superseded" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1-rc.1 "$SHA1")"
	run_check_pr BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1")"
	NEXT=1.1.0-rc.1 run_check_pr BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=other version PR open::"
}

@test "#1870 supersede: versions compare by number, not as text (1.10.0 is higher than 1.9.0)" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.9.0 "$SHA1")"
	NEXT=1.10.0 run_check_pr BUMP_CHANGE=supersede
	assert_success
	assert_line "obsolete-pr-number=43"
	rs_set_pulls "$(rs_pr_json 43 release/v1.10.0 "$SHA1")"
	NEXT=1.9.0 run_check_pr BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=other version PR open::"
}

@test "#1870 supersede: a version component with a leading zero is read as decimal" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.08.0 "$SHA1")"
	NEXT=1.9.0 run_check_pr BUMP_CHANGE=supersede
	assert_success
	assert_line "obsolete-pr-number=43"
}

@test "#1870 supersede: several own PRs still fail closed" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$SHA1")" "$(rs_pr_json 43 release/v1.0.2 "$SHA2")"
	run_check_pr BUMP_CHANGE=supersede
	assert_failure
	assert_output --partial "::error title=several version PRs open::"
	refute_output --partial "obsolete-pr-number"
}

@test "#1870 supersede: an own PR for the same version is the PR to refresh, as without the opt-in" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.1.0 "$SHA1")"
	run_check_pr BUMP_CHANGE=supersede
	assert_success
	assert_line "pr-number=43"
	refute_output --partial "obsolete-pr-number"
}

@test "#1870 default bump-change: the #1846 state is refused exactly as before the input existed" {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1")"
	run_check_pr
	local without="$output"
	assert_failure
	run_check_pr BUMP_CHANGE=refuse
	assert_failure
	assert_equal "$output" "$without"
	assert_output --partial "::error title=other version PR open::"
	refute_output --partial "bump-change"
}

@test "#1870 an unknown bump-change value fails instead of being read as refuse" {
	run_check_pr BUMP_CHANGE=replace
	assert_failure
	assert_output --partial "::error title=bump-change unknown::"
}

# --- #1870: the obsolete PR and the merge queue ---------------------------------

# The merge-queue reply for own PR #43 when it is queued.
queued_43() {
	jq -n '{data: {repository: {pullRequest: {number: 43, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}'
}

obsolete_pr_43() {
	rs_set_pulls "$(rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" main "${1:-on}")"
}

writes() {
	grep -E '^pr ' "$RS_GH/calls.log" || true
}

queue_reads() {
	grep -c '^api graphql ' "$RS_GH/calls.log" || true
}

@test "#1870 supersede: the queue is read before auto-merge is turned off on the obsolete PR, and once more after" {
	obsolete_pr_43
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_success
	assert_line "obsolete-pr-number=43"
	local first write last
	first="$(grep -n '^api graphql ' "$RS_GH/calls.log" | head -n 1 | cut -d: -f1)"
	write="$(grep -n -- '--disable-auto' "$RS_GH/calls.log" | cut -d: -f1)"
	last="$(grep -n '^api graphql ' "$RS_GH/calls.log" | tail -n 1 | cut -d: -f1)"
	((first < write && write < last))
}

@test "#1870 supersede: an obsolete PR already in the merge queue stops the run before anything is built" {
	obsolete_pr_43 off
	queued_43 >"$RS_GH/queue-43.json"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=version PR queued::version PR #43 is in the merge queue and can still merge from it"
	assert_output --partial "Obsolete version PR #43 for 1.0.1 could not be held outside the merge queue. Nothing was built or published. Remove #43 from the merge queue by hand"
	refute_output --partial "obsolete-pr-number="
	refute_output --partial "pr-exists="
	assert_equal "$(writes)" ""
	run grep -c '^failure-reason=version-pr-queued$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "#1870 supersede in prepare (read-only token): an obsolete PR in the merge queue stops the run before the hook job" {
	obsolete_pr_43
	queued_43 >"$RS_GH/queue-43.json"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=version PR queued::obsolete version PR #43 for 1.0.1 is in the merge queue and can still merge from it under its lower version; this run computed 1.1.0."
	assert_output --partial "Nothing was built or published"
	refute_output --partial "obsolete-pr-number="
	refute_output --partial "pr-conflict"
	assert_equal "$(writes)" ""
}

@test "#1870 supersede in prepare (read-only token): an obsolete PR that is neither queued nor armed lets the hook start, and nothing is written" {
	obsolete_pr_43 off
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_success
	assert_line "obsolete-pr-number=43"
	assert_equal "$(queue_reads)" "1"
	assert_equal "$(writes)" ""
	# Both states were read before the hook: the queue, then auto-merge.
	local queue detail
	queue="$(grep -n '^api graphql ' "$RS_GH/calls.log" | cut -d: -f1)"
	detail="$(grep -n "^api repos/${RS_REPO}/pulls/43$" "$RS_GH/calls.log" | cut -d: -f1)"
	((queue < detail))
}

# The hook job runs next and can take as long as the caller's hook does. An
# obsolete PR with auto-merge on can turn green and merge in that time, and
# this job's token cannot turn it off: prepare stops, so the hook never
# starts beside it.
@test "#1870 supersede in prepare (read-only token): an armed obsolete PR stops the run before the hook job" {
	obsolete_pr_43
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=version PR armed::obsolete version PR #43 for 1.0.1 has auto-merge on and could merge under its lower version while the version update hook runs; this run computed 1.1.0"
	assert_output --partial "this job's read-only token cannot turn auto-merge off"
	assert_output --partial "Nothing was built or published"
	assert_output --partial "then re-run all jobs of this run"
	# What the workflow's hook-needed gate reads: no output that starts the hook.
	refute_output --partial "obsolete-pr-number="
	refute_output --partial "pr-exists="
	refute_output --partial "pr-conflict"
	assert_equal "$(get_github_output pr-exists)" ""
	run grep -c '^failure-reason=version-pr-armed$' "$GITHUB_OUTPUT"
	assert_output "1"
	# Read-only: it stopped, it did not hold.
	assert_equal "$(writes)" ""
	assert_equal "$(jq -r '.[0].auto_merge | tostring' "$RS_GH/pulls.json")" '{"merge_method":"squash"}'
}

@test "#1870 supersede in prepare (read-only token): an obsolete PR whose auto-merge cannot be read stops the run, never 'off'" {
	obsolete_pr_43 off
	# The detail read fails.
	echo "api repos/${RS_REPO}/pulls/43|1|HTTP 500: Internal Server Error (https://api.github.com/repos/${RS_REPO}/pulls/43)" >"$RS_GH/flaky"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=version PR unreadable::could not read pull request #43"
	refute_output --partial "obsolete-pr-number="
	assert_equal "$(writes)" ""
	# A reply without the auto_merge field is unreadable too, not "off".
	rm -f "$RS_GH/flaky" "$RS_GH/flaky.1"
	rs_pr_json 43 release/v1.0.1 "$SHA1" | jq 'del(.auto_merge)' >"$RS_GH/pr-43.json"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=version PR unreadable::pull request #43 came back without the expected fields"
	refute_output --partial "obsolete-pr-number="
}

@test "#1870 supersede in prepare (read-only token): an obsolete PR that became someone else's between the reads stops the run" {
	obsolete_pr_43 off
	rs_pr_json 43 release/v1.0.1 "$SHA1" "$RS_BOT" "$RS_REPO" develop >"$RS_GH/pr-43.json"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	refute_output --partial "obsolete-pr-number="
}

@test "#1870 supersede in prepare: after the red run's hold turned auto-merge off, re-running all jobs goes on" {
	obsolete_pr_43
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=version PR armed::"
	# The hold-auto-merge job of that red run (its own token).
	run env GH_TOKEN=fake-token REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" \
		BRANCH_PREFIX=release/v HOLD_ALL_OWN=true bash -c '"$0" 2>&1' \
		"${PROJECT_ROOT}/scripts/ci/release/hold-version-pr-auto-merge.sh"
	assert_success
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
	# "Re-run all jobs": prepare reads the same PR again.
	jq '.[0].auto_merge = null' "$RS_GH/pulls.json" >"$RS_GH/tmp" && mv "$RS_GH/tmp" "$RS_GH/pulls.json"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_success
	assert_line "obsolete-pr-number=43"
}

@test "#1870 supersede with the write token: an armed obsolete PR is held, not refused: version-pr goes on" {
	obsolete_pr_43
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_success
	assert_line "obsolete-pr-number=43"
	refute_output --partial "version PR armed"
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "#1870 without supersede an armed PR for another version is deferred in prepare as before: no hook, no armed check" {
	obsolete_pr_43
	run_check_pr DEFER_CONFLICTS=true
	assert_success
	assert_line "pr-conflict=true"
	refute_output --partial "version PR armed"
	run grep -c "^api repos/${RS_REPO}/pulls/43$" "$RS_GH/calls.log"
	assert_output "0"
}

@test "#1870 supersede: a merge queue that cannot be read is red with either token, never 'not queued'" {
	obsolete_pr_43
	echo 1 >"$RS_GH/queue-43.rc"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
	refute_output --partial "obsolete-pr-number="
	assert_equal "$(writes)" ""
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
	echo 0 >"$RS_GH/queue-43.rc"
	echo '{"data": {"repository": {"pullRequest": {"number": 43}}}}' >"$RS_GH/queue-43.json"
	run_check_pr BUMP_CHANGE=supersede DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "the merge queue state of pull request #43 came back without the expected fields"
	refute_output --partial "obsolete-pr-number="
}

@test "#1870 supersede: an obsolete PR that enters the queue while auto-merge is turned off stops the run" {
	obsolete_pr_43
	queued_43 >"$RS_GH/queue-43.next.json"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=version PR queued::"
	refute_output --partial "obsolete-pr-number="
	# The hold itself took effect before the second queue read.
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-43.json")" "null"
}

@test "#1870 without supersede the merge queue is not read here, as before" {
	obsolete_pr_43
	run_check_pr HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=other version PR open::"
	assert_equal "$(queue_reads)" "0"
}

@test "#1870 supersede: an own PR for the same version is not an obsolete one: no queue read here" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
	run_check_pr BUMP_CHANGE=supersede HOLD_AUTO_MERGE=true
	assert_success
	assert_line "pr-number=42"
	assert_equal "$(queue_reads)" "0"
}

# --- #1870: the candidate of a run outside its window ---------------------------

@test "#1870 outside the window: the PR the window step saw is still the open one: the run goes on" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA1")"
	run_check_pr WINDOW_REASON=open-candidate WINDOW_CANDIDATES="42:1.1.0:${SHA1}"
	assert_success
	assert_line "pr-number=42"
}

@test "#1870 outside the window: the candidate was closed since the window step: red, nothing is created" {
	run_check_pr WINDOW_REASON=open-candidate WINDOW_CANDIDATES="42:1.1.0:${SHA1}" HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=release candidate changed::this run is outside the release window and went on only to keep version PR #42 (1.1.0 at ${SHA1}) current"
	assert_output --partial "the open version PRs are now: none"
	refute_output --partial "pr-exists="
	run grep -c '^failure-reason=release-candidate-changed$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "#1870 outside the window: another PR took the candidate's place: it is disarmed with the write token, then red" {
	rs_set_pulls "$(rs_pr_json 44 release/v1.1.0 "$SHA2" "$RS_BOT" "$RS_REPO" main on)"
	run_check_pr WINDOW_REASON=open-candidate WINDOW_CANDIDATES="42:1.1.0:${SHA1}" HOLD_AUTO_MERGE=true
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	assert_output --partial "the open version PRs are now: #44 (1.1.0 at ${SHA2})"
	refute_output --partial "pr-number="
	assert_equal "$(jq -r '.auto_merge | tostring' "$RS_GH/pr-44.json")" "null"
}

@test "#1870 outside the window: a moved candidate head is red in prepare without a write" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.1.0 "$SHA2" "$RS_BOT" "$RS_REPO" main on)"
	run_check_pr WINDOW_REASON=open-candidate WINDOW_CANDIDATES="42:1.1.0:${SHA1}" DEFER_CONFLICTS=true
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	assert_equal "$(writes)" ""
}

@test "#1870 outside the window without a candidate list is red, never 'free to create'" {
	run_check_pr WINDOW_REASON=open-candidate
	assert_failure
	assert_output --partial "::error title=release candidate unknown::"
	refute_output --partial "pr-exists="
}

@test "#1870 a scheduled or urgent run is not bound to a candidate" {
	run_check_pr WINDOW_REASON=scheduled
	assert_success
	assert_line "pr-number="
	run_check_pr WINDOW_REASON=urgent WINDOW_CANDIDATES="42:1.1.0:${SHA1}"
	assert_success
	assert_line "pr-number="
}
