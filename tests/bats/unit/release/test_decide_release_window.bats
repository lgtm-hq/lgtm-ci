#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/release/decide-release-window.sh (#1870)
#
# The window decides when a version PR is created. A stub gh holds the open
# pull requests; nothing here needs a repository.

load "../../../helpers/common"
load "../../../helpers/github_env"
load "../../../helpers/release_state"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/decide-release-window.sh"
HEAD_SHA="1111111111111111111111111111111111111111"

setup() {
	setup_temp_dir
	setup_github_env
	RS_GH="${BATS_TEST_TMPDIR}/gh-stub"
	export RS_GH RS_REPO RS_BOT
	rs_stub_gh
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

# Usage: run_window <event> [NAME=VALUE...]
run_window() {
	local event="$1"
	shift
	run env REPO="$RS_REPO" DEFAULT_BRANCH=main BRANCH_PREFIX=release/v RELEASE_AUTHOR="$RS_BOT" \
		RELEASE_WINDOW=scheduled EVENT_NAME="$event" "$@" bash -c '"$0" 2>&1' "$SCRIPT"
}

writes() {
	grep -E '^pr (merge|close|comment)' "$RS_GH/calls.log" || true
}

@test "no window configured: every run proceeds and the open PRs are not even read" {
	run_window push RELEASE_WINDOW=
	assert_success
	assert_line "proceed=true"
	assert_line "reason=window-disabled"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "scheduled window: a schedule event proceeds without reading the open PRs" {
	run_window schedule
	assert_success
	assert_line "proceed=true"
	assert_line "reason=scheduled"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "pushes before the window: no version PR is open, so the run is a green no-op" {
	run_window push
	assert_success
	assert_line "proceed=false"
	assert_line "reason=outside-window"
	assert_output --partial "::notice title=outside release window::"
	assert_equal "$(writes)" ""
}

@test "a plain manual dispatch is outside the window like a push" {
	run_window workflow_dispatch
	assert_success
	assert_line "proceed=false"
	assert_line "reason=outside-window"
}

@test "a workflow_run event is outside the window like a push" {
	run_window workflow_run
	assert_success
	assert_line "proceed=false"
}

@test "push with an own version PR open: the run proceeds to keep that PR current" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "proceed=true"
	assert_line "reason=open-candidate"
	assert_equal "$(writes)" ""
}

@test "push with two own version PRs open proceeds, so the later checks refuse them by name" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")" "$(rs_pr_json 43 release/v1.1.0 "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "reason=open-candidate"
}

@test "push with an own PR whose head is not a version still counts as an open candidate" {
	rs_set_pulls "$(rs_pr_json 42 release/vnext "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "proceed=true"
	assert_line "reason=open-candidate"
}

@test "a foreign PR titled like a version PR does not open the window" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA" mallory)"
	run_window push
	assert_success
	assert_line "proceed=false"
}

@test "a fork PR from a branch named like the release branch does not open the window" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA" "$RS_BOT" fork/widget)"
	run_window push
	assert_success
	assert_line "proceed=false"
}

@test "another tag family's version PR does not open the window for this family" {
	rs_set_pulls "$(rs_pr_json 42 release/actions-v2.0.1 "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "proceed=false"
	assert_line "reason=outside-window"
}

@test "the open PR list cannot be read: red, never 'no PR'" {
	echo 1 >"$RS_GH/pulls.rc"
	run_window push
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "proceed="
}

@test "urgent dispatch by a listed actor bypasses the window and is logged" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS="alice, bob" ACTOR=bob
	assert_success
	assert_line "proceed=true"
	assert_line "reason=urgent"
	assert_output --partial "::notice title=urgent release::bob bypassed the release window"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "**Urgent release:** \`bob\` bypassed the release window"
}

@test "urgent dispatch: logins compare without case, and an App bot can be listed" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS="Alice ops-bot[bot]" ACTOR=alice
	assert_success
	assert_line "reason=urgent"
	run_window workflow_dispatch URGENT=true URGENT_ACTORS="Alice ops-bot[bot]" ACTOR="ops-bot[bot]"
	assert_success
	assert_line "reason=urgent"
}

