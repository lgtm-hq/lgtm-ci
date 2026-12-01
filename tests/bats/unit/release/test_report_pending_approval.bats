#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/release/report-pending-approval.sh (#1763)
#
# gh is a stub that answers from recorded API answers in
# tests/fixtures/pending-approval; each test moves their timestamps relative
# to now with jq and logs every gh call to GH_CALLS.

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/gh_issue_stub"

setup() {
	setup_temp_dir
	save_path
	export SCRIPT="${PROJECT_ROOT}/scripts/ci/release/report-pending-approval.sh"
	export RECORDED="${PROJECT_ROOT}/tests/fixtures/pending-approval"
	export API="${BATS_TEST_TMPDIR}/api"
	mkdir -p "$API"
	export GH_TOKEN=test-token
	export GITHUB_REPOSITORY=octo-org/octo-repo
	export GITHUB_SERVER_URL=https://github.com
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	export WATCH_WORKFLOW=publish.yml
	export APPROVAL_ENVIRONMENT=pypi
	export THRESHOLD_MINUTES=60
	export TRACKING_KEY=publish
	export MAX_RUNS=20
	export FAILURE_ISSUE_LABELS="ci,release,automation"
	export GITHUB_RUN_NUMBER=1
	install_pending_stub
	# Default: run 4101 has waited two hours on pypi.
	waiting_runs "$(ago 7200)"
	jq --arg t "$(ago 7200)" '.[0].wait_timer_started_at = $t' \
		"$RECORDED/pending-pypi.json" >"$API/pending_4101.json"
	cp "$RECORDED/approvals-none.json" "$API/approvals_4101.json"
	cp "$RECORDED/attempt-completed.json" "$API/run_4101.json"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# ago <seconds>: an API timestamp that many seconds before now.
ago() {
	jq -rn --argjson s "$1" 'now - $s | floor | todate'
}

# waiting_runs <run_started_at>...: one waiting run per timestamp, ids 4101 up.
waiting_runs() {
	jq --args '.workflow_runs[0] as $r
		| .workflow_runs = [$ARGS.positional | to_entries[]
			| $r + {id: (4101 + .key), run_started_at: .value, created_at: .value}]
		| .total_count = (.workflow_runs | length)' \
		"$@" <"$RECORDED/runs-waiting.json" >"$API/runs_page1.json"
}

# reviews <state>...: a review history for pypi with one review per state.
reviews() {
	jq --args '.[0] as $r | [$ARGS.positional[] | $r + {state: .}]' "$@" \
		<"$RECORDED/approvals-rejected.json" >"$API/approvals_4101.json"
}

# completed_attempt <conclusion> <run_started_at>: attempt 1 of run 4101.
completed_attempt() {
	jq --arg c "$1" --arg t "$2" '.conclusion = $c | .run_started_at = $t' \
		"$RECORDED/attempt-completed.json" >"$API/attempt_4101_1.json"
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
}

# reported_issue [<approved>:<rejected>]: issue #31 for run 4101 attempt 1,
# filed when pypi's review history held that many reviews (default 0:0).
reported_issue() {
	add_issue 31 "github-actions[bot]" Bot \
		$'<!-- lgtm-ci:pending-approval:publish:4101:1 -->\n<!-- lgtm-ci:pending-approval-reviews:'"${1:-0:0}"$' -->\n\n## Summary\n\nwaiting'
}

# install_pending_stub: gh answers the Actions API from the files in $API and
# hands issue listings and single-issue reads to the shared tracking-issue
# stub (tests/helpers/gh_issue_stub.bash), which reads STUB_ISSUES. A
# pending_<run>.json.<n> file, when present, answers the n-th and later reads
# of that run's pending deployments.
install_pending_stub() {
	install_gh_issue_stub
	mv "${BATS_TEST_TMPDIR}/bin/gh" "${BATS_TEST_TMPDIR}/bin/gh-issue-stub"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$GH_CALLS"
body_file="" body=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
	case "${args[i]}" in
	--body-file) body_file="${args[i + 1]}" ;;
	--body) body="${args[i + 1]}" ;;
	esac
done
repo="repos/${GITHUB_REPOSITORY}"
case "$1 $2" in
"api --paginate")
	case "$3" in
	"${repo}/issues?"*) GH_CALLS=/dev/null exec "${0%/*}/gh-issue-stub" "$@" ;;
	"${repo}/actions/workflows/${WATCH_WORKFLOW}/runs?status=waiting&per_page=100")
		[[ -z "${FAIL_RUNS:-}" ]] || exit 1
		cat "$API"/runs_page*.json
		;;
	*) exit 3 ;;
	esac
	;;
