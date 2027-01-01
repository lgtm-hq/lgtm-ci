#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/all-checks-gate.sh
# Bats isolates each test environment, including exported configuration.
# shellcheck disable=SC2030,SC2031

load "../../../helpers/common"
load "../../../helpers/mocks"

SHA="0123456789abcdef0123456789abcdef01234567"
RUN_URL="https://github.com/lgtm-hq/example/actions/runs"

setup() {
	setup_temp_dir
	save_path
	export SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/all-checks-gate.sh"
	export GITHUB_REPOSITORY="lgtm-hq/example"
	export GH_TOKEN="test-token"
	export HEAD_SHA="$SHA"
	export SELF_WORKFLOW_REF="lgtm-hq/example/.github/workflows/all-checks-gate.yml@refs/pull/7/merge"
	export SELF_RUN_ID="900"
	export SETTLE_SECONDS="60"
	export POLL_INTERVAL="30"
	export TIMEOUT_SECONDS="600"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary.md"
	export FIXTURES="${BATS_TEST_TMPDIR}/fixtures"
	export CLOCK_FILE="${BATS_TEST_TMPDIR}/clock"
	export POLL_FILE="${BATS_TEST_TMPDIR}/polls"
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh_calls"
	unset IGNORE_PATTERN MAX_API_ERRORS GH_CMD_TIMEOUT TIMEOUT_MINUTES TIMEOUT_MARGIN_SECONDS
	unset ALLOW_EMPTY CANCELLED_WITHOUT_JOBS FAIL_ON_DRAFT PR_DRAFT
	: >"$GITHUB_OUTPUT"
	: >"$GH_CALLS"
	echo 1000 >"$CLOCK_FILE"
	echo 0 >"$POLL_FILE"
	mkdir -p "$FIXTURES"
	_mock_tools
}

teardown() {
	restore_path
	teardown_temp_dir
}

# gh answers from $FIXTURES/<poll>/{runs,checks,statuses}.ndjson (the already
# --jq-filtered lines real gh would print), falling back to the newest earlier
# poll, so a test describes only the polls where something changes. Each
# actions/runs call starts a new poll. A missing file for the poll means an
# empty list; a file named fail makes that poll's calls exit 1 with the file's
# content on stderr. `gh api
# rate_limit` prints $FIXTURES/rate_limit ("<remaining> <reset>") once when
# present. Every call is appended to $GH_CALLS. sleep advances a fake clock
# that date reads, so timeouts run instantly.
_mock_tools() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"

	cat >"${mock_bin}/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >>"$GH_CALLS"
url=""
for arg in "$@"; do
	case "$arg" in
	repos/* | rate_limit) url="$arg" ;;
	esac
done
case "$url" in
rate_limit)
	if [[ -f "$FIXTURES/rate_limit" ]]; then
		cat "$FIXTURES/rate_limit"
		rm -f "$FIXTURES/rate_limit"
	else
		echo "4999 0"
	fi
	exit 0
	;;
*/actions/runs\?*)
	kind=runs
	echo $(($(cat "$POLL_FILE") + 1)) >"$POLL_FILE"
	;;