@test "urgent dispatch by an actor who is not listed fails and writes nothing" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA" "$RS_BOT" "$RS_REPO" main on)"
	run_window workflow_dispatch URGENT=true URGENT_ACTORS="alice,bob" ACTOR=mallory
	assert_failure
	assert_output --partial "::error title=urgent release not authorized::mallory is not listed"
	assert_output --partial "the next scheduled window runs as usual"
	refute_output --partial "proceed="
	assert_equal "$(cat "$RS_GH/calls.log")" ""
	run grep -c '^failure-reason=urgent-release-not-authorized$' "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "urgent dispatch with nobody listed fails: the default authorizes no one" {
	run_window workflow_dispatch URGENT=true ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release not authorized::urgent-release-actors is empty"
}

@test "urgent dispatch: a listed name that only contains the actor's does not authorize" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS="alice-admin" ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release not authorized::"
}

@test "urgent-release on a push or schedule event is refused: it is a dispatch input" {
	run_window push URGENT=true URGENT_ACTORS=alice ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release refused::"
	run_window schedule URGENT=true URGENT_ACTORS=alice ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release refused::"
}

@test "urgent-release without a release window is a misconfiguration, not a silent pass" {
	run_window workflow_dispatch RELEASE_WINDOW= URGENT=true URGENT_ACTORS=alice ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release misconfigured::"
}

@test "a malformed actor list fails closed instead of matching by accident" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS='alice;rm' ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release misconfigured::"
	run_window workflow_dispatch URGENT=true URGENT_ACTORS='*' ACTOR=alice
	assert_failure
	assert_output --partial "::error title=urgent release misconfigured::"
}

@test "an empty triggering actor is refused" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS=alice ACTOR=
	assert_failure
	assert_output --partial "::error title=urgent release refused::"
}

@test "an unknown release-window value fails instead of being read as no window" {
	run_window push RELEASE_WINDOW=daily
	assert_failure
	assert_output --partial "::error title=release window unknown::"
}

@test "an urgent-release value that is not a boolean fails" {
	run_window workflow_dispatch URGENT=yes
	assert_failure
	assert_output --partial "::error title=urgent release misconfigured::"
}

@test "an event without a repository (empty default branch) fails before any decision" {
	run_window schedule DEFAULT_BRANCH=
	assert_failure
	assert_output --partial "::error title=version PR lookup misconfigured::"
}

# --- version-pr after prepare (the hook path) ---------------------------------

# What prepare hands over. Usage: after_prepare <proceed> <reason> [candidates]
after_prepare() {
	printf '%s\n' "PREPARE_RESULT=success" "PREPARE_PROCEED=$1" "PREPARE_REASON=$2" "PREPARE_CANDIDATES=${3:-}"
}

# run_window with prepare's hand-over. Usage: run_after <event> <proceed> <reason> <candidates> [NAME=VALUE...]
run_after() {
	local event="$1" proceed="$2" reason="$3" candidates="$4"
	shift 4
	run_window "$event" PREPARE_RESULT=success PREPARE_PROCEED="$proceed" PREPARE_REASON="$reason" \
		PREPARE_CANDIDATES="$candidates" "$@"
}

failure_reason() {
	sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
}

OTHER_SHA="2222222222222222222222222222222222222222"

@test "version-pr keeps prepare's no-op: a PR that appeared since belongs to the run that opened it" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_after push false outside-window ""
	assert_success
	assert_line "proceed=false"
	assert_line "reason=outside-window"
	refute_output --partial "candidates="
}

@test "version-pr is bound to prepare's candidate: the same PR at the same head goes on with prepare's list" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_success
	assert_line "proceed=true"
	assert_line "reason=open-candidate"
	assert_line "candidates=42:1.0.1:${HEAD_SHA}"
	assert_equal "$(writes)" ""
}

