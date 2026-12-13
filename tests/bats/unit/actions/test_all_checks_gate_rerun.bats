#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Exercise the gate rerun handler at the gh API boundary.

load "../../../helpers/common"
load "../../../helpers/mocks"

setup() {
	setup_temp_dir
	save_path
	export SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/all-checks-gate-rerun.sh"
	export GITHUB_REPOSITORY="lgtm-hq/example"
	export GITHUB_EVENT_PATH="${BATS_TEST_TMPDIR}/event.json"
	export GITHUB_WORKFLOW_REF="lgtm-hq/example/.github/workflows/all-checks-gate-rerun.yml@refs/heads/main"
	export GATE_WORKFLOW="all-checks-gate.yml"
	export FIXTURES="${BATS_TEST_TMPDIR}"
	export GH_CALLS="${BATS_TEST_TMPDIR}/calls"
	: >"$GH_CALLS"
	jq -n '{workflow_run: {id: 7, name: "CI", path: ".github/workflows/ci.yml", status: "completed", conclusion: "success", run_attempt: 2, head_sha: "0123456789abcdef0123456789abcdef01234567", updated_at: "2026-01-02T00:00:00Z"}}' >"$GITHUB_EVENT_PATH"
	jq '.workflow_run' "$GITHUB_EVENT_PATH" >"$FIXTURES/trigger"
	jq -n '{id: 9, name: "All Checks Gate", path: ".github/workflows/all-checks-gate.yml", status: "completed", conclusion: "failure", run_attempt: 1, head_sha: "0123456789abcdef0123456789abcdef01234567", updated_at: "2026-01-01T00:00:00Z"}' >"$FIXTURES/gate"
	mkdir -p "$FIXTURES/bin"
	cat >"$FIXTURES/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -eu
echo "$*" >>"$GH_CALLS"
# Print the runs on stdin as --paginate does: back-to-back page envelopes of
# PAGE_SIZE runs. The total is the distinct run count unless the first
# argument overrides it with raw JSON, or "absent" drops it; TOTAL_DRIFT adds
# the page index to it.
pages() {
 jq -sc --argjson size "${PAGE_SIZE:-100}" --arg total "${1:-}" --arg drift "${TOTAL_DRIFT:-}" '
  (if $total == "" or $total == "absent"
   then (map(select(type == "object")) | unique_by(.id) | length) + (map(select(type != "object")) | length)
   else $total | fromjson end) as $count
  | . as $runs
  | range(0; [length, 1] | max; $size) as $start
  | {total_count: (if $drift == "" then $count else $count + $start end), workflow_runs: $runs[$start:$start + $size]}
  | if $total == "absent" then del(.total_count) else . end'
}
case "$*" in
*rerun-failed-jobs*)
 args="$*"; id="${args##*runs/}"; id="${id%%/*}"
 [[ "${FAIL_POST:-}" != true && "${FAIL_POST_ID:-}" != "$id" ]] || exit 1
 touch "$FIXTURES/reran" "$FIXTURES/reran-$id" ;;
*'actions/workflows/'*'/runs?head_sha='*)
 [[ "${FAIL_LIST:-}" != true ]] || exit 1
 [[ ! -f "$FIXTURES/gate-pages" ]] || { cat "$FIXTURES/gate-pages"; exit 0; }
 # The gate file's runs on the head.
 { if [[ -f "$FIXTURES/gate-listing" ]]; then cat "$FIXTURES/gate-listing"; else cat "$FIXTURES/gate"; fi
   [[ ! -f "$FIXTURES/gate11" ]] || cat "$FIXTURES/gate11"; } | pages "${GATE_TOTAL:-}" ;;
*'actions/runs?head_sha='*)
 [[ "${FAIL_HEAD_LIST:-}" != true ]] || exit 1
 [[ ! -f "$FIXTURES/head-pages" ]] || { cat "$FIXTURES/head-pages"; exit 0; }
 # Every run on the head: the trigger, the gate(s) and extras.
 { cat "$FIXTURES/trigger"
   if [[ -f "$FIXTURES/gate-listing" ]]; then cat "$FIXTURES/gate-listing"; else cat "$FIXTURES/gate"; fi
   [[ ! -f "$FIXTURES/gate11" ]] || cat "$FIXTURES/gate11"
   [[ ! -f "$FIXTURES/runs" ]] || cat "$FIXTURES/runs"; } | pages "${HEAD_TOTAL:-}" ;;