*/check-runs\?*) kind=checks ;;
*/status\?*) kind=statuses ;;
*/actions/runs/*/jobs\?*) kind=jobs ;;
*) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
poll="$(cat "$POLL_FILE")"
for ((p = poll; p >= 1; p--)); do
	if [[ -e "$FIXTURES/$p/fail" ]]; then
		if [[ "$p" == "$poll" ]]; then
			cat "$FIXTURES/$p/fail" >&2
			exit 1
		fi
		continue
	fi
	if [[ -d "$FIXTURES/$p" ]]; then
		[[ -f "$FIXTURES/$p/${kind}.ndjson" ]] && cat "$FIXTURES/$p/${kind}.ndjson"
		exit 0
	fi
done
exit 0
EOF
	cat >"${mock_bin}/sleep" <<'EOF'
#!/usr/bin/env bash
echo $(($(cat "$CLOCK_FILE") + $1)) >"$CLOCK_FILE"
EOF
	cat >"${mock_bin}/date" <<'EOF'
#!/usr/bin/env bash
cat "$CLOCK_FILE"
EOF
	cat >"${mock_bin}/timeout" <<'EOF'
#!/usr/bin/env bash
shift
exec "$@"
EOF
	chmod +x "${mock_bin}"/*
	export PATH="${mock_bin}:$PATH"
}

# poll <n> <kind> <ndjson lines...>
poll() {
	local n="$1" kind="$2"
	shift 2
	mkdir -p "$FIXTURES/$n"
	printf '%s\n' "$@" >>"$FIXTURES/$n/${kind}.ndjson"
}

check() { # id name status conclusion [app] [run-id] [suite]
	local conclusion="null" url=""
	[[ "$4" != "null" ]] && conclusion="\"$4\""
	[[ -n "${6:-}" && "${6:-}" != "0" ]] && url="${RUN_URL}/$6/job/$1"
	jq -cn --argjson id "$1" --arg name "$2" --arg status "$3" \
		--argjson conclusion "$conclusion" --arg app "${5:-github-actions}" \
		--arg url "$url" --argjson suite "${7:-0}" \
		--arg head_sha "$SHA" \
		'{id: $id, name: $name, status: $status, conclusion: $conclusion, app: $app, suite: $suite, url: $url, head_sha: $head_sha}'
}

run_() { # id name path status conclusion [event] [attempt]
	local conclusion="null"
	[[ "$5" != "null" ]] && conclusion="\"$5\""
	printf '{"id":%s,"name":"%s","path":"%s","event":"%s","status":"%s","conclusion":%s,"run_attempt":%s,"head_sha":"%s","check_suite_id":0}' \
		"$1" "$2" "$3" "${6:-pull_request}" "$4" "$conclusion" "${7:-1}" "$SHA"
}

job_() { # id name attempt conclusion — synthetic raw jobs API row
	jq -cn --argjson id "$1" --arg name "$2" --argjson attempt "$3" \
		--arg conclusion "$4" --arg sha "$SHA" --arg repo "$GITHUB_REPOSITORY" \
		'{id: $id, name: $name, run_id: 1, run_attempt: $attempt, head_sha: $sha,
		status: "completed", conclusion: $conclusion, runner_id: 1, steps: [],
		check_run_url: ("https://api.github.com/repos/" + $repo + "/check-runs/" + ($id|tostring))}'
}

status_() { # context state
	printf '{"context":"%s","state":"%s"}' "$1" "$2"
}

@test "all-checks-gate: passes when every other check succeeded, skipped or was neutral" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'quality / Lint' completed success github-actions 1)" \
		"$(check 12 'notify-failure' completed skipped github-actions 1)" \
		"$(check 13 'ai-review / AI Review' completed neutral github-actions 1)"
	poll 1 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 4 other check(s) passed"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "status=passed"
	assert_output --partial "exit-code=0"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "✅ All Checks Passed: passed"
}

@test "all-checks-gate: queries every page of runs, all check runs and statuses for the commit" {
	export ALLOW_EMPTY=true
	run bash "$SCRIPT"
	assert_success
	run cat "$GH_CALLS"
	assert_output --partial "api --paginate repos/lgtm-hq/example/actions/runs?head_sha=${SHA}&per_page=100"
	assert_output --partial "api --paginate repos/lgtm-hq/example/commits/${SHA}/check-runs?filter=all&per_page=100"
	assert_output --partial "api --paginate repos/lgtm-hq/example/commits/${SHA}/status?per_page=100"
}

@test "all-checks-gate: waits for running workflows, then passes after the settle period" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml in_progress null)"
	poll 1 checks "$(check 11 'quality / Lint' in_progress null github-actions 1)"
	poll 3 runs "$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 3 checks "$(check 11 'quality / Lint' completed success github-actions 1)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "waiting on 1: workflow run CI (in_progress)"
	assert_output --partial "nothing pending; settling for 60s"
	# polls 1-2 pending, 3 quiet, 4 still within settle, 5 settled
	run cat "$POLL_FILE"
	assert_output "5"
}

@test "all-checks-gate: only lists workflow runs while one is still running" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml in_progress null)"
	poll 2 runs "$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 2 checks "$(check 11 'lint' completed success github-actions 1)"

	run bash "$SCRIPT"
	assert_success
	# poll 1 is one request; polls 2-4 fetch runs, check runs and statuses
	run grep -c "check-runs" "$GH_CALLS"
	assert_output "3"
	run grep -c "actions/runs" "$GH_CALLS"
	assert_output "4"
}

# late_finish <clock>: the first poll after the fake clock reaches <clock>
# answers from the fixtures of `poll late ...`, so that a check ends at a time
# instead of at a poll number.
late_finish() {
	export LATE_AT="$1" TIMEOUT_SECONDS=3000
	cat >"${BATS_TEST_TMPDIR}/bin/sleep" <<'EOF'
#!/usr/bin/env bash
clock=$(($(cat "$CLOCK_FILE") + $1))
echo "$clock" >"$CLOCK_FILE"
if ((clock >= LATE_AT)) && [[ -d "$FIXTURES/late" ]]; then
	mv "$FIXTURES/late" "$FIXTURES/$(($(cat "$POLL_FILE") + 1))"
fi
EOF
}

# late_run: the only workflow run ends 365s after the start, between two polls.
late_run() {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml in_progress null)"
	poll late runs "$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll late checks "$(check 11 'lint' completed success github-actions 1)"
	late_finish 1365
}

@test "all-checks-gate: a late workflow run is seen within one poll interval" {
	late_run

	run bash "$SCRIPT"
	assert_success
	# #2140: polls every 30s, so the one at 390s sees the end 25s after it.
	assert_output --partial "[390s] nothing pending; settling for 60s"
	run cat "$CLOCK_FILE"
	assert_output "1450"
	# 14 looks from 0s to 390s, none left out, and two in the quiet period
	run cat "$POLL_FILE"
	assert_output "16"
}

@test "all-checks-gate: the caller's poll interval is kept while a run stays pending" {
	export POLL_INTERVAL=50
	late_run

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "[400s] nothing pending; settling for 60s"
	# 9 looks from 0s to 400s, and two in the quiet period
	run cat "$POLL_FILE"
	assert_output "11"
}

@test "all-checks-gate: a late status is seen within two poll intervals" {
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll late statuses "$(status_ CodeRabbit success)"
	late_finish 1365

	run bash "$SCRIPT"
	assert_success
	# polls at 0, 30, 75 and then every 60s: the one at 375s sees the end
	assert_output --partial "[375s] nothing pending; settling for 60s"
}

@test "all-checks-gate: waits for a workflow run whose jobs have no check run yet" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml in_progress null)"
	poll 1 checks "$(check 11 'build / Build' completed success github-actions 1)"
	poll 2 runs "$(run_ 1 CI .github/workflows/ci.yml completed failure)"
	poll 2 checks "$(check 11 'build / Build' completed success github-actions 1)" \
		"$(check 12 'deploy / Deploy' completed failure github-actions 1)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "waiting on 1: workflow run CI (in_progress)"
	assert_output --partial "check deploy / Deploy: failure"
}

@test "all-checks-gate: fails on failure, cancelled, timed_out, action_required, stale and no conclusion" {
	poll 1 checks "$(check 11 'a' completed failure)" \
		"$(check 12 'b' completed cancelled)" \
		"$(check 13 'c' completed timed_out)" \
		"$(check 14 'd' completed action_required)" \
		"$(check 15 'e' completed stale)" \
		"$(check 16 'f' completed success)" \
		"$(check 17 'g' completed null)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "6 check(s) did not pass"
	for line in "a: failure" "b: cancelled" "c: timed_out" "d: action_required" "e: stale" "g: none"; do
		assert_output --partial "check ${line}"
	done
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "status=failed"
	assert_output --partial "exit-code=1"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "❌ failed"
}

@test "all-checks-gate: a re-run or superseded run of the same workflow replaces the old result" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success pull_request 2)"
	poll 1 checks "$(check 11 'test / Tests' completed cancelled github-actions 1)" \
		"$(check 19 'test / Tests' completed success github-actions 2)" \
		"$(check 12 'lint' completed failure github-actions 2)" \
		"$(check 18 'lint' completed success github-actions 2)"
	poll 1 jobs "$(jq -cn --argjson tests "$(job_ 19 'test / Tests' 2 success)" \
		--argjson old "$(job_ 12 lint 1 failure)" --argjson new "$(job_ 18 lint 2 success)" \
		'{total_count: 3, jobs: ([$tests, $old, $new] | map(.run_id = 2))}')"

	run bash "$SCRIPT"
	assert_success
	refute_output --partial "cancelled"
	assert_output --partial "All 2 other check(s) passed"
}

@test "all-checks-gate: a cancelled job the newer run never ran keeps the old run" {
	# Fail closed: nothing newer re-did `test (3.11)`; re-running run 1 clears it
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test (3.11)' completed cancelled github-actions 1)" \
		"$(check 12 'test (3.12)' completed success github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check test (3.11): cancelled"
}

@test "all-checks-gate: same-run retry retains a real cancellation with no replacement" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed success pull_request 2)"
	poll 1 checks "$(check 11 'Required test' completed cancelled github-actions 1)" \
		"$(check 22 'Unrelated job' completed success github-actions 1)"
	poll 1 jobs "$(jq -cn --argjson old "$(job_ 11 'Required test' 1 cancelled)" \
		--argjson new "$(job_ 22 'Unrelated job' 2 success)" '{total_count: 2, jobs: [$old, $new]}')"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Required test: cancelled"
}

@test "all-checks-gate: every current shared-name matrix leg is evaluated after retry" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed success pull_request 2)"
	poll 1 checks "$(check 21 'Matrix' completed failure github-actions 1)" \
		"$(check 22 'Matrix' completed success github-actions 1)"
	poll 1 jobs "$(jq -cn --argjson failed "$(job_ 21 Matrix 2 failure)" \
		--argjson passed "$(job_ 22 Matrix 2 success)" '{total_count: 2, jobs: [$failed, $passed]}')"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Matrix: failure"
	assert_output --partial "check Matrix: success"
}

# matrix_rerun <attempt-1 conclusions...> -- <attempt-2 conclusions...>
# Shared-name legs of run 1: ids 1x in attempt 1, 2x in attempt 2.
matrix_rerun() {
	local attempt=1 id=11 jobs=() checks=()
	for conclusion in "$@"; do
		if [[ "$conclusion" == "--" ]]; then
			attempt=2 id=21
			continue
		fi
		checks+=("$(check "$id" Matrix completed "$conclusion" github-actions 1)")
		jobs+=("$(job_ "$id" Matrix "$attempt" "$conclusion")")
		id=$((id + 1))
	done
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed success workflow_dispatch 2)"
	poll 1 checks "${checks[@]}"
	poll 1 jobs "$(printf '%s\n' "${jobs[@]}" | jq -cs '{total_count: length, jobs: .}')"
}

@test "all-checks-gate: a full successful matrix re-run retires the cancelled legs" {
	matrix_rerun cancelled cancelled cancelled cancelled -- success success success success

	run bash "$SCRIPT"
	assert_success
	refute_output --partial "cancelled"
	assert_output --partial "All 4 other check(s) passed"
}

@test "all-checks-gate: a failed-only matrix re-run keeps the older cancelled leg" {
	matrix_rerun success success success cancelled -- success

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Matrix: cancelled"
}

@test "all-checks-gate: only the latest attempt counts when legs share a name (#2182)" {
	matrix_rerun failure success success success success -- success success success success success

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 5 other check(s) passed"
}

@test "all-checks-gate: legs that share a name in a first attempt are all judged" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 Matrix completed failure github-actions 1)" \
		"$(check 12 Matrix completed success github-actions 1)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Matrix: failure"
	assert_output --partial "check Matrix: success"
}

@test "all-checks-gate: a matrix re-run with fewer legs keeps the cancelled legs" {
	matrix_rerun cancelled cancelled -- success
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Matrix: cancelled"
}

@test "all-checks-gate: a full matrix re-run with a skipped leg keeps cancelled legs" {
	matrix_rerun cancelled cancelled -- success skipped
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Matrix: cancelled"
}

@test "all-checks-gate: a later run whose jobs skip cannot hide an earlier failure" {
	# e.g. synchronize failed, then a `labeled` run of the same workflow skipped
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed failure)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed failure github-actions 1)" \
		"$(check 12 'test' completed skipped github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check test: failure"
	assert_output --partial "workflow run CI: failure"
}

@test "all-checks-gate: a cancelled run is not superseded by a newer run whose jobs all skip" {
	# e.g. a `labeled` run cancels the real `synchronize` run and skips its jobs
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'test' completed skipped github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run CI: cancelled"
	assert_output --partial "check test: cancelled"
}

@test "all-checks-gate: a newer run's unrelated job does not supersede a cancelled test" {
	# `labeled` cancels the `opened` run; label-sync runs, test skips
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'label-sync' completed success github-actions 2)" \
		"$(check 13 'test' completed skipped github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check test: cancelled"

	run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
	assert_failure
	assert_output --partial "check test: cancelled"
	refute_output --partial "no unfinished job recorded"
}

@test "all-checks-gate: a chain of superseded runs collapses to the run that did the work" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 3 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'test' completed cancelled github-actions 2)" \
		"$(check 13 'test' completed success github-actions 3)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 1 other check(s) passed"
}

@test "all-checks-gate: a run cancelled before any job started needs a newer run that did work" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 12 'test' completed skipped github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run CI: cancelled"
}

# The same snapshot must pass by default and with explicit supersede.
# Only fail keeps the cancelled run and tells the caller which run to retry.
assert_cancellation_policy() {
	local count="$1" default_log default_summary
	shift
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 12 'label-sync' completed success github-actions 2)" "$@"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All $count other check(s) passed"
	refute_output --partial "cancelled"
	assert_equal $'status=passed\nexit-code=0' "$(cat "$GITHUB_OUTPUT")"
	default_log="$output"
	default_summary="$(cat "$GITHUB_STEP_SUMMARY")"

	: >"$GITHUB_STEP_SUMMARY"
	: >"$GITHUB_OUTPUT"
	run env CANCELLED_WITHOUT_JOBS=supersede bash "$SCRIPT"
	assert_success
	assert_output "$default_log"
	assert_equal $'status=passed\nexit-code=0' "$(cat "$GITHUB_OUTPUT")"
	assert_equal "$default_summary" "$(cat "$GITHUB_STEP_SUMMARY")"

	: >"$GITHUB_STEP_SUMMARY"
	: >"$GITHUB_OUTPUT"
	run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run CI: cancelled"
	assert_output --partial "gh run rerun 1"
	assert_equal $'status=failed\nexit-code=1' "$(cat "$GITHUB_OUTPUT")"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "workflow run CI: cancelled"
	assert_output --partial "gh run rerun 1"
}

@test "all-checks-gate: cancelled-without-jobs when only unrelated work ran later" {
	assert_cancellation_policy 1
}

@test "all-checks-gate: cancelled-without-jobs when the later run also skipped tests" {
	assert_cancellation_policy 2 "$(check 13 'test' completed skipped github-actions 2)"
}

@test "all-checks-gate: cancelled-without-jobs when only setup passed before cancellation" {
	assert_cancellation_policy 2 "$(check 11 'setup' completed success github-actions 1)" \
		"$(check 13 'test' completed skipped github-actions 2)"
}

@test "all-checks-gate: cancelled-without-jobs still allows a matching replacement" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'test' completed success github-actions 2)"

	run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
	assert_success
	assert_output --partial "All 1 other check(s) passed"
}

@test "all-checks-gate: cancelled-without-jobs clears after the same run succeeds on retry" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)"
	poll 2 runs "$(run_ 1 CI .github/workflows/ci.yml completed success pull_request 2)"
	poll 2 checks "$(check 21 'test' completed success github-actions 1)"
	poll 2 jobs "$(jq -cn --argjson job "$(job_ 21 test 2 success)" '{total_count: 1, jobs: [$job]}')"

	run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
	assert_success
	assert_output --partial "All 1 other check(s) passed"
}

@test "all-checks-gate: cancelled-without-jobs ignores jobs an older attempt left unfinished" {
	local shape jobs
	# Attempt 2 was cancelled after setup passed, or before any job started.
	for shape in setup-passed no-jobs; do
		rm -rf "${FIXTURES:?}/1"
		echo 0 >"$POLL_FILE"
		jobs="$(job_ 11 setup 1 cancelled)"
		poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled pull_request 2)" \
			"$(run_ 2 CI .github/workflows/ci.yml completed success)"
		poll 1 checks "$(check 11 'setup' completed cancelled github-actions 1)" \
			"$(check 12 'setup' completed success github-actions 2)" \
			"$(check 13 'test' completed skipped github-actions 2)"
		if [[ "$shape" == setup-passed ]]; then
			poll 1 checks "$(check 21 'setup' completed success github-actions 1)"
			jobs+=$'\n'"$(job_ 21 setup 2 success)"
		fi
		poll 1 jobs "$(jq -cs '{total_count: length, jobs: .}' <<<"$jobs")"

		run env CANCELLED_WITHOUT_JOBS=supersede bash "$SCRIPT"
		assert_success

		echo 0 >"$POLL_FILE"
		run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
		assert_failure
		assert_output --partial "workflow run CI: cancelled (no unfinished job recorded). Re-run with gh run rerun 1"
	done
}

@test "all-checks-gate: cancelled-without-jobs does not count an ignored unfinished job" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'advisory' completed cancelled github-actions 1)" \
		"$(check 12 'advisory' completed success github-actions 2)" \
		"$(check 13 'label-sync' completed success github-actions 2)"
	export IGNORE_PATTERN='^advisory$'

	run bash "$SCRIPT"
	assert_success

	run env CANCELLED_WITHOUT_JOBS=fail bash "$SCRIPT"
	assert_failure
	assert_output --partial "gh run rerun 1"
}

@test "all-checks-gate: rejects invalid cancelled-without-jobs before polling" {
	run env CANCELLED_WITHOUT_JOBS="" bash "$SCRIPT"
	assert_failure
	assert_output --partial "CANCELLED_WITHOUT_JOBS must be supersede or fail"

	run env CANCELLED_WITHOUT_JOBS=$'typo\n::error::injected' bash "$SCRIPT"
	assert_failure
	assert_output --partial "CANCELLED_WITHOUT_JOBS must be supersede or fail"
	refute_line "::error::injected"
	assert_equal "" "$(cat "$GH_CALLS")"
}

@test "all-checks-gate: a run cancelled by a newer run on another event is superseded" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled push)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success pull_request)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'test' completed success github-actions 2)"

	run bash "$SCRIPT"
	assert_success
}

@test "all-checks-gate: same job name in two workflows is judged separately" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed failure)" \
		"$(run_ 2 Docker .github/workflows/docker.yml completed success)"
	poll 1 checks "$(check 11 'build' completed failure github-actions 1)" \
		"$(check 12 'build' completed success github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check build: failure"
	assert_output --partial "check build: success"
}

@test "all-checks-gate: same workflow on push and pull_request is judged separately" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed failure push)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success pull_request)"
	poll 1 checks "$(check 11 'test' completed failure github-actions 1)" \
		"$(check 12 'test' completed success github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check test: failure"
	assert_output --partial "workflow run CI: failure"
}

@test "all-checks-gate: same check name from two apps is judged separately" {
	poll 1 checks "$(check 11 'Security' completed failure socket-security 0 101)" \
		"$(check 12 'Security' completed success other-app 0 102)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check Security: failure"
}

@test "all-checks-gate: a cancelled workflow run without check runs fails the gate" {
	poll 1 runs "$(run_ 3 Nightly .github/workflows/nightly.yml completed cancelled)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run Nightly: cancelled"
}

@test "all-checks-gate: a workflow run that failed to start or awaits approval fails the gate" {
	poll 1 runs "$(run_ 3 Broken .github/workflows/broken.yml completed startup_failure)" \
		"$(run_ 4 Fork .github/workflows/fork.yml completed action_required)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run Broken: startup_failure"
	assert_output --partial "workflow run Fork: action_required"
}

@test "all-checks-gate: excludes its own check runs and workflow runs" {
	poll 1 runs "$(run_ 900 'All Checks Gate' .github/workflows/all-checks-gate.yml in_progress null)" \
		"$(run_ 800 'All Checks Gate' .github/workflows/all-checks-gate.yml in_progress null)" \
		"$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 21 'gate / ✅ All Checks Passed' in_progress null github-actions 900)" \
		"$(check 20 'gate / ✅ All Checks Passed' completed failure github-actions 800)" \
		"$(check 23 'job of an older gate run' completed failure github-actions 800)" \
		"$(check 22 '✅ All Checks Passed' completed failure)" \
		"$(check 11 'quality / Lint' completed success github-actions 1)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "excluding own workflow: .github/workflows/all-checks-gate.yml"
	assert_output --partial "All 1 other check(s) passed"
}

@test "all-checks-gate: fails when the gate shares its workflow run with other jobs" {
	poll 1 runs "$(run_ 900 CI .github/workflows/all-checks-gate.yml in_progress null)"
	poll 1 checks "$(check 21 'gate / ✅ All Checks Passed' in_progress null github-actions 900)" \
		"$(check 22 'test / Tests' completed failure github-actions 900)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "shares its workflow run with other jobs (test / Tests)"
}

@test "all-checks-gate: keeps check runs of unknown runs and third-party checks named like the gate" {
	poll 1 checks "$(check 11 'orphan' completed failure github-actions 777)" \
		"$(check 12 'x / ✅ All Checks Passed' completed failure other-app 0 55)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check orphan: failure"
	assert_output --partial "check x / ✅ All Checks Passed: failure"
}

@test "all-checks-gate: a workflow ref from another repository excludes only the own run id" {
	export SELF_WORKFLOW_REF="other/repo/.github/workflows/all-checks-gate.yml@refs/heads/main"
	poll 1 runs "$(run_ 900 'All Checks Gate' .github/workflows/all-checks-gate.yml in_progress null)" \
		"$(run_ 2 'Other' .github/workflows/all-checks-gate.yml in_progress null)"
	poll 2 runs "$(run_ 900 'All Checks Gate' .github/workflows/all-checks-gate.yml in_progress null)" \
		"$(run_ 2 'Other' .github/workflows/all-checks-gate.yml completed failure)"

	run bash "$SCRIPT"
	assert_failure
	refute_output --partial "excluding own workflow"
	assert_output --partial "waiting on 1: workflow run Other (in_progress)"
	assert_output --partial "workflow run Other: failure"
}

@test "all-checks-gate: an ignored workflow's check runs are dropped with it" {
	poll 1 runs "$(run_ 5 Nightly .github/workflows/nightly.yml completed failure)" \
		"$(run_ 1 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'build' completed failure github-actions 5)" \
		"$(check 12 'lint' completed success github-actions 1)"
	export IGNORE_PATTERN='^Nightly$'

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 1 other check(s) passed"
	assert_output --partial "workflow run Nightly: failure"
	assert_output --partial "check build: failure"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Ignored (not judged)"
	assert_output --partial "workflow run Nightly: failure"
	assert_output --partial "check build: failure"
}

@test "all-checks-gate: ignored failures cannot hide a judged failure" {
	poll 1 checks "$(check 11 ignored completed failure)" "$(check 12 lint completed failure)"
	export IGNORE_PATTERN='^ignored$'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "1 check(s) did not pass"
	assert_output --partial "Ignored (not judged)"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "| ❌ failed | check lint: failure |"
	assert_output --partial "- check ignored: failure"
}

@test "all-checks-gate: a pending commit status keeps the gate waiting until it resolves" {
	poll 1 statuses "$(status_ renovate/stability-days pending)" "$(status_ CodeRabbit pending)"
	poll 2 statuses "$(status_ renovate/stability-days success)" "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "status renovate/stability-days (pending); status CodeRabbit (pending)"
}

@test "all-checks-gate: failure and error commit statuses fail the gate" {
	poll 1 statuses "$(status_ ci/legacy failure)" "$(status_ ci/other error)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "status ci/legacy: failure"
	assert_output --partial "status ci/other: error"
}

@test "all-checks-gate: a timeout while a run is pending still lists runs that already failed" {
	poll 1 runs "$(run_ 1 Slow .github/workflows/slow.yml in_progress null)" \
		"$(run_ 2 Lint .github/workflows/lint.yml completed failure)"
	export TIMEOUT_SECONDS=60

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 60s"
	assert_output --partial "workflow run Slow (in_progress)"
	assert_output --partial "workflow run Lint: failure"
}

@test "all-checks-gate: a timeout while runs are pending flags cancelled runs as possibly superseded" {
	poll 1 runs "$(run_ 1 Slow .github/workflows/slow.yml in_progress null)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed cancelled)"
	export TIMEOUT_SECONDS=60

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "workflow run CI: cancelled (may be superseded)"
}

@test "all-checks-gate: backs off while only a status stays pending, up to 2x the interval" {
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll 5 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	# pending sleeps 30, 45, 60 (capped), 60; then settle 30 + 30
	run cat "$CLOCK_FILE"
	assert_output "1255"
}

@test "all-checks-gate: polls once more at the deadline instead of giving up a long sleep early" {
	export TIMEOUT_SECONDS=100 POLL_INTERVAL=60 SETTLE_SECONDS=0
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll 2 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	# poll 1 at 1000, poll 2 at 1060 (quiet), poll 3 at the deadline 1100
	run cat "$CLOCK_FILE"
	assert_output "1100"
}

@test "all-checks-gate: a deadline inside the settle period says so" {
	export TIMEOUT_SECONDS=90
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll 3 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "while settling"
}

# limit_in_settle <poll at which the last status resolves (4 or later)> [state]
# TIMEOUT_MINUTES=5 on the fake clock: polls at 1000, 1030, 1060, 1090 and 1120
# (the limit); the extra time ends at 1210 and the job limit is 1300.
limit_in_settle() {
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=5
	poll 1 statuses "$(status_ CodeRabbit pending)"
	# Steady 30s polls: the pending set changes each time, so no back-off.
	poll 2 statuses "$(status_ CodeRabbit pending)" "$(status_ Second pending)"
	poll 3 statuses "$(status_ CodeRabbit pending)"
	poll "$1" statuses "$(status_ CodeRabbit "${2:-success}")"
}

@test "all-checks-gate: a limit inside the quiet period finishes it and passes" {
	limit_in_settle 4 # quiet from 1090, limit at 1120

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "[120s] time limit reached with nothing pending"
	assert_output --partial "All 1 other check(s) passed"
	# never shorter than settle-seconds: 1090 + 60
	run cat "$CLOCK_FILE"
	assert_output "1150"
}

@test "all-checks-gate: a quiet period that begins right at the limit is finished" {
	limit_in_settle 5 # quiet from 1120

	run bash "$SCRIPT"
	assert_success
	run cat "$CLOCK_FILE"
	assert_output "1180"
}

@test "all-checks-gate: a long poll interval still polls at the end of the quiet period" {
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=5 POLL_INTERVAL=500
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll 2 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	run cat "$CLOCK_FILE"
	assert_output "1180"
}

@test "all-checks-gate: a failed check still fails after the extra time" {
	limit_in_settle 4 failure

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "time limit reached with nothing pending"
	assert_output --partial "status CodeRabbit: failure"
	assert_output --partial "1 check(s) did not pass"
}

@test "all-checks-gate: a check that starts in the extra time and never finishes fails by name" {
	limit_in_settle 4
	poll 6 checks "$(check 12 'late / Report' in_progress null)"
	poll 6 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Still pending"
	assert_output --partial "check late / Report (in_progress)"
	assert_output --partial "Timed out after 190s waiting for checks to finish"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "status=failed"
	run cat "$CLOCK_FILE"
	assert_output "1190"
}

@test "all-checks-gate: a check that finishes in the extra time gets a full quiet period" {
	limit_in_settle 5 # quiet from 1120
	export SETTLE_SECONDS=30
	poll 6 checks "$(check 12 'late / Report' completed success)"
	poll 6 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 2 other check(s) passed"
	# changed at 1150, quiet until 1180
	run cat "$CLOCK_FILE"
	assert_output "1180"
}

@test "all-checks-gate: changes in the extra time cannot extend it again" {
	limit_in_settle 4
	local n
	for n in 5 6 7 8 9 10 11 12; do
		poll "$n" checks "$(check "$n" "late $n" completed success)"
	done

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 190s while settling"
	run cat "$CLOCK_FILE"
	assert_output "1190"
}

@test "all-checks-gate: a check still pending at the limit gets no extra time" {
	limit_in_settle 6

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 120s waiting for checks to finish"
	refute_output --partial "time limit reached with nothing pending"
	run cat "$CLOCK_FILE"
	assert_output "1120"
}

@test "all-checks-gate: a settle period that does not fit the reserve fails at the limit" {
	limit_in_settle 4
	export SETTLE_SECONDS=200

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 120s while settling (nothing pending for under 200s)"
	run cat "$CLOCK_FILE"
	assert_output "1120"
}

@test "all-checks-gate: a job limit without a full reserve gets no extra time" {
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=2
	poll 1 statuses "$(status_ CodeRabbit pending)"
	poll 2 statuses "$(status_ CodeRabbit success)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 60s while settling"
}

@test "all-checks-gate: a failed poll in the extra time is retried" {
	limit_in_settle 4
	mkdir -p "$FIXTURES/6" && touch "$FIXTURES/6/fail"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "API poll failed (1/5)"
	run cat "$CLOCK_FILE"
	assert_output "1180"
}

@test "all-checks-gate: a rate limit in the extra time stops at its hard end and is named" {
	limit_in_settle 4
	mkdir -p "$FIXTURES/6" "$FIXTURES/7"
	echo "gh: API rate limit exceeded (HTTP 403)" | tee "$FIXTURES/6/fail" >"$FIXTURES/7/fail"
	echo "0 9000" >"$FIXTURES/rate_limit"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 190s: the last API poll failed"
	run cat "$CLOCK_FILE"
	assert_output "1190"
}

# log_timeouts <seconds each call takes after the limit> — records
# "<clock> <bound> <command>" for every bounded command.
log_timeouts() {
	export TIMEOUT_LOG="${BATS_TEST_TMPDIR}/timeouts" CALL_SECONDS="$1"
	cat >"${BATS_TEST_TMPDIR}/bin/timeout" <<'EOF'
#!/usr/bin/env bash
clock="$(cat "$CLOCK_FILE")"
echo "$clock $1 $2" >>"$TIMEOUT_LOG"
shift
((clock <= 1120)) || echo $((clock + CALL_SECONDS)) >"$CLOCK_FILE"
exec "$@"
EOF
}

@test "all-checks-gate: a quiet period that is over just after a poll is polled again at once" {
	limit_in_settle 4 # quiet from 1090
	export SETTLE_SECONDS=31
	# From the limit on, the clock moves by one second after every read: the poll
	# at 1120 is one second early, and the period is over when the sleep is chosen.
	cat >"${BATS_TEST_TMPDIR}/bin/date" <<'EOF'
#!/usr/bin/env bash
clock="$(cat "$CLOCK_FILE")"
echo "$clock"
((clock < 1120)) || echo $((clock + 1)) >"$CLOCK_FILE"
EOF

	run bash "$SCRIPT"
	assert_success
	# A full poll interval would end after 1150.
	run cat "$CLOCK_FILE"
	((output < 1140))
}

@test "all-checks-gate: a runner without the timeout command gets no extra time" {
	limit_in_settle 4
	# A PATH with everything the gate needs except timeout.
	local dir="${BATS_TEST_TMPDIR}/no-timeout" tool
	mkdir -p "$dir"
	rm "${BATS_TEST_TMPDIR}/bin/timeout"
	for tool in awk bash basename cat cp cut dirname env grep head jq mkdir mktemp mv python3 rm sed sort tail tee tr uniq wc; do
		ln -s "$(command -v "$tool")" "$dir/$tool"
	done

	PATH="${BATS_TEST_TMPDIR}/bin:$dir" run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 120s while settling"
	refute_output --partial "time limit reached with nothing pending"
	refute_output --partial "command not found"
}

@test "all-checks-gate: API calls in the extra time are cut at its hard end" {
	limit_in_settle 4
	export GH_CMD_TIMEOUT=30
	mkdir -p "$FIXTURES/6" "$FIXTURES/7"
	touch "$FIXTURES/6/fail" "$FIXTURES/7/fail"
	log_timeouts 10

	run bash "$SCRIPT"
	assert_failure
	# The last call starts at 1190 and may take only the 20s left until 1210.
	run tail -n 1 "$TIMEOUT_LOG"
	assert_output --regexp "^1190 20 .*/lib/github/run-gh$"
}