@test "the candidate was closed while the hook ran: red, not a green no-op and no new pull request" {
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=release candidate changed::this run is outside the release window and went on only to keep version PR #42 (1.0.1 at ${HEAD_SHA}) current"
	assert_output --partial "the open version PRs are now: none"
	refute_output --partial "proceed="
	refute_output --partial "candidates="
	assert_equal "$(failure_reason)" "release-candidate-changed"
	assert_equal "$(writes)" ""
}

@test "the candidate was closed and another PR opened while the hook ran: the new one is not adopted" {
	# PR A (#42) is gone; PR B (#57) for the same version is open in its place.
	rs_set_pulls "$(rs_pr_json 57 release/v1.0.1 "$OTHER_SHA")"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	assert_output --partial "the open version PRs are now: #57 (1.0.1 at ${OTHER_SHA})"
	refute_output --partial "candidates="
	refute_output --partial "proceed=true"
	assert_equal "$(failure_reason)" "release-candidate-changed"
}

@test "the candidate's head moved while the hook ran: same number, another commit: red" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$OTHER_SHA")"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
	refute_output --partial "proceed=true"
}

@test "a second version PR appeared beside the candidate while the hook ran: red" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")" "$(rs_pr_json 57 release/v1.1.0 "$OTHER_SHA")"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=release candidate changed::"
}

@test "the open PRs cannot be read after prepare: red, the binding is not skipped" {
	echo 1 >"$RS_GH/pulls.rc"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=pull request lookup failed::"
	refute_output --partial "proceed="
}

@test "prepare proceeded on a schedule: version-pr reaches the same decision and reads no PR" {
	run_after schedule true scheduled ""
	assert_success
	assert_line "reason=scheduled"
	assert_equal "$(cat "$RS_GH/calls.log")" ""
}

@test "prepare decided for another event than this job sees: red" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_after push true scheduled ""
	assert_failure
	assert_output --partial "::error title=release window changed::the prepare job decided 'scheduled' for this run and this job decides 'outside-window' for event 'push'"
	refute_output --partial "proceed="
	run_after schedule true open-candidate "42:1.0.1:${HEAD_SHA}"
	assert_failure
	assert_output --partial "::error title=release window changed::the prepare job decided 'open-candidate' for this run and this job decides 'scheduled'"
	run_after schedule false outside-window ""
	assert_failure
	assert_output --partial "::error title=release window changed::"
}

@test "prepare's decision does not weaken the urgent authorization in version-pr" {
	run_after workflow_dispatch true urgent "" URGENT=true URGENT_ACTORS=alice ACTOR=mallory
	assert_failure
	assert_output --partial "::error title=urgent release not authorized::"
}

@test "prepare's urgent decision holds for the authorized actor in version-pr" {
	run_after workflow_dispatch true urgent "" URGENT=true URGENT_ACTORS=alice ACTOR=alice
	assert_success
	assert_line "reason=urgent"
}

@test "a hand-over that is incomplete or contradicts itself is red, never read as 'prepare did not run'" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	local case_
	# proceed | reason | candidates
	for case_ in \
		"true||" \
		"|open-candidate|42:1.0.1:${HEAD_SHA}" \
		"||42:1.0.1:${HEAD_SHA}" \
		"true|open-candidate|" \
		"true|scheduled|42:1.0.1:${HEAD_SHA}" \
		"false|open-candidate|42:1.0.1:${HEAD_SHA}" \
		"true|outside-window|" \
		"false|scheduled|" \
		"true|window-disabled|" \
		"true|open-candidate|42:1.0.1:abc" \
		"true|open-candidate|42:1.0.1:${HEAD_SHA} " \
		"true|open-candidate|x:1.0.1:${HEAD_SHA}" \
		"true|open-candidate|42:1.0.1:${HEAD_SHA};57:1.0.1:${OTHER_SHA}"; do
		IFS='|' read -r proceed reason candidates <<<"$case_"
		run_window push PREPARE_PROCEED="$proceed" PREPARE_REASON="$reason" PREPARE_CANDIDATES="$candidates"
		assert_failure
		assert_output --partial "::error title=release window unreadable::"
		refute_line --regexp '^proceed='
	done
}