"api ${repo}/issues/"*) GH_CALLS=/dev/null exec "${0%/*}/gh-issue-stub" "$@" ;;
"api ${repo}/actions/runs/"*)
	path="${2#"${repo}/actions/runs/"}"
	case "$path" in
	*/pending_deployments)
		file="pending_${path%%/*}.json"
		reads="$(($(cat "$API/$file.reads" 2>/dev/null || echo 0) + 1))"
		echo "$reads" >"$API/$file.reads"
		for ((n = reads; n > 1; n--)); do
			if [[ -f "$API/$file.$n" ]]; then
				file="$file.$n"
				break
			fi
		done
		;;
	*/approvals) file="approvals_${path%%/*}.json" ;;
	*/attempts/*) file="attempt_${path%%/*}_${path##*/}.json" ;;
	*/*) exit 3 ;;
	*) file="run_${path}.json" ;;
	esac
	if [[ -n "${DELETED_RUN:-}" && "$file" == attempt_* ]]; then
		echo "gh: Not Found (HTTP 404)" >&2
		exit 1
	fi
	[[ -f "$API/$file" ]] || exit 1
	cat "$API/$file"
	;;
"label list") printf 'CI\nrelease\n' ;;
"issue create")
	[[ -z "${STUB_CREATE_FAIL:-}" ]] || exit 1
	cp "$body_file" "$API/created_body.md"
	echo "https://github.com/octo-org/octo-repo/issues/77"
	;;
"issue edit") cp "$body_file" "$API/edited_body.md" ;;
"issue comment") printf '%s' "$body" >"$API/comment.md" ;;
"issue close") ;;
*) exit 3 ;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
}

assert_no_issue_write() {
	run grep -E '^issue (create|edit|comment|close)' "$GH_CALLS"
	assert_failure
}

assert_refused() {
	local title="$1"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=invalid ${title}::"
	run grep -c . "$GH_CALLS"
	assert_output "0"
}

# --- input refusals: each fails before any API call --------------------------

@test "report-pending-approval: refuses a workflow that is not a bare workflow file name" {
	local bad
	for bad in "" "../publish.yml" "publish.json" "a.yml;id" ".hidden.yml" \
		"sub/publish.yml" "$(printf 'p%.0s' {1..125}).yml"; do
		WATCH_WORKFLOW="$bad" assert_refused workflow
	done
}

@test "report-pending-approval: refuses an environment outside GitHub's name rules" {
	local bad
	for bad in "" " pypi" "pypi " 'py$pi' 'py`pi' "py/pi" $'py\npi' \
		"$(printf 'e%.0s' {1..256})"; do
		APPROVAL_ENVIRONMENT="$bad" assert_refused environment
	done
	APPROVAL_ENVIRONMENT="$(printf 'e%.0s' {1..255})" run bash "$SCRIPT"
	refute_output --partial "invalid environment"
}

@test "report-pending-approval: refuses a threshold outside 5 to 40320 minutes" {
	local bad
	for bad in 4 0 40321 99999 1.5 6O -60 " 60"; do
		THRESHOLD_MINUTES="$bad" assert_refused threshold-minutes
	done
}

@test "report-pending-approval: refuses a tracking key that is not a lower-case slug" {
	local bad
	for bad in "" Publish -publish pub_lish "pub lish" "pub:lish" \
		"$(printf 'k%.0s' {1..64})"; do
		TRACKING_KEY="$bad" assert_refused tracking-key
	done
}

@test "report-pending-approval: refuses max-runs outside 1 to 100" {
	local bad
	for bad in 0 101 x 1e2; do
		MAX_RUNS="$bad" assert_refused max-runs
	done
}

@test "report-pending-approval: refuses malformed labels" {
	local bad
	for bad in 'ci;release' 'ci,,release' "$(printf 'l,%.0s' {1..10})l" \
		"$(printf 'l%.0s' {1..51})"; do
		FAILURE_ISSUE_LABELS="$bad" assert_refused failure-issue-labels
	done
}

@test "report-pending-approval: refuses a missing or malformed run number" {
	local bad
	for bad in "" 0 01 x 12345678901 "-1"; do
		GITHUB_RUN_NUMBER="$bad" assert_refused run-number
	done
}

@test "report-pending-approval: refuses a missing token, repository or https origin" {
	GH_TOKEN="" assert_refused token
	GITHUB_REPOSITORY="octo-org" assert_refused repository
	GITHUB_REPOSITORY="octo-org/repo/x" assert_refused repository
	GITHUB_SERVER_URL="http://github.com" assert_refused server-url
}

# --- waiting runs -------------------------------------------------------------

@test "report-pending-approval: a run under the threshold files nothing" {
	jq --arg t "$(ago 600)" '.[0].wait_timer_started_at = $t' \
		"$RECORDED/pending-pypi.json" >"$API/pending_4101.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 has waited 10 of 60 minutes"
	assert_no_issue_write
}

@test "report-pending-approval: the threshold counts from wait_timer_started_at, else the run start" {
	jq '.[0].wait_timer_started_at = null' "$RECORDED/pending-pypi.json" >"$API/pending_4101.json"
	waiting_runs "$(ago 1800)"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 has waited 30 of 60 minutes"
	assert_no_issue_write
}

@test "report-pending-approval: a run over the threshold files one labelled issue" {
	run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
	run grep '^issue create' "$GH_CALLS"
	assert_output --partial "--title fix(release): pypi approval pending for v1.2.3 (publish)"
	assert_output --partial "--label CI --label release"
	refute_output --partial "--label automation"
	run cat "$API/created_body.md"
	assert_line --index 0 "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"
	assert_output --partial "has waited 120 minutes for an approval of the \`pypi\` environment"
	assert_output --partial "[4101](https://github.com/octo-org/octo-repo/actions/runs/4101)"
	assert_output --partial "Required reviewers:** octocat, release-team"
	assert_output --partial "concurrency group stay open"
	assert_line --index 1 "<!-- lgtm-ci:pending-approval-reviews:0:0 -->"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Run 4101: waiting 120 min, issue filed"
}

@test "report-pending-approval: a run waiting on another environment files nothing" {
	cp "$RECORDED/pending-other.json" "$API/pending_4101.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 is not waiting for a reviewer of pypi"
	assert_no_issue_write
}

@test "report-pending-approval: a deployment held only by a wait timer is not an approval" {
	jq --arg t "$(ago 7200)" '.[0] |= (.wait_timer = 180 | .wait_timer_started_at = $t
		| .reviewers = [])' "$RECORDED/pending-pypi.json" >"$API/pending_4101.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 is not waiting for a reviewer of pypi (another environment, a wait timer or another protection rule)"
	assert_no_issue_write
}

@test "report-pending-approval: the environment matches case-insensitively, as GitHub's does" {
	APPROVAL_ENVIRONMENT=PyPI run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
}

@test "report-pending-approval: an already reported run is neither filed nor commented on again" {
	reported_issue
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 is already reported; not commenting again"
	assert_no_issue_write
	run grep -c 'actions/runs/4101/attempts' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: a marker planted by a person does not count as reported" {
	add_issue 30 someone User "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"
	run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
}

@test "report-pending-approval: an issue a person closed while the run waits is not filed again" {
	local started
	started="$(jq -r '.workflow_runs[0].run_started_at' "$API/runs_page1.json")"
	jq --arg u "$(ago 60)" '. + [{number: 35, state: "closed", updated_at: $u,
		user: {login: "github-actions[bot]", type: "Bot"},
		body: "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"}]' "$STUB_ISSUES" >"$API/i"
	mv "$API/i" "$STUB_ISSUES"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 is already reported; not commenting again"
	assert_no_issue_write
	# The window starts at the oldest waiting run's start; the closed issue is
	# never rechecked.
	run grep -c "issues?state=all&since=${started}&per_page=100" "$GH_CALLS"
	assert_output "1"
	run grep -c '/attempts/' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: the closed-issue window starts at the oldest waiting run" {
	# Run 4101 started two hours ago, 4102 ten minutes ago (under the
	# threshold); 4101's issue was closed an hour ago, before 4102 started.
	waiting_runs "$(ago 7200)" "$(ago 600)"
	jq --arg t "$(ago 600)" '.[0].wait_timer_started_at = $t' \
		"$RECORDED/pending-pypi.json" >"$API/pending_4102.json"
	jq --arg u "$(ago 3600)" '. + [{number: 35, state: "closed", updated_at: $u,
		user: {login: "github-actions[bot]", type: "Bot"},
		body: "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"}]' "$STUB_ISSUES" >"$API/i"
	mv "$API/i" "$STUB_ISSUES"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 is already reported"
	assert_no_issue_write
}

@test "report-pending-approval: an issue last updated before the oldest waiting run does not count" {
	jq --arg u "$(ago 86400)" '. + [{number: 35, state: "closed", updated_at: $u,
		user: {login: "github-actions[bot]", type: "Bot"},
		body: "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"}]' "$STUB_ISSUES" >"$API/i"
	mv "$API/i" "$STUB_ISSUES"
	run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
}

@test "report-pending-approval: without waiting runs only open issues are listed" {
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
	run bash "$SCRIPT"
	assert_success
	run grep -c 'state=all' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: a later attempt of a reported run gets its own issue" {
	reported_issue
	jq '.workflow_runs[0].run_attempt = 2' "$API/runs_page1.json" >"$API/r" && mv "$API/r" "$API/runs_page1.json"
	jq '.conclusion = "failure"' "$RECORDED/attempt-completed.json" >"$API/attempt_4101_1.json"
	jq '.run_attempt = 2' "$RECORDED/attempt-completed.json" >"$API/run_4101.json"
	reviews rejected
	run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
	# The new issue's baseline counts attempt 1's rejection.
	run head -n 2 "$API/created_body.md"
	assert_output $'<!-- lgtm-ci:pending-approval:publish:4101:2 -->\n<!-- lgtm-ci:pending-approval-reviews:0:1 -->'
	# Attempt 1's issue records the rejection and that the run was re-run.
	run cat "$API/comment.md"
	assert_output --partial "Rejected: \`octocat\` rejected the deployment to \`pypi\`"
	assert_output --partial "re-run as attempt 2"
}

@test "report-pending-approval: an unsafe ref stays out of the title and is sanitised in the body" {
	jq '.workflow_runs[0].head_branch = "v1 @octocat <!-- lgtm-ci:x -->"' "$API/runs_page1.json" >"$API/r"
	mv "$API/r" "$API/runs_page1.json"
	run bash "$SCRIPT"
	assert_success
	run grep '^issue create' "$GH_CALLS"
	assert_output --partial "--title fix(release): pypi approval pending for run 4101 (publish)"
	run cat "$API/created_body.md"
	refute_output --partial "<!-- lgtm-ci:x"
	# Only the issue marker and the review baseline.
	run grep -c -F '<!-- lgtm-ci:' "$API/created_body.md"
	assert_output "2"
}

@test "report-pending-approval: lists at most 20 required reviewers" {
	jq '.[0].reviewers = [range(1; 22) | {type: "User", reviewer: {login: "r\(.)", id: ., type: "User"}}]' \
		"$API/pending_4101.json" >"$API/p"
	mv "$API/p" "$API/pending_4101.json"
	run bash "$SCRIPT"
	assert_success
	run grep -F "Required reviewers:" "$API/created_body.md"
	assert_output --partial "r1, r2,"
	assert_output --partial ", r20"
	refute_output --partial "r21"
}

# --- runs that left the waiting list ------------------------------------------

@test "report-pending-approval: an approved run that concluded green closes its issue" {
	reported_issue
	completed_attempt success "$(ago 7200)"
	run bash "$SCRIPT"
	assert_success
	run grep '^issue close' "$GH_CALLS"
	assert_output --partial "issue close 31 "
	assert_output --partial "approved and concluded successfully"
	run grep -E '^(issue (create|edit|comment)|api .*/approvals)' "$GH_CALLS"
	assert_failure
}