@test "all-checks-gate: retry reconciliation in the extra time is cut at its hard end" {
	limit_in_settle 4
	poll 4 runs "$(run_ 1 CI .github/workflows/ci.yml completed success pull_request 2)"
	poll 4 checks "$(check 22 'Test' completed success github-actions 1)"
	poll 4 jobs "$(jq -cn --argjson job "$(job_ 22 Test 2 success)" '{total_count: 1, jobs: [$job]}')"
	log_timeouts 0

	run bash "$SCRIPT"
	assert_success
	run grep python3 "$TIMEOUT_LOG"
	assert_output "1150 60 python3"
}

@test "all-checks-gate: times out and names what is still pending" {
	poll 1 statuses "$(status_ CodeRabbit pending)"
	export TIMEOUT_SECONDS=120

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Timed out after 120s"
	assert_output --partial "status CodeRabbit (pending)"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "timed out"
}

@test "all-checks-gate: ignore pattern drops matching checks, statuses and workflows" {
	poll 1 runs "$(run_ 2 'Stuck Bot' .github/workflows/bot.yml queued null)"
	poll 1 checks "$(check 11 'flaky / Probe' completed failure)" "$(check 12 'lint' completed success)"
	poll 1 statuses "$(status_ 'SlowBot' pending)"
	export IGNORE_PATTERN='^(flaky / |SlowBot$|Stuck Bot$)'

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "All 1 other check(s) passed"
	assert_output --partial "Ignored (not judged)"
	assert_output --partial "workflow run Stuck Bot: queued"
	assert_output --partial "check flaky / Probe: failure"
	assert_output --partial "status SlowBot: pending"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "Ignored (not judged)"
	assert_output --partial "workflow run Stuck Bot: queued"
	assert_output --partial "check flaky / Probe: failure"
	assert_output --partial "status SlowBot: pending"
}

