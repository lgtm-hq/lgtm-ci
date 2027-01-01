#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/wait-for-artifacts.sh (#803)
#
# The gh mock replays a scripted sequence: each listing call consumes the next
# line of LIST_SEQUENCE, each download call for an id consumes the next line of
# that id's download sequence. `sleep` is stubbed so the backoff is recorded,
# not waited on, and the budget is exhausted by the scheduled sum.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="scripts/ci/actions/wait-for-artifacts.sh"

setup() {
	setup_temp_dir
	save_path
	export GITHUB_REPOSITORY="lgtm-hq/py-lintro"
	export GITHUB_RUN_ID="30249542557"
	export GH_TOKEN="test-token"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	export SLEEP_CALLS="${BATS_TEST_TMPDIR}/sleep_calls"
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh_calls"
	export MOCK_STATE="${BATS_TEST_TMPDIR}/mock_state"
	mkdir -p "$MOCK_STATE"
	: >"$SLEEP_CALLS"
	: >"$GH_CALLS"
	unset RESULTS_LIST LITERAL MISSING_LEVEL GITHUB_RUN_ATTEMPT
	unset DOWNLOAD_DIR MATRIX_JSON MATRIX_KEY WAIT_BUDGET_SECONDS BACKOFF_SCHEDULE GH_CMD_TIMEOUT TIMEOUT_BIN
	_mock_sleep
	_mock_timeout_passthrough
	# Resolved before any test narrows PATH: a missing pgrep would make every
	# "nothing left running" check pass without looking.
	PGREP="$(command -v pgrep)" || fail "pgrep is required to check for leftover processes"
	# A sleep marker unique to this test, so a process search cannot match others.
	MARKER="41.$((RANDOM % 900 + 100))$$"
}

teardown() {
	local pids
	pids="$("$PGREP" -f "sleep ${MARKER}" 2>/dev/null)" || pids=""
	if [[ -n "$pids" ]]; then
		# shellcheck disable=SC2086 # one pid per word
		kill -KILL $pids 2>/dev/null || true
	fi
	restore_path
	teardown_temp_dir
}

# Fail when a process sleeping under MARKER is still running; tell "none"
# apart from a pgrep that could not look.
_assert_no_marked_processes() {
	local found rc=0
	found="$("$PGREP" -f "sleep ${MARKER}" 2>&1)" || rc=$?
	case "$rc" in
	0) fail "left running after the call: ${found}" ;;
	1) return 0 ;;
	*) fail "pgrep could not inspect processes (exit ${rc}): ${found}" ;;
	esac
}

# Record each sleep instead of waiting.
_mock_sleep() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/sleep" <<EOF
#!/usr/bin/env bash
echo "\$@" >> '${SLEEP_CALLS}'
EOF
	chmod +x "${mock_bin}/sleep"
	export PATH="${mock_bin}:$PATH"
}

# Portable stand-in for coreutils `timeout`: strips flags and the bound, runs
# the command. macOS ships no `timeout`, so the suite must not depend on it.
_mock_timeout_passthrough() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/timeout" <<'EOF'
#!/usr/bin/env bash
while [[ "$1" == -* ]]; do
	case "$1" in
	-k | -s) shift 2 ;;
	*) shift ;;
	esac
done
shift # the bound
exec "$@"
EOF
	chmod +x "${mock_bin}/timeout"
	export PATH="${mock_bin}:$PATH"
}

# A `timeout` stand-in that reports the bound tripped (exit 124) for every
# wrapped command, without running it.
# `timeout` reports 124 when the command died on SIGTERM and 137 when it had
# to be SIGKILLed after --kill-after; the default here is 124.
_mock_timeout_trips() {
	local code="${1:-124}"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/timeout" <<EOF
#!/usr/bin/env bash
exit ${code}
EOF
	chmod +x "${mock_bin}/timeout"
}

# JSON for one listing page (already in the `--slurp` array shape) holding the
# given "id:name" or "id:name:sha256hex" artifacts. Without a digest the
# entry has `"digest": null`, as pre-v4 artifacts do.
_listing() {
	local items=() entry id name digest
	for entry in "$@"; do
		id="${entry%%:*}"
		name="${entry#*:}"
		digest="null"
		if [[ "$name" == *:* ]]; then
			digest="\"sha256:${name#*:}\""
			name="${name%%:*}"
		fi
		items+=("{\"id\":${id},\"name\":\"${name}\",\"expired\":false,\"digest\":${digest}}")
	done
	local joined
	joined="$(
		IFS=,
		printf '%s' "${items[*]}"
	)"
	printf '[{"total_count":%d,"artifacts":[%s]}]' "$#" "$joined"
}

# Install the gh mock. Listing responses come from the file written by
# _list_sequence; download responses for id N from _download_sequence N.
# A response line of "404" makes the call fail like gh does on HTTP 404; "401",
# "403", "500", "502", "503" and "504" fail with that answer in the shape gh
# prints it (`gh: <message> (HTTP N)`, or `gh: HTTP N` for a body without a
# message, as the zip endpoint answered in #1606); "partial:<code>" writes a
# truncated body to stdout first, as a stream cut off mid-download would;
# "raw:<text>" fails with <text> as stderr (a literal \n starts a new line);
# "hang:<seconds>" stalls in the real /bin/sleep (the PATH `sleep` is stubbed);
# anything else is the response body.
_mock_gh() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/gh" <<EOF
#!/usr/bin/env bash
echo "\$*" >> '${GH_CALLS}'
state='${MOCK_STATE}'

# Pop the first line of a sequence file; the last line repeats once exhausted.
pop() {
	local file="\$1" line rest
	[[ -s "\$file" ]] || { echo "gh mock: no scripted response in \$file" >&2; exit 97; }
	line="\$(head -n 1 "\$file")"
	rest="\$(tail -n +2 "\$file")"
	if [[ -n "\$rest" ]]; then
		printf '%s\n' "\$rest" > "\$file"
	fi
	printf '%s' "\$line"
}

respond() {
	local line="\$1"
	case "\$line" in
	404) echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
	403) echo "gh: Resource not accessible by integration (HTTP 403)" >&2; exit 1 ;;
	401) echo "gh: Bad credentials (HTTP 401)" >&2; exit 1 ;;
	500) echo "gh: Internal Server Error (HTTP 500)" >&2; exit 1 ;;
	502) echo "gh: Bad Gateway (HTTP 502)" >&2; exit 1 ;;
	503) echo "gh: HTTP 503" >&2; exit 1 ;;
	504) echo "gh: HTTP 504" >&2; exit 1 ;;
	partial:*) printf 'PK\\003\\004truncated'; respond "\${line#partial:}" ;;
	raw:*) printf '%b\\n' "\${line#raw:}" >&2; exit 1 ;;
	hang:*) exec /bin/sleep "\${line#hang:}" ;;
	*) printf '%s' "\$line" ;;
	esac
}

case "\$*" in
	*runs/*/artifacts*)
		respond "\$(pop "\$state/list")"
		;;
	*actions/artifacts/*/zip*)
		args="\$*"
		id="\${args#*actions/artifacts/}"
		id="\${id%%/*}"
		line="\$(pop "\$state/download-\$id")"
		case "\$line" in
		404|401|403|500|502|503|504|partial:*|raw:*|hang:*) respond "\$line" ;;
		zip:*) cat "\${line#zip:}" ;;
		*) printf '%s' "\$line" ;;
		esac
		;;
	*)
		echo "unexpected gh call: \$*" >&2
		exit 1
		;;
esac
EOF
	chmod +x "${mock_bin}/gh"
	export PATH="${mock_bin}:$PATH"
}

_list_sequence() {
	printf '%s\n' "$@" >"${MOCK_STATE}/list"
}