@test "report-pending-approval: a run still running after approval keeps its issue open" {
	reported_issue
	completed_attempt success "$(ago 7200)"
	jq '.status = "in_progress" | .conclusion = null' "$API/attempt_4101_1.json" >"$API/a"
	mv "$API/a" "$API/attempt_4101_1.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 is in_progress; issue #31 stays open"
	assert_no_issue_write
	run grep -c 'issue view' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: a rejection is recorded once and the issue stays open" {
	reported_issue
	completed_attempt failure "$(ago 7200)"
	reviews rejected
	run bash "$SCRIPT"
	assert_success
	run grep -c -E '^issue (create|close)' "$GH_CALLS"
	assert_output "0"
	run cat "$API/edited_body.md"
	assert_line --index 0 "<!-- lgtm-ci:pending-approval-ended:publish:4101:1 -->"
	assert_output --partial "## Outcome"
	assert_output --partial "Rejected: \`octocat\` rejected the deployment to \`pypi\`. Comment: Wrong tag"
	refute_output --partial "re-run"
	refute_output --partial "@octo-org/admins"
	run cat "$API/comment.md"
	assert_output --partial "Rejected:"
	assert_output --partial "stays open"
}

@test "report-pending-approval: an approval that expired after 30 days is reported as expired" {
	reported_issue
	completed_attempt failure "$(ago $((31 * 86400)))"
	cp "$RECORDED/approvals-none.json" "$API/approvals_4101.json"
	run bash "$SCRIPT"
	assert_success
	run cat "$API/edited_body.md"
	assert_output --partial "Expired: nobody approved the deployment to \`pypi\` within GitHub's 30-day limit"
	run grep -c '^issue close' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: cancelled, failed-after-approval and short failures are told apart" {
	reported_issue
	completed_attempt cancelled "$(ago 7200)"
	cp "$RECORDED/approvals-none.json" "$API/approvals_4101.json"
	run bash "$SCRIPT"
	assert_success
	run cat "$API/comment.md"
	assert_output --partial "Cancelled: the run was cancelled before anyone approved"
	completed_attempt failure "$(ago 7200)"
	cp "$RECORDED/approvals-approved.json" "$API/approvals_4101.json"
	run bash "$SCRIPT"
	run cat "$API/comment.md"
	assert_output --partial "Approved, but the run concluded \`failure\`"
	cp "$RECORDED/approvals-none.json" "$API/approvals_4101.json"
	run bash "$SCRIPT"
	run cat "$API/comment.md"
	assert_output --partial "Ended without approval: the run concluded \`failure\`"
}

