#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Behaviour of report-pending-approval.sh against recorded Actions API
#          answers (#1763)

load "../../../helpers/common"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/report-pending-approval.sh"
FIXTURES="${PROJECT_ROOT}/tests/fixtures/pending-approval"

# The fixtures' job starts waiting at 2026-12-22T12:32:11Z.
WAIT_STARTED=1797942731

setup() {
	setup_temp_dir
	export API="${BATS_TEST_TMPDIR}/api"
	export CALLS="${BATS_TEST_TMPDIR}/calls"
	export BODIES="${BATS_TEST_TMPDIR}/bodies"
	mkdir -p "$API" "$BODIES" "${BATS_TEST_TMPDIR}/bin"
	: >"$CALLS"

	export GH_TOKEN=token
	export GITHUB_REPOSITORY=owner/repo
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary"
	export WATCH_WORKFLOW=publish.yml
	export APPROVAL_ENVIRONMENT=pypi
	export THRESHOLD_MINUTES=60
	export TRACKING_KEY=publish
	export FAILURE_ISSUE_LABELS=ci,release
	unset GITHUB_SERVER_URL STUB_FAIL STUB_NO_LABEL

	at_minutes 90
	cat >"${BATS_TEST_TMPDIR}/bin/date" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == "-u +%s" ]] && exec cat "$API/now"
