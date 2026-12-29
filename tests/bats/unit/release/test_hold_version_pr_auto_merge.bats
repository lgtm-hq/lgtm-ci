#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/hold-version-pr-auto-merge.sh (#910,
# fix round 2): the version-pr job's catch-all on failure. Once the job knows
# its own PR, no red run leaves that PR's auto-merge on.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/hold-version-pr-auto-merge.sh"
SHA1="1111111111111111111111111111111111111111"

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

run_hold() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" PR_NUMBER=42 \
		BRANCH=release/v1.1.0 "$@" bash -c '"$0" 2>&1' "$SCRIPT"
}

@test "turns auto-merge off on the own PR and reads it back as off" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_hold
	assert_success
	run cat "$RS_GH/calls.log"
	assert_output --partial "pr merge 42 --repo ${RS_REPO} --disable-auto"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
}

@test "a PR that is no longer the workflow's own is left untouched (red)" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" develop on >"$RS_GH/pr-42.json"
	run_hold
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "--disable-auto"
}

@test "auto-merge that stays on is red" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	touch "$RS_GH/sticky-auto"
	run_hold
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
}

@test "no PR number: nothing to hold" {
	run_hold PR_NUMBER=
	assert_success
	run cat "$RS_GH/calls.log"
	assert_output ""
}

@test "a malformed PR number is refused" {
	run_hold PR_NUMBER="42; rm"
	assert_failure
	assert_output --partial "::error title=version PR unknown::"
}

# --- the lookup by release branch (#2064) --------------------------------------

@test "branch lookup: only the own PR on exactly this run's branch is held" {
	local number
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.9 "$SHA1")" "$(rs_pr_json 42 release/v1.1.0 "$SHA1")" \
		"$(rs_pr_json 43 release/v1.1.0 "$SHA1" "someone")"
	rs_pr_json 41 release/v1.0.9 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-41.json"
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	run_hold PR_NUMBER= BRANCH_PREFIX=release/v
	assert_success
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-42.json")" "null"
	run cat "$RS_GH/calls.log"
	for number in 41 43; do refute_output --partial "pr merge ${number}"; done
}

@test "branch lookup: no own PR on this run's branch, nothing to hold" {
	rs_set_pulls "$(rs_pr_json 41 release/v1.0.9 "$SHA1")"
	run_hold PR_NUMBER= BRANCH_PREFIX=release/v
	assert_success
	assert_output --partial "nothing to hold"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
}

@test "branch lookup: a failed list is red, never 'no PR'" {
	echo 1 >"$RS_GH/pulls.rc"
	run_hold PR_NUMBER= BRANCH_PREFIX=release/v
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
}

# --- HOLD_ALL_OWN: the hold-auto-merge job (#910) ------------------------------
# No PR number and no release branch are known: every own open version PR is
# found by its identity (author, head repository, release branch, base) and
# held, and a queued one is red by name, never written to.

SHA2="2222222222222222222222222222222222222222"

run_hold_all() {
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main RELEASE_AUTHOR="$RS_BOT" PR_NUMBER= BRANCH= \
		BRANCH_PREFIX=release/v HOLD_ALL_OWN=true RS_RETRY_DELAY=0 "$@" bash -c '"$0" 2>&1' "$SCRIPT"
}

# Number of logged gh calls containing <substring>.
gh_calls() {
	grep -cF -- "$1" "$RS_GH/calls.log" || true
}

# GitHub's exact refusal of the mutation for a token without contents: write
# (#910 live evidence, runs 46597037577 and 46597652982).
REFUSAL="GraphQL: Resource not accessible by integration (disablePullRequestAutoMerge)"