@test "report-pending-approval: a reported run beyond the bound that still waits is left alone" {
	reported_issue
	completed_attempt success "$(ago 7200)"
	jq '.status = "waiting" | .conclusion = null' "$API/attempt_4101_1.json" >"$API/a"
	mv "$API/a" "$API/attempt_4101_1.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 is waiting; issue #31 stays open"
	assert_no_issue_write
}

# --- unreadable state fails red -----------------------------------------------

assert_unreadable() {
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "::error title=unreadable approval state::$1"
	run grep -E '^issue (create|edit|comment|close)' "$GH_CALLS"
	assert_failure
}

@test "report-pending-approval: a failed or empty run listing is unreadable, not nothing waiting" {
	FAIL_RUNS=1 assert_unreadable "could not list the waiting runs of publish.yml"
	: >"$API/runs_page1.json"
	assert_unreadable "the waiting-run listing of publish.yml is malformed, incomplete or over GitHub's 1000-run limit"
}

@test "report-pending-approval: an incomplete or capped run listing is unreadable" {
	local change
	# total_count above the runs read, below them, missing, of the wrong type,
	# and above GitHub's 1000-run cap for a status filter; an empty list with
	# a nonzero count never reads as nothing waiting.
	for change in '.total_count = 2' '.total_count = 0' 'del(.total_count)' \
		'.total_count = "1"' '.total_count = 1.5' '.total_count = 1001' \
		'.workflow_runs = [] | .total_count = 1'; do
		jq "$change" "$RECORDED/runs-waiting.json" >"$API/runs_page1.json"
		assert_unreadable "the waiting-run listing of publish.yml is malformed, incomplete or over GitHub's 1000-run limit"
	done
	# Pages that disagree on the total, though one total matches the runs read.
	jq '.total_count = 2 | .workflow_runs += [.workflow_runs[0] | .id = 4102]' \
		"$RECORDED/runs-waiting.json" >"$API/runs_page1.json"
	jq '.total_count = 3 | .workflow_runs[0].id = 4102' "$RECORDED/runs-waiting.json" >"$API/runs_page2.json"
	assert_unreadable "the waiting-run listing of publish.yml is malformed"
	# A complete listing of 1,001 runs is still over GitHub's cap.
	rm "$API/runs_page2.json"
	jq '.workflow_runs[0] as $r | .total_count = 1001
		| .workflow_runs = [range(1001) | $r + {id: (5000 + .)}]' \
		"$RECORDED/runs-waiting.json" >"$API/runs_page1.json"
	assert_unreadable "over GitHub's 1000-run limit"
}

