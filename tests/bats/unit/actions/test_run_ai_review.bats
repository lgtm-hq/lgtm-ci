#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/run-ai-review.sh (preflight + exit contract)

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/run-ai-review.sh"

setup() {
	setup_temp_dir
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github-output"
	touch "$GITHUB_OUTPUT"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Write a fake lintro binary that prints $1 to stdout, $2 to stderr, exits $3.
write_fake_lintro() {
	local out="$1" err="$2" code="$3"
	local bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		printf 'cat <<'\''LINTRO_OUT'\''\n%s\nLINTRO_OUT\n' "$out"
		printf 'cat <<'\''LINTRO_ERR'\''>&2\n%s\nLINTRO_ERR\n' "$err"
		echo "exit ${code}"
	} >"$bin"
	chmod +x "$bin"
	echo "$bin"
}

success_json() {
	cat <<'JSON'
{"metadata":{"model":"grok-4.6","provider":"cursor","verdict":"approve"},"summary":"ok","findings":[],"verdict":"approve"}
JSON
}

error_json() {
	cat <<'JSON'
{"error":{"kind":"auth_failed","provider":"anthropic","status":401,"retryable":false,"provider_unavailable":true,"message":"invalid key"}}
JSON
}

run_review() {
	env STEP=run \
		GITHUB_REPOSITORY="x/y" PR_NUMBER=1 \
		"$@" bash "$SCRIPT"
}

# --- preflight ---------------------------------------------------------------

@test "preflight: same-repo PR runs" {
	STEP=preflight EVENT_NAME=pull_request HEAD_REPO="x/y" BASE_REPO="x/y" \
		PR_NUMBER=1 run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "should-run=true"
	assert_output --partial "skip-reason="
}

@test "preflight: fork PR skips with fork reason" {
	STEP=preflight EVENT_NAME=pull_request HEAD_REPO="fork/y" BASE_REPO="x/y" \
		PR_NUMBER=1 run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "should-run=false"
	assert_output --partial "skip-reason=fork"
}

@test "preflight: non-PR event skips with not-a-pr reason" {
	STEP=preflight EVENT_NAME=push PR_NUMBER=1 run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "skip-reason=not-a-pr"
}

@test "preflight: missing PR number skips with not-a-pr reason" {
	STEP=preflight EVENT_NAME=pull_request HEAD_REPO="x/y" BASE_REPO="x/y" \
		PR_NUMBER="" run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "should-run=false"
	assert_output --partial "skip-reason=not-a-pr"
}

# --- run: exit-code contract -------------------------------------------------

@test "run: exit 0 is reviewed and succeeds even when blocking" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=true
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=reviewed"
	assert_output --partial "exit-code=0"
}

@test "run: exit 1 findings succeed when non-blocking" {
	local bin
	bin="$(write_fake_lintro '{"verdict":"changes_requested"}' "" 1)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=findings"
}

@test "run: exit 1 changes-requested fails when blocking" {
	local bin
	bin="$(write_fake_lintro '{"verdict":"changes_requested"}' "" 1)"
	run run_review LINTRO_BIN="$bin" BLOCKING=true
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=findings"
	assert_output --partial "verdict=changes_requested"
}

@test "run: exit 1 with empty verdict fails when blocking" {
	local bin
	bin="$(write_fake_lintro '{}' "" 1)"
	run run_review LINTRO_BIN="$bin" BLOCKING=true
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=findings"
	assert_output --partial "verdict="
}

@test "run: exit 1 approve verdict succeeds even when blocking" {
	local bin
	bin="$(write_fake_lintro '{"verdict":"approve"}' "" 1)"
	run run_review LINTRO_BIN="$bin" BLOCKING=true
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=findings"
	assert_output --partial "verdict=approve"
}

@test "run: review argv targets the PR repo" {
	local bin="${BATS_TEST_TMPDIR}/lintro"
	local argv_file="${BATS_TEST_TMPDIR}/argv"
	{
		echo '#!/usr/bin/env bash'
		printf 'printf "%%s\\n" "$@" >"%s"\n' "$argv_file"
		printf 'cat <<'\''LINTRO_OUT'\''\n%s\nLINTRO_OUT\n' "$(success_json)"
		echo "exit 0"
	} >"$bin"
	chmod +x "$bin"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_success
	# Bind each option to its value — presence alone would pass with --repo
	# pointing at another repository. (Flag tokens start with --, which the
	# assert_line fallback rejects as an option, hence grep.)
	run bash -c "grep -Fx -A1 -- '--repo' '$argv_file' | tail -1"
	assert_output "x/y"
	run bash -c "grep -Fx -A1 -- '--pr' '$argv_file' | tail -1"
	assert_output "1"
}

@test "run: authentication failure is red even when non-blocking" {
	local bin
	bin="$(write_fake_lintro "$(error_json)" "" 2)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	assert_output --partial "Renew the selected session or review key"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=no-review"
	assert_output --partial "error-kind=auth_failed"
}

@test "run: other no-review outcomes preserve the non-blocking policy" {
	local bin
	bin="$(write_fake_lintro '{"error":{"kind":"rate_limited"}}' "" 2)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_success
}

@test "run: exit 2 fails when blocking" {
	local bin
	bin="$(write_fake_lintro "$(error_json)" "" 2)"
	run run_review LINTRO_BIN="$bin" BLOCKING=true
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=no-review"
}

@test "run: unexpected exit code fails even when non-blocking" {
	local bin
	bin="$(write_fake_lintro "" "boom" 3)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=broken"
}

@test "run: incomplete coverage reddens the check even when non-blocking" {
	local bin
	bin="$(write_fake_lintro '{"readiness_verdict":"incomplete","coverage":{"complete":false,"covered_at_head":2,"eligible":5},"verdict":"nits"}' "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=incomplete"
	assert_output --partial "verdict=incomplete"
}