# Own PRs 44 (v1.1.0) and 45 (v1.0.9), a foreign PR 46 on a release branch
# and a PR 47 from a fork, all with auto-merge on.
own_and_foreign_prs() {
	rs_set_pulls \
		"$(rs_pr_json 44 release/v1.1.0 "$SHA1")" \
		"$(rs_pr_json 45 release/v1.0.9 "$SHA2")" \
		"$(rs_pr_json 46 release/v1.2.0 "$SHA1" "someone")" \
		"$(rs_pr_json 47 release/v1.3.0 "$SHA1" "$RS_BOT" "fork/widget")"
	rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-44.json"
	rs_pr_json 45 release/v1.0.9 "$SHA2" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-45.json"
	rs_pr_json 46 release/v1.2.0 "$SHA1" "someone" "$RS_REPO" main on >"$RS_GH/pr-46.json"
	rs_pr_json 47 release/v1.3.0 "$SHA1" "$RS_BOT" "fork/widget" main on >"$RS_GH/pr-47.json"
}

queued_reply() {
	jq -n --argjson n "$1" '{data: {repository: {pullRequest: {number: $n, mergeQueueEntry: {position: 1, state: "QUEUED"}}}}}'
}

@test "hold all: every own PR is held with no number or branch known, others untouched" {
	own_and_foreign_prs
	run_hold_all
	assert_success
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-46.json")" "squash"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-47.json")" "squash"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge 46"
	refute_output --partial "pr merge 47"
	# Only reads and the auto-merge write: no draft, ready, close, dequeue or
	# requeue call of any kind.
	run grep -vE '^(api --paginate repos/|api repos/acme/widget/pulls/(44|45)$|api graphql |pr merge (44|45) --repo acme/widget --disable-auto$)' \
		"$RS_GH/calls.log"
	assert_output ""
}

@test "hold all: a PR already off is confirmed by reading, with no write" {
	own_and_foreign_prs
	rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main off >"$RS_GH/pr-44.json"
	run_hold_all
	assert_success
	assert_output --partial "Auto-merge is off on version PR #44"
	assert_equal "$(gh_calls "pr merge 44")" "0"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: an own PR whose head is not a version is red by name after the valid ones are held" {
	own_and_foreign_prs
	rs_set_pulls \
		"$(rs_pr_json 44 release/v1.1.0 "$SHA1")" \
		"$(rs_pr_json 48 release/vnext "$SHA1")" \
		"$(rs_pr_json 45 release/v1.0.9 "$SHA2")"
	rs_pr_json 48 release/vnext "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-48.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup unreadable::own pull request(s) #48 have a head that is release/v plus"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-48.json")" "squash"
	assert_equal "$(gh_calls "pulls/48")" "0"
	assert_equal "$(gh_calls "number=48")" "0"
	# The red line comes after both holds.
	run grep -n -e "Auto-merge is off on version PR #45" -e "own pull request(s) #48" <<<"$output"
	assert_line --index 0 --partial "Auto-merge is off on version PR #45"
}

@test "hold all: the fresh read must match every identity field (author, head repository, head ref)" {
	local field
	for field in author repo ref; do
		rs_stub_gh
		own_and_foreign_prs
		case "$field" in
		author) rs_pr_json 44 release/v1.1.0 "$SHA1" "someone" "$RS_REPO" main on >"$RS_GH/pr-44.json" ;;
		repo) rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "fork/widget" main on >"$RS_GH/pr-44.json" ;;
		ref) rs_pr_json 44 release/v9.9.9 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-44.json" ;;
		esac
		run_hold_all
		assert_failure
		assert_output --partial "::error title=not the workflow's own PR::pull request #44"
		assert_equal "$(gh_calls "pr merge 44")" "0"
		# Never retried: one detail read.
		assert_equal "$(gh_calls "pulls/44")" "1"
		assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
	done
}

@test "hold all: a well-shaped merge-queue reply for another PR number is red" {
	own_and_foreign_prs
	jq -n '{data: {repository: {pullRequest: {number: 45, mergeQueueEntry: null}}}}' >"$RS_GH/queue-44.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::the merge queue state of pull request #44"
	assert_equal "$(gh_calls "pr merge 44")" "0"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: a merge-queue reply with data and a non-empty errors array is red" {
	own_and_foreign_prs
	jq -n '{data: {repository: {pullRequest: {number: 44, mergeQueueEntry: null}}},
		errors: [{message: "Something went wrong"}]}' >"$RS_GH/queue-44.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::the merge queue state of pull request #44"
	assert_equal "$(gh_calls "pr merge 44")" "0"
}