exec /bin/date "$@"
EOF
	# Answers each endpoint from a file in $API; a missing file is a failed
	# request. Writes are logged, their bodies kept.
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [[ "$1" == api ]]; then
	endpoint="${*: -1}"
	echo "api ${endpoint}" >>"$CALLS"
	path="${endpoint#repos/owner/repo/}"
	case "$path" in
	issues\?*state=open*) file=issues-open ;;
	issues\?*state=closed*) file=issues-closed ;;
	actions/workflows/publish.yml/runs\?status=waiting*) file=runs ;;
	issues/*/comments\?*) file="comments-$(cut -d/ -f2 <<<"$path")" ;;
	actions/runs/*/attempts/*/jobs\?*) file="jobs-$(cut -d/ -f3,5 <<<"$path" | tr / -)" ;;
	actions/runs/*/approvals) file="approvals-$(cut -d/ -f3 <<<"$path")" ;;
	actions/runs/*/pending_deployments) file="pending-$(cut -d/ -f3 <<<"$path")" ;;
	actions/runs/*/attempts/*) file="attempt-$(cut -d/ -f3,5 <<<"$path" | tr / -)" ;;
	*) exit 1 ;;
	esac
	cat "$API/${file}.json" 2>/dev/null
	exit
fi
verb="$2"
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
	case "${args[i]}" in
	--body | --comment) printf '%s' "${args[i + 1]}" >"$BODIES/$verb" ;;
	--title) printf '%s' "${args[i + 1]}" >"$BODIES/title" ;;
	esac
done
case "$verb" in
create) echo "create" >>"$CALLS" ;;
edit)
	if [[ "$*" == *--add-label* ]]; then
		echo "edit $3 label ${*: -1}" >>"$CALLS"
	else
		echo "edit $3" >>"$CALLS"
	fi
	;;
*) echo "$verb $3" >>"$CALLS" ;;
esac
[[ "${STUB_FAIL:-}" != "$verb" ]] || exit 1
[[ -z "${STUB_NO_LABEL:-}" || "$*" != *"--add-label ${STUB_NO_LABEL}" ]] || exit 1
[[ "$verb" != create ]] || echo "https://github.com/owner/repo/issues/77"
# A posted comment is listed from then on.
if [[ "$verb" == comment ]]; then
	jq --rawfile body "$BODIES/comment" \
		'. + [{body: $body, user: {login: "github-actions[bot]", type: "Bot"}}]' \
		"$API/comments-$3.json" >"$API/comments.tmp"
	mv "$API/comments.tmp" "$API/comments-$3.json"
fi
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/date" "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"

	echo '[]' >"$API/issues-open.json"
	echo '[]' >"$API/issues-closed.json"
	echo '[]' >"$API/comments-7.json"
	echo '{"total_count":0,"workflow_runs":[]}' >"$API/runs.json"
}

teardown() {
	teardown_temp_dir
}

# at_minutes <n>: the clock reads n minutes after the job started waiting.
at_minutes() {
	echo $((WAIT_STARTED + $1 * 60)) >"$API/now"
}

waiting_run() {
	cp "$FIXTURES/runs-waiting.json" "$API/runs.json"
	cp "$FIXTURES/jobs-waiting.json" "$API/jobs-501-1.json"
	cp "$FIXTURES/approvals-none.json" "$API/approvals-501.json"
	cp "$FIXTURES/pending-pypi.json" "$API/pending-501.json"
	echo '{"status":"waiting","conclusion":null,"updated_at":"2026-12-22T12:32:12Z"}' \
		>"$API/attempt-501-1.json"
}

marker() {
	echo "<!-- lgtm-ci:pending-approval:${1:-publish} run=501 attempt=1 approved=${2:-0} rejected=${3:-0} since=${WAIT_STARTED} -->"
}

# issue_json <body> [login] [type]
issue_json() {
	jq -nc --arg b "$1" --arg l "${2:-github-actions[bot]}" --arg t "${3:-Bot}" \
		'[{number: 7, body: $b, user: {login: $l, type: $t}}]'
}

open_issue() {
	issue_json "$(marker publish "${1:-0}" "${2:-0}")"$'\n\nbody text' >"$API/issues-open.json"
}

# concluded <conclusion> [updated_at] [approvals fixture]
concluded() {
	jq --arg c "$1" --arg u "${2:-2026-12-22T13:00:00Z}" '.conclusion = $c | .updated_at = $u' \
		"$FIXTURES/attempt-success.json" >"$API/attempt-501-1.json"
	cp "$FIXTURES/${3:-approvals-none.json}" "$API/approvals-501.json"
}

assert_no_writes() {
	run grep -E '^(create|edit|comment|close)' "$CALLS"
	assert_failure
}

# assert_outcome <text>: commented once, marker retired, issue left open.
assert_outcome() {
	run cat "$BODIES/comment"
	assert_output --partial "$1"
	run cat "$BODIES/edit"
	assert_output --partial "<!-- lgtm-ci:pending-approval-ended:publish run=501"
	assert_output --partial "## Outcome"
	assert_output --partial "$1"
	run grep -c '^close' "$CALLS"
	assert_output 0
}

# =============================================================================
# Filing
# =============================================================================

@test "pending approval: a run over the threshold gets one labelled issue" {
	waiting_run
	run bash "$SCRIPT"
	assert_success
	run grep -c '^create' "$CALLS"
	assert_output 1
	run cat "$BODIES/title"
	assert_output "fix(release): pypi approval pending for v1.2.3 (publish)"
	run head -n 1 "$BODIES/create"
	assert_output "$(marker)"
	run cat "$BODIES/create"
	assert_output --partial "has waited 90 minutes"
	assert_output --partial "https://github.com/owner/repo/actions/runs/501"
	assert_output --partial "30 days"
	run grep '^edit' "$CALLS"
	assert_line "edit https://github.com/owner/repo/issues/77 label ci"
	assert_line "edit https://github.com/owner/repo/issues/77 label release"
}

@test "pending approval: a run under the threshold files nothing" {
	waiting_run
	at_minutes 59
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: the wait is counted from the waiting job, not the run start" {
	# The run started 43 minutes before the job began to wait.
	waiting_run
	at_minutes 30
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: the environment matches case-insensitively" {
	waiting_run
	export APPROVAL_ENVIRONMENT=PyPI
	run bash "$SCRIPT"
	assert_success
	run grep -c '^create' "$CALLS"
	assert_output 1
}

@test "pending approval: a wait on another environment files nothing" {
	waiting_run
	export APPROVAL_ENVIRONMENT=npm
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: a wait timer without reviewers is not an approval wait" {
	waiting_run
	jq '.[0].reviewers = []' "$FIXTURES/pending-pypi.json" >"$API/pending-501.json"
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: an elapsed wait timer is not counted as a review" {
	waiting_run
	cp "$FIXTURES/approvals-wait-timer.json" "$API/approvals-501.json"
	run bash "$SCRIPT"
	assert_success
	run head -n 1 "$BODIES/create"
	assert_output "$(marker publish 0 0)"
}

@test "pending approval: reviews of earlier attempts become the baseline" {
	waiting_run
	jq -s add "$FIXTURES/approvals-approved.json" "$FIXTURES/approvals-rejected.json" \
		>"$API/approvals-501.json"
	run bash "$SCRIPT"
	assert_success
	run head -n 1 "$BODIES/create"
	assert_output "$(marker publish 1 1)"
}

@test "pending approval: an open issue is not filed or commented again" {
	waiting_run
	open_issue
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: an issue closed by hand is not filed again" {
	waiting_run
	issue_json "$(marker)" >"$API/issues-closed.json"
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
	run grep 'state=closed' "$CALLS"
	assert_output --partial "since=2026-12-22T11:49:19Z"
}

@test "pending approval: a marker planted by a person or under another key is ignored" {
	waiting_run
	jq -s add <(issue_json "$(marker)" someone User) <(issue_json "$(marker other)") \
		>"$API/issues-open.json"
	run bash "$SCRIPT"
	assert_success
	run grep -c '^create' "$CALLS"
	assert_output 1
	run grep -E '^(comment|close)' "$CALLS"
	assert_failure
}

@test "pending approval: every page of a listing is read" {
	waiting_run
	{
		echo '[]'
		issue_json "$(marker)"
	} >"$API/issues-open.json"
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: an unsafe ref stays out of the title and is quoted in the body" {
	waiting_run
	jq '.workflow_runs[0].head_branch = "@someone<x>"' "$FIXTURES/runs-waiting.json" \
		>"$API/runs.json"
	run bash "$SCRIPT"
	assert_success
	run cat "$BODIES/title"
	assert_output "fix(release): pypi approval pending for run 501 (publish)"
	run cat "$BODIES/create"
	refute_output --partial "ref @someone"
}

@test "pending approval: spaces around labels are trimmed" {
	waiting_run
	export FAILURE_ISSUE_LABELS=' ci , release notes ,  '
	run bash "$SCRIPT"
	assert_success
	run grep '^edit' "$CALLS"
	assert_line "edit https://github.com/owner/repo/issues/77 label ci"
	assert_line "edit https://github.com/owner/repo/issues/77 label release notes"
	run grep -c '^edit' "$CALLS"
	assert_output 2
}

@test "pending approval: a non-ASCII ref stays out of the title in any locale" {
	waiting_run
	jq '.workflow_runs[0].head_branch = "v\u00e9"' "$FIXTURES/runs-waiting.json" \
		>"$API/runs.json"
	LC_ALL=en_US.UTF-8 run bash "$SCRIPT"
	assert_success
	run cat "$BODIES/title"
	assert_output "fix(release): pypi approval pending for run 501 (publish)"
}

@test "pending approval: a missing label is skipped and the issue still filed" {
	waiting_run
	export STUB_NO_LABEL=ci
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Could not add the label 'ci'"
	run grep '^edit' "$CALLS"
	assert_line "edit https://github.com/owner/repo/issues/77 label release"
}

# =============================================================================
# Resolving
# =============================================================================

@test "pending approval: an approved and successful run closes its issue" {
	open_issue
	concluded success "" approvals-approved.json
	run bash "$SCRIPT"
	assert_success
	run grep '^close' "$CALLS"
	assert_output "close 7"
	run cat "$BODIES/close"
	assert_output --partial "attempt 1 concluded successfully"
}

@test "pending approval: a green attempt closes despite a later rejection" {
	# The review history spans re-runs, so a later attempt's rejection shows.
	open_issue
	concluded success "" approvals-rejected.json
	run bash "$SCRIPT"
	assert_success
	run grep '^close' "$CALLS"
	assert_output "close 7"
	run grep -E '^(comment|edit)' "$CALLS"
	assert_failure
}

@test "pending approval: a failed marker edit never repeats the outcome comment" {
	open_issue
	concluded failure
	STUB_FAIL=edit run bash "$SCRIPT"
	assert_failure
	STUB_FAIL=edit run bash "$SCRIPT"
	assert_failure
	run bash "$SCRIPT"
	assert_success
	run grep -c '^comment' "$CALLS"
	assert_output 1
	run grep -c '^edit' "$CALLS"
	assert_output 3
	run head -n 1 "$BODIES/comment"
	assert_output "<!-- lgtm-ci:pending-approval-outcome:run=501 attempt=1 -->"
	run cat "$BODIES/edit"
	assert_output --partial "<!-- lgtm-ci:pending-approval-ended:publish run=501"
}

@test "pending approval: another attempt's or a person's comment does not count" {
	open_issue
	concluded failure
	jq -n '[
		{body: "<!-- lgtm-ci:pending-approval-outcome:run=501 attempt=10 -->",
		 user: {login: "github-actions[bot]", type: "Bot"}},
		{body: "<!-- lgtm-ci:pending-approval-outcome:run=501 attempt=1 -->",
		 user: {login: "someone", type: "User"}}
	]' >"$API/comments-7.json"
	run bash "$SCRIPT"
	assert_success
	run grep -c '^comment' "$CALLS"
	assert_output 1
}

@test "pending approval: an unfinished run leaves its issue alone" {
	open_issue
	echo '{"status":"in_progress","conclusion":null,"updated_at":"2026-12-22T13:00:00Z"}' \
		>"$API/attempt-501-1.json"
	run bash "$SCRIPT"
	assert_success
	assert_no_writes
}

@test "pending approval: a rejection is reported as rejected" {
	open_issue
	concluded failure "" approvals-rejected.json
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Rejected: a reviewer rejected the deployment to \`pypi\`"
}

@test "pending approval: an expired approval is reported as expired" {
	open_issue
	concluded failure 2027-01-21T12:32:15Z
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Expired: nobody approved"
}

@test "pending approval: an approved run that failed says so" {
	open_issue
	concluded failure "" approvals-approved.json
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Approved, but the run concluded \`failure\`"
}

@test "pending approval: a cancelled run says so" {
	open_issue
	concluded cancelled
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Cancelled: the run was cancelled before anyone approved"
}

@test "pending approval: an early failure without a review is not called expired" {
	open_issue
	concluded failure
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Ended without approval"
}

@test "pending approval: a rejection from before the issue was filed is not this wait's" {
	open_issue 0 1
	concluded cancelled "" approvals-rejected.json
	run bash "$SCRIPT"
	assert_success
	assert_outcome "Cancelled:"
}

# =============================================================================
# Unreadable state and failed writes
# =============================================================================

@test "pending approval: an unreadable listing fails and writes nothing" {
	local file
	for file in runs issues-open issues-closed; do
		waiting_run
		echo '[]' >"$API/issues-open.json"
		echo '[]' >"$API/issues-closed.json"
		: >"$CALLS"
		rm "$API/${file}.json"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "unreadable approval state"
		assert_no_writes
	done
}

@test "pending approval: unreadable run state is never read as nothing waiting" {
	local file answer
	for file in jobs-501-1 approvals-501 pending-501; do
		# A failed request, an empty answer and an error document.
		for answer in missing '' '{"message":"Not Found"}'; do
			waiting_run
			: >"$CALLS"
			if [[ "$answer" == missing ]]; then
				rm "$API/${file}.json"
			else
				printf '%s' "$answer" >"$API/${file}.json"
			fi
			run bash "$SCRIPT"
			assert_failure
			assert_output --partial "unreadable approval state"
			assert_no_writes
		done
	done
}

@test "pending approval: a pending deployment with no waiting job is unreadable" {
	waiting_run
	echo '{"jobs":[]}' >"$API/jobs-501-1.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "no waiting job"
	assert_no_writes
}

@test "pending approval: an unreadable attempt fails and leaves the issue" {
	open_issue
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "could not read run 501 attempt 1"
	assert_no_writes
}

@test "pending approval: an unreadable review history leaves a failed run's issue" {
	open_issue
	concluded failure
	rm "$API/approvals-501.json"
	run bash "$SCRIPT"
	assert_failure
	assert_no_writes
}

@test "pending approval: unreadable comments post nothing" {
	open_issue
	concluded failure
	rm "$API/comments-7.json"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "could not read the comments of issue #7"
	assert_no_writes
}

@test "pending approval: one unreadable run does not stop the others" {
	waiting_run
	jq '.workflow_runs += [.workflow_runs[0] | .id = 502] | .total_count = 2' \
		"$FIXTURES/runs-waiting.json" >"$API/runs.json"
	rm "$API/jobs-501-1.json"
	cp "$FIXTURES/jobs-waiting.json" "$API/jobs-502-1.json"
	cp "$FIXTURES/approvals-none.json" "$API/approvals-502.json"
	cp "$FIXTURES/pending-pypi.json" "$API/pending-502.json"
	run bash "$SCRIPT"
	assert_failure
	run grep -c '^create' "$CALLS"
	assert_output 1
	run head -n 1 "$BODIES/create"
	assert_output --partial "run=502"
}

@test "pending approval: a failed write fails the job" {
	waiting_run
	STUB_FAIL=create run bash "$SCRIPT"
	assert_failure

	open_issue
	concluded success
	echo '{"total_count":0,"workflow_runs":[]}' >"$API/runs.json"
	STUB_FAIL=close run bash "$SCRIPT"
	assert_failure

	concluded failure
	: >"$CALLS"
	STUB_FAIL=comment run bash "$SCRIPT"
	assert_failure
	# The marker is kept, so the next tick tries again.
	run grep -c '^edit' "$CALLS"
	assert_output 0

	STUB_FAIL=edit run bash "$SCRIPT"
	assert_failure
}

# =============================================================================
# Inputs
# =============================================================================

@test "pending approval: invalid inputs are refused before any API call" {
	local case
	for case in \
		WATCH_WORKFLOW=../publish.yml \
		WATCH_WORKFLOW=publish.sh \
		'APPROVAL_ENVIRONMENT=py;pi' \
		APPROVAL_ENVIRONMENT= \
		THRESHOLD_MINUTES=0 \
		THRESHOLD_MINUTES=43201 \
		'THRESHOLD_MINUTES=a[$(id)]' \
		TRACKING_KEY=Publish \
		'TRACKING_KEY=a b' \
		GITHUB_REPOSITORY=owner \
		GH_TOKEN=; do
		run env "$case" bash "$SCRIPT"
		assert_failure
		assert_output --partial "::error title=invalid"
	done
	[[ ! -s "$CALLS" ]]
}