@test "run: coverage.complete false alone reddens incomplete without readiness_verdict" {
	# jq // treats JSON false as missing; the gate must still fire on complete:false.
	local bin
	bin="$(write_fake_lintro '{"coverage":{"complete":false,"covered_at_head":2,"eligible":5},"verdict":"nits"}' "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=incomplete"
	assert_output --partial "verdict=incomplete"
}

@test "run: complete coverage does not trip the incomplete gate" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=reviewed"
}

# --- run: timeout + size gate conclusion matrix (#1098) ----------------------

# Fake lintro that never finishes. REVIEW_TIMEOUT_SECONDS=1 makes GNU
# timeout signal it, which is exactly the job-cap shape on #1094/#1097.
# $1 = "ignore-term" makes it survive SIGTERM so --kill-after escalates.
write_hanging_lintro() {
	local bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		if [[ "${1:-}" == "ignore-term" ]]; then
			echo "trap '' TERM"
		fi
		# A partial stderr line (no newline) at the moment the bound fires —
		# the wrapper's diagnostic must still be recognised (#1099 review).
		echo 'printf "partial line" >&2'
		echo 'sleep 30'
		echo 'exit 0'
	} >"$bin"
	chmod +x "$bin"
	echo "$bin"
}

# Mock gh: records every call with its GH_TOKEN; answers the pulls/N size
# lookup with $1; the comment list is the JSON array in $2 (default: no
# comments). $3 = "patch-fails" makes PATCH exit 1 (403 shape), "no-account"
# the question for the account. A write keeps its text in the file "posted".
_mock_gh_comment() {
	local diff_lines="$1" comments_json="${2:-[]}" patch_mode="${3:-}"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	printf '%s' "$comments_json" >"${BATS_TEST_TMPDIR}/comments.json"
	cat >"${mock_bin}/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$@" >>"${BATS_TEST_TMPDIR}/gh-calls"
echo "token=\${GH_TOKEN:-}" >>"${BATS_TEST_TMPDIR}/gh-calls"
echo "--" >>"${BATS_TEST_TMPDIR}/gh-calls"
if [[ " \$* " == *" -X PATCH "* && "${patch_mode}" == "patch-fails" ]]; then
	exit 1
fi
if [[ " \$* " == *" -X "* ]]; then
	for word; do [[ "\$word" != body=* ]] || printf '%s\n' "\${word#body=}" >"${BATS_TEST_TMPDIR}/posted"; done
	echo '{"id": 4242, "html_url": "https://github.com/comment"}'
	exit 0
fi
if [[ "\$2" == graphql ]]; then
	[[ "${patch_mode}" == "no-account" ]] && exit 1
	echo '{"data": {"viewer": {"login": "lintro-review[bot]", "databaseId": 99}}}'
	exit 0
fi
if [[ " \$* " == *"/issues/"*"/comments?per_page="* ]]; then
	[[ " \$* " == *" --paginate "* ]] || { echo "comment lookup must paginate" >&2; exit 1; }
	cat "${BATS_TEST_TMPDIR}/comments.json"
	exit 0
fi
echo "${diff_lines}"
EOF
	chmod +x "${mock_bin}/gh"
	save_path
	export PATH="${mock_bin}:$PATH"
}

BOT_MARKER_COMMENT='[{"id":4242,"user":{"id":99,"type":"Bot","login":"lintro-review[bot]"},"body":"<!-- lintro-ai-review-incomplete -->\n:warning: old"}]'
USER_MARKER_COMMENT='[{"id":7,"user":{"id":8,"type":"User","login":"someone"},"body":"<!-- lintro-ai-review-incomplete -->\nspoof"}]'

@test "run: timed-out review is neutral (exit 0) when non-blocking" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro)"
	_mock_gh_comment 1900
	export GITHUB_STEP_SUMMARY="${BATS_TEST_TMPDIR}/summary"
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=1 \
		GH_TOKEN=workflow-token GITHUB_TOKEN=app-token
	assert_success
	assert_output --partial "::warning::AI review did not complete"
	assert_output --partial "(diff: 1900 lines)"
	assert_output --partial "This check is neutral"
	refute_output --partial "::error::"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=timed-out"
	assert_output --partial "exit-code=124"
	run cat "$GITHUB_STEP_SUMMARY"
	assert_output --partial "did not complete"
	# Size lookup uses the workflow token; the comment goes out as the bot
	# (App token). Each gh call is recorded as args, token line, "--".
	run awk -v RS='--\n' '/pulls\/1/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "token=workflow-token"
	refute_output --partial "token=app-token"
	run awk -v RS='--\n' '/-X/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "POST"
	assert_output --partial "repos/x/y/issues/1/comments"
	assert_output --partial "token=app-token"
	assert_equal "$(head -1 "${BATS_TEST_TMPDIR}/posted")" "<!-- lgtm-ci:ai-review -->"
}

@test "run: timed-out review updates its existing PR comment instead of adding one" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro)"
	_mock_gh_comment 1900 "$BOT_MARKER_COMMENT"
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=1 GITHUB_TOKEN=app-token
	assert_success
	run awk -v RS='--\n' '/-X/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "PATCH"
	assert_output --partial "repos/x/y/issues/comments/4242"
	refute_output --partial "POST"
	# A notice from before #2241 is taken over and kept as the earlier run.
	run cat "${BATS_TEST_TMPDIR}/posted"
	assert_line --index 0 "<!-- lgtm-ci:ai-review -->"
	assert_output --partial "AI review did not complete: the review step hit its 1s bound"
	assert_output --partial "Previous runs (1)"
	assert_line ":warning: old"
	refute_output --partial "lintro-ai-review-incomplete"
}

@test "run: a complete review settles the notice that is there, and makes none (#2241)" {
	local bin code
	for code in 0 1; do
		_mock_gh_comment 10 "$BOT_MARKER_COMMENT"
		bin="$(write_fake_lintro "$(success_json)" "" "$code")"
		run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token
		assert_success
		run cat "${BATS_TEST_TMPDIR}/posted"
		assert_line --index 0 "<!-- lgtm-ci:ai-review -->"
		assert_line "AI review completed. What it found is in the review itself."
		assert_line ":warning: old"
		refute_output --regexp "[Aa]pprove"
		rm "${BATS_TEST_TMPDIR}/posted"

		_mock_gh_comment 10
		run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token
		assert_success
		[[ ! -e "${BATS_TEST_TMPDIR}/posted" ]]
	done
}