_download_sequence() {
	local id="$1"
	shift
	printf '%s\n' "$@" >"${MOCK_STATE}/download-${id}"
}

# The download tests build real archives with `zip` and the script extracts
# with `unzip`; skip rather than fail confusingly on a host without them.
# Called at the top of each test, not inside _zip_for: `skip` has no effect in
# a command-substitution subshell.
_require_zip_tools() {
	command -v zip >/dev/null 2>&1 || skip "zip command not available"
	command -v unzip >/dev/null 2>&1 || skip "unzip command not available"
}

# Build a real zip holding a results.v1 results.json (#1080) for the given
# leg (its name recorded as matrix.value), echo its path.
_zip_for() {
	local name="$1" dir zip
	dir="${BATS_TEST_TMPDIR}/zips/${name}"
	zip="${BATS_TEST_TMPDIR}/zips/${name}.zip"
	mkdir -p "$dir"
	printf '{"tool":"pytest","status":"passed","counts":{"passed":1,"failed":0,"skipped":0,"total":1},"duration_ms":1,"artifacts":[],"source":{"runner":"run-pytest","version":"t"},"matrix":{"key":"leg","value":"%s"}}\n' "$name" >"${dir}/results.json"
	(cd "$dir" && zip -q "$zip" results.json)
	printf '%s' "$zip"
}

_count_calls() {
	local file="$1" needle="$2"
	grep -c -- "$needle" "$file" || true
}

run_wait() {
	run bash "${PROJECT_ROOT}/${SCRIPT}" "$@"
}

# =============================================================================
# Argument and environment validation
# =============================================================================

@test "wait-for-artifacts: requires EXPECTED_COUNT and PATTERN" {
	_mock_gh
	run_wait
	assert_failure
	assert_output --partial "usage: wait-for-artifacts.sh EXPECTED_COUNT PATTERN"

	run_wait 2
	assert_failure
	assert_output --partial "usage: wait-for-artifacts.sh EXPECTED_COUNT PATTERN"
}

@test "wait-for-artifacts: rejects an EXPECTED_COUNT that is no whole number" {
	_mock_gh
	local count
	for count in two -1 1.5 01; do
		run_wait "$count" 'python-results-*'
		assert_failure
		assert_output --partial "EXPECTED_COUNT must be a whole number or empty (got '${count}')"
	done
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: an empty EXPECTED_COUNT takes what is there on the first poll" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.12)" "$(_listing)"

	run_wait "" 'python-results-*'
	assert_success
	assert_output --partial "Found 2/0 artifacts"
	run_wait "" 'python-results-*'
	assert_success
	assert_output --partial ": none"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: requires GH_TOKEN, GITHUB_REPOSITORY and GITHUB_RUN_ID" {
	_mock_gh
	run env -u GH_TOKEN bash "${PROJECT_ROOT}/${SCRIPT}" 2 'python-results-*'
	assert_failure
	assert_output --partial "GH_TOKEN is required"

	run env -u GITHUB_REPOSITORY bash "${PROJECT_ROOT}/${SCRIPT}" 2 'python-results-*'
	assert_failure
	assert_output --partial "GITHUB_REPOSITORY is required"

	run env -u GITHUB_RUN_ID bash "${PROJECT_ROOT}/${SCRIPT}" 2 'python-results-*'
	assert_failure
	assert_output --partial "GITHUB_RUN_ID is required"
}

@test "wait-for-artifacts: rejects a malformed BACKOFF_SCHEDULE" {
	_mock_gh
	BACKOFF_SCHEDULE="2 fast" run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "BACKOFF_SCHEDULE entries must be positive integers"
}

@test "wait-for-artifacts: rejects non-integer WAIT_BUDGET_SECONDS and GH_CMD_TIMEOUT" {
	_mock_gh
	WAIT_BUDGET_SECONDS="ninety" run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "WAIT_BUDGET_SECONDS must be a non-negative integer"

	GH_CMD_TIMEOUT=0 run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "GH_CMD_TIMEOUT must be a positive integer"
}

@test "wait-for-artifacts: rejects padded wait budgets before making any calls" {
	_mock_gh
	local budget
	for budget in 010 08; do
		WAIT_BUDGET_SECONDS="$budget" run_wait 1 'python-results-*'
		assert_failure
		assert_output --partial "WAIT_BUDGET_SECONDS must be a non-negative integer without leading zeros"
		[[ ! -s "$GH_CALLS" ]]
	done
}

@test "wait-for-artifacts: says so when a longer wait budget is limited to 300 seconds" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.12)"
	local budget
	for budget in 301 99999999999999999999; do
		WAIT_BUDGET_SECONDS="$budget" run_wait 1 'python-results-*'
		assert_success
		assert_output --partial "::notice::WAIT_BUDGET_SECONDS is limited to 300"
	done
	WAIT_BUDGET_SECONDS=300 run_wait 1 'python-results-*'
	assert_success
	refute_output --partial "is limited to 300"
}

@test "wait-for-artifacts: rejects a whitespace-only BACKOFF_SCHEDULE" {
	_mock_gh
	BACKOFF_SCHEDULE="   " run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "BACKOFF_SCHEDULE must list at least one delay"
}

@test "wait-for-artifacts: an explicit TIMEOUT_BIN that is not on PATH fails loudly" {
	_mock_gh
	TIMEOUT_BIN=/nonexistent/timeout run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "TIMEOUT_BIN '/nonexistent/timeout' not found on PATH"
}

@test "wait-for-artifacts: fails loudly when no bound at all is available" {
	_mock_gh
	rm -f "${BATS_TEST_TMPDIR}/bin/timeout"
	# Hide any real coreutils timeout/gtimeout and perl: the bound must never
	# be silently dropped (#743).
	local bare="${BATS_TEST_TMPDIR}/bare"
	mkdir -p "$bare"
	ln -sf "$(command -v dirname)" "${bare}/dirname"
	run env PATH="${BATS_TEST_TMPDIR}/bin:${bare}" /bin/bash "${PROJECT_ROOT}/${SCRIPT}" 2 'python-results-*'
	assert_failure
	assert_output --partial "Neither 'timeout' nor 'gtimeout' nor 'perl' is on PATH; no hard bound can be put on gh calls"
	[[ ! -s "$GH_CALLS" ]]
}

# =============================================================================
# No coreutils timeout on PATH (the hosted macOS images, #1729)
# =============================================================================

# Put the tools the script and the mocks run on PATH after the mocks, with no
# `timeout` or `gtimeout`, so lib/bounded-run.sh's perl watchdog is the bound.
_path_without_timeout() {
	rm -f "${BATS_TEST_TMPDIR}/bin/timeout"
	local sysbin="${BATS_TEST_TMPDIR}/sysbin" tool src
	mkdir -p "$sysbin"
	for tool in bash env perl jq mktemp rm cat head tail tr grep cut mkdir \
		dirname date wc unzip zip sha256sum shasum; do
		src="$(command -v "$tool" 2>/dev/null)" || continue
		ln -sf "$src" "${sysbin}/${tool}"
	done
	export PATH="${BATS_TEST_TMPDIR}/bin:${sysbin}"
}

@test "wait-for-artifacts: without coreutils timeout a normal run succeeds under the perl bound" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	_path_without_timeout

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "gh calls are bounded by the perl watchdog"
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 1"
	assert_output --partial "Downloaded 2 artifact(s) to ${DOWNLOAD_DIR} in 2 request(s)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.14/results.json" ]]
}