@test "report-pending-approval: a malformed run listing is unreadable" {
	local change
	for change in 'del(.workflow_runs)' '.workflow_runs[0].id = "4101"' \
		'.workflow_runs[0].run_attempt = 0' '.workflow_runs[0].run_attempt = 1.5' \
		'.workflow_runs[0].run_started_at = "yesterday"' '.workflow_runs[0].status = 1' \
		'.workflow_runs[0].status = "unreadable"' \
		'.workflow_runs[0].head_branch = ["v1"]' '.workflow_runs = [1]' \
		'.workflow_runs = {"run": .workflow_runs[0]}'; do
		jq "$change" "$RECORDED/runs-waiting.json" >"$API/runs_page1.json"
		: >"$GH_CALLS"
		assert_unreadable "the waiting-run listing of publish.yml is malformed"
	done
	cp "$RECORDED/runs-waiting.json" "$API/runs_page1.json"
	echo '{"total_count": 1}' >"$API/runs_page2.json"
	assert_unreadable "the waiting-run listing of publish.yml is malformed"
}

@test "report-pending-approval: every page counts, a run on two pages once, other states not at all" {
	# Two distinct runs over three pages; 4102 moved on to in_progress.
	jq '.total_count = 2' "$API/runs_page1.json" >"$API/p" && mv "$API/p" "$API/runs_page1.json"
	cp "$API/runs_page1.json" "$API/runs_page2.json"
	jq '.workflow_runs[0] |= (.id = 4102 | .status = "in_progress")' \
		"$API/runs_page1.json" >"$API/runs_page3.json"
	run bash "$SCRIPT"
	assert_success
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
	run grep -c 'runs/4102/' "$GH_CALLS"
	assert_output "0"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "1 waiting runs listed"
}

@test "report-pending-approval: an issue with an unrecognised marker is left alone" {
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
	add_issue 32 "github-actions[bot]" Bot "<!-- lgtm-ci:pending-approval:publish:4101 -->"
	add_issue 33 "github-actions[bot]" Bot "<!-- lgtm-ci:pending-approval:publish:x:1 -->"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Issue #32 carries an unrecognised marker; left alone"
	assert_output --partial "Issue #33 carries an unrecognised marker; left alone"
	run grep -c '/attempts/' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: failed or malformed pending deployments are unreadable" {
	rm "$API/pending_4101.json"
	assert_unreadable "could not read the pending deployments of run 4101"
	local change
	# One field broken at a time in a valid recorded answer.
	for change in '{}' '.[0].environment = null' '.[0].environment.name = 1' \
		'.[0].environment.name = ("e" * 256)' '.[0].wait_timer_started_at = "soon"' \
		'del(.[0].reviewers)' '.[0].reviewers = "octocat"' '.[0].reviewers = [1]' \
		'.[0].reviewers = {"a": .[0].reviewers[0]}' '.[0].reviewers[0].type = "Robot"' \
		'.[0].reviewers[0].reviewer = null' '.[0].reviewers[0].reviewer.login = 7' \
		'.[0].reviewers[0].reviewer.login = "@octo-org/admins"' \
		'.[0].reviewers[0].reviewer.login = ("a" * 40)' \
		'.[0].reviewers[1].reviewer |= del(.slug)' '.[0].reviewers[1].reviewer.slug = "a b"'; do
		jq "$change" "$RECORDED/pending-pypi.json" >"$API/pending_4101.json"
		assert_unreadable "the pending deployments of run 4101 are malformed"
	done
}