@test "run: without a known account nothing is posted, and it is said once (#2241)" {
	local bin
	_mock_gh_comment 10 "$BOT_MARKER_COMMENT" no-account
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token
	assert_success
	[[ ! -e "${BATS_TEST_TMPDIR}/posted" ]]
	assert_equal "$(grep -c '^::warning::could not post the comment about the AI review on PR #1' <<<"$output")" 1

	_mock_gh_comment 5000 "$BOT_MARKER_COMMENT" no-account
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token MAX_DIFF_LINES=2000
	assert_success
	assert_output --partial "AI review did not complete"
	[[ ! -e "${BATS_TEST_TMPDIR}/posted" ]]
	assert_equal "$(grep -c '^::warning::could not post the comment about the AI review on PR #1' <<<"$output")" 1
}

@test "run: review_comment strips AI provider credentials from post-pr-comment on upsert and update (#2241)" {
	_mock_gh_comment 5000 "$BOT_MARKER_COMMENT"
	# Record provider env vars seen by gh during comment posting.
	local gh_bin="${BATS_TEST_TMPDIR}/bin/gh"
	sed -i.bak '2a\
echo "leaked=${ANTHROPIC_API_KEY:-}|${OPENAI_API_KEY:-}|${GOOGLE_API_KEY:-}|${CODEX_HOME:-}" >>"'"${BATS_TEST_TMPDIR}"'/leaked-env"
' "$gh_bin"
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"

	# Upsert path (size skip)
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token MAX_DIFF_LINES=2000 \
		ANTHROPIC_API_KEY=sk-ant-secret OPENAI_API_KEY=sk-openai-secret GOOGLE_API_KEY=goog-secret CODEX_HOME=/tmp/codex-secret
	assert_success
	[[ -e "${BATS_TEST_TMPDIR}/posted" ]]
	run grep -F "secret" "${BATS_TEST_TMPDIR}/leaked-env"
	assert_failure

	# Update path (clean review settling an older notice)
	rm -f "${BATS_TEST_TMPDIR}/posted" "${BATS_TEST_TMPDIR}/leaked-env"
	_mock_gh_comment 10 "$BOT_MARKER_COMMENT"
	sed -i.bak '2a\
echo "leaked=${ANTHROPIC_API_KEY:-}|${OPENAI_API_KEY:-}|${GOOGLE_API_KEY:-}|${CODEX_HOME:-}" >>"'"${BATS_TEST_TMPDIR}"'/leaked-env"
' "$gh_bin"
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token \
		ANTHROPIC_API_KEY=sk-ant-secret OPENAI_API_KEY=sk-openai-secret GOOGLE_API_KEY=goog-secret CODEX_HOME=/tmp/codex-secret
	assert_success
	[[ -e "${BATS_TEST_TMPDIR}/posted" ]]
	run grep -F "secret" "${BATS_TEST_TMPDIR}/leaked-env"
	assert_failure
}

@test "bounded: without timeout on the runner a command just runs, and its status stays (#2241)" {
	local code want got rc
	code="$(sed -n '/^bounded() {$/,/^}$/p' "$SCRIPT")"
	[[ -n "$code" ]]
	for want in 0 3; do
		# Standard output alone, and no BASH_ENV: with coverage a child shell can print
		# its trace.
		rc=0
		got="$(env -u BASH_ENV PATH=/nowhere "$BASH" -c "$code"$'\n'"bounded 5 \"\$BASH\" -c 'echo ran; exit $want'" 2>/dev/null)" || rc=$?
		assert_equal "$rc $got" "$want ran"
	done
}

@test "run: a review that is not complete leaves the notice as it is (#2241)" {
	_mock_gh_comment 10 "$BOT_MARKER_COMMENT"
	local bin json
	json="$(success_json | jq '.coverage = {complete: false, covered_at_head: 1, eligible: 2}')"
	bin="$(write_fake_lintro "$json" "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token
	assert_failure
	bin="$(write_fake_lintro "" "boom" 2)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token
	[[ ! -e "${BATS_TEST_TMPDIR}/posted" ]]
}

@test "run: a marker comment from a non-bot user is ignored and a fresh one is posted" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro)"
	_mock_gh_comment 1900 "$USER_MARKER_COMMENT"
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=1 GITHUB_TOKEN=app-token
	assert_success
	run awk -v RS='--\n' '/-X/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "POST"
	refute_output --partial "PATCH"
	refute_output --partial "issues/comments/7"
}

@test "run: a failed edit is a warning and adds no second comment" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro)"
	_mock_gh_comment 1900 "$BOT_MARKER_COMMENT" patch-fails
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=1 GITHUB_TOKEN=app-token
	assert_success
	assert_output --partial "::warning::could not post the comment about the AI review on PR #1"
	run awk -v RS='--\n' '/-X/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "PATCH"
	refute_output --partial "POST"
}

@test "run: a review that ignores SIGTERM is killed and still timed-out, not broken" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro ignore-term)"
	_mock_gh_comment 1900
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=1 REVIEW_KILL_AFTER_SECONDS=1
	assert_success
	refute_output --partial "::error::"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=timed-out"
	assert_output --partial "exit-code=137"
}

@test "run: timed-out review fails when blocking and says so in the notice" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	bin="$(write_hanging_lintro)"
	_mock_gh_comment 1900
	run run_review LINTRO_BIN="$bin" BLOCKING=true REVIEW_TIMEOUT_SECONDS=1
	assert_failure
	assert_output --partial "blocking: true"
	refute_output --partial "This check is neutral"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=timed-out"
}