*actions/runs/7*) cat "$FIXTURES/trigger" ;;
*actions/runs/9*)
 # After the re-run request, gate-verify answers the verification reads.
 [[ ! -f "$FIXTURES/reran-9" || ! -f "$FIXTURES/gate-verify" ]] || { cat "$FIXTURES/gate-verify"; exit 0; }
 [[ ! -f "$FIXTURES/gate-reread" ]] || { cat "$FIXTURES/gate-reread"; exit 0; }
 if [[ -f "$FIXTURES/reran-9" ]]; then jq -s '.[0] | .status="queued" | .conclusion=null | .run_attempt=2' "$FIXTURES/gate"; else jq -s '.[0]' "$FIXTURES/gate"; fi ;;
*actions/runs/11*)
 if [[ -f "$FIXTURES/reran-11" ]]; then jq '.status="queued" | .conclusion=null | .run_attempt=2' "$FIXTURES/gate11"; else cat "$FIXTURES/gate11"; fi ;;
*) exit 2 ;;
esac
EOF
	chmod +x "$FIXTURES/bin/gh"
	export PATH="$FIXTURES/bin:$PATH"
}

teardown() {
	restore_path
	teardown_temp_dir
}

@test "gate-rerun: successful later attempt reruns a failed same-SHA gate and verifies it" {
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: first attempts and unsuccessful completions do not call the API" {
	cp "$GITHUB_EVENT_PATH" "$FIXTURES/original-event"
	for change in '.workflow_run.run_attempt=1' '.workflow_run.conclusion="failure"'; do
		jq "$change" "$FIXTURES/original-event" >"$FIXTURES/changed"
		cp "$FIXTURES/changed" "$GITHUB_EVENT_PATH"
		run bash "$SCRIPT"
		assert_success
		[[ ! -s "$GH_CALLS" ]]
	done
}

@test "gate-rerun: running successful unrelated and newer failed gates are not rerun" {
	cp "$FIXTURES/gate" "$FIXTURES/original"
	for change in '.status="in_progress"' '.status="queued"' '.conclusion="success"' '.head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"' '.path=".github/workflows/other.yml"' '.updated_at="2026-01-03T00:00:00Z"'; do
		jq "$change" "$FIXTURES/original" >"$FIXTURES/gate"
		run bash "$SCRIPT"
		assert_success
		[[ ! -f "$FIXTURES/reran" ]]
	done
}

@test "gate-rerun: duplicate listing and event replay submit only once" {
	cp "$FIXTURES/gate" "$FIXTURES/copy"
	cat "$FIXTURES/copy" >>"$FIXTURES/gate"
	# The fresh-run endpoint must return a single object even with duplicate pages.
	run bash "$SCRIPT"
	assert_success
	run bash "$SCRIPT"
	assert_success
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: stale successful delivery cannot retry a gate" {
	jq '.run_attempt=3 | .conclusion="failure"' "$FIXTURES/trigger" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/trigger"
	run bash "$SCRIPT"
	assert_success
	[[ ! -f "$FIXTURES/reran" ]]
}

@test "gate-rerun: failed list reads never submit writes" {
	export FAIL_LIST=true
	run bash "$SCRIPT"
	assert_failure
	[[ ! -f "$FIXTURES/reran" ]]
}

@test "gate-rerun: ambiguous POST failure is not retried" {
	export FAIL_POST=true
	run bash "$SCRIPT"
	assert_failure
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: a gate without a valid run attempt is never re-run" {
	cp "$FIXTURES/gate" "$FIXTURES/original"
	for change in 'del(.run_attempt)' '.run_attempt=null' '.run_attempt="2"' '.run_attempt=0' '.run_attempt=1.5'; do
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/original" >"$FIXTURES/gate"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "run 9: run_attempt is missing or malformed"
		run grep -c rerun-failed-jobs "$GH_CALLS"
		assert_output "0"
	done
}

