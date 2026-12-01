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
case "$*" in
*rerun-failed-jobs*)
 args="$*"; id="${args##*runs/}"; id="${id%%/*}"
 [[ "${FAIL_POST:-}" != true && "${FAIL_POST_ID:-}" != "$id" ]] || exit 1
 touch "$FIXTURES/reran" "$FIXTURES/reran-$id" ;;
*'actions/runs?head_sha='*)
 [[ "${FAIL_LIST:-}" != true ]] || exit 1
 # One page of every run on the head: the trigger, the gate(s) and extras.
 cat "$FIXTURES/trigger"
 if [[ -f "$FIXTURES/gate-listing" ]]; then cat "$FIXTURES/gate-listing"; else cat "$FIXTURES/gate"; fi
 [[ ! -f "$FIXTURES/gate11" ]] || cat "$FIXTURES/gate11"
 [[ ! -f "$FIXTURES/runs" ]] || cat "$FIXTURES/runs" ;;
*actions/runs/7*) cat "$FIXTURES/trigger" ;;
*actions/runs/9*)
 if [[ -f "$FIXTURES/reran-9" ]]; then jq -s '.[0] | .status="queued" | .conclusion=null | .run_attempt=2' "$FIXTURES/gate"; else jq -s '.[0]' "$FIXTURES/gate"; fi ;;
*actions/runs/12*) jq -s '.[0]' "$FIXTURES/runs" ;;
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
	for change in 'del(.run_attempt)' '.run_attempt=null' '.run_attempt="2"' '.run_attempt=0'; do
		: >"$GH_CALLS"
		jq "$change" "$FIXTURES/original" >"$FIXTURES/gate"
		run bash "$SCRIPT"
		assert_failure
		assert_output --partial "no valid run_attempt"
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
	for change in '.run_attempt=1' '.run_attempt="2"' 'del(.run_attempt)' '.conclusion="failure"' '.conclusion="cancelled"' '.status="in_progress"' '.updated_at="2026-01-02T12:00:00Z"' '.updated_at="2026-01-03T00:00:00Z"' '.head_sha="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"' 'del(.path)'; do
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
	run grep -c rerun-failed-jobs "$GH_CALLS"
	assert_output "0"
}