@test "run: lintro's own 124 or 137 under the wrapper is broken when the bound did not fire" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin
	for code in 124 137; do
		: >"$GITHUB_OUTPUT"
		bin="$(write_fake_lintro "" "boom" "$code")"
		run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=60
		assert_failure
		run cat "$GITHUB_OUTPUT"
		assert_output --partial "outcome=broken"
	done
	# Delayed self-exit: lintro runs a while, then exits 124 on its own
	# (an elapsed-seconds heuristic misread this); the wrapper's own
	# "sending signal" diagnostic is the only evidence that counts. The
	# bound is generous so runner load cannot make it fire first.
	: >"$GITHUB_OUTPUT"
	bin="${BATS_TEST_TMPDIR}/lintro"
	printf '#!/usr/bin/env bash\nsleep 2.3\nexit 124\n' >"$bin"
	chmod +x "$bin"
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=30
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=broken"
	# lintro printing the wrapper's diagnostic itself is not evidence: the
	# wrapper's stderr is a separate stream.
	: >"$GITHUB_OUTPUT"
	printf '#!/usr/bin/env bash\necho "timeout: sending signal TERM to command lintro" >&2\nexit 124\n' >"$bin"
	chmod +x "$bin"
	run run_review LINTRO_BIN="$bin" BLOCKING=false REVIEW_TIMEOUT_SECONDS=60
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=broken"
}

@test "run: review bound is the cap remainder from preflight minus the margin" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin now
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	now="$(date +%s)"
	# 30-minute cap, preflight anchored 600s ago → 1800-600-240 = 960s.
	run run_review LINTRO_BIN="$bin" JOB_TIMEOUT_MINUTES=30 JOB_STARTED_AT=$((now - 600)) BLOCKING=false
	assert_success
	assert_output --regexp "review-timeout=9(59|60)s"
	# No anchor: measured from now.
	run run_review LINTRO_BIN="$bin" JOB_TIMEOUT_MINUTES=30 BLOCKING=false
	assert_success
	assert_output --regexp "review-timeout=15(59|60)s"
	# Test hook wins over the derivation.
	run run_review LINTRO_BIN="$bin" JOB_TIMEOUT_MINUTES=30 REVIEW_TIMEOUT_SECONDS=42 BLOCKING=false
	assert_success
	assert_output --partial "review-timeout=42s"
}

@test "run: too little cap left is timed-out without running lintro" {
	local bin="${BATS_TEST_TMPDIR}/lintro" now
	{
		echo '#!/usr/bin/env bash'
		echo "touch '${BATS_TEST_TMPDIR}/lintro-ran'"
		echo 'exit 0'
	} >"$bin"
	chmod +x "$bin"
	_mock_gh_comment 1900
	now="$(date +%s)"
	# 30-minute cap with 28 minutes already gone: 120-240 < 60.
	run run_review LINTRO_BIN="$bin" JOB_TIMEOUT_MINUTES=30 JOB_STARTED_AT=$((now - 1680)) BLOCKING=false
	assert_success
	assert_output --partial "job cap remained before the review could start"
	assert_output --partial "Re-run the job"
	refute_output --partial "Split the PR"
	[[ ! -e "${BATS_TEST_TMPDIR}/lintro-ran" ]]
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=timed-out"
	# lintro did not run, so there is no lintro exit code to report.
	assert_output --partial "exit-code=0"
}

@test "run: wrapper pins LC_ALL=C for itself but lintro keeps the caller's locale" {
	command -v timeout >/dev/null || skip "GNU timeout not installed"
	local bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		echo "printf '%s' \"\${LC_ALL:-unset}\" >'${BATS_TEST_TMPDIR}/lc'"
		printf 'cat <<'\''LINTRO_OUT'\''\n%s\nLINTRO_OUT\n' "$(success_json)"
		echo 'exit 0'
	} >"$bin"
	chmod +x "$bin"
	run run_review LINTRO_BIN="$bin" BLOCKING=false LC_ALL=fr_FR.UTF-8
	assert_success
	run cat "${BATS_TEST_TMPDIR}/lc"
	assert_output "fr_FR.UTF-8"
	# Empty LC_ALL in the caller's env: the shim unsets it for lintro.
	run run_review LINTRO_BIN="$bin" BLOCKING=false LC_ALL=
	assert_success
	run cat "${BATS_TEST_TMPDIR}/lc"
	assert_output "unset"
}

@test "run: without GNU timeout a 124 is broken, not timed-out" {
	# Only the wrapper's 124 means timed-out. With no `timeout` on PATH the
	# code is lintro's own and stays in the unexpected-exit branch.
	local bin
	bin="$(write_fake_lintro "" "boom" 124)"
	local empty_bin="${BATS_TEST_TMPDIR}/nopath"
	mkdir -p "$empty_bin"
	for tool in bash jq cat mktemp rm mkdir env dirname tr date; do
		ln -s "$(command -v "$tool")" "${empty_bin}/${tool}"
	done
	PATH="$empty_bin" run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	assert_output --partial "GNU timeout not found"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=broken"
}

@test "run: diff above max-diff-lines is skipped-size, neutral, and never runs lintro" {
	local bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		echo "touch '${BATS_TEST_TMPDIR}/lintro-ran'"
		echo 'exit 0'
	} >"$bin"
	chmod +x "$bin"
	_mock_gh_comment 2500
	run run_review LINTRO_BIN="$bin" BLOCKING=false MAX_DIFF_LINES=2000 \
		GH_TOKEN=workflow-token GITHUB_TOKEN=app-token
	assert_success
	assert_output --partial "::warning::AI review did not complete: the diff exceeds max-diff-lines=2000 (diff: 2500 lines)"
	[[ ! -e "${BATS_TEST_TMPDIR}/lintro-ran" ]]
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=skipped-size"
	run awk -v RS='--\n' '/pulls\/1/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "token=workflow-token"
	run awk -v RS='--\n' '/-X/' "${BATS_TEST_TMPDIR}/gh-calls"
	assert_output --partial "repos/x/y/issues/1/comments"
	assert_output --partial "token=app-token"
}