@test "all-checks-gate: ignore pattern alone releases a status that never finishes" {
	poll 1 statuses "$(status_ 'renovate/stability-days' pending)" "$(status_ CodeRabbit success)"
	export IGNORE_PATTERN='^renovate/stability-days$'

	run bash "$SCRIPT"
	assert_success
	refute_output --partial "stability-days (pending)"
}

@test "all-checks-gate: a check that appears during the settle period restarts it" {
	poll 1 checks "$(check 11 'lint' completed success)"
	poll 2 checks "$(check 11 'lint' completed success)" "$(check 12 'late / Report' completed failure)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check late / Report: failure"
}

@test "all-checks-gate: check names cannot inject workflow commands or break the summary" {
	poll 1 checks "$(check 11 $'evil\n::error::injected' completed failure)" \
		"$(check 12 'a | b' completed success)"

	run bash "$SCRIPT"
	assert_failure
	refute_line "::error::injected"
	assert_output --partial "check evil ::error::injected: failure"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial 'check a \| b: success'
}

@test "all-checks-gate: fails when nothing else ran" {
	export GITHUB_EVENT_NAME=merge_group
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "No other checks found"
	assert_output --partial "trigger on merge_group"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "status=failed"
}

@test "all-checks-gate: allow-empty passes with a warning when nothing else ran" {
	export ALLOW_EMPTY=true
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "nothing to gate (allow-empty)"
}