@test "wait-for-artifacts: the leftover-process check sees a live process with PATH narrowed" {
	# Guards the two checks below: with the narrowed PATH they must still
	# find a process, not pass because pgrep is missing.
	/bin/sleep "$MARKER" </dev/null >/dev/null 2>&1 3>&- &
	local sleeper=$!
	_path_without_timeout
	run _assert_no_marked_processes
	kill -KILL "$sleeper" 2>/dev/null || true
	wait "$sleeper" 2>/dev/null || true
	assert_failure
	assert_output --partial "left running after the call"
}

@test "wait-for-artifacts: without coreutils timeout a hung listing is bounded and reported" {
	_mock_gh
	_list_sequence "hang:${MARKER}"
	_path_without_timeout
	export GH_CMD_TIMEOUT=1

	SECONDS=0
	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing timed out after 1s (poll 1, exit 124); not retrying"
	((SECONDS < 8)) || fail "the hung listing was not cut at its bound (${SECONDS}s)"
	[[ ! -s "$SLEEP_CALLS" ]]
	_assert_no_marked_processes
}

@test "wait-for-artifacts: without coreutils timeout a hung download is bounded and reported" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "hang:${MARKER}"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	_path_without_timeout
	export GH_CMD_TIMEOUT=1

	SECONDS=0
	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) timed out after 1s (exit 124); not retrying"
	((SECONDS < 8)) || fail "the hung download was not cut at its bound (${SECONDS}s)"
	_assert_no_marked_processes
}

@test "wait-for-artifacts: without coreutils timeout a GH_CMD_TIMEOUT beyond the timer limit still runs bounded" {
	# The validation accepts any positive integer, as before; the perl bound
	# caps it at its timer's limit rather than refusing or dropping it.
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_path_without_timeout
	export GH_CMD_TIMEOUT=9999999999999999999999999999999999999

	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "Found 1/1 artifacts matching 'python-results-*' on poll 1"
	refute_output --partial "could not arm"
}

# =============================================================================
# Listing: happy path
# =============================================================================

@test "wait-for-artifacts: exact count on the first poll succeeds with no sleep" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 1"
	assert_output --partial "python-results-3.11, python-results-3.14"
	[[ ! -s "$SLEEP_CALLS" ]] || fail "happy path must not sleep: $(cat "$SLEEP_CALLS")"
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "1" ]]
	assert_file_contains "$GITHUB_OUTPUT" '^polls=1$'
	assert_file_contains "$GITHUB_OUTPUT" '^artifact-count=2$'
	assert_file_contains "$GITHUB_OUTPUT" '^elapsed-seconds=[0-9]+$'
}

@test "wait-for-artifacts: lists with an explicit GET, pagination and the per-run endpoint" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"

	run_wait 1 'python-results-*'
	assert_success
	run cat "$GH_CALLS"
	assert_output --partial "api -X GET --paginate --slurp repos/lgtm-hq/py-lintro/actions/runs/30249542557/artifacts?per_page=100"
}

@test "wait-for-artifacts: ignores artifacts that do not match the pattern" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-coverage-3.11 3:python-results-3.14 4:node-results-22)"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*'"
	refute_output --partial "python-coverage"
	refute_output --partial "node-results"
}

@test "wait-for-artifacts: ignores expired artifacts" {
	_mock_gh
	printf '[{"total_count":3,"artifacts":[{"id":1,"name":"python-results-3.11","expired":false},{"id":2,"name":"python-results-3.14","expired":false},{"id":3,"name":"python-results-3.9","expired":true}]}]' \
		>"${MOCK_STATE}/list"

	run_wait 2 'python-results-*'
	assert_success
	refute_output --partial "python-results-3.9"
}

@test "wait-for-artifacts: folds paginated pages into one count" {
	_mock_gh
	printf '[{"total_count":2,"artifacts":[{"id":1,"name":"python-results-3.11","expired":false}]},{"total_count":2,"artifacts":[{"id":2,"name":"python-results-3.14","expired":false}]}]' \
		>"${MOCK_STATE}/list"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 2/2 artifacts"
}

# =============================================================================
# Listing: under-count (retried) and over-count (not retried)
# =============================================================================

@test "wait-for-artifacts: under-count then complete retries with backoff and succeeds" {
	_mock_gh
	_list_sequence \
		"$(_listing 1:python-results-3.11)" \
		"$(_listing 1:python-results-3.11)" \
		"$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_success
	# The "budget left" figure also counts wall-clock time, so it is not pinned.
	assert_output --partial "Poll 1: found 1/2 artifacts matching 'python-results-*' (python-results-3.11); listing may lag uploads, retrying in 2s"
	assert_output --partial "Poll 2: found 1/2 artifacts matching 'python-results-*' (python-results-3.11); listing may lag uploads, retrying in 4s"
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 3"
	run cat "$SLEEP_CALLS"
	assert_output "2
4"
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "3" ]]
	assert_file_contains "$GITHUB_OUTPUT" '^polls=3$'
}

@test "wait-for-artifacts: zero matches is an under-count and is retried" {
	_mock_gh
	_list_sequence \
		"$(_listing)" \
		"$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Poll 1: found 0/2 artifacts matching 'python-results-*' (none)"
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 2"
}

@test "wait-for-artifacts: permanent under-count fails after the budget, naming the missing artifact" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Expected 2 artifacts matching 'python-results-*', found 1 after 7 polls over 90s (missing: python-results-3.14; found: python-results-3.11)"
	# 2+4+8+16+30+30 = 90 s: seven polls fit the budget, an eighth would not.
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n4\n8\n16\n30\n30' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "7" ]]
}

@test "wait-for-artifacts: missing names are a warning when the failed job explains them" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"

	MISSING_LEVEL=warning WAIT_BUDGET_SECONDS=0 run_wait 2 'python-results-*'
	assert_failure 1
	assert_output --partial "::warning::Expected 2 artifacts matching"
	refute_output --partial "::error"

	MISSING_LEVEL=notice run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "MISSING_LEVEL must be error or warning"
}

@test "wait-for-artifacts: permanent under-count without a matrix still reports the found set and window" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export WAIT_BUDGET_SECONDS=10

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "found 1 after 4 polls over 10s (found: python-results-3.11)"
	refute_output --partial "missing:"
	# 2+4 = 6 s, then the 8 s step is clamped to the 4 s left so the whole
	# budget is used; nothing remains for a fifth poll.
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n4\n4' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
}

@test "wait-for-artifacts: a zero budget polls exactly once" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export WAIT_BUDGET_SECONDS=0

	run_wait 2 'python-results-*'
	assert_failure
	# Wall-clock time counts too, so the window is not pinned to 0 s here.
	assert_output --regexp "found 1 after 1 polls over [0-9]+s"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: honours a custom backoff schedule, repeating its last step" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export BACKOFF_SCHEDULE="1 3"
	export WAIT_BUDGET_SECONDS=10

	run_wait 2 'python-results-*'
	assert_failure
	# 1+3+3+3 = 10 spends the budget exactly; no fifth sleep follows.
	[[ "$(cat "$SLEEP_CALLS")" == $'1\n3\n3\n3' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
}

@test "wait-for-artifacts: more than EXPECTED_COUNT is not judged here and needs no other poll" {
	_mock_gh
	_list_sequence \
		"$(_listing 1:python-results-3.11)" \
		"$(_listing 1:python-results-3.11 2:python-results-3.14 3:python-results-3.12)"
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 3/2 artifacts"
	[[ "$(jq -c 'map(.name)' "$RESULTS_LIST")" == '["python-results-3.11","python-results-3.12","python-results-3.14"]' ]]
	run cat "$SLEEP_CALLS"
	assert_output "2"
}

@test "wait-for-artifacts: a caller's glob is read as the download action reads it" {
	_mock_gh
	_list_sequence "$(_listing 1:py-results-1 2:go-results-1 3:js-results-1 4:py-results-1-raw '5:py-results-[1]')"
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"
	local pattern
	while IFS='|' read -r pattern expected; do
		run_wait "" "$pattern"
		assert_success
		[[ "$(jq -r 'map(.name) | join(" ")' "$RESULTS_LIST")" == "$expected" ]] ||
			fail "${pattern}: $(cat "$RESULTS_LIST")"
	done <<-'EOF'
		{py,go}-results-*|go-results-1 py-results-1 py-results-1-raw py-results-[1]
		py-results-1{,-raw}|py-results-1 py-results-1-raw
		py-results-*{,-raw}|py-results-1 py-results-1-raw py-results-[1]
		{p{x,y},js}-results-?|js-results-1 py-results-1
		??-results-[0-9]|go-results-1 js-results-1 py-results-1
		none-*|
	EOF
	run_wait "" 'py-results-!(*-raw)'
	[[ "$(jq -r 'map(.name) | join(" ")' "$RESULTS_LIST")" == "py-results-1 py-results-[1]" ]]
}

# =============================================================================
# Listing: unrelated errors are not retried
# =============================================================================

@test "wait-for-artifacts: a listing error other than under-count fails immediately" {
	_mock_gh
	_list_sequence "raw:gh: Validation Failed (HTTP 422)"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing failed (poll 1, exit 1): gh: Validation Failed (HTTP 422)"
	[[ ! -s "$SLEEP_CALLS" ]]
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "1" ]]
}