@test "prepare succeeded and handed over nothing: red, this job does not decide on its own" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_window push PREPARE_RESULT=success
	assert_failure
	assert_output --partial "::error title=release window unreadable::the prepare job (result 'success') handed over proceed='', reason='', candidates=''"
	refute_line --regexp '^proceed='
}

@test "prepare was skipped (no hook): this job decides on its own, as before" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_window push PREPARE_RESULT=skipped
	assert_success
	assert_line "reason=open-candidate"
	assert_line "candidates=42:1.0.1:${HEAD_SHA}"
}

@test "a skipped prepare that still hands something over, or a failed one, is refused" {
	run_window push PREPARE_RESULT=skipped PREPARE_PROCEED=true PREPARE_REASON=scheduled
	assert_failure
	assert_output --partial "::error title=release window unreadable::"
	run_window push PREPARE_RESULT=failure
	assert_failure
	assert_output --partial "::error title=release window unreadable::the prepare job ended as 'failure'"
}

@test "two candidates from prepare, both still open at the same heads: bound to both" {
	rs_set_pulls "$(rs_pr_json 57 release/v1.1.0 "$OTHER_SHA")" "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_after push true open-candidate "42:1.0.1:${HEAD_SHA} 57:1.1.0:${OTHER_SHA}"
	assert_success
	assert_line "candidates=42:1.0.1:${HEAD_SHA} 57:1.1.0:${OTHER_SHA}"
}

@test "a malformed decision from prepare fails" {
	run_window push PREPARE_PROCEED=maybe
	assert_failure
	assert_output --partial "::error title=release window unreadable::"
}

@test "GitHub Enterprise Server: the urgent log links the run on the instance, not github.com" {
	run_window workflow_dispatch URGENT=true URGENT_ACTORS=alice ACTOR=alice \
		GITHUB_SERVER_URL=https://ghe.example.test GITHUB_RUN_ID=77
	assert_success
	assert_output --partial "https://ghe.example.test/${RS_REPO}/actions/runs/77"
	refute_output --partial "github.com"
}

# --- the candidates a run outside the window goes on for ------------------------

@test "open-candidate names the pull request the run goes on for: number, version and head" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "reason=open-candidate"
	assert_line "candidates=42:1.0.1:${HEAD_SHA}"
	run grep -c "^candidates=42:1.0.1:${HEAD_SHA}$" "$GITHUB_OUTPUT"
	assert_output "1"
}

@test "several open own PRs are all named, in number order, so a later change of any is seen" {
	local other="2222222222222222222222222222222222222222"
	rs_set_pulls "$(rs_pr_json 43 release/v1.1.0 "$other")" "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")" \
		"$(rs_pr_json 44 release/v1.0.1 "$HEAD_SHA" mallory)"
	run_window push
	assert_success
	assert_line "candidates=42:1.0.1:${HEAD_SHA} 43:1.1.0:${other}"
}

@test "an own PR with a head that is not a version is named with no version" {
	rs_set_pulls "$(rs_pr_json 42 release/vnext "$HEAD_SHA")"
	run_window push
	assert_success
	assert_line "candidates=42:-:${HEAD_SHA}"
}

@test "a scheduled, an urgent and a no-op run name no candidate: they are not bound to one" {
	rs_set_pulls "$(rs_pr_json 42 release/v1.0.1 "$HEAD_SHA")"
	run_window schedule
	assert_success
	refute_output --partial "candidates="
	run_window workflow_dispatch URGENT=true URGENT_ACTORS=alice ACTOR=alice
	assert_success
	assert_line "reason=urgent"
	refute_output --partial "candidates="
	echo '[]' >"$RS_GH/pulls.json"
	run_window push
	assert_success
	assert_line "reason=outside-window"
	refute_output --partial "candidates="
	run grep -c '^candidates=' "$GITHUB_OUTPUT"
	assert_output "0"
}