@test "run: skipped-size fails when blocking (diff size is author-controlled)" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	_mock_gh_comment 2500
	run run_review LINTRO_BIN="$bin" BLOCKING=true MAX_DIFF_LINES=2000
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=skipped-size"
}

@test "run: diff at or below max-diff-lines runs the review" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	_mock_gh_comment 2000
	run run_review LINTRO_BIN="$bin" BLOCKING=false MAX_DIFF_LINES=2000
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=reviewed"
}

@test "run: size gate fails open with a notice when the lookup fails" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	_mock_gh_comment "not-a-number"
	run run_review LINTRO_BIN="$bin" BLOCKING=false MAX_DIFF_LINES=2000
	assert_success
	assert_output --partial "::notice::size gate: could not read the PR diff size"
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=reviewed"
}

@test "run: max-diff-lines=0 disables the size gate" {
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"
	_mock_gh_comment 999999
	run run_review LINTRO_BIN="$bin" BLOCKING=false MAX_DIFF_LINES=0
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=reviewed"
}

@test "run: real errors still fail alongside the neutral timeout path" {
	# Conclusion matrix guard: only a bound that fired maps to exit 0;
	# INCOMPLETE and unexpected codes keep reddening.
	local bin
	bin="$(write_fake_lintro '{"coverage":{"complete":false,"covered_at_head":1,"eligible":4}}' "" 0)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	bin="$(write_fake_lintro "" "boom" 7)"
	run run_review LINTRO_BIN="$bin" BLOCKING=false
	assert_failure
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "outcome=broken"
}

@test "preflight: emits the started-at epoch anchor for the review budget" {
	STEP=preflight EVENT_NAME=pull_request HEAD_REPO="x/y" BASE_REPO="x/y" \
		PR_NUMBER=1 run bash "$SCRIPT"
	assert_success
	run bash -c "grep -E '^started-at=[0-9]{10}' '$GITHUB_OUTPUT'"
	assert_success
}

@test "locate: writes empty run-id when gh is unavailable or lists nothing" {
	PATH="/usr/bin:/bin" STEP=locate GITHUB_REPOSITORY="x/y" PR_NUMBER=1 \
		GITHUB_RUN_ID=9 run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "run-id="
}

# Mock gh that applies --jq to a fixture (same as real `gh api --jq`) and
# answers run-status lookups. Artifact created_at order is newest-wins;
# numeric unique must not flip that to oldest-first.
_mock_gh_locate() {
	local artifacts_json="$1"
	local status_map="$2"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	printf '%s' "$artifacts_json" >"${BATS_TEST_TMPDIR}/artifacts.json"
	printf '%s' "$status_map" >"${BATS_TEST_TMPDIR}/run_status.json"
	cat >"${mock_bin}/gh" <<EOF
#!/usr/bin/env bash
jq_filter=""
url=""
while [[ \$# -gt 0 ]]; do
	case "\$1" in
	--jq)
		jq_filter="\$2"
		shift 2
		;;
	--paginate)
		shift
		;;
	api)
		shift
		;;
	*)
		if [[ -z "\$url" && "\$1" == repos/* ]]; then
			url="\$1"
		fi
		shift
		;;
	esac
done
if [[ "\$url" == *"/actions/artifacts"* ]]; then
	if [[ -n "\$jq_filter" ]]; then
		jq -r "\$jq_filter" "${BATS_TEST_TMPDIR}/artifacts.json"
	else
		cat "${BATS_TEST_TMPDIR}/artifacts.json"
	fi
	exit 0
fi
if [[ "\$url" == *"/actions/runs/"* ]]; then
	run_id="\${url##*/}"
	status="\$(jq -r --arg id "\$run_id" '.[\$id] // empty' "${BATS_TEST_TMPDIR}/run_status.json")"
	if [[ -n "\$jq_filter" ]]; then
		jq -r "\$jq_filter" <<<"{\"status\": \"\${status}\"}"
	else
		printf '%s\n' "\$status"
	fi
	exit 0
fi
echo "unexpected gh call url=\$url" >&2
exit 1
EOF
	chmod +x "${mock_bin}/gh"
	save_path
	export PATH="${mock_bin}:$PATH"
}

@test "locate: newest completed trusted run wins (not oldest unique id)" {
	# Older completed 100, newer completed 200, newest in-progress 300.
	# jq unique re-sorts ids 100,200,300 and would pick 100; newest-wins is 200.
	_mock_gh_locate "$(
		cat <<'JSON'
{"artifacts":[
  {"expired":false,"name":"lintro-review-state-pr-1-old","workflow_run":{"id":100},"created_at":"2020-01-01T00:00:00Z"},
  {"expired":false,"name":"lintro-review-state-pr-1-new","workflow_run":{"id":200},"created_at":"2024-01-01T00:00:00Z"},
  {"expired":false,"name":"lintro-review-state-pr-1-live","workflow_run":{"id":300},"created_at":"2025-01-01T00:00:00Z"},
  {"expired":false,"name":"lintro-review-state-pr-1-self","workflow_run":{"id":9},"created_at":"2026-01-01T00:00:00Z"}
]}
JSON
	)" '{"100":"completed","200":"completed","300":"in_progress","9":"completed"}'
	STEP=locate GITHUB_REPOSITORY="x/y" PR_NUMBER=1 GITHUB_RUN_ID=9 \
		run bash "$SCRIPT"
	assert_success
	run cat "$GITHUB_OUTPUT"
	assert_output --partial "run-id=200"
	# Guard against oldest-wins regressing while still matching the partial.
	run bash -c "grep -E '^run-id=' '$GITHUB_OUTPUT'"
	assert_output "run-id=200"
}