@test "wait-for-artifacts: a 403 on the listing names the actions: read grant and does not retry" {
	_mock_gh
	_list_sequence 403

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing was forbidden (poll 1)"
	assert_output --partial "HTTP 403"
	assert_output --partial "must have 'actions: read' under 'permissions:'"
	[[ ! -s "$SLEEP_CALLS" ]]
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "1" ]]
}

@test "wait-for-artifacts: a listing that trips the timeout bound fails immediately" {
	_mock_gh
	_mock_timeout_trips
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing timed out after 30s (poll 1, exit 124); not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: every gh call runs under the timeout bound" {
	_require_zip_tools
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	export TIMEOUT_CALLS="${BATS_TEST_TMPDIR}/timeout_calls"
	: >"$TIMEOUT_CALLS"
	cat >"${mock_bin}/timeout" <<'EOF'
#!/usr/bin/env bash
echo "$*" >>"$TIMEOUT_CALLS"
while [[ "$1" == -* ]]; do
	case "$1" in
	-k | -s) shift 2 ;;
	*) shift ;;
	esac
done
shift
exec "$@"
EOF
	chmod +x "${mock_bin}/timeout"
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/results"
	export GH_CMD_TIMEOUT=7

	run_wait 1 'python-results-*'
	assert_success
	run cat "$TIMEOUT_CALLS"
	assert_line --index 0 --regexp "--kill-after=10s 7 [^ ]*/run-gh api -X GET --paginate --slurp repos/"
	assert_line --index 1 --regexp "--kill-after=10s 7 [^ ]*/run-gh api -X GET repos/lgtm-hq/py-lintro/actions/artifacts/1/zip"
	[[ "$(_count_calls "$TIMEOUT_CALLS" "/run-gh ")" == "$(wc -l <"$GH_CALLS" | tr -d ' ')" ]]
}

@test "wait-for-artifacts: with coreutils timeout on PATH the output is unchanged (golden, #1729)" {
	# The perl bound only adds a line when it is the bound; a runner with
	# `timeout` sees exactly what it saw before lib/bounded-run.sh. Only the
	# elapsed seconds vary between runs.
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/results"

	run_wait 1 'python-results-*'
	assert_success
	local expected
	expected="$(
		cat <<EOF
[INFO] Waiting for 1 artifact(s) matching 'python-results-*' on run ${GITHUB_RUN_ID} (budget 90s, backoff 2 4 8 16 30s)
[SUCCESS] Found 1/1 artifacts matching 'python-results-*' on poll 1 after Ns: python-results-3.11
[INFO] Downloaded python-results-3.11 (id 1) to ${DOWNLOAD_DIR}/python-results-3.11
[SUCCESS] Downloaded 1 artifact(s) to ${DOWNLOAD_DIR} in 1 request(s)
EOF
	)"
	assert_equal "$(sed 's/ after [0-9]*s: / after Ns: /' <<<"$output")" "$expected"
}

# =============================================================================
# Download
# =============================================================================

@test "wait-for-artifacts: without DOWNLOAD_DIR only the listing is awaited" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_success
	[[ "$(_count_calls "$GH_CALLS" "/zip")" == "0" ]]
	refute_output --partial "Downloaded"
}

@test "wait-for-artifacts: downloads each listed artifact into DOWNLOAD_DIR/<name>/" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Downloaded 2 artifact(s) to ${DOWNLOAD_DIR} in 2 request(s)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ -f "${DOWNLOAD_DIR}/python-results-3.14/results.json" ]]
	run jq -r .matrix.value "${DOWNLOAD_DIR}/python-results-3.14/results.json"
	assert_output 'python-results-3.14'
	run cat "$GH_CALLS"
	assert_output --partial "api -X GET repos/lgtm-hq/py-lintro/actions/artifacts/1/zip"
	assert_output --partial "api -X GET repos/lgtm-hq/py-lintro/actions/artifacts/2/zip"
}

@test "wait-for-artifacts: each artifact gets a folder of its own" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 2 'python-results-*'
	assert_success
	# One folder for each artifact: the report names a job by it (#2123).
	assert_file_exists "${DOWNLOAD_DIR}/python-results-3.11/results.json"
	assert_file_exists "${DOWNLOAD_DIR}/python-results-3.14/results.json"
}

@test "wait-for-artifacts: 404 then 200 on download retries that artifact and succeeds" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 8646450086:python-results-3.11 8646450237:python-results-3.14)"
	_download_sequence 8646450086 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 8646450237 404 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Artifact python-results-3.14 (id 8646450237) is listed but not yet downloadable (HTTP 404); retrying in 2s"
	assert_output --partial "Downloaded 2 artifact(s) to ${DOWNLOAD_DIR} in 3 request(s)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.14/results.json" ]]
	run cat "$SLEEP_CALLS"
	assert_output "2"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/8646450237/zip")" == "2" ]]
	[[ "$(_count_calls "$GH_CALLS" "artifacts/8646450086/zip")" == "1" ]]
}

@test "wait-for-artifacts: a listed artifact becomes downloadable after 120 seconds" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.12)"
	# Attempts at 0, 2, 6, 14, 30, 60 and 90 seconds all miss.
	_download_sequence 1 404 404 404 404 404 404 404 "zip:$(_zip_for python-results-3.12)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_success
	assert_file_contains "$GITHUB_OUTPUT" '^elapsed-seconds=120$'
	[[ -f "${DOWNLOAD_DIR}/python-results-3.12/results.json" ]]
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "8" ]]
}

@test "wait-for-artifacts: a permanent 404 shares 300 seconds with listing and earlier downloads" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing)" "$(_listing 1:python-results-3.11 2:python-results-3.12)"
	_download_sequence 1 404 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 404
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=300 BACKOFF_SCHEDULE=80

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.12 (id 2) was uploaded but still not downloadable after 300 seconds (HTTP 404, 3 download attempts, #803). Answers seen: HTTP 404 x3"
	# Listing and the first download spent 160 seconds, leaving only 140.
	[[ "$(cat "$SLEEP_CALLS")" == $'80\n80\n80\n60' ]]
	[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.12" ]]
}

@test "wait-for-artifacts: a 503 cannot use a listed 404's extension" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.12)"
	_download_sequence 1 404 503
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=300 BACKOFF_SCHEDULE=120

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "still answered HTTP 503 after 2 attempts over 120s (answers seen: HTTP 404 x1, HTTP 503 x1)"
	[[ "$(cat "$SLEEP_CALLS")" == 120 ]]
}