@test "hold all: owner and name are sent to GraphQL as strings, even when they look like a number or a boolean" {
	rs_set_pulls "$(rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "123/true")"
	rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "123/true" main on >"$RS_GH/pr-44.json"
	run_hold_all REPO=123/true
	assert_success
	assert_equal "$(gh_calls "api graphql -f owner=123 -f name=true -F number=44 ")" "2"
}

@test "hold all: a transient error on a PR's read is retried once, then held" {
	own_and_foreign_prs
	echo "number=44|1" >"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_output --partial "::warning title=merge queue unreadable (transient)::"
	refute_output --partial "::error"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a write that fails transiently without effect is retried and then held" {
	own_and_foreign_prs
	echo "--disable-auto|1" >"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_output --partial "::warning title=auto-merge still on (transient)::could not turn auto-merge off on version PR #44"
	assert_equal "$(gh_calls "pr merge 44")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a lost reply after the write is settled by the retry's fresh read, with no second write" {
	own_and_foreign_prs
	touch "$RS_GH/disable.lost-reply"
	run_hold_all
	assert_success
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
	assert_equal "$(gh_calls "pr merge 44")" "1"
	assert_equal "$(gh_calls "pr merge 45")" "1"
}

@test "hold all: a transient error on both attempts is red for that PR only; at most two attempts" {
	own_and_foreign_prs
	echo "pulls/44|9" >"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=auto-merge state unknown::version PR #44: GitHub failed transiently on both attempts"
	assert_equal "$(gh_calls "pulls/44")" "2"
	assert_equal "$(gh_calls "pr merge 44")" "0"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: a transient error on the PR list is retried once" {
	own_and_foreign_prs
	echo "--paginate|1" >"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a PR list that fails transiently twice is red and holds nothing" {
	own_and_foreign_prs
	echo "--paginate|9" >"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::GitHub failed transiently on both attempts"
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(gh_calls "pr merge")" "0"
}

# A sleep that only logs its delay, so the tests see which wait was chosen.
fake_sleep() {
	printf '#!/usr/bin/env bash\necho "$1" >>"%s/sleep.log"\n' "$RS_GH" >"${BATS_TEST_TMPDIR}/bin/sleep"
	chmod +x "${BATS_TEST_TMPDIR}/bin/sleep"
}

SECONDARY="gh: You have exceeded a secondary rate limit. Please wait a few minutes before you try again. (HTTP 403)"

@test "hold all: a refusal of the list in a repository named timeout is red after one call, even if a retry would see no PR" {
	rs_set_pulls
	echo "--paginate|1|HTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/timeout/pulls)" \
		>"$RS_GH/flaky"
	run_hold_all REPO=acme/timeout
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::could not list open pull requests of acme/timeout: gh exited 1: HTTP 403: Resource not accessible by integration"
	refute_output --partial "transient"
	refute_output --partial "nothing to hold"
	assert_equal "$(gh_calls "--paginate")" "1"
}

@test "hold all: transient words in the repository name never make a failure retried" {
	local name
	for name in timeout timed-out unexpected-EOF connection-reset i-o-timeout secondary-rate-limit HTTP-502 abuse; do
		rs_stub_gh
		rm -f "$RS_GH"/flaky*
		rs_set_pulls
		echo "--paginate|1|HTTP 404: Not Found (https://api.github.com/repos/acme/${name}/pulls)" >"$RS_GH/flaky"
		run_hold_all REPO="acme/${name}"
		assert_failure
		assert_output --partial "::error title=pull request lookup failed::"
		refute_output --partial "transient"
		assert_equal "$(gh_calls "--paginate")" "1"
	done
}

@test "hold all: a refusal whose text also holds transient words is red after one call" {
	own_and_foreign_prs
	echo "pulls/44|1|gh: Resource not accessible by integration; request timed out after a secondary rate limit (HTTP 403)" \
		>"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=version PR unreadable::could not read pull request #44: gh exited 1: gh: Resource not accessible"
	refute_output --partial "rate limited"
	refute_output --partial "transient"
	assert_equal "$(gh_calls "pulls/44")" "1"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: a secondary rate limit on the list waits a minute, then retries once" {
	own_and_foreign_prs
	fake_sleep
	echo "--paginate|1|${SECONDARY}" >"$RS_GH/flaky"
	run_hold_all RS_RETRY_DELAY= RS_RATE_LIMIT_DELAY=
	assert_success
	assert_output --partial "::warning title=pull request lookup failed (rate limited)::"
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(cat "$RS_GH/sleep.log")" "60"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a secondary rate limit on the write waits a minute, then the write is held" {
	own_and_foreign_prs
	fake_sleep
	echo "--disable-auto|1|GraphQL: You have exceeded a secondary rate limit. Please wait a few minutes before you try again. (disablePullRequestAutoMerge)" \
		>"$RS_GH/flaky"
	run_hold_all RS_RETRY_DELAY= RS_RATE_LIMIT_DELAY=
	assert_success
	assert_equal "$(gh_calls "pr merge 44")" "2"
	assert_equal "$(cat "$RS_GH/sleep.log")" "60"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a 5xx waits the short delay before its one retry" {
	own_and_foreign_prs
	fake_sleep
	echo "--paginate|1|gh: HTTP 502" >"$RS_GH/flaky"
	run_hold_all RS_RETRY_DELAY= RS_RATE_LIMIT_DELAY=
	assert_success
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(cat "$RS_GH/sleep.log")" "5"
}

@test "hold all: a secondary rate limit on both attempts is red, after two calls" {
	own_and_foreign_prs
	echo "--paginate|9|${SECONDARY}" >"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::GitHub failed transiently on both attempts"
	assert_equal "$(gh_calls "--paginate")" "2"
}

@test "hold all: a secondary rate limit on both attempts for one PR is red for that PR only" {
	own_and_foreign_prs
	echo "pulls/44|9|${SECONDARY}" >"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=auto-merge state unknown::version PR #44: GitHub failed transiently on both attempts"
	assert_equal "$(gh_calls "pulls/44")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: a primary rate limit or a bare 429 is red after one call" {
	local message
	for message in "gh: API rate limit exceeded for installation ID 123. (HTTP 403)" "gh: HTTP 429"; do
		rs_stub_gh
		rm -f "$RS_GH"/flaky*
		own_and_foreign_prs
		echo "--paginate|1|${message}" >"$RS_GH/flaky"
		run_hold_all
		assert_failure
		assert_output --partial "::error title=pull request lookup failed::"
		assert_equal "$(gh_calls "--paginate")" "1"
	done
}

@test "hold all: gh's config refusal under a path holding i/o timeout is red after one call" {
	rs_set_pulls
	local dir="/tmp/cfg/i/o timeout"
	echo "--paginate|1|warning: failed to load config: open ${dir}/config.yml: permission denied\\nfailed to create root command: failed to read configuration: open ${dir}/config.yml: permission denied" \
		>"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	assert_output --partial "config.yml: permission denied"
	refute_output --partial "transient"
	refute_output --partial "nothing to hold"
	assert_equal "$(gh_calls "--paginate")" "1"
}

@test "hold all: a refusal for a repository ending in /EOF is red after one call" {
	rs_set_pulls
	echo "--paginate|1|HTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/EOF/pulls)" \
		>"$RS_GH/flaky"
	run_hold_all REPO=acme/EOF
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "transient"
	assert_equal "$(gh_calls "--paginate")" "1"
}

@test "hold all: a transport phrase in the middle of a path is red after one call" {
	rs_set_pulls
	echo '--paginate|1|Get "https://api.github.com/repos/acme/widget/pulls": open /tmp/i/o timeout/x: no such file or directory' \
		>"$RS_GH/flaky"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "transient"
	assert_equal "$(gh_calls "--paginate")" "1"
}

@test "hold all: a dropped connection on the list (Go's EOF) waits the short delay and retries once" {
	own_and_foreign_prs
	fake_sleep
	echo '--paginate|1|Get "https://api.github.com/repos/acme/widget/pulls?state=open&base=main&per_page=100": EOF' \
		>"$RS_GH/flaky"
	run_hold_all RS_RETRY_DELAY= RS_RATE_LIMIT_DELAY=
	assert_success
	assert_output --partial "::warning title=pull request lookup failed (transient)::"
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(cat "$RS_GH/sleep.log")" "5"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a response cut off after its headers (bare unexpected EOF) is retried once" {
	own_and_foreign_prs
	fake_sleep
	echo '--paginate|1|unexpected EOF' >"$RS_GH/flaky"
	run_hold_all RS_RETRY_DELAY= RS_RATE_LIMIT_DELAY=
	assert_success
	assert_output --partial "::warning title=pull request lookup failed (transient)::"
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(cat "$RS_GH/sleep.log")" "5"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a write dropped before it took effect (Post EOF) is written once more, then held" {
	own_and_foreign_prs
	echo '--disable-auto|1|Post "https://api.github.com/graphql": EOF' >"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_equal "$(gh_calls "pr merge 44")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a write whose reply was lost (Post EOF) is settled by a fresh read, with no second write" {
	own_and_foreign_prs
	echo 'Post "https://api.github.com/graphql": EOF' >"$RS_GH/disable.lost-reply"
	run_hold_all
	assert_success
	assert_equal "$(gh_calls "pr merge 44")" "1"
	assert_equal "$(gh_calls "pulls/44")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: an HTTP/2 GOAWAY on a PR read is retried once, then held" {
	own_and_foreign_prs
	echo '/pulls/44|1|Get "https://api.github.com/repos/acme/widget/pulls/44": http2: server sent GOAWAY and closed the connection; LastStreamID=1, ErrCode=NO_ERROR, debug=""' \
		>"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_equal "$(gh_calls "pulls/44")" "3"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "hold all: a warning line before a dropped connection still gets the one retry" {
	own_and_foreign_prs
	echo '--paginate|1|A new release of gh is available: 2.1.0 -> 2.2.0\nGet "https://api.github.com/repos/acme/widget/pulls": EOF' \
		>"$RS_GH/flaky"
	run_hold_all
	assert_success
	assert_equal "$(gh_calls "--paginate")" "2"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-44.json")" "null"
}

@test "the in-job hold (default mode) never retries a transient error" {
	rs_pr_json 42 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" main on >"$RS_GH/pr-42.json"
	echo "pulls/42|1" >"$RS_GH/flaky"
	run_hold RS_RETRY_DELAY=0
	assert_failure
	assert_output --partial "::error title=version PR unreadable::could not read pull request #42: gh exited 1: HTTP 502"
	refute_output --partial "transient"
	assert_equal "$(gh_calls "pulls/42")" "1"
}

@test "hold all: no own PR open is green and writes nothing" {
	rs_set_pulls "$(rs_pr_json 46 release/v1.2.0 "$SHA1" "someone")"
	run_hold_all
	assert_success
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
}

@test "hold all: identity is re-read before each write; a retargeted PR is red and untouched" {
	own_and_foreign_prs
	# Listed as own, retargeted before the hold's read.
	rs_pr_json 44 release/v1.1.0 "$SHA1" "$RS_BOT" "$RS_REPO" develop on >"$RS_GH/pr-44.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=not the workflow's own PR::pull request #44"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge 44"
	# The other own PR is still held.
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
}

@test "hold all: a queued PR is red by name, never written to or reported held" {
	own_and_foreign_prs
	queued_reply 44 >"$RS_GH/queue-44.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=version PR queued::version PR #44 is in the merge queue"
	refute_output --partial "Auto-merge is off on version PR #44"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge 44"
	refute_output --regexp "dequeue|enqueue"
	assert_equal "$(jq -r '.auto_merge' "$RS_GH/pr-45.json")" "null"
	assert_equal "$(grep '^failure-reason=' "$GITHUB_OUTPUT" | tail -n 1)" "failure-reason=version-pr-queued"
}

@test "hold all: a PR that enters the queue during the hold is red by name" {
	own_and_foreign_prs
	queued_reply 45 >"$RS_GH/queue-45.next.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=version PR queued::version PR #45 is in the merge queue"
}

@test "hold all: an unreadable merge-queue state is red, never read as not queued" {
	own_and_foreign_prs
	echo '{"data": {"repository": {"pullRequest": {"number": 44}}}}' >"$RS_GH/queue-44.json"
	echo 'HTTP 403' >"$RS_GH/queue-45.json"
	echo 1 >"$RS_GH/queue-45.rc"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::the merge queue state of pull request #44 came back without"
	assert_output --partial "::error title=merge queue unreadable::could not read the merge queue state of pull request #45"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge 44"
	refute_output --partial "pr merge 45"
	# Neither a malformed reply nor a refusal is retried.
	assert_equal "$(gh_calls "number=45")" "1"
	assert_equal "$(gh_calls "number=44")" "1"
}

@test "hold all: a GraphQL error reply is red" {
	own_and_foreign_prs
	echo '{"data": null, "errors": [{"message": "Resource not accessible by integration"}]}' >"$RS_GH/queue-44.json"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=merge queue unreadable::"
}

@test "hold all: a failed read-back is red (auto-merge still on)" {
	own_and_foreign_prs
	touch "$RS_GH/sticky-auto"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=auto-merge still on::"
	refute_output --partial "Auto-merge is off on version PR #44"
}

@test "hold all: GitHub's refusal of the write is loud red, never retried, nothing reported held" {
	own_and_foreign_prs
	echo "$REFUSAL" >"$RS_GH/disable.err"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=auto-merge still on::could not turn auto-merge off on version PR #44: gh exited 1: ${REFUSAL}"
	assert_output --partial "::error title=auto-merge still on::could not turn auto-merge off on version PR #45: gh exited 1: ${REFUSAL}"
	refute_output --partial "Auto-merge is off"
	refute_output --partial "transient"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-44.json")" "squash"
	assert_equal "$(jq -r '.auto_merge.merge_method' "$RS_GH/pr-45.json")" "squash"
	# One write per PR: a refusal is not transient.
	assert_equal "$(gh_calls "pr merge 44")" "1"
	assert_equal "$(gh_calls "pr merge 45")" "1"
	assert_equal "$(grep '^failure-reason=' "$GITHUB_OUTPUT" | tail -n 1)" "failure-reason=auto-merge-still-on"
}

@test "hold all: an unreadable open-PR list is red" {
	echo 'HTTP 500' >"$RS_GH/pulls.json"
	echo 1 >"$RS_GH/pulls.rc"
	run_hold_all
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
}

@test "hold all: refuses a known PR number, a branch, no prefix, no base or an unknown mode" {
	run_hold_all PR_NUMBER=42
	assert_failure
	assert_output --partial "::error title=hold scope unknown::"
	run_hold_all BRANCH=release/v1.1.0
	assert_failure
	assert_output --partial "::error title=hold scope unknown::"
	run_hold_all BRANCH_PREFIX=
	assert_failure
	assert_output --partial "::error title=hold scope unknown::"
	run_hold_all DEFAULT_BRANCH=
	assert_failure
	assert_output --partial "::error title=hold scope unknown::"
	run_hold_all HOLD_ALL_OWN=yes
	assert_failure
	assert_output --partial "::error title=hold scope unknown::"
	run cat "$RS_GH/calls.log"
	assert_output ""
}

@test "hold all: a release identity that is not a bot login is refused" {
	own_and_foreign_prs
	run_hold_all RELEASE_AUTHOR="[bot]"
	assert_failure
	assert_output --partial "::error title=release identity unknown::"
	run cat "$RS_GH/calls.log"
	refute_output --partial "pr merge"
}