@test "report-pending-approval: an answer that is not exactly one JSON document is unreadable" {
	local answer
	for answer in '' ' ' '[] []'; do
		printf '%s' "$answer" >"$API/pending_4101.json"
		assert_unreadable "the pending deployments of run 4101 are malformed"
	done
	reported_issue
	completed_attempt failure "$(ago 7200)"
	for answer in '' '{} {}'; do
		printf '%s' "$answer" >"$API/attempt_4101_1.json"
		assert_unreadable "run 4101 attempt 1 is malformed"
	done
	completed_attempt failure "$(ago 7200)"
	for answer in '' '[] []'; do
		printf '%s' "$answer" >"$API/approvals_4101.json"
		assert_unreadable "the review history of run 4101 is malformed"
	done
	reviews rejected
	for answer in '' "$(cat "$API/run_4101.json") {}"; do
		printf '%s' "$answer" >"$API/run_4101.json"
		assert_unreadable "run 4101 is malformed"
	done
}

@test "report-pending-approval: a failed issue listing is unreadable before any write" {
	STUB_LIST_FAIL=1 assert_unreadable "could not list the open pending-approval issues"
	STUB_LIST_ALL_FAIL=1 assert_unreadable "could not list the pending-approval issues of the waiting runs"
}

@test "report-pending-approval: failed or malformed attempts and review history are unreadable" {
	reported_issue
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
	assert_unreadable "could not read run 4101 attempt 1"
	local answer change
	for change in '.run_attempt = 2' '.id = 4102' '.conclusion = "odd"' \
		'.status = "in_progress" | .conclusion = "failure"' '.status = "Done!" | .conclusion = null' \
		'.status = "in progress" | .conclusion = null' '.status = "unreadable" | .conclusion = null' \
		'.status = "completed" | .conclusion = null' 'del(.run_started_at)' '[.]'; do
		jq "$change" "$RECORDED/attempt-completed.json" >"$API/attempt_4101_1.json"
		assert_unreadable "run 4101 attempt 1 is malformed"
	done
	completed_attempt failure "$(ago 7200)"
	rm "$API/approvals_4101.json"
	assert_unreadable "could not read the review history of run 4101"
	# One field broken at a time in a valid recorded answer.
	for change in '{}' '[.[0], 1]' '.[0].state = "maybe"' '.[0].environments = null' \
		'.[0].environments[0].name = 1' '.[0].environments = {"a": .[0].environments[0]}' \
		'.[0].user = null' '.[0].user.login = 7' '.[0].user.login = "@octo-org/admins"' \
		'.[0].comment = {"text": "no"}' '.[0].comment = null' '.[0].comment = ("x" * 65537)'; do
		jq "$change" "$RECORDED/approvals-rejected.json" >"$API/approvals_4101.json"
		assert_unreadable "the review history of run 4101 is malformed"
	done
}

@test "report-pending-approval: a failed or malformed latest-attempt read is unreadable" {
	reported_issue
	completed_attempt failure "$(ago 7200)"
	reviews rejected
	rm "$API/run_4101.json"
	assert_unreadable "could not read run 4101"
	local change
	for change in '.run_attempt = "2"' '.run_attempt = 0' '.id = 4102'; do
		jq "$change" "$RECORDED/attempt-completed.json" >"$API/run_4101.json"
		assert_unreadable "run 4101 is malformed"
	done
}

@test "report-pending-approval: a lost review baseline or a shrunk history is unreadable" {
	add_issue 31 "github-actions[bot]" Bot "<!-- lgtm-ci:pending-approval:publish:4101:1 -->"
	completed_attempt failure "$(ago 7200)"
	assert_unreadable "issue #31 has lost its review baseline"
	echo '[]' >"$STUB_ISSUES"
	reported_issue 0:2
	reviews rejected
	assert_unreadable "the review history of run 4101 has fewer reviews than when its issue was filed"
}

@test "report-pending-approval: a failed issue write fails the step" {
	STUB_CREATE_FAIL=1 run bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "Could not open the pending-approval tracking issue"
}

# --- reads that change under the reporter ------------------------------------------