@test "all-checks-gate: fail-on-draft fails a draft PR at once" {
	export FAIL_ON_DRAFT=true PR_DRAFT=true
	poll 1 checks "$(check 11 'lint' completed success)"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "Draft PR: not gated"
	run cat "$GH_CALLS"
	assert_output ""
}

@test "all-checks-gate: drafts are gated normally without fail-on-draft" {
	export PR_DRAFT=true
	poll 1 checks "$(check 11 'lint' completed skipped)"
	run bash "$SCRIPT"
	assert_success
}

@test "all-checks-gate: retries failed API polls, then fails after MAX_API_ERRORS" {
	mkdir -p "$FIXTURES/1" "$FIXTURES/2" "$FIXTURES/3"
	touch "$FIXTURES/1/fail" "$FIXTURES/2/fail" "$FIXTURES/3/fail"
	export MAX_API_ERRORS=3

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "API poll failed (1/3)"
	assert_output --partial "3 consecutive API polls failed"
}

@test "all-checks-gate: recovers from a transient API failure" {
	mkdir -p "$FIXTURES/1" && touch "$FIXTURES/1/fail"
	poll 2 checks "$(check 11 'lint' completed success)"

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "API poll failed (1/5)"
}

@test "all-checks-gate: waits out an exhausted rate limit instead of counting an error" {
	mkdir -p "$FIXTURES/1" && touch "$FIXTURES/1/fail"
	poll 2 checks "$(check 11 'lint' completed success)"
	echo "0 1300" >"$FIXTURES/rate_limit"
	export MAX_API_ERRORS=1

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "API rate limit hit; waiting 301s"
	refute_output --partial "API poll failed"
}