@test "wait-for-artifacts: server errors on listing and download each stop at 90 seconds" {
	_mock_gh
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=300 BACKOFF_SCHEDULE=60
	_list_sequence 503

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "listing still answered HTTP 503 after 3 polls over 90s"

	_list_sequence "$(_listing 1:python-results-3.12)"
	_download_sequence 1 503
	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "still answered HTTP 503 after 3 attempts over 90s"
}

@test "wait-for-artifacts: a listing 404 or a 404 mentioned in another error cannot trigger a retry" {
	_mock_gh
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	_list_sequence 404
	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "Artifact listing failed (poll 1, exit 1)"

	_list_sequence "$(_listing 1:python-results-3.12)"
	_download_sequence 1 "raw:gh: HTTP 404 in artifact name (HTTP 403)"
	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "Download of artifact python-results-3.12 (id 1) failed (exit 1)"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: download 404 retries share the wait budget and give up when it is spent" {
	_require_zip_tools
	_mock_gh
	_list_sequence \
		"$(_listing 1:python-results-3.11)" \
		"$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 404
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=10

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "Artifact python-results-3.14 (id 2) was uploaded but still not downloadable after 10 seconds (HTTP 404, 4 download attempts, #803)"
	# 2 s spent on the listing retry leaves 8 s: the download's own backoff
	# restarts at 2, then 4, then the 8 s step is clamped to the 2 s left.
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n2\n4\n2' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/2/zip")" == "4" ]]
}

@test "wait-for-artifacts: a non-404, non-transient download error fails immediately" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 "raw:gh: Gone (HTTP 410)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Download of artifact python-results-3.14 (id 2) failed (exit 1): gh: Gone (HTTP 410)"
	[[ ! -s "$SLEEP_CALLS" ]]
	[[ "$(_count_calls "$GH_CALLS" "artifacts/2/zip")" == "1" ]]
}

@test "wait-for-artifacts: a download that trips the timeout bound fails immediately" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	cat >"${mock_bin}/timeout" <<'EOF'
#!/usr/bin/env bash
while [[ "$1" == -* ]]; do
	case "$1" in
	-k | -s) shift 2 ;;
	*) shift ;;
	esac
done
shift
case "$*" in
*/zip*) exit 124 ;;
*) exec "$@" ;;
esac
EOF
	chmod +x "${mock_bin}/timeout"
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "Download of artifact python-results-3.11 (id 1) timed out after 30s (exit 124); not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a corrupt archive is an integrity failure, not retried" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "this is not a zip"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) downloaded but is not a valid zip; not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "1" ]]
	[[ ! -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
}

# =============================================================================
# Name-based check when the matrix is known
# =============================================================================

@test "wait-for-artifacts: a pattern that could be read in two ways is refused before any request" {
	_mock_gh
	local pattern
	for pattern in '{api,ui{1..2}}-results-*' 'ui{1..2}' '{ui}-*' '{a,b' 'a}' '!ui-*' '#ui' 'ui-@(a|b)' \
		'ui-!(a)-x' 'ui-[[:digit:]]' 'ui-[a' 'a,b' 'ui\*' 'ui-(a)' 'ui-\${a,b}'; do
		run_wait "" "$pattern"
		assert_failure 1
		assert_output --partial "The pattern '${pattern}' has more than"
		assert_output --partial "plain list, such as {api,ui1,ui2}-results-*"
	done
	[[ ! -s "$GH_CALLS" ]]
	# A name of ours is no pattern, whatever is in it.
	_list_sequence "$(_listing 1:ui-1..2)"
	LITERAL=true run_wait "" 'ui{1..2}'
	refute_output --partial "The pattern"
}

# Two pages of a list that an upload moved while they were read.
_pages() {
	local total="$1" first="$2" second="$3"
	printf '[%s,%s]' "$(_listing $first | jq -c --argjson n "${total%/*}" '.[0] | .total_count = $n')" \
		"$(_listing $second | jq -c --argjson n "${total#*/}" '.[0] | .total_count = $n')"
}

@test "wait-for-artifacts: a list that changes while it is read is read again" {
	_mock_gh
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"
	local moved
	# An id on both pages, two totals, and a page that is short.
	for moved in "$(_pages 2/3 '1:py-results-1 2:other' '2:other')" \
		"$(_pages 1/2 '1:py-results-1' '1:py-results-1')" \
		"$(_pages 3/3 '1:py-results-1' '2:other')"; do
		: >"$SLEEP_CALLS"
		_list_sequence "$moved" "$(_listing 1:py-results-1 3:py-results-1)"
		run_wait 1 'py-results-*'
		assert_success
		assert_output --partial "Poll 1: the list changed while it was read; retrying in 2s"
		[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == "[1,3]" ]]

		_list_sequence "$moved"
		run_wait 1 'py-results-*'
		assert_failure 1
		assert_output --partial "::error::The list of this run's artifacts kept changing"
		[[ ! -e "$RESULTS_LIST" ]]
	done
}

@test "wait-for-artifacts: a second upload that shows up during the download is found" {
	_require_zip_tools
	_mock_gh
	_list_sequence \
		"$(_listing '1:ui[1]-tests')" \
		"$(_listing '1:ui[1]-tests' '2:ui[1]-tests')"
	_download_sequence 1 "zip:$(_zip_for one)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	LITERAL=true run_wait 1 'ui[1]-tests'
	assert_success
	assert_output --partial "the list changed since the download, which starts again"
	assert_output --partial "so none is taken: ui[1]-tests"
	[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == "[1,2]" ]]
	[[ ! -e "${DOWNLOAD_DIR}/ui[1]-tests" ]]
	[[ "$(_count_calls "$GH_CALLS" "runs/${GITHUB_RUN_ID}/artifacts")" == "3" ]]
}

@test "wait-for-artifacts: a result that is replaced during the download is taken anew" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:py-results-1 5:py-results-2)" "$(_listing 7:py-results-1)"
	_download_sequence 1 "zip:$(_zip_for old)"
	_download_sequence 5 "zip:$(_zip_for gone)"
	_download_sequence 7 "zip:$(_zip_for new)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	run_wait "" 'py-results-*'
	assert_success
	[[ "$(jq -r .matrix.value "${DOWNLOAD_DIR}/py-results-1/results.json")" == new ]]
	[[ ! -e "${DOWNLOAD_DIR}/py-results-2" ]]
	[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == "[7]" ]]

	# Without time left nobody knows, and that is red.
	_list_sequence "$(_listing 1:py-results-1)" "$(_listing 7:py-results-1)"
	WAIT_BUDGET_SECONDS=0 run_wait "" 'py-results-*'
	assert_failure 1
	assert_output --partial "kept changing while they were downloaded"
	[[ ! -e "$RESULTS_LIST" ]]
}

@test "wait-for-artifacts: another call's artifact never stands in for a missing leg" {
	_require_zip_tools
	_mock_gh
	# Two artifacts fit the text, but 3.12 is not a leg of this matrix.
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.12)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version" WAIT_BUDGET_SECONDS=0
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "missing: python-results-3.14; found: python-results-3.11"
	# What did arrive is there: the other jobs keep their rows.
	[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.12" ]]
	[[ "$(jq -c 'map(.name)' "$RESULTS_LIST")" == '["python-results-3.11"]' ]]
}