@test "report-pending-approval: a review between the two pending reads files nothing" {
	# The first read sees the wait; the rejection lands before the review
	# history is read, so the second read no longer finds the wait.
	reviews rejected
	cp "$RECORDED/pending-other.json" "$API/pending_4101.json.2"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 stopped waiting on pypi while it was read; it is checked again next tick"
	assert_no_issue_write
	run grep -c 'runs/4101/pending_deployments' "$GH_CALLS"
	assert_output "2"
	# Next tick the run has concluded: there is no issue, so nothing is
	# written and no false "ended without approval" appears.
	completed_attempt failure "$(ago 7200)"
	run bash "$SCRIPT"
	assert_success
	assert_no_issue_write
}

@test "report-pending-approval: a review after the second pending read counts for the attempt" {
	run bash "$SCRIPT"
	assert_success
	run sed -n 2p "$API/created_body.md"
	assert_output "<!-- lgtm-ci:pending-approval-reviews:0:0 -->"
	# The rejection lands after filing; the run then fails.
	add_issue 31 "github-actions[bot]" Bot "$(cat "$API/created_body.md")"
	reviews rejected
	completed_attempt failure "$(ago 7200)"
	run bash "$SCRIPT"
	assert_success
	run cat "$API/comment.md"
	assert_output --partial "Rejected: \`octocat\` rejected the deployment to \`pypi\`"
}

@test "report-pending-approval: a re-run between the reads files nothing" {
	jq '.run_attempt = 2' "$RECORDED/attempt-completed.json" >"$API/run_4101.json"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Run 4101 attempt 1 stopped waiting on pypi while it was read"
	assert_no_issue_write
}

@test "report-pending-approval: an unreadable second read fails, never reads as a left wait" {
	: >"$API/pending_4101.json.2"
	assert_unreadable "the pending deployments of run 4101 are malformed"
	rm "$API/pending_4101.json.2" "$API/pending_4101.json.reads"
	rm "$API/run_4101.json"
	assert_unreadable "could not read run 4101"
}

# --- the issue is read again before an outcome is written ---------------------------

# issue_answer <jq change>: the REST answer for issue #31, changed.
issue_answer() {
	jq --argjson n 31 '.[] | select(.number == $n) | {number, state: "open", user, body}' \
		"$STUB_ISSUES" | jq "$1" >"$API/issue_31.json"
	export STUB_ISSUE_ANSWER="$API/issue_31.json"
}

@test "report-pending-approval: an issue that changed since the listing is left alone" {
	reported_issue
	completed_attempt failure "$(ago 7200)"
	reviews rejected
	local change
	for change in '.state = "closed"' '.user.login = "someone" | .user.type = "User"' \
		'.body |= sub("publish:4101:1"; "publish:9999:1")' '. + {pull_request: {}}'; do
		issue_answer "$change"
		: >"$GH_CALLS"
		run bash "$SCRIPT"
		assert_success
		assert_output --partial "Issue #31 changed since it was listed (closed, or its marker changed); nothing was written to it"
		assert_no_issue_write
	done
}

@test "report-pending-approval: a malformed or unreadable issue re-read writes nothing" {
	reported_issue
	completed_attempt failure "$(ago 7200)"
	reviews rejected
	local change
	for change in '.body = 7' '.number = 32' '.state = "gone"' 'del(.user)' '[.]'; do
		issue_answer "$change"
		run bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "Issue #31 is malformed; nothing was written to it"
		run grep -E '^issue (edit|comment)' "$GH_CALLS"
		assert_failure
	done
	export STUB_ISSUE_ANSWER="$API/missing.json"
	run bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "Could not read issue #31"
}

@test "report-pending-approval: a malformed issue listing page is unreadable, never no issue" {
	local page
	for page in '{}' '[1]' '[{"number": "31", "user": {"login": "x", "type": "Bot"}, "body": ""}]' \
		'[{"number": 31, "user": null, "body": ""}]' \
		'[{"number": 31, "user": {"login": "x", "type": "Bot"}, "body": 7}]'; do
		printf '%s' "$page" >"$API/page.json"
		STUB_PAGE="$API/page.json" assert_unreadable "could not list the open pending-approval issues"
	done
}

# --- the review baseline ---------------------------------------------------------

@test "report-pending-approval: a filed issue records the environment's earlier reviews" {
	reviews approved rejected pending approved
	jq '.[3].environments[0].name = "staging"' "$API/approvals_4101.json" >"$API/a"
	mv "$API/a" "$API/approvals_4101.json"
	run bash "$SCRIPT"
	assert_success
	run sed -n 2p "$API/created_body.md"
	assert_output "<!-- lgtm-ci:pending-approval-reviews:1:1 -->"
}

@test "report-pending-approval: reviews from before the issue do not count for its attempt" {
	reported_issue 0:1
	completed_attempt failure "$(ago $((31 * 86400)))"
	reviews rejected
	run bash "$SCRIPT"
	assert_success
	run cat "$API/comment.md"
	assert_output --partial "Expired:"
	refute_output --partial "Rejected"
	# No new review: the latest attempt is not needed.
	run grep -cx 'api repos/octo-org/octo-repo/actions/runs/4101' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: several rejections name no single reviewer" {
	reported_issue 0:1
	completed_attempt failure "$(ago 7200)"
	reviews rejected rejected
	run bash "$SCRIPT"
	assert_success
	run cat "$API/comment.md"
	assert_output --partial "Rejected: a reviewer rejected the deployment to \`pypi\`; see the run's review history."
	refute_output --partial "octocat"
}