@test "gate-rerun: a failed POST for one gate still refreshes the next gate" {
	jq '.id=11' "$FIXTURES/gate" >"$FIXTURES/gate11"
	export FAIL_POST_ID=9
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Rerun request for gate 9 failed; not retrying"
	assert_output --partial "Re-ran gate 11 attempt 1"
	assert_output --partial "Failed to refresh gate(s): 9"
	[[ ! -f "$FIXTURES/reran-9" ]]
	[[ -f "$FIXTURES/reran-11" ]]
	run grep -c 'runs/9/rerun-failed-jobs' "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: another gate workflow file name is listed and re-run" {
	export GATE_WORKFLOW="gate.yaml"
	jq '.path=".github/workflows/gate.yaml" | .name="Gate"' "$FIXTURES/gate" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/gate"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
	run grep -c 'actions/runs?head_sha=' "$GH_CALLS"
	assert_output "1"
	run grep -c 'all-checks-gate.yml' "$GH_CALLS"
	assert_output "0"
}

@test "gate-rerun: a run of another workflow file is not re-run as the named gate" {
	export GATE_WORKFLOW="gate.yaml"
	run bash "$SCRIPT"
	assert_success
	[[ ! -f "$FIXTURES/reran" ]]
}

@test "gate-rerun: a listed run of another workflow file is not re-run even when its re-read matches" {
	jq '.path=".github/workflows/other.yml"' "$FIXTURES/gate" >"$FIXTURES/gate-listing"
	run bash "$SCRIPT"
	assert_success
	[[ ! -f "$FIXTURES/reran" ]]
}

@test "gate-rerun: a run whose re-read names another workflow file is not re-run" {
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	jq '.path=".github/workflows/other.yml"' "$FIXTURES/gate-listing" >"$FIXTURES/gate"
	run bash "$SCRIPT"
	assert_success
	[[ ! -f "$FIXTURES/reran" ]]
}

@test "gate-rerun: gate workflow names other than a workflow file name are refused before any API call" {
	local long
	long="$(printf 'a%.0s' {1..124}).yml"
	for name in "" "../ci.yml" "sub/gate.yml" ".github/workflows/gate.yml" 'dir\gate.yml' "gate.json" "gate.yml.sh" "gate" ".yml" "-gate.yml" "gate yml.yml" 'gate;id.yml' 'gate$(id).yml' 'gate`id`.yml' "gate|id.yml" "gate&.yml" "gate*.yml" $'gate.yml\nx.yml' $'gate.yml\n' "a${long}" "${long%.yml}.yaml" ".gate.yml"; do
		: >"$GH_CALLS"
		GATE_WORKFLOW="$name" run bash "$SCRIPT"
		assert_failure
		assert_output --partial "gate-workflow"
		[[ ! -s "$GH_CALLS" ]]
	done
}

@test "gate-rerun: an unset gate workflow name is refused before any API call" {
	unset GATE_WORKFLOW
	run bash "$SCRIPT"
	assert_failure
	[[ ! -s "$GH_CALLS" ]]
}

@test "gate-rerun: a gate workflow name at the length bound is accepted" {
	local name
	cp "$FIXTURES/gate" "$FIXTURES/original"
	# 128 characters each, with either extension.
	for name in "$(printf 'a%.0s' {1..124}).yml" "$(printf 'a%.0s' {1..123}).yaml"; do
		: >"$GH_CALLS"
		rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
		export GATE_WORKFLOW="$name"
		# Re-running a gate of that file proves the name was accepted and used.
		jq --arg path ".github/workflows/${name}" '.path=$path' "$FIXTURES/original" >"$FIXTURES/gate"
		run bash "$SCRIPT"
		assert_success
		refute_output --partial "gate-workflow"
		assert_output --partial "Re-ran gate 9 attempt 1"
	done
}

@test "gate-rerun: completions of the gate or of the companion itself are refused (no loop)" {
	cp "$GITHUB_EVENT_PATH" "$FIXTURES/original-event"
	for path in ".github/workflows/all-checks-gate.yml" ".github/workflows/all-checks-gate-rerun.yml"; do
		: >"$GH_CALLS"
		jq --arg path "$path" '.workflow_run.path=$path' "$FIXTURES/original-event" >"$GITHUB_EVENT_PATH"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "refresh loop"
		[[ ! -s "$GH_CALLS" ]]
	done
}

@test "gate-rerun: the no-loop refusal follows the configured gate and companion names" {
	export GATE_WORKFLOW="gate.yaml"
	export GITHUB_WORKFLOW_REF="lgtm-hq/example/.github/workflows/gate-refresh.yml@refs/heads/main"
	cp "$GITHUB_EVENT_PATH" "$FIXTURES/original-event"
	for path in ".github/workflows/gate.yaml" ".github/workflows/gate-refresh.yml"; do
		: >"$GH_CALLS"
		jq --arg path "$path" '.workflow_run.path=$path' "$FIXTURES/original-event" >"$GITHUB_EVENT_PATH"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "refresh loop"
		[[ ! -s "$GH_CALLS" ]]
	done
}

@test "gate-rerun: an event without a workflow path is refused" {
	jq 'del(.workflow_run.path)' "$GITHUB_EVENT_PATH" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$GITHUB_EVENT_PATH"
	run bash "$SCRIPT"
	assert_failure
	[[ ! -s "$GH_CALLS" ]]
}

@test "gate-rerun: a workflow ref outside this repository is refused" {
	for ref in "" "other/repo/.github/workflows/all-checks-gate-rerun.yml@refs/heads/main" "lgtm-hq/example/all-checks-gate-rerun.yml@refs/heads/main" "lgtm-hq/example/.github/workflows/all-checks-gate-rerun.yml"; do
		: >"$GH_CALLS"
		GITHUB_WORKFLOW_REF="$ref" run bash "$SCRIPT"
		assert_failure
		[[ ! -s "$GH_CALLS" ]]
	done
}

# Out of order (#1762): the gate failed after this delivery's success, and a
# later-attempt success of another workflow completed after the gate. That
# success's own handler may have been replaced while it waited.
out_of_order() {
	jq '.updated_at="2026-01-03T00:00:00Z"' "$FIXTURES/gate" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/gate"
	other_run "$@"
}

# Append a run of another workflow on the same head: a successful attempt 2
# completed after the gate, changed by the jq filters given.
other_run() {
	local run
	run="$(jq -n '{id: 8, name: "Lint", path: ".github/workflows/lint.yml", status: "completed", conclusion: "success", run_attempt: 2, head_sha: "0123456789abcdef0123456789abcdef01234567", updated_at: "2026-01-04T00:00:00Z"}')"
	for change in "$@"; do
		run="$(jq "$change" <<<"$run")"
	done
	echo "$run" >>"$FIXTURES/runs"
}

@test "gate-rerun: a delivery older than the gate failure still refreshes it for a newer standing success" {
	out_of_order
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: the head's runs are read in one paginated listing of every workflow" {
	out_of_order
	run bash "$SCRIPT"
	assert_success
	run grep -c -- '--paginate repos/lgtm-hq/example/actions/runs?head_sha=0123456789abcdef0123456789abcdef01234567&exclude_pull_requests=true&per_page=100' "$GH_CALLS"
	assert_output "1"
	run grep -c 'actions/runs/7' "$GH_CALLS"
	assert_output "0"
}

@test "gate-rerun: only a standing completed later-attempt success after the gate failure counts" {
	cp "$FIXTURES/gate" "$FIXTURES/original"
	# Well-formed runs that are not a standing later-attempt success after the
	# gate; malformed ones fail the handler instead (tests below).
	for change in '.run_attempt=1' '.conclusion="failure"' '.conclusion="cancelled"' '.status="in_progress" | .conclusion=null' '.updated_at="2026-01-02T12:00:00Z"' '.updated_at="2026-01-03T00:00:00Z"' '.head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"'; do
		rm -f "$FIXTURES/runs" "$FIXTURES/reran"
		: >"$GH_CALLS"
		cp "$FIXTURES/original" "$FIXTURES/gate"
		out_of_order "$change"
		run bash "$SCRIPT"
		assert_success
		[[ ! -f "$FIXTURES/reran" ]] || fail "re-ran for: $change"
	done
}

@test "gate-rerun: later-attempt successes of the gate or the companion never outdate a gate" {
	for path in ".github/workflows/all-checks-gate.yml" ".github/workflows/all-checks-gate-rerun.yml"; do
		rm -f "$FIXTURES/runs" "$FIXTURES/reran"
		out_of_order ".path=\"$path\" | .id=12"
		run bash "$SCRIPT"
		assert_success
		[[ ! -f "$FIXTURES/reran" ]] || fail "re-ran for: $path"
	done
}

@test "gate-rerun: a delivery whose run was retried again since still refreshes for another standing success" {
	jq '.run_attempt=3 | .conclusion="failure" | .updated_at="2026-01-05T00:00:00Z"' "$FIXTURES/trigger" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/trigger"
	out_of_order
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
}

@test "gate-rerun: no standing later-attempt success on the head refreshes nothing" {
	jq '.run_attempt=3 | .conclusion="failure"' "$FIXTURES/trigger" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/trigger"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "nothing to refresh"
	run grep -c 'actions/runs/9' "$GH_CALLS"
	assert_output "0"
}

@test "gate-rerun: a malformed completion time in the listing fails without a write" {
	out_of_order '.updated_at="not a time"'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "run 8: updated_at is missing or malformed"
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "0"
}

# Assert the handler failed with the given reason before any gate re-read or
# re-run request.
assert_refused_before_write() {
	assert_failure
	assert_output --partial "$1"
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "0"
	run grep -c 'actions/runs/9$' "$GH_CALLS"
	assert_output "0"
}

# Write PAGES pages of 100 well-formed first-attempt runs on the head, each
# page reporting TOTAL, as the head-wide listing.
head_pages() {
	jq -nc --argjson total "$1" --argjson pages "$2" '
		[range(1000; 1000 + 100 * $pages) | {id: ., path: ".github/workflows/ci.yml", status: "completed", conclusion: "success", run_attempt: 1, head_sha: "0123456789abcdef0123456789abcdef01234567", updated_at: "2026-01-01T00:00:00Z"}] as $runs
		| range(0; 100 * $pages; 100) as $start
		| {total_count: $total, workflow_runs: $runs[$start:$start + 100]}' >"$FIXTURES/head-pages"
}

@test "gate-rerun: exactly 1,000 runs returned with a larger total fails before any write" {
	out_of_order
	head_pages 1500 10
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: 1500 runs reported; the API returns at most 1,000"
}

@test "gate-rerun: a listing at the 1,000-run cap fails even when the count matches" {
	out_of_order
	head_pages 1000 10
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: 1000 runs reported"
}

@test "gate-rerun: a gate listing at the cap fails before the head is listed" {
	export GATE_TOTAL=1000
	run bash "$SCRIPT"
	assert_refused_before_write "gate runs: 1000 runs reported"
	run grep -c 'actions/runs?head_sha=' "$GH_CALLS"
	assert_output "0"
}

@test "gate-rerun: a complete multi-page listing reconciles across pages" {
	export PAGE_SIZE=1
	jq '.id=11 | .updated_at="2026-01-03T12:00:00Z"' "$FIXTURES/gate" >"$FIXTURES/gate11"
	out_of_order
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
	assert_output --partial "Re-ran gate 11 attempt 1"
	run grep -c -- '--paginate repos/lgtm-hq/example/actions/workflows/all-checks-gate.yml/runs?head_sha=0123456789abcdef0123456789abcdef01234567&exclude_pull_requests=true&per_page=100' "$GH_CALLS"
	assert_output "1"
	run grep -c -- '--paginate repos/lgtm-hq/example/actions/runs?head_sha=' "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: fewer or more distinct runs than reported fail before any write" {
	out_of_order
	for total in 5 2; do
		: >"$GH_CALLS"
		HEAD_TOTAL="$total" run bash "$SCRIPT"
		assert_refused_before_write "runs on the head: 3 distinct runs retrieved of ${total} reported"
	done
	: >"$GH_CALLS"
	GATE_TOTAL=2 run bash "$SCRIPT"
	assert_refused_before_write "gate runs: 1 distinct runs retrieved of 2 reported"
}

@test "gate-rerun: a total_count that is missing or not a non-negative integer fails" {
	out_of_order
	for total in absent null '"3"' 3.5 -1 true '{}'; do
		: >"$GH_CALLS"
		HEAD_TOTAL="$total" run bash "$SCRIPT"
		assert_refused_before_write "runs on the head: a page has no non-negative integer total_count"
		: >"$GH_CALLS"
		GATE_TOTAL="$total" run bash "$SCRIPT"
		assert_refused_before_write "gate runs: a page has no non-negative integer total_count"
	done
}

@test "gate-rerun: pages without a run list, non-object pages and an empty answer fail" {
	out_of_order
	for page in '{"total_count": 0}' '{"total_count": 0, "workflow_runs": {}}' '[]' '5' ''; do
		: >"$GH_CALLS"
		printf '%s' "$page" >"$FIXTURES/head-pages"
		run bash "$SCRIPT"
		assert_refused_before_write "runs on the head: a page has no non-negative integer total_count and workflow_runs list"
	done
}

@test "gate-rerun: totals that change between pages fail" {
	out_of_order
	# Two gate runs, so the gate listing has two pages to drift between.
	jq '.id=11' "$FIXTURES/gate" >"$FIXTURES/gate11"
	export PAGE_SIZE=1 TOTAL_DRIFT=1
	run bash "$SCRIPT"
	assert_refused_before_write "gate runs: the total changed between pages"
	rm "$FIXTURES/gate11"
	unset TOTAL_DRIFT
	: >"$GH_CALLS"
	# Only the head listing drifts now.
	jq -sc 'to_entries[] | {total_count: (3 + .key), workflow_runs: [.value]}' "$FIXTURES/trigger" "$FIXTURES/gate" "$FIXTURES/runs" >"$FIXTURES/head-pages"
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: the total changed between pages"
}

@test "gate-rerun: a listing that is not JSON fails" {
	out_of_order
	echo 'not json' >"$FIXTURES/head-pages"
	run bash "$SCRIPT"
	assert_refused_before_write "the runs on the head listing is not JSON"
	: >"$GH_CALLS"
	echo 'not json' >"$FIXTURES/gate-pages"
	run bash "$SCRIPT"
	assert_refused_before_write "the gate runs listing is not JSON"
}

@test "gate-rerun: a failed head listing never writes" {
	out_of_order
	export FAIL_HEAD_LIST=true
	run bash "$SCRIPT"
	assert_refused_before_write "could not list runs on the head"
}

@test "gate-rerun: a head without a failed gate is never listed, however busy" {
	jq '.conclusion="success"' "$FIXTURES/gate" >"$FIXTURES/changed"
	cp "$FIXTURES/changed" "$FIXTURES/gate"
	head_pages 5000 10
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "No failed gate on 0123456789abcdef0123456789abcdef01234567; nothing to refresh"
	run grep -c 'actions/runs?head_sha=' "$GH_CALLS"
	assert_output "0"
}

# Each field reconciliation reads, with missing, null and wrong-typed values.
# Each line: field, then a jq filter that breaks it. An id problem has no
# usable id, so its message differs.
malformed_cases() {
	cat <<'CASES'
id	del(.id)
id	.id=null
id	.id="8"
id	.id=1.5
id	.id=0
path	del(.path)
path	.path=null
path	.path=5
path	.path=""
head_sha	del(.head_sha)
head_sha	.head_sha=null
head_sha	.head_sha=5
head_sha	.head_sha="abc"
status	del(.status)
status	.status=null
status	.status=5
status	.status=""
conclusion	del(.conclusion)
conclusion	.conclusion=null
conclusion	.conclusion=5
conclusion	.status="in_progress" | .conclusion=5
run_attempt	del(.run_attempt)
run_attempt	.run_attempt=null
run_attempt	.run_attempt="2"
run_attempt	.run_attempt=1.5
run_attempt	.run_attempt=0
updated_at	del(.updated_at)
updated_at	.updated_at=null
updated_at	.updated_at=5
updated_at	.updated_at="not a time"
CASES
}

# The reason the handler names for a broken field of run ID.
malformed_reason() {
	if [[ "$1" == id ]]; then
		echo "a run has no positive integer id"
	else
		echo "run $2: $1 is missing or malformed"
	fi
}

@test "gate-rerun: a malformed run in the head listing fails without a write" {
	local field change
	cp "$FIXTURES/gate" "$FIXTURES/original"
	while IFS=$'\t' read -r field change; do
		rm -f "$FIXTURES/runs"
		: >"$GH_CALLS"
		cp "$FIXTURES/original" "$FIXTURES/gate"
		out_of_order "$change"
		run bash "$SCRIPT"
		assert_refused_before_write "runs on the head: $(malformed_reason "$field" 8)"
	done < <(malformed_cases)
}

@test "gate-rerun: a malformed run in the gate listing fails before the head is listed" {
	local field change
	while IFS=$'\t' read -r field change; do
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/gate" >"$FIXTURES/gate-listing"
		run bash "$SCRIPT"
		assert_refused_before_write "gate runs: $(malformed_reason "$field" 9)"
		run grep -c 'actions/runs?head_sha=' "$GH_CALLS"
		assert_output "0"
	done < <(malformed_cases)
}

@test "gate-rerun: a malformed gate re-read fails that gate without a write" {
	local field change
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	out_of_order
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	while IFS=$'\t' read -r field change; do
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/gate" >"$FIXTURES/gate-reread"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "Gate 9 re-read: $(malformed_reason "$field" 9)"
		assert_output --partial "Failed to refresh gate(s): 9"
		run grep -c rerun-failed-jobs "$GH_CALLS"
		assert_output "0"
	done < <(malformed_cases)
}

@test "gate-rerun: a gate re-read that is not a JSON run fails that gate without a write" {
	out_of_order
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	for answer in 'not json' '[]' '5'; do
		: >"$GH_CALLS"
		echo "$answer" >"$FIXTURES/gate-reread"
		run bash "$SCRIPT"
		assert_failure
		if [[ "$answer" == 'not json' ]]; then
			assert_output --partial "Gate 9 re-read is not JSON"
		else
			assert_output --partial "Gate 9 re-read: a run is not an object"
		fi
		run grep -c rerun-failed-jobs "$GH_CALLS"
		assert_output "0"
	done
}

@test "gate-rerun: a non-object run in a listing fails without a write" {
	out_of_order
	echo 5 >>"$FIXTURES/runs"
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: a run is not an object"
}

@test "gate-rerun: a malformed event run fails before any API call" {
	local field change
	cp "$GITHUB_EVENT_PATH" "$FIXTURES/original-event"
	while IFS=$'\t' read -r field change; do
		# A missing or non-string path is the loop refusal's (tested above).
		[[ "$field" != path || "$change" == '.path=""' ]] || continue
		: >"$GH_CALLS"
		jq ".workflow_run |= ($change)" "$FIXTURES/original-event" >"$GITHUB_EVENT_PATH"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "workflow_run: $(malformed_reason "$field" 7)"
		[[ ! -s "$GH_CALLS" ]] || fail "API called for: $change"
	done < <(malformed_cases)
}

@test "gate-rerun: a head listing without the triggering run fails before any write" {
	out_of_order
	# Empty, and complete by its own count but without run 7.
	echo '{"total_count": 0, "workflow_runs": []}' >"$FIXTURES/head-pages"
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: the triggering run 7 is not listed"
	: >"$GH_CALLS"
	jq -sc '{total_count: 2, workflow_runs: .}' "$FIXTURES/gate" "$FIXTURES/runs" >"$FIXTURES/head-pages"
	run bash "$SCRIPT"
	assert_refused_before_write "runs on the head: the triggering run 7 is not listed"
}

@test "gate-rerun: a run whose re-read names another head SHA is not re-run" {
	out_of_order
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	jq '.head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"' "$FIXTURES/gate" >"$FIXTURES/gate-reread"
	run bash "$SCRIPT"
	assert_success
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "0"
	run grep -c 'actions/runs/9$' "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: a run in progress without a conclusion is well-formed" {
	out_of_order
	other_run '.id=13 | .status="in_progress" | .conclusion=null'
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Re-ran gate 9 attempt 1"
}

@test "gate-rerun: an event without a workflow_run object fails with the reason before any API call" {
	for event in '{}' '{"workflow_run": null}' '{"workflow_run": 5}' '{"workflow_run": []}' 'not json'; do
		: >"$GH_CALLS"
		printf '%s\n' "$event" >"$GITHUB_EVENT_PATH"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "malformed event::the event is not JSON or has no workflow_run object"
		[[ ! -s "$GH_CALLS" ]] || fail "API called for: $event"
	done
}

# Assert the re-run request was sent once and never reported as verified.
assert_unverified() {
	assert_failure
	assert_output --partial "$1"
	refute_output --partial "Re-ran gate 9"
	assert_output --partial "Failed to refresh gate(s): 9"
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "1"
}

@test "gate-rerun: a malformed verification read is a named failure, never a success" {
	local change
	for change in '.run_attempt="1"' '.run_attempt="2"' 'del(.run_attempt)' '.run_attempt=null' '.status=5' 'del(.status)' '.status="queued" | .conclusion=null | .head_sha=5'; do
		rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/gate" >"$FIXTURES/gate-verify"
		run bash "$SCRIPT"
		assert_unverified "Gate 9 verification read: run 9: "
	done
}

@test "gate-rerun: a verification read that is not a JSON run is a named failure" {
	echo 'not json' >"$FIXTURES/gate-verify"
	run bash "$SCRIPT"
	assert_unverified "Gate 9 verification read is not JSON"
	rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
	: >"$GH_CALLS"
	echo '[]' >"$FIXTURES/gate-verify"
	run bash "$SCRIPT"
	assert_unverified "Gate 9 verification read: a run is not an object"
	local answer
	for answer in '{"status": "queued"}' '{"run_attempt": {"x": 1}}'; do
		rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
		: >"$GH_CALLS"
		echo "$answer" >"$FIXTURES/gate-verify"
		run bash "$SCRIPT"
		assert_unverified "Gate 9 verification read: a run has no positive integer id"
	done
}

@test "gate-rerun: a verification read of another run never verifies" {
	local change
	for change in '.id=11' '.path=".github/workflows/other.yml"' '.head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"'; do
		rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
		: >"$GH_CALLS"
		# Queued and on a newer attempt: it would verify if it were gate run 9.
		jq "$change | .status=\"queued\" | .conclusion=null | .run_attempt=2" "$FIXTURES/gate" >"$FIXTURES/gate-verify"
		run bash "$SCRIPT"
		assert_output --partial "is not gate run 9 of .github/workflows/all-checks-gate.yml on 0123456789abcdef0123456789abcdef01234567"
		assert_unverified "Gate 9 verification read: run "
	done
}

@test "gate-rerun: a re-read that answers for another run ID is not re-run" {
	out_of_order
	cp "$FIXTURES/gate" "$FIXTURES/gate-listing"
	jq '.id=11' "$FIXTURES/gate" >"$FIXTURES/gate-reread"
	run bash "$SCRIPT"
	assert_success
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "0"
}

@test "gate-rerun: a valid run that never changes after the request is not verified" {
	cp "$FIXTURES/gate" "$FIXTURES/gate-verify"
	run bash "$SCRIPT"
	assert_unverified "Could not verify rerun of gate 9"
	# One read before the request and five verification reads, all read-only.
	run grep -c 'actions/runs/9$' "$GH_CALLS"
	assert_output "6"
}

@test "gate-rerun: a newer attempt that already completed, or the same attempt queued, verifies" {
	local change
	for change in '.run_attempt=2' '.status="queued" | .conclusion=null' '.status="in_progress" | .conclusion=null'; do
		rm -f "$FIXTURES/reran" "$FIXTURES/reran-9"
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/gate" >"$FIXTURES/gate-verify"
		run bash "$SCRIPT"
		assert_success
		assert_output --partial "Re-ran gate 9 attempt 1"
	done
}

@test "all-checks-gate-rerun: an actions-only checkout encodes the repository in a diagnostic" {
	cp "$SCRIPT" "$BATS_TEST_TMPDIR/refresh.sh"
	run env GITHUB_REPOSITORY=$'a%0A\r\nb' bash -O xpg_echo "$BATS_TEST_TMPDIR/refresh.sh"
	assert_failure
	assert_output --partial "::error title=unknown companion workflow::"
	assert_output --partial "a%250A%0D%0Ab"
}