@test "run: invokes lintro with --pr --post --output json" {
	local bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		echo 'printf "%s\n" "$@" >"'"${BATS_TEST_TMPDIR}"'/args"'
		echo 'echo "{\"metadata\":{}}"'
		echo 'exit 0'
	} >"$bin"
	chmod +x "$bin"
	run run_review LINTRO_BIN="$bin"
	assert_success
	run cat "${BATS_TEST_TMPDIR}/args"
	assert_output --partial "review"
	assert_output --partial "--pr"
	assert_output --partial "--post"
	assert_output --partial "--output"
	assert_output --partial "json"
}

@test "install: refuses versions below the auth provenance floor and non-release inputs" {
    for version in 0.173.0 0.130.0 latest '0.173.1;echo injected'; do
        STEP=install LINTRO_VERSION="$version" run bash "$SCRIPT"
        assert_failure
        assert_output --partial 'lintro-version must be'
    done
}

@test "size: oversized diff skips before installs or provider credentials are needed" {
    _mock_gh_comment 2500
    STEP=size GITHUB_REPOSITORY=x/y PR_NUMBER=1 MAX_DIFF_LINES=2000 GH_TOKEN=workflow-token run bash "$SCRIPT"
    assert_success
    run cat "$GITHUB_OUTPUT"
    assert_line 'skip-size=true'
    assert_line 'diff-lines=2500'
    run cat "${BATS_TEST_TMPDIR}/gh-calls"
    refute_output --partial '--method'
}

@test "size: disabled gate does not fetch a diff" {
    _mock_gh_comment 2500
    STEP=size MAX_DIFF_LINES=0 run bash "$SCRIPT"
    assert_success
    run cat "$GITHUB_OUTPUT"
    assert_line 'skip-size=false'
    [[ ! -s "${BATS_TEST_TMPDIR}/gh-calls" ]]
}

@test "install: reports the workflow default immediately after the pinned installation" {
	mock_command_record uv
	source "$PROJECT_ROOT/scripts/ci/versions.env"
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	STEP=install LINTRO_VERSION="" run bash "$SCRIPT"
	assert_success
	refute_output --partial "::notice::"
	assert_file_contains_literal "$BATS_TEST_TMPDIR/mock_calls_uv" "lintro[ai]==$DEFAULT_LINTRO_VERSION"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro $DEFAULT_LINTRO_VERSION · workflow default"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-version=$DEFAULT_LINTRO_VERSION"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-source=workflow default"
}

@test "install: an older override survives a later timeout without entering the PR comment" {
	mock_command_record uv
	source "$PROJECT_ROOT/scripts/ci/versions.env"
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	STEP=install LINTRO_VERSION=0.178.1 run bash "$SCRIPT"
	assert_success
	assert_output --partial "::notice::Lintro caller override 0.178.1 is older than workflow default $DEFAULT_LINTRO_VERSION"
	assert_file_contains_literal "$BATS_TEST_TMPDIR/mock_calls_uv" 'lintro[ai]==0.178.1'
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-version=0.178.1"
	assert_file_contains_literal "$GITHUB_OUTPUT" "lintro-source=caller override"
	local expected="Lintro 0.178.1 · caller override (workflow default $DEFAULT_LINTRO_VERSION)"
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "$expected"
	_mock_gh_comment 1900
	run run_review LINTRO_BIN="$(write_fake_lintro "" "" 1)" JOB_TIMEOUT_MINUTES=1 GITHUB_TOKEN=mock
	assert_success
	assert_file_contains_literal "$GITHUB_OUTPUT" "outcome=timed-out"
	assert_equal "$(grep '^Lintro ' "$GITHUB_STEP_SUMMARY")" "$expected"
	run cat "$BATS_TEST_TMPDIR/gh-calls"
	assert_output --partial "AI review did not complete"
	refute_output --partial "caller override"
	refute_output --partial "workflow default"
}

@test "install: rejects below-floor and malformed versions without exposing unsafe data" {
	mock_command_record uv
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	STEP=install LINTRO_VERSION=0.173.0 run bash "$SCRIPT"
	assert_failure
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro requested 0.173.0 · caller override · rejected"
	: >"$GITHUB_STEP_SUMMARY"
	STEP=install LINTRO_VERSION=$'1.2.3\n::error::injected' run bash "$SCRIPT"
	assert_failure
	refute_output --partial injected
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro requested unknown · caller override · rejected"
	[[ ! -s "$GITHUB_OUTPUT" && ! -s "$BATS_TEST_TMPDIR/mock_calls_uv" ]]
}

@test "install: a failed installation preserves its exit status without claiming an effective version" {
	mock_command_multi uv '
		*"pip install"*) exit 7 ;;
		*) exit 0 ;;
	'
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	STEP=install LINTRO_VERSION=1.2.3 run bash "$SCRIPT"
	assert_equal "$status" 7
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro requested 1.2.3 · caller override · rejected"
	[[ ! -s "$GITHUB_OUTPUT" ]]
}

@test "preflight and size skips name no effective version and tolerate a broken summary" {
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/summary"
	STEP=preflight EVENT_NAME=push run bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$GITHUB_STEP_SUMMARY")" "Lintro not run (skipped)"
	: >"$GITHUB_STEP_SUMMARY"
	STEP=skipped-size MAX_DIFF_LINES=10 DIFF_LINES=11 GITHUB_TOKEN="" run bash "$SCRIPT"
	assert_success
	assert_equal "$(grep '^Lintro ' "$GITHUB_STEP_SUMMARY")" "Lintro not run (skipped)"
	run cat "$GITHUB_OUTPUT"
	refute_output --partial "lintro-version="
	refute_output --partial "lintro-source="
	GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR" STEP=skipped-size GITHUB_TOKEN="" run bash "$SCRIPT"
	assert_success
}

# --- review depth and strictness (#1954) --------------------------------------