@test "wait-for-artifacts: a name is compared literally, with or without a matrix" {
	_mock_gh
	_list_sequence "$(_listing 1:ui1-tests '2:ui[1]-tests' '3:ui[1]-{a,b}-x y-2' '4:ui[1]-{a,b}-z-2')"
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	LITERAL=true run_wait "" 'ui[1]-tests'
	assert_success
	[[ "$(jq -c . "$RESULTS_LIST")" == '[{"id":2,"name":"ui[1]-tests"}]' ]]

	export MATRIX_KEY="suite, browser, shard"
	export MATRIX_JSON='{"suite":["{a,b}"],"browser":["x y","z"],"shard":["2"]}'
	run_wait "" 'ui[1]-*-*-*'
	assert_success
	[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == '[3,4]' ]]
}

@test "wait-for-artifacts: a literal name with a star and no matrix is a mistake" {
	_mock_gh
	LITERAL=true run_wait "" 'web-*'
	assert_failure
	assert_output --partial "it has a '*' and no MATRIX_KEY"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: with the matrix known, the expected set passes regardless of listing order" {
	_mock_gh
	_list_sequence "$(_listing 2:python-results-3.14 1:python-results-3.11)"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 2/2 artifacts"
}

@test "wait-for-artifacts: fails when EXPECTED_COUNT and the matrix disagree" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 3 'python-results-*'
	assert_failure
	assert_output --partial "EXPECTED_COUNT is 3 but the matrix has 2 names"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: a MATRIX_KEY that names no include entry fails instead of silently losing the by-name check" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	export MATRIX_JSON='{"include":[{"node-version":"22"},{"node-version":"24"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "a job without python-version"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: without a job in the matrix nothing is taken" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	export MATRIX_KEY="python-version" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"
	local matrix
	for matrix in '{"include":[]}' ''; do
		MATRIX_JSON="$matrix" run_wait "" 'python-results-*'
		assert_success
		[[ "$(cat "$RESULTS_LIST")" == "[]" ]]
	done
}

@test "wait-for-artifacts: refuses an artifact name that is not a safe directory name" {
	_mock_gh
	printf '[{"total_count":2,"artifacts":[{"id":1,"name":"python-results-3.11","expired":false},{"id":2,"name":"python-results-../../etc","expired":false}]}]' \
		>"${MOCK_STATE}/list"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "is not a safe directory name; refusing to download"
	[[ "$(_count_calls "$GH_CALLS" "/zip")" == "0" ]]
}

@test "wait-for-artifacts: the reusable-workflow shape (matrix + download) succeeds end to end" {
	_require_zip_tools
	_mock_gh
	_list_sequence \
		"$(_listing 1:python-results-3.11)" \
		"$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	_download_sequence 2 404 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 2"
	assert_output --partial "Downloaded 2 artifact(s)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ -f "${DOWNLOAD_DIR}/python-results-3.14/results.json" ]]
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n2' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
}

# GitHub takes a second upload of a name, and its ids do not rise with time: which of the
# two is newer, or whose it is, cannot be told. So both are said and none is taken.
@test "wait-for-artifacts: of a name that is there twice none is taken, and both are listed" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 10:python-results-3.11 42:python-results-3.14 11:python-results-3.14)"
	_download_sequence 10 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "so none is taken: python-results-3.14"
	[[ "$(jq -c 'map([.id, .name])' "$RESULTS_LIST")" == '[[10,"python-results-3.11"],[11,"python-results-3.14"],[42,"python-results-3.14"]]' ]]
	[[ -d "${DOWNLOAD_DIR}/python-results-3.11" && ! -e "${DOWNLOAD_DIR}/python-results-3.14" ]]
	[[ "$(_count_calls "$GH_CALLS" "/zip")" == "1" ]]
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: after a re-run a result that was just replaced may still be listed" {
	_mock_gh
	_list_sequence \
		"$(_listing 10:python-results-3.11 11:python-results-3.11)" \
		"$(_listing 11:python-results-3.11)"
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json" GITHUB_RUN_ATTEMPT=2

	run_wait 1 'python-results-*'
	assert_success
	[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == "[11]" ]]

	_list_sequence "$(_listing 10:python-results-3.11 11:python-results-3.11)"
	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "There is more than one result with this name"
	[[ "$(jq -c 'map(.id)' "$RESULTS_LIST")" == "[10,11]" ]]
}

@test "wait-for-artifacts: one artifact that cannot be had does not cost the others, nor the exit code" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	_download_sequence 1 401
	_download_sequence 2 "zip:$(_zip_for python-results-3.14)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records" RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"

	run_wait 2 'python-results-*'
	assert_failure 1
	assert_output --partial "Download of artifact python-results-3.11 (id 1) failed"
	[[ -d "${DOWNLOAD_DIR}/python-results-3.14" && ! -e "${DOWNLOAD_DIR}/python-results-3.11" ]]
	[[ "$(jq length "$RESULTS_LIST")" == "2" ]]
}

@test "wait-for-artifacts: no list is left when the listing fails, also none of before" {
	_mock_gh
	_list_sequence 403
	export RESULTS_LIST="${BATS_TEST_TMPDIR}/list.json"
	echo '[]' >"$RESULTS_LIST"

	run_wait 1 'python-results-*'
	assert_failure
	[[ ! -e "$RESULTS_LIST" ]]
}

@test "wait-for-artifacts: a MATRIX_JSON that does not parse fails instead of weakening the check" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	export MATRIX_JSON='{"include":['
	export MATRIX_KEY="python-version"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::The names of the artifacts are not known:"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: a matrix include entry that is not an object fails instead of passing a partial name list" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	# jq would emit "python-results-3.11" and then fail on the number; a partial
	# list of one name must not satisfy EXPECTED_COUNT=1.
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},0]}'
	export MATRIX_KEY="python-version"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::The names of the artifacts are not known:"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: a malformed MATRIX_JSON with EXPECTED_COUNT=1 does not pass via the diagnostic line" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export MATRIX_JSON='not json'
	export MATRIX_KEY="python-version"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::The names of the artifacts are not known:"
}

@test "wait-for-artifacts: the final sleep is clamped to the remaining budget" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export BACKOFF_SCHEDULE="3"
	export WAIT_BUDGET_SECONDS=5

	run_wait 2 'python-results-*'
	assert_failure
	# 3 s, then 2 s of budget left: sleep exactly that, then fail at 5 s —
	# not at 3 s with budget unused.
	[[ "$(cat "$SLEEP_CALLS")" == $'3\n2' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
	assert_output --partial "after 3 polls over 5s"
}

# =============================================================================
# Digest verification
# =============================================================================

_sha256_of() {
	if command -v sha256sum >/dev/null 2>&1; then
		sha256sum "$1" | cut -d' ' -f1
	else
		shasum -a 256 "$1" | cut -d' ' -f1
	fi
}

@test "wait-for-artifacts: a download matching the listed digest is accepted and reported as verified" {
	_require_zip_tools
	_mock_gh
	local zip
	zip="$(_zip_for python-results-3.11)"
	_list_sequence "$(_listing "1:python-results-3.11:$(_sha256_of "$zip")")"
	_download_sequence 1 "zip:${zip}"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "Downloaded python-results-3.11 (id 1) to ${DOWNLOAD_DIR}/python-results-3.11 (digest verified)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
}

@test "wait-for-artifacts: a download whose digest differs from the listing is an integrity failure, not retried" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing "1:python-results-3.11:$(printf 'a%.0s' {1..64})")"
	_download_sequence 1 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) digest mismatch: listing says sha256:aaaa"
	assert_output --partial "not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "1" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
}

@test "wait-for-artifacts: scratch files are removed on every exit path" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "this is not a zip"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export TMPDIR="${BATS_TEST_TMPDIR}/scratch"
	mkdir -p "$TMPDIR"

	run_wait 1 'python-results-*'
	assert_failure
	[[ -z "$(ls -A "$TMPDIR")" ]] || fail "scratch left behind: $(ls -A "$TMPDIR")"
}