@test "all-checks-gate: a rate-limit reset in the past waits at least a second" {
	mkdir -p "$FIXTURES/1" && touch "$FIXTURES/1/fail"
	poll 2 checks "$(check 11 'lint' completed success)"
	echo "0 900" >"$FIXTURES/rate_limit"
	export MAX_API_ERRORS=1

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "API rate limit hit; waiting 1s"
}

@test "all-checks-gate: a secondary rate limit waits instead of counting an error" {
	mkdir -p "$FIXTURES/1"
	echo "gh: You have exceeded a secondary rate limit (HTTP 403)" >"$FIXTURES/1/fail"
	poll 2 checks "$(check 11 'lint' completed success)"
	export MAX_API_ERRORS=1

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "API rate limit hit; waiting 60s"
	refute_output --partial "API poll failed"
}

@test "all-checks-gate: derives the wait budget from TIMEOUT_MINUTES" {
	poll 1 statuses "$(status_ CodeRabbit pending)"
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=5

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "timeout 120s"
	assert_output --partial "Timed out after 120s"
}

@test "all-checks-gate: an extended caller timeout covers a 120-minute dependency" {
	# Rustume#1067: this is a caller budget contract, not a fixed reducer cap.
	poll 1 statuses "$(status_ Docker pending)"
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=130

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "timeout 7620s"
	assert_output --partial "Timed out after 7620s"
}