@test "report-pending-approval: a deleted run is recorded as deleted, not as unreadable" {
	reported_issue
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
	DELETED_RUN=1 run bash "$SCRIPT"
	assert_success
	run cat "$API/edited_body.md"
	assert_line --index 0 "<!-- lgtm-ci:pending-approval-ended:publish:4101:1 -->"
	assert_output --partial "Deleted: run 4101 no longer exists"
	run grep -c -E '^(issue close|api .*/approvals)' "$GH_CALLS"
	assert_output "0"
}

# --- bounds and fairness ---------------------------------------------------------

# overdue_runs <id>...: pending deployments, empty review histories and run
# answers for runs that have waited two hours on pypi.
overdue_runs() {
	local id
	for id in "$@"; do
		jq --arg t "$(ago 7200)" '.[0].wait_timer_started_at = $t' \
			"$RECORDED/pending-pypi.json" >"$API/pending_${id}.json"
		cp "$RECORDED/approvals-none.json" "$API/approvals_${id}.json"
		jq --argjson id "$id" '.id = $id' "$RECORDED/attempt-completed.json" >"$API/run_${id}.json"
	done
}

@test "report-pending-approval: checks max-runs unreported runs, oldest first, and says so" {
	waiting_runs "$(ago 600)" "$(ago 9000)" "$(ago 7200)"
	overdue_runs 4101 4102 4103
	MAX_RUNS=2 run bash "$SCRIPT"
	assert_success
	assert_output --partial "::notice title=run bound reached::3 waiting runs are not reported yet; this tick checks 2 (max-runs) of them from position 1, and the next tick moves on, so every one is checked within 2 ticks"
	run grep -c 'runs/410[23]/pending_deployments' "$GH_CALLS"
	assert_output "4"
	run grep -c 'runs/4101/pending_deployments' "$GH_CALLS"
	assert_output "0"
}

@test "report-pending-approval: a reported run does not use up the run budget" {
	waiting_runs "$(ago 9000)" "$(ago 7200)"
	overdue_runs 4101 4102
	reported_issue
	MAX_RUNS=1 run bash "$SCRIPT"
	assert_success
	refute_output --partial "run bound reached"
	run grep -c 'runs/4101/' "$GH_CALLS"
	assert_output "0"
	run head -n 1 "$API/created_body.md"
	assert_output "<!-- lgtm-ci:pending-approval:publish:4102:1 -->"
}

@test "report-pending-approval: runs waiting on other environments cannot starve one on pypi" {
	waiting_runs "$(ago 9000)" "$(ago 8000)" "$(ago 7200)"
	overdue_runs 4101 4102 4103
	cp "$RECORDED/pending-other.json" "$API/pending_4101.json"
	cp "$RECORDED/pending-other.json" "$API/pending_4102.json"
	GITHUB_RUN_NUMBER=7 MAX_RUNS=2 run bash "$SCRIPT"
	assert_success
	assert_no_issue_write
	# The next tick moves the window on and reaches run 4103.
	GITHUB_RUN_NUMBER=8 MAX_RUNS=2 run bash "$SCRIPT"
	assert_success
	run head -n 1 "$API/created_body.md"
	assert_output "<!-- lgtm-ci:pending-approval:publish:4103:1 -->"
}

@test "report-pending-approval: rechecks max-runs reported runs per tick and reaches every one" {
	echo '{"total_count": 0, "workflow_runs": []}' >"$API/runs_page1.json"
	local n
	for n in 1 2 3; do
		add_issue "$((40 + n))" "github-actions[bot]" Bot "<!-- lgtm-ci:pending-approval:publish:$((5000 + n)):1 -->"
		jq --argjson id "$((5000 + n))" '.id = $id | .status = "in_progress" | .conclusion = null' \
			"$RECORDED/attempt-completed.json" >"$API/attempt_$((5000 + n))_1.json"
	done
	# Issue #43's run concluded green; the first window holds #41 and #42.
	jq '.id = 5003' "$RECORDED/attempt-completed.json" >"$API/attempt_5003_1.json"
	MAX_RUNS=2 run bash "$SCRIPT"
	assert_success
	assert_output --partial "::notice title=run bound reached::3 reported runs left the waiting list; this tick checks 2 (max-runs) of them from position 1"
	run grep -c '/attempts/' "$GH_CALLS"
	assert_output "2"
	assert_no_issue_write
	GITHUB_RUN_NUMBER=2 MAX_RUNS=2 run bash "$SCRIPT"
	assert_success
	run grep '^issue close' "$GH_CALLS"
	assert_output --partial "issue close 43 "
}