@test "wait-for-artifacts: an archive whose entries escape the destination is refused" {
	_require_zip_tools
	command -v python3 >/dev/null 2>&1 || skip "python3 not available"
	_mock_gh
	# `zip` normalises away `..`, so craft the archive with Python's zipfile.
	local evil="${BATS_TEST_TMPDIR}/evil.zip"
	python3 -I -c 'import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w") as z:
    z.writestr("../escape.json", "{}")
    z.writestr("results.json", "{}")' "$evil"
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "zip:${evil}"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) contains entries that escape the destination directory; not retrying"
	# `../escape.json` relative to DOWNLOAD_DIR/python-results-3.11 lands in
	# DOWNLOAD_DIR itself; nothing may have been extracted at all.
	[[ ! -e "${DOWNLOAD_DIR}/escape.json" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a multi-wildcard PATTERN with the matrix set is rejected, not checked by count" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"
	export MATRIX_JSON='{"include":[{"python-version":"3.11"},{"python-version":"3.14"}]}'
	export MATRIX_KEY="python-version"

	run_wait 2 '*-results-*'
	assert_failure
	assert_output --partial "one * for each key"
	[[ ! -s "$GH_CALLS" ]]
}

@test "wait-for-artifacts: a listing killed after --kill-after (exit 137) is reported as a timeout" {
	_mock_gh
	_mock_timeout_trips 137
	_list_sequence "$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing timed out after 30s (poll 1, exit 137); not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a download killed after --kill-after (exit 137) is reported as a timeout" {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	cat >"${mock_bin}/timeout" <<'EOF'
#!/usr/bin/env bash
while [[ "$1" == -* ]]; do
	case "$1" in
	-k | -s) shift 2 ;;
	*) shift ;;
	esac
done
shift
case "$*" in
*/zip*) exit 137 ;;
*) exec "$@" ;;
esac
EOF
	chmod +x "${mock_bin}/timeout"
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "Download of artifact python-results-3.11 (id 1) timed out after 30s (exit 137); not retrying"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: an archive containing a symlink entry is refused" {
	_require_zip_tools
	_mock_gh
	local dir="${BATS_TEST_TMPDIR}/symlinked" zip="${BATS_TEST_TMPDIR}/symlinked.zip"
	mkdir -p "$dir"
	ln -s /etc/passwd "${dir}/link"
	printf '{}' >"${dir}/results.json"
	(cd "$dir" && zip -qy "$zip" link results.json)
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 "zip:${zip}"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) contains symlink entries; not retrying"
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
	[[ ! -s "$SLEEP_CALLS" ]]
}

# =============================================================================
# Transient server errors (#1606)
# =============================================================================

# A `timeout` stand-in that trips (exit 124) on the Nth download call only and
# runs every other call.
_mock_timeout_trips_on_download() {
	local nth="$1" mock_bin="${BATS_TEST_TMPDIR}/bin"
	cat >"${mock_bin}/timeout" <<EOF
#!/usr/bin/env bash
while [[ "\$1" == -* ]]; do
	case "\$1" in
	-k | -s) shift 2 ;;
	*) shift ;;
	esac
done
shift
case "\$*" in
*/zip*)
	echo x >> '${BATS_TEST_TMPDIR}/zip_calls'
	if [[ "\$(wc -l <'${BATS_TEST_TMPDIR}/zip_calls' | tr -d ' ')" == "${nth}" ]]; then
		exit 124
	fi
	;;
esac
exec "\$@"
EOF
	chmod +x "${mock_bin}/timeout"
}

@test "wait-for-artifacts: a download that answers 503 and then succeeds is retried with a log line" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 14273884094:python-results-3.12)"
	_download_sequence 14273884094 503 "zip:$(_zip_for python-results-3.12)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "Artifact python-results-3.12 (id 14273884094) download answered HTTP 503 (transient server error); retrying in 2s"
	assert_output --partial "Downloaded 1 artifact(s) to ${DOWNLOAD_DIR} in 2 request(s)"
	[[ -f "${DOWNLOAD_DIR}/python-results-3.12/results.json" ]]
	run cat "$SLEEP_CALLS"
	assert_output "2"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/14273884094/zip")" == "2" ]]
}

@test "wait-for-artifacts: a download answering 500, 502 or 504 is retried too" {
	_require_zip_tools
	_mock_gh
	local code zip
	zip="$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	for code in 500 502 504; do
		: >"$SLEEP_CALLS"
		: >"$GH_CALLS"
		rm -rf "$DOWNLOAD_DIR"
		_list_sequence "$(_listing 1:python-results-3.11)"
		_download_sequence 1 "$code" "zip:${zip}"

		run_wait 1 'python-results-*'
		assert_success
		assert_output --partial "Artifact python-results-3.11 (id 1) download answered HTTP ${code} (transient server error); retrying in 2s"
		[[ -f "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
		[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "2" ]] || fail "HTTP ${code}: not retried once"
	done
}

@test "wait-for-artifacts: a download that keeps answering 503 fails when the budget ends, naming the answers" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 503
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=10

	run_wait 1 'python-results-*'
	assert_failure
	local expected="Download of artifact python-results-3.11 (id 1) still answered HTTP 503 after 4 attempts over 10s (answers seen: HTTP 503 x4); a transient GitHub server error outlasted the wait budget (#1606)"
	assert_output --partial "::error::${expected}"
	# 2, 4, then the 8 s step clamped to the 4 s left.
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n4\n4' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "4" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.11" ]]
}

@test "wait-for-artifacts: a 401 or 403 on download fails at once without a retry" {
	_mock_gh
	local code
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	for code in 401 403; do
		: >"$SLEEP_CALLS"
		: >"$GH_CALLS"
		_list_sequence "$(_listing 1:python-results-3.11)"
		_download_sequence 1 "$code"

		run_wait 1 'python-results-*'
		assert_failure
		assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) failed (exit 1): gh: "
		assert_output --partial "(HTTP ${code})"
		refute_output --partial "retrying"
		refute_output --partial "transient"
		[[ ! -s "$SLEEP_CALLS" ]]
		[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "1" ]]
	done
}

@test "wait-for-artifacts: a download that times out after a 503 retry still fails at once" {
	_mock_gh
	_mock_timeout_trips_on_download 2
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 503
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "download answered HTTP 503 (transient server error); retrying in 2s"
	assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) timed out after 30s (exit 124); not retrying"
	run cat "$SLEEP_CALLS"
	assert_output "2"
}

@test "wait-for-artifacts: a digest mismatch after a retried download is still fatal and not retried" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing "1:python-results-3.11:$(printf 'a%.0s' {1..64})")"
	_download_sequence 1 503 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) digest mismatch: listing says sha256:aaaa"
	assert_output --partial "not retrying"
	run cat "$SLEEP_CALLS"
	assert_output "2"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "2" ]]
	[[ ! -e "${DOWNLOAD_DIR}/python-results-3.11/results.json" ]]
}

@test "wait-for-artifacts: a body cut off by a 503 is discarded, not appended to on the retry" {
	_require_zip_tools
	_mock_gh
	local zip
	zip="$(_zip_for python-results-3.11)"
	_list_sequence "$(_listing "1:python-results-3.11:$(_sha256_of "$zip")")"
	_download_sequence 1 partial:503 "zip:${zip}"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "download answered HTTP 503 (transient server error)"
	# The digest covers the whole file: any leftover byte would fail it.
	assert_output --partial "Downloaded python-results-3.11 (id 1) to ${DOWNLOAD_DIR}/python-results-3.11 (digest verified)"
}