@test "all-checks-gate: the wait budget derived from TIMEOUT_MINUTES has a 60s floor" {
	poll 1 statuses "$(status_ CodeRabbit pending)"
	unset TIMEOUT_SECONDS
	export TIMEOUT_MINUTES=2

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "timeout 60s"
}

@test "all-checks-gate: rejects an invalid ignore regex" {
	export IGNORE_PATTERN='('
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "IGNORE_PATTERN is not a valid regex"
}

@test "all-checks-gate: caller-supplied values cannot inject workflow commands" {
	export IGNORE_PATTERN=$'^skip\n::error::injected'
	poll 1 checks "$(check 11 'lint' completed success)"
	run bash "$SCRIPT"
	assert_success
	refute_line "::error::injected"
	assert_output --partial "ignoring checks matching: ^skip ::error::injected"
}

@test "all-checks-gate: rejects a malformed HEAD_SHA" {
	export HEAD_SHA="main"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "HEAD_SHA must be a 40-character commit SHA"
}

@test "all-checks-gate: rejects non-integer timing inputs" {
	export SETTLE_SECONDS="soon"
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "SETTLE_SECONDS must be a non-negative integer"
}

@test "all-checks-gate: cancelled run cannot hide genuine failed work" {
	poll 1 runs "$(run_ 1 CI .github/workflows/ci.yml completed cancelled)" \
		"$(run_ 2 CI .github/workflows/ci.yml completed success)"
	poll 1 checks "$(check 11 'test' completed cancelled github-actions 1)" \
		"$(check 12 'test' completed success github-actions 2)" \
		"$(check 13 'failed work' completed failure github-actions 1)" \
		"$(check 14 'failed work' completed success github-actions 2)"

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "check failed work: failure"
	assert_output --partial "workflow run CI: cancelled"
}

@test "all-checks-gate: an actions-only checkout validates the head and escapes percent" {
	cp "$SCRIPT" "$BATS_TEST_TMPDIR/gate.sh"
	run env HEAD_SHA='bad%0A' bash -O xpg_echo "$BATS_TEST_TMPDIR/gate.sh"
	assert_failure
	assert_output --partial "::error title=all-checks-gate::HEAD_SHA"
	assert_output --partial "bad%250A"
}

@test "all-checks-gate: an actions-only checkout can report a draft without an output file" {
	cp "$SCRIPT" "$BATS_TEST_TMPDIR/gate.sh"
	run env -u GITHUB_OUTPUT FAIL_ON_DRAFT=true PR_DRAFT=true bash "$BATS_TEST_TMPDIR/gate.sh"
	assert_failure
	assert_output --partial "Draft PR: not gated"
	assert_equal "" "$(cat "$GH_CALLS")"
}