# Fake lintro that records its argv one token per line and prints $1.
write_argv_lintro() {
	local json="$1" bin="${BATS_TEST_TMPDIR}/lintro"
	{
		echo '#!/usr/bin/env bash'
		printf 'printf "%%s\\n" "$@" >"%s"\n' "${BATS_TEST_TMPDIR}/argv"
		printf 'cat <<'\''LINTRO_OUT'\''\n%s\nLINTRO_OUT\n' "$json"
		echo "exit 0"
	} >"$bin"
	chmod +x "$bin"
	echo "$bin"
}

@test "run: unset depth and strictness leave the review argv unchanged" {
	local bin
	bin="$(write_argv_lintro "$(success_json)")"
	run run_review LINTRO_BIN="$bin" AI_REVIEW_DEPTH= AI_REVIEW_STRICTNESS=
	assert_success
	run cat "${BATS_TEST_TMPDIR}/argv"
	assert_output "$(printf '%s\n' review --pr 1 --repo x/y --post --output json)"
}

@test "run: depth and strictness reach lintro as --depth and --strictness" {
	local bin
	bin="$(write_argv_lintro "$(success_json)")"
	run run_review LINTRO_BIN="$bin" AI_REVIEW_DEPTH=3 AI_REVIEW_STRICTNESS=thorough
	assert_success
	run bash -c "grep -Fx -A1 -- '--depth' '${BATS_TEST_TMPDIR}/argv' | tail -1"
	assert_output "3"
	run bash -c "grep -Fx -A1 -- '--strictness' '${BATS_TEST_TMPDIR}/argv' | tail -1"
	assert_output "thorough"
}

@test "run: strictness alone adds only --strictness" {
	local bin
	bin="$(write_argv_lintro "$(success_json)")"
	run run_review LINTRO_BIN="$bin" AI_REVIEW_STRICTNESS=focused
	assert_success
	run bash -c "grep -Fxc -- '--depth' '${BATS_TEST_TMPDIR}/argv' || true"
	assert_output "0"
	run bash -c "grep -Fx -A1 -- '--strictness' '${BATS_TEST_TMPDIR}/argv' | tail -1"
	assert_output "focused"
}

@test "run and preflight: invalid depth or strictness fails before lintro runs" {
	local bin value
	bin="$(write_argv_lintro "$(success_json)")"
	for value in 0 4 " 2" "2 " 1.0 "1;x" "--depth"; do
		run run_review LINTRO_BIN="$bin" AI_REVIEW_DEPTH="$value"
		assert_failure
		assert_output --partial "review-depth must be 1, 2 or 3"
		run env STEP=preflight EVENT_NAME=pull_request HEAD_REPO=x/y BASE_REPO=x/y \
			PR_NUMBER=1 AI_REVIEW_DEPTH="$value" bash "$SCRIPT"
		assert_failure
		assert_output --partial "review-depth must be 1, 2 or 3"
	done
	for value in strict Thorough "balanced " "focused,thorough"; do
		run run_review LINTRO_BIN="$bin" AI_REVIEW_STRICTNESS="$value"
		assert_failure
		assert_output --partial "review-strictness must be focused, balanced or thorough"
	done
	assert_file_not_exist "${BATS_TEST_TMPDIR}/argv"
}

@test "run: job summary shows head-tree checkout, depth and strictness" {
	local bin summary="${BATS_TEST_TMPDIR}/summary"
	bin="$(write_argv_lintro '{"metadata":{"depth":2,"strictness":"thorough","delta_reason":"delta"},"coverage_degradations":[]}')"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary" AI_REVIEW_DEPTH=2
	assert_success
	run cat "$summary"
	assert_output --partial "AI review checkout: head tree · depth: 2 · strictness: thorough"
}

@test "run: job summary and a warning flag a no-tree review" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	for json in \
		'{"metadata":{"depth":1,"strictness":"balanced","delta_reason":"no_tree"},"coverage_degradations":[]}' \
		'{"metadata":{"depth":1,"strictness":"balanced","delta_reason":""},"coverage_degradations":[{"reason":"no_tree_for_agent"}]}'; do
		rm -f "$summary"
		bin="$(write_argv_lintro "$json")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		assert_output --partial "::warning::lintro review ran without the PR head tree"
		run cat "$summary"
		assert_output --partial "AI review checkout: none (no tree, degraded) · depth: 1 · strictness: balanced"
	done
}

@test "run: job summary without review JSON reports the requested shape" {
	local bin summary="${BATS_TEST_TMPDIR}/summary"
	bin="$(write_fake_lintro "$(error_json)" "" 2)"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary" AI_REVIEW_STRICTNESS=focused
	run cat "$summary"
	assert_output --partial "AI review checkout: unknown (no review JSON) · depth: lintro default · strictness: focused"
}

@test "run: an explicit no-tree signal wins over a malformed degradation list" {
	local bin summary="${BATS_TEST_TMPDIR}/summary"
	bin="$(write_argv_lintro '{"metadata":{"delta_reason":"no_tree"},"coverage_degradations":"bad"}')"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
	assert_success
	assert_output --partial "::warning::lintro review ran without the PR head tree"
	run cat "$summary"
	assert_output --partial "AI review checkout: none (no tree, degraded)"
	refute_output --partial "head tree"
}

@test "run: job summary never claims a head tree without checkout evidence" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	for json in \
		'{"metadata":{}}' \
		'{"metadata":{"delta_reason":"first_round"},"coverage_degradations":[]}' \
		'{"metadata":{"delta_reason":7},"coverage_degradations":"bad"}' \
		'{"metadata":{"transport":"cli"},"coverage_degradations":"bad"}' \
		'{"metadata":{"transport":"api"},"coverage_degradations":[]}'; do
		rm -f "$summary"
		bin="$(write_argv_lintro "$json")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		refute_output --partial "::warning::lintro review ran without the PR head tree"
		run cat "$summary"
		assert_output --partial "AI review checkout: unknown (no checkout evidence in review JSON)"
		refute_output --partial "head tree"
	done
}