@test "wait-for-artifacts: a 404, then a 503, then success fit one budget and one backoff" {
	_require_zip_tools
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 404 503 "zip:$(_zip_for python-results-3.11)"
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"

	run_wait 1 'python-results-*'
	assert_success
	assert_output --partial "Artifact python-results-3.11 (id 1) is listed but not yet downloadable (HTTP 404); retrying in 2s"
	assert_output --partial "Artifact python-results-3.11 (id 1) download answered HTTP 503 (transient server error); retrying in 4s"
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n4' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
	[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "3" ]]
}

@test "wait-for-artifacts: a 404 and 503 mix that outlasts the budget lists every answer seen" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 404 503 404 503
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=10

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) still answered HTTP 503 after 4 attempts over 10s (answers seen: HTTP 404 x2, HTTP 503 x2)"
}

@test "wait-for-artifacts: a download that ends on 404 keeps the 404 give-up and names the answers" {
	_mock_gh
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 503 404
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	export WAIT_BUDGET_SECONDS=10

	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact python-results-3.11 (id 1) was uploaded but still not downloadable after 10 seconds (HTTP 404, 4 download attempts, #803). Answers seen: HTTP 503 x1, HTTP 404 x3"
	refute_output --partial "transient GitHub server error outlasted"
}

@test "wait-for-artifacts: 503 elsewhere in the error text is not a transient answer" {
	_mock_gh
	local stderr
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	for stderr in \
		"gh: Gone (HTTP 410)" \
		"gh: artifact python-results-HTTP 503 expired (HTTP 410)" \
		"gh: HTTP 5030" \
		"gh: HTTP 503: see https://api.github.com/repos/o/r/actions/artifacts/503/zip" \
		"error connecting to api.github.com: HTTP 503"; do
		: >"$SLEEP_CALLS"
		: >"$GH_CALLS"
		_list_sequence "$(_listing 5035035:python-results-3.503)"
		_download_sequence 5035035 "raw:${stderr}"

		run_wait 1 'python-results-*'
		assert_failure
		assert_output --partial "::error::Download of artifact python-results-3.503 (id 5035035) failed (exit 1): ${stderr%%https:*}"
		refute_output --partial "/repos/o/r/actions/"
		refute_output --partial "retrying"
		[[ ! -s "$SLEEP_CALLS" ]] || fail "retried on: ${stderr}"
		[[ "$(_count_calls "$GH_CALLS" "artifacts/5035035/zip")" == "1" ]]
	done
}

@test "wait-for-artifacts: a listing that answers a transient server error is retried within the budget" {
	_mock_gh
	_list_sequence 503 "$(_listing 1:python-results-3.11 2:python-results-3.14)"

	run_wait 2 'python-results-*'
	assert_success
	assert_output --partial "Poll 1: artifact listing answered HTTP 503 (transient server error); retrying in 2s"
	assert_output --partial "Found 2/2 artifacts matching 'python-results-*' on poll 2"
	run cat "$SLEEP_CALLS"
	assert_output "2"
}

@test "wait-for-artifacts: a listing that keeps answering 502 fails when the budget ends" {
	_mock_gh
	_list_sequence 502
	export WAIT_BUDGET_SECONDS=10

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing still answered HTTP 502 after 4 polls over 10s (answers seen: HTTP 502 x4); a transient GitHub server error outlasted the wait budget (#1606)"
	[[ "$(cat "$SLEEP_CALLS")" == $'2\n4\n4' ]] || fail "unexpected backoff: $(cat "$SLEEP_CALLS")"
}

@test "wait-for-artifacts: a listing 401 still fails at once" {
	_mock_gh
	_list_sequence 401

	run_wait 2 'python-results-*'
	assert_failure
	assert_output --partial "::error::Artifact listing failed (poll 1, exit 1): gh: Bad credentials (HTTP 401)"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a 401 or 403 next to a 503 on download fails at once, in either order" {
	_mock_gh
	local stderr
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	for stderr in \
		'gh: Resource not accessible by integration (HTTP 403)\ngh: HTTP 503' \
		'gh: HTTP 503\ngh: Resource not accessible by integration (HTTP 403)' \
		'gh: Bad credentials (HTTP 401)\ngh: HTTP 503' \
		'gh: HTTP 503\ngh: unexpected end of stream'; do
		: >"$SLEEP_CALLS"
		: >"$GH_CALLS"
		_list_sequence "$(_listing 1:python-results-3.11)"
		_download_sequence 1 "raw:${stderr}"

		run_wait 1 'python-results-*'
		assert_failure
		assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) failed (exit 1): gh: "
		refute_output --partial "retrying"
		refute_output --partial "transient GitHub server error"
		[[ ! -s "$SLEEP_CALLS" ]] || fail "retried: ${stderr}"
		[[ "$(_count_calls "$GH_CALLS" "artifacts/1/zip")" == "1" ]]
	done
}

@test "wait-for-artifacts: a 401 next to a 503 on the listing fails at once" {
	_mock_gh
	_list_sequence 'raw:gh: Bad credentials (HTTP 401)\ngh: HTTP 503'

	run_wait 1 'python-results-*'
	assert_failure
	refute_output --partial "retrying"
	refute_output --partial "transient GitHub server error"
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a 403 or a 503 next to a 404 on download fails at once" {
	_mock_gh
	local stderr
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/python-results"
	for stderr in \
		'gh: Resource not accessible by integration (HTTP 403)\ngh: Not Found (HTTP 404)' \
		'gh: Not Found (HTTP 404)\ngh: Resource not accessible by integration (HTTP 403)' \
		'gh: Not Found (HTTP 404)\ngh: HTTP 503'; do
		: >"$SLEEP_CALLS"
		: >"$GH_CALLS"
		_list_sequence "$(_listing 1:python-results-3.11)"
		_download_sequence 1 "raw:${stderr}"

		run_wait 1 'python-results-*'
		assert_failure
		assert_output --partial "::error::Download of artifact python-results-3.11 (id 1) failed (exit 1): gh: "
		refute_output --partial "retrying"
		[[ ! -s "$SLEEP_CALLS" ]] || fail "retried: ${stderr}"
	done
}

@test "wait-for-artifacts: a connection that breaks is retried, one that is refused is not" {
	_require_zip_tools
	_mock_gh
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/records"
	local why
	for why in 'read: connection reset by peer' 'unexpected EOF' 'net/http: TLS handshake timeout' 'i/o timeout'; do
		: >"$SLEEP_CALLS"
		_list_sequence "raw:Get https://example.invalid/list: ${why}" "$(_listing 1:python-results-3.11)"
		_download_sequence 1 "raw:Get https://example.invalid/zip: ${why}" "zip:$(_zip_for python-results-3.11)"
		run_wait 1 'python-results-*'
		assert_success
		assert_output --partial "answered HTTP 000"
		run cat "$SLEEP_CALLS"
		assert_output $'2\n2'
	done

	: >"$SLEEP_CALLS"
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 'raw:dial tcp: connect: connection refused'
	run_wait 1 'python-results-*'
	assert_failure 1
	_download_sequence 1 'raw:gh: Not Found (HTTP 404)\nread: connection reset by peer'
	run_wait 1 'python-results-*'
	assert_failure 1
	[[ ! -s "$SLEEP_CALLS" ]]
}

@test "wait-for-artifacts: a signed redirect never reaches a download annotation" {
	_mock_gh
	export DOWNLOAD_DIR="${BATS_TEST_TMPDIR}/results"
	_list_sequence "$(_listing 1:python-results-3.11)"
	_download_sequence 1 'raw:Get "https://example.invalid/blob?sig=private": connection refused'
	run_wait 1 'python-results-*'
	assert_failure
	assert_output --partial 'failed (exit 1'
	assert_output --partial 'https://example.invalid/…'
	assert_output --partial 'connection refused'
	refute_output --partial 'sig=private'
}