@test "run: a no_tree_for_agent row flags no-tree even without metadata" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	for json in \
		'{"coverage_degradations":[{"reason":"no_tree_for_agent"}]}' \
		'{"metadata":"bad","coverage_degradations":[{"reason":"no_tree_for_agent"}]}'; do
		rm -f "$summary"
		bin="$(write_argv_lintro "$json")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		assert_output --partial "::warning::lintro review ran without the PR head tree"
		run cat "$summary"
		assert_output --partial "AI review checkout: none (no tree, degraded)"
		refute_output --partial "head tree"
	done
}

@test "run: malformed degradation rows never prove a CLI head tree" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	for json in \
		'{"metadata":{"transport":"cli","delta_reason":"first_round"},"coverage_degradations":[null]}' \
		'{"metadata":{"transport":"cli","delta_reason":"first_round"},"coverage_degradations":[{"reason":7}]}' \
		'{"metadata":{"transport":"cli","delta_reason":"first_round","coverage_degradations":[]},"coverage_degradations":["x"]}'; do
		rm -f "$summary"
		bin="$(write_argv_lintro "$json")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		refute_output --partial "::warning::lintro review ran without the PR head tree"
		run cat "$summary"
		assert_output --partial "AI review checkout: unknown (no checkout evidence in review JSON)"
		refute_output --partial "head tree"
	done
}

@test "run: job summary accepts lintro's head-only delta reasons and a clean CLI run" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	for json in \
		'{"metadata":{"delta_reason":"same_head"}}' \
		'{"metadata":{"delta_reason":"delta_failed"}}' \
		'{"metadata":{"delta_reason":"first_round","transport":"cli","coverage_degradations":[]}}'; do
		rm -f "$summary"
		bin="$(write_argv_lintro "$json")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		run cat "$summary"
		assert_output --partial "AI review checkout: head tree · "
	done
}

@test "run: job summary reports only depth 1 to 3 from the review JSON" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" depth
	for depth in 0 4 '"bad"' '"2"' 2.5 null -1; do
		rm -f "$summary"
		bin="$(write_argv_lintro "{\"metadata\":{\"depth\":${depth},\"strictness\":\"focused\",\"delta_reason\":\"delta\"}}")"
		run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary"
		assert_success
		run cat "$summary"
		assert_output --partial "AI review checkout: head tree · depth: unknown · strictness: focused"
	done
}

@test "run: on Codex the summary separates Lintro's checkout from agent tree access" {
	local bin summary="${BATS_TEST_TMPDIR}/summary" json
	# Both Codex auth modes (api_key, oauth) run as openai on the CLI transport;
	# ai_review_auth.py forwards only provider and transport to this script.
	json='{"metadata":{"depth":2,"strictness":"balanced","delta_reason":"delta","transport":"cli"},"coverage_degradations":[]}'
	bin="$(write_argv_lintro "$json")"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary" \
		LINTRO_AI_PROVIDER=openai LINTRO_AI_TRANSPORT=cli
	assert_success
	run cat "$summary"
	assert_output --partial "AI review checkout: head tree (Lintro delta only; the Codex sandbox cannot read it) · depth: 2"
	# Other CLI agents read the tree; only Codex gets the qualifier.
	rm -f "$summary"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary" \
		LINTRO_AI_PROVIDER=anthropic LINTRO_AI_TRANSPORT=cli
	run cat "$summary"
	assert_output --partial "AI review checkout: head tree · depth: 2"
	# A Codex run without a tree still reports none and warns.
	rm -f "$summary"
	bin="$(write_argv_lintro '{"metadata":{"delta_reason":"first_round","transport":"cli"},"coverage_degradations":[{"reason":"no_tree_for_agent"}]}')"
	run run_review LINTRO_BIN="$bin" GITHUB_STEP_SUMMARY="$summary" \
		LINTRO_AI_PROVIDER=openai LINTRO_AI_TRANSPORT=cli
	assert_output --partial "::warning::lintro review ran without the PR head tree"
	run cat "$summary"
	assert_output --partial "AI review checkout: none (no tree, degraded)"
}

@test "run: review_comment forwards explicit HISTORY=false and HISTORY_LIMIT overrides (#2241)" {
	_mock_gh_comment 5000 "$BOT_MARKER_COMMENT"
	local bin
	bin="$(write_fake_lintro "$(success_json)" "" 0)"

	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token MAX_DIFF_LINES=2000 HISTORY=false
	assert_success
	run cat "${BATS_TEST_TMPDIR}/posted"
	refute_output --partial "Previous runs"
	refute_output --partial "lgtm-ci:history:latest"

	# Build two real history entries across runs 10 and 20, then settle in run 30 with HISTORY_LIMIT=1.
	_mock_gh_comment 5000 "[]"
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token MAX_DIFF_LINES=1000 GITHUB_RUN_ID=10 GITHUB_RUN_NUMBER=10 HISTORY=true
	assert_success
	local after_run10 after_run20
	after_run10="$(jq -cn --arg body "$(cat "${BATS_TEST_TMPDIR}/posted")" '[{id:4242,user:{id:99,type:"Bot",login:"lintro-review[bot]"},body:$body}]')"

	_mock_gh_comment 5000 "$after_run10"
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token MAX_DIFF_LINES=2000 GITHUB_RUN_ID=20 GITHUB_RUN_NUMBER=20 HISTORY=true
	assert_success
	after_run20="$(jq -cn --arg body "$(cat "${BATS_TEST_TMPDIR}/posted")" '[{id:4242,user:{id:99,type:"Bot",login:"lintro-review[bot]"},body:$body}]')"

	_mock_gh_comment 10 "$after_run20"
	STEP=run run run_review LINTRO_BIN="$bin" BLOCKING=false GITHUB_TOKEN=app-token GITHUB_RUN_ID=30 GITHUB_RUN_NUMBER=30 HISTORY=true HISTORY_LIMIT=1
	assert_success
	run cat "${BATS_TEST_TMPDIR}/posted"
	assert_output --partial "Previous runs (1)"
	assert_output --partial "max-diff-lines=2000"
	refute_output --partial "max-diff-lines=1000"
}
