#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for the run history of post-pr-comment (#1346):
# scripts/ci/actions/post-pr-comment-history.sh (pure composer) and the
# HISTORY=true path of scripts/ci/actions/post-pr-comment.sh

load "../../../helpers/common"

bats_require_minimum_version 1.5.0

HELPER="${PROJECT_ROOT}/scripts/ci/actions/post-pr-comment-history.sh"
POSTER="${PROJECT_ROOT}/scripts/ci/actions/post-pr-comment.sh"
MARKER_LINE='<!-- lgtm-ci:test-marker -->'

setup() {
	setup_temp_dir
	export MARKER_TAG="$MARKER_LINE"
	export RUN_URL="https://github.com/lgtm-hq/consumer/actions/runs/200"
	export HISTORY_LIMIT=3
	export LGTM_CI_HISTORY_NOW="2026-11-05T12:00:00Z"
	unset HISTORY_SUMMARY HISTORY_MAX_BYTES
	export EXISTING="${BATS_TEST_TMPDIR}/existing.md"
	: >"$EXISTING"
	export NEW_BODY_FILE="${BATS_TEST_TMPDIR}/new.md"
}

teardown() {
	teardown_temp_dir
}

# _compose <run-id> <attempt> <sha> <body> [stdin-file]: compose the next body
# for run <run-id> (run number = run id / 100) over the existing comment.
_compose() {
	printf '%s\n' "$4" >"$NEW_BODY_FILE"
	run env -u BASH_ENV RUN_ID="$1" RUN_ATTEMPT="$2" RUN_NUMBER="$(($1 / 100))" HEAD_SHA="$3" \
		RUN_URL="https://github.com/lgtm-hq/consumer/actions/runs/$1" \
		bash "$HELPER" <"${5:-$EXISTING}"
}

# _advance <run-id> <attempt> <sha> <body>: compose and keep stdout alone as the
# existing comment for the next call (stderr never leaks into history).
_advance() {
	printf '%s\n' "$4" >"$NEW_BODY_FILE"
	run --separate-stderr env -u BASH_ENV RUN_ID="$1" RUN_ATTEMPT="$2" RUN_NUMBER="$(($1 / 100))" HEAD_SHA="$3" \
		RUN_URL="https://github.com/lgtm-hq/consumer/actions/runs/$1" \
		bash "$HELPER" <"${5:-$EXISTING}"
	assert_success
	printf '%s\n' "$output" >"$EXISTING"
}

_entry_runs() {
	grep -oE '^<!-- lgtm-ci:history:entry sha=[^ ]+ run=[0-9]+' <<<"$1" | sed 's/.*run=//' | paste -sd, -
}

# =============================================================================
# Composer
# =============================================================================

@test "post-pr-comment-history: first run is stamped with no archive" {
	_compose 100 1 aaaaaaaaaaaa "## Test Results"

	assert_success
	assert_line --index 0 "$MARKER_LINE"
	assert_line --index 1 "<!-- lgtm-ci:history:latest sha=aaaaaaaaaaaa run=100 attempt=1 number=1 at=2026-11-05T12:00:00Z -->"
	assert_line --index 2 "## Test Results"
	refute_output --partial "Previous runs"
	refute_output --partial "lgtm-ci:history:start"
}

@test "post-pr-comment-history: second run archives the first under its stamp" {
	HISTORY_SUMMARY="1 passed, 0 failed" LGTM_CI_HISTORY_NOW="2026-11-05T10:00:00Z" \
		_advance 100 1 aaaaaaaaaaaa "first body"

	_compose 200 1 bbbbbbbbbbbb "second body"

	assert_success
	assert_line --index 1 --partial "lgtm-ci:history:latest sha=bbbbbbbbbbbb run=200"
	assert_line --index 2 "second body"
	assert_output --partial "<details><summary>🕘 Previous runs (1)</summary>"
	assert_output --partial "<!-- lgtm-ci:history:entry sha=aaaaaaaaaaaa run=100 attempt=1 number=1 at=2026-11-05T10:00:00Z -->"
	assert_output --partial '<details><summary>Run #1 · aaaaaaa · 2026-11-05T10:00:00Z · <a href="https://github.com/lgtm-hq/consumer/actions/runs/100/attempts/1">workflow run</a> · 1 passed, 0 failed</summary>'
	assert_output --partial "first body"
	# The latest section holds only the new body: the old one sits after start.
	run awk '/lgtm-ci:history:start/{exit} {print}' <<<"$output"
	refute_output --partial "first body"
}

@test "post-pr-comment-history: unstamped pre-history comment is archived as run=0" {
	printf '%s\n%s\n' "$MARKER_LINE" "legacy body" >"$EXISTING"
	_advance 200 1 bbbbbbbbbbbb "new body"
	_compose 300 1 cccccccccccc "newest body"

	assert_success
	assert_output --partial "<!-- lgtm-ci:history:entry sha=unknown run=0 attempt=0 number=0 at=unknown -->"
	assert_output --partial "<details><summary>earlier run (unstamped)</summary>"
	assert_output --partial "legacy body"
	# run=0 sorts last, after the stamped run 200.
	assert_equal "$(_entry_runs "$output")" "200,0"
}

@test "post-pr-comment-history: history-limit keeps the newest runs" {
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	_advance 300 1 cccccccccccc "body 300"
	HISTORY_LIMIT=2 _compose 400 1 dddddddddddd "body 400"

	assert_success
	assert_equal "$(_entry_runs "$output")" "300,200"
	assert_output --partial "Previous runs (2)"
	refute_output --partial "body 100"
	# Limit trimming is silent: no size note.
	refute_output --partial "older runs not listed"
}

@test "post-pr-comment-history: history-limit 0 keeps every run" {
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	_advance 300 1 cccccccccccc "body 300"
	_advance 400 1 dddddddddddd "body 400"
	HISTORY_LIMIT=0 _compose 500 1 eeeeeeeeeeee "body 500"

	assert_success
	assert_equal "$(_entry_runs "$output")" "400,300,200,100"
}

@test "post-pr-comment-history: size cap drops the oldest runs and notes the count" {
	local filler
	filler="$(printf 'x%.0s' {1..300})"
	_advance 100 1 aaaaaaaaaaaa "body 100 ${filler}"
	_advance 200 1 bbbbbbbbbbbb "body 200 ${filler}"
	_advance 300 1 cccccccccccc "body 300 ${filler}"
	_advance 400 1 dddddddddddd "body 400 ${filler}"
	# Room for the latest section and about two archived entries.
	HISTORY_MAX_BYTES=2000 HISTORY_LIMIT=0 _compose 500 1 eeeeeeeeeeee "body 500 ${filler}"

	assert_success
	# Newest-first prefix kept; the oldest tail (200, 100) is dropped and counted.
	assert_equal "$(_entry_runs "$output")" "400,300"
	refute_output --partial "body 200"
	refute_output --partial "body 100"
	assert_output --partial "> ✂️ 2 older runs not listed (size limit)"
	assert_output --partial "Previous runs (2)"
	run env LC_ALL=C bash -c 'printf "%s" "$1" | wc -c' _ "$output"
	assert [ "${output// /}" -le 2000 ]
}

@test "post-pr-comment-history: size note counts only size-cap drops, not limit trims" {
	local filler
	filler="$(printf 'x%.0s' {1..300})"
	_advance 100 1 aaaaaaaaaaaa "body 100 ${filler}"
	_advance 200 1 bbbbbbbbbbbb "body 200 ${filler}"
	_advance 300 1 cccccccccccc "body 300 ${filler}"
	_advance 400 1 dddddddddddd "body 400 ${filler}"
	# The limit trims run 100; the cap then drops 300 and 200 (k=2, not 3).
	HISTORY_MAX_BYTES=1500 HISTORY_LIMIT=3 _compose 500 1 eeeeeeeeeeee "body 500 ${filler}"

	assert_success
	assert_equal "$(_entry_runs "$output")" "400"
	assert_output --partial "> ✂️ 2 older runs not listed (size limit)"
}

@test "post-pr-comment-history: an entry larger than the budget drops it and every older run" {
	local big
	big="$(printf 'y%.0s' {1..5000})"
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200 ${big}"
	_advance 300 1 cccccccccccc "body 300"
	HISTORY_MAX_BYTES=3000 _compose 400 1 dddddddddddd "body 400"

	assert_success
	# The archive stays a contiguous newest-first prefix: run 100 would fit,
	# but it is older than the oversize run 200, so both are dropped.
	assert_equal "$(_entry_runs "$output")" "300"
	refute_output --partial "$big"
	refute_output --partial "body 100"
	assert_output --partial "Previous runs (1)"
	assert_output --partial "> ✂️ 2 older runs not listed (size limit)"
}

@test "post-pr-comment-history: an oversize newest entry leaves only the note" {
	local big
	big="$(printf 'y%.0s' {1..5000})"
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200 ${big}"
	HISTORY_MAX_BYTES=3000 _compose 300 1 cccccccccccc "body 300"

	assert_success
	assert_equal "$(_entry_runs "$output")" ""
	refute_output --partial "body 100"
	assert_output --partial "Previous runs (0)"
	assert_output --partial "> ✂️ 2 older runs not listed (size limit)"
}

@test "post-pr-comment-history: the latest section is never cut when it alone exceeds the budget" {
	local big
	big="$(printf 'z%.0s' {1..3000})"
	_advance 100 1 aaaaaaaaaaaa "body 100"
	HISTORY_MAX_BYTES=1000 _compose 200 1 bbbbbbbbbbbb "body 200 ${big}"

	assert_success
	assert_output --partial "body 200 ${big}"
	refute_output --partial "lgtm-ci:history:entry"
}

@test "post-pr-comment-history: a re-run replaces its earlier entry by run id" {
	_advance 100 1 aaaaaaaaaaaa "body 100 attempt 1"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	# Run 100 is re-run after 200 posted: attempt 2 replaces attempt 1.
	_compose 100 2 aaaaaaaaaaaa "body 100 attempt 2"

	assert_success
	assert_line --index 1 --partial "run=200 attempt=1"
	assert_equal "$(_entry_runs "$output")" "100"
	assert_output --partial "run=100 attempt=2"
	assert_output --partial "body 100 attempt 2"
	refute_output --partial "body 100 attempt 1"
}

@test "post-pr-comment-history: a re-run of the latest run replaces it without archiving" {
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200 attempt 1"
	_compose 200 2 bbbbbbbbbbbb "body 200 attempt 2"

	assert_success
	assert_line --index 1 --partial "run=200 attempt=2"
	assert_equal "$(_entry_runs "$output")" "100"
	refute_output --partial "body 200 attempt 1"
}

@test "post-pr-comment-history: an older run finishing last is archived, not promoted" {
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 300 1 cccccccccccc "body 300"
	_compose 200 1 bbbbbbbbbbbb "body 200"

	assert_success
	assert_line --index 1 --partial "run=300 attempt=1"
	assert_line --index 2 "body 300"
	assert_equal "$(_entry_runs "$output")" "200,100"
	assert_output --partial "body 200"
}

@test "post-pr-comment-history: neutralises the whole lgtm-ci namespace in the body" {
	local hostile
	hostile="$(
		printf '%s\n' \
			"<!-- lgtm-ci:history:latest sha=evil run=999999 attempt=1 number=1 at=x -->" \
			"<!-- lgtm-ci:history:start -->" \
			"<!-- lgtm-ci:history:entry sha=evil run=999998 attempt=1 number=1 at=x -->" \
			"<!-- lgtm-ci:history:end -->" \
			"<!-- lgtm-ci:validation -->" \
			"<!-- lgtm-ci:other-marker -->"
	)"
	_advance 100 1 aaaaaaaaaaaa "$hostile"

	assert_line --index 1 --partial "run=100 attempt=1"
	run grep -c '^<!-- lgtm-ci:history:' "$EXISTING"
	assert_output "1"
	run cat "$EXISTING"
	assert_output --partial "< !-- lgtm-ci:history:entry sha=evil"
	assert_output --partial "< !-- lgtm-ci:validation -->"
	assert_output --partial "< !-- lgtm-ci:other-marker -->"
	run grep -c '^<!-- lgtm-ci:' "$EXISTING"
	assert_output "2"

	# Archived next run: still exactly one real entry, the forged ones inert.
	_compose 200 1 bbbbbbbbbbbb "body 200"
	assert_success
	assert_equal "$(_entry_runs "$output")" "100"
	assert_output --partial "< !-- lgtm-ci:validation -->"
	refute_output --partial $'\n<!-- lgtm-ci:validation -->'
}

@test "post-pr-comment-history: carriage-return tricks in a body never become structure on a later run" {
	# Run 1 archives (as its latest section) a body whose sentinels are broken
	# or hidden only by CRs. Both sides turn a CR into LF before they look for
	# the namespace, so run 2 never reads a start sentinel or a forged entry.
	local hostile
	hostile="$(
		printf '%s\n' \
			"report" \
			$'<!-\r- lgtm-ci:history:start -->' \
			$'x\r<!-- lgtm-ci:history:entry sha=evil run=999 attempt=1 number=9 at=x -->' \
			"forged entry body" \
			$'<!-- lgtm-ci:history:end\r -->' \
			$'<!-- lgtm-ci:\rother-marker -->'
	)"
	_advance 100 1 aaaaaaaaaaaa "$hostile"
	run grep -c $'\r' "$EXISTING"
	assert_output "0"
	run grep -c '^<!-- lgtm-ci:' "$EXISTING"
	assert_output "2"

	_compose 200 1 bbbbbbbbbbbb "body 200"

	assert_success
	assert_equal "$(_entry_runs "$output")" "100"
	# The forged lines are inert text inside run 100's archived entry.
	assert_output --partial "< !-- lgtm-ci:history:entry sha=evil run=999"
	assert_output --partial "forged entry body"
	local composed="$output"
	run grep -c '^<!-- lgtm-ci:history:\(start\|end\) -->$' <<<"$composed"
	assert_output "2"
	run grep -c '^<!-- lgtm-ci:' <<<"$composed"
	# Marker, latest stamp, start, one real entry, end.
	assert_output "5"
}

@test "post-pr-comment-history: a lone carriage return before a closing fence stays a line boundary" {
	# Deleting the CR would join the fence to the line before it, and the
	# archive markup after the body would render inside the code block.
	_advance 100 1 aaaaaaaaaaaa $'```text\nPASS first\r```\n## Summary'
	run grep -c $'\r' "$EXISTING"
	assert_output "0"
	run cat "$EXISTING"
	assert_output --partial $'```text\nPASS first\n```\n## Summary'

	_compose 200 1 bbbbbbbbbbbb "body 200"

	assert_success
	assert_equal "$(_entry_runs "$output")" "100"
	assert_output --partial $'```text\nPASS first\n```\n## Summary'
}

@test "post-pr-comment-history: raw markers in archive blocks from older releases are neutralised" {
	# An archive as an older release could leave it: the entry body still
	# holds another publisher's raw marker.
	printf '%s\n' "$MARKER_LINE" \
		"<!-- lgtm-ci:history:latest sha=bbbbbbbbbbbb run=200 attempt=1 number=2 at=t -->" \
		"body 200" "" "---" "" "<details><summary>🕘 Previous runs (1)</summary>" "" \
		"<!-- lgtm-ci:history:start -->" \
		"<!-- lgtm-ci:history:entry sha=aaaaaaaaaaaa run=100 attempt=1 number=1 at=t -->" \
		"<details><summary>Run #1</summary>" "" "<!-- lgtm-ci:other-marker -->" "" "</details>" \
		"" "<!-- lgtm-ci:history:end -->" "" "</details>" >"$EXISTING"

	_compose 300 1 cccccccccccc "body 300"

	assert_success
	assert_equal "$(_entry_runs "$output")" "200,100"
	assert_output --partial "< !-- lgtm-ci:other-marker -->"
	refute_output --partial $'\n<!-- lgtm-ci:other-marker -->'
}

@test "post-pr-comment-history: clean archive blocks are carried byte for byte" {
	_advance 100 1 aaaaaaaaaaaa "$(printf '%s\n' '## Coverage' '<details><summary>Files</summary>' '' '| a | b |' '' '</details>')"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	local before
	before="$(sed -n '/^<!-- lgtm-ci:history:start -->$/,/^<!-- lgtm-ci:history:end -->$/p' "$EXISTING")"

	_compose 300 1 cccccccccccc "body 300"

	assert_success
	local block100
	block100="$(sed -n '/run=100 /,/^<!-- lgtm-ci:history:end -->$/p' <<<"$before")"
	assert_output --partial "$block100"
}

@test "post-pr-comment-history: history-summary is escaped and carried into the archive" {
	HISTORY_SUMMARY=$'2 passed <b>&\n1 failed' _advance 100 1 aaaaaaaaaaaa "body 100"
	_compose 200 1 bbbbbbbbbbbb "body 200"

	assert_success
	assert_output --partial "· 2 passed &lt;b&gt;&amp; 1 failed</summary>"
}

@test "post-pr-comment-history: of an earlier preview only its numbers are kept (#2241)" {
	local fields='Info: [old](/old)
Extra: ![image](/img)'
	_advance 100 1 aaaaaaaaaaaa "[Download](https://example.com/100)"
	HISTORY_FIELDS="$(printf '%s' "$fields" | base64 | tr -d '\n')" HISTORY_SUMMARY="![b](/c) <b>" \
		_advance 200 1 bbbbbbbbbbbb "- [Download](https://example.com/200)"
	# What an older release stored is a whole block; it becomes a line too.
	_advance 300 1 cccccccccccc "[Download](https://example.com/300)"
	assert_output --partial "<summary>Run #2 · bbbbbbb"
	HISTORY_ENTRIES=preview _compose 400 1 dddddddddddd "none"

	assert_success
	assert_equal "$(_entry_runs "$output")" "300,200,100"
	assert_output --partial "Previous runs (3)"
	assert_equal "$(grep '^- ' <<<"$output")" "- Run 3 · ccccccc · 2026-11-05T12:00:00Z · preview
- Run 2 · bbbbbbb · 2026-11-05T12:00:00Z · preview
- Run 1 · aaaaaaa · 2026-11-05T12:00:00Z · preview"
	run sed -n '/history:start/,$p' <<<"$output"
	refute_output --regexp '\]\(|<b|<a|details><summary>|example'
	# The lines stay as they are in the next run.
	HISTORY_ENTRIES=preview _advance 400 1 dddddddddddd "none"
	HISTORY_ENTRIES=preview _compose 500 1 eeeeeeeeeeee "none"
	assert_line "- Run 3 · ccccccc · 2026-11-05T12:00:00Z · preview"
}

@test "post-pr-comment-history: archived bodies keep their own <details> blocks" {
	_advance 100 1 aaaaaaaaaaaa "$(printf '%s\n' '## Coverage' '<details><summary>Files</summary>' '' '| a | b |' '' '</details>')"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	_compose 300 1 cccccccccccc "body 300"

	assert_success
	assert_equal "$(_entry_runs "$output")" "200,100"
	assert_output --partial "<details><summary>Files</summary>"
}

@test "post-pr-comment-history: rejects a non-numeric history-limit" {
	HISTORY_LIMIT=three _compose 100 1 aaaaaaaaaaaa "body"

	assert_failure
	assert_output --partial "HISTORY_LIMIT must be a non-negative integer, got 'three'"
}

@test "post-pr-comment-history: rejects a history-limit too large to count with (#2241)" {
	local limit
	for limit in 1000000000 18446744073709551617; do
		HISTORY_LIMIT="$limit" _compose 100 1 aaaaaaaaaaaa "body"

		assert_failure
		assert_output --partial "HISTORY_LIMIT must be a non-negative integer of at most nine digits, got '${limit}'"
	done
}

@test "post-pr-comment-history: the largest history-limit and one with a leading zero count (#2241)" {
	local limit
	_advance 100 1 aaaaaaaaaaaa "body 100"
	_advance 200 1 bbbbbbbbbbbb "body 200"
	for limit in 999999999 08; do
		HISTORY_LIMIT="$limit" _compose 300 1 cccccccccccc "body 300"

		assert_success
		assert_equal "$(_entry_runs "$output")" "200,100"
	done
}

# =============================================================================
# post-pr-comment.sh with HISTORY=true (gh stubbed)
# =============================================================================

_setup_gh_stub() {
	export GH_TOKEN="test-token"
	export GITHUB_REPOSITORY="lgtm-hq/consumer"
	export PR_NUMBER="42"
	export MARKER="test-marker"
	export MODE="upsert"
	export DELETE_ON_EMPTY="false"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/github_output"
	: >"$GITHUB_OUTPUT"
	export GITHUB_RUN_ID=200 GITHUB_RUN_ATTEMPT=1 GITHUB_RUN_NUMBER=2
	export GITHUB_SHA=mergesha00000 EVENT_PULL_REQUEST_HEAD_SHA=headsha111111
	export GITHUB_SERVER_URL="https://github.com"

	# gh stub. Every call's argv goes to $GH_CALLS, one line per call.
	#   api graphql (viewer): prints $GH_VIEWER_LOGIN (default
	#     github-actions[bot]); with $GH_VIEWER_FAIL set: exit 1
	#   listing (--paginate): prints each line of $GH_PAGES_FILE (one JSON
	#     array per page), or $GH_LIST_JSON; exits $GH_LIST_EXIT
	#   listing (no --paginate): prints $GH_LIST_JSON
	#   -X DELETE: comment ids in $GH_DELETE_403 answer HTTP 403
	#   -X POST / -X PATCH: writes the body= field to $GH_BODY and prints
	#     {"id": 99, "html_url": ...}
	#     (with $GH_WRITE_FAIL set: HTTP 422 on stderr, exit 1)
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh_calls"
	export GH_BODY="${BATS_TEST_TMPDIR}/gh_body"
	: >"$GH_CALLS"
	rm -f "$GH_BODY"
	export GH_LIST_JSON='[]'
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$GH_CALLS"
if [[ "$1 $2" == "api graphql" ]]; then
	[[ -z "${GH_VIEWER_FAIL:-}" ]] || exit 1
	printf '{"data":{"viewer":{"login":"%s","databaseId":%s}}}\n' "${GH_VIEWER_LOGIN:-github-actions[bot]}" "${GH_VIEWER_ID:-41898282}"
	exit 0
fi
args=("$@")
method=GET
for ((i = 0; i < ${#args[@]}; i++)); do
	[[ "${args[i]}" == "-X" ]] && method="${args[i + 1]}"
done
case "$method" in
DELETE)
	id="${!#}"
	id="${id##*/}"
	if [[ " ${GH_DELETE_403:-} " == *" $id "* ]]; then
		echo "gh: Resource not accessible by integration (HTTP 403)" >&2
		exit 1
	fi
	exit 0
	;;
POST | PATCH)
	for ((i = 0; i < ${#args[@]}; i++)); do
		if [[ "${args[i]}" == "-f" && "${args[i + 1]}" == body=* ]]; then
			printf '%s' "${args[i + 1]#body=}" >"$GH_BODY"
		fi
	done
	if [[ -n "${GH_WRITE_FAIL:-}" ]]; then
		echo "gh: Validation Failed (HTTP 422)" >&2
		exit 1
	fi
	printf '{"id": 99, "html_url": "https://github.com/c/99"}\n'
	exit 0
	;;
esac
if [[ " $* " == *" --paginate "* && -n "${GH_PAGES_FILE:-}" ]]; then
	cat "$GH_PAGES_FILE"
else
	printf '%s\n' "$GH_LIST_JSON"
fi
exit "${GH_LIST_EXIT:-0}"
EOF
	chmod +x "${mock_bin}/gh"
	export PATH="${mock_bin}:$PATH"
}

_post() { # body [HISTORY]
	run env \
		STEP="post" \
		EVENT_NAME="pull_request" \
		EVENT_PULL_REQUEST_HEAD_REPO_FULL_NAME="lgtm-hq/consumer" \
		BODY_FROM_INPUT="$1" \
		HISTORY="${2:-true}" \
		bash "$POSTER"
}

# _comment <id> <body> [login]: one listing element as JSON, written by
# github-actions[bot] unless a login is given.
_comment() {
	jq -cn --argjson id "$1" --arg body "$2" --arg login "${3:-github-actions[bot]}" \
		'{id: $id, user: {login: $login, id: 41898282, type: "Bot"}, body: $body}'
}

@test "post-pr-comment: history POST stamps the new comment" {
	_setup_gh_stub

	_post "first result"

	assert_success
	grep -q 'action-taken=created' "$GITHUB_OUTPUT"
	run cat "$GH_BODY"
	assert_line --index 0 "$MARKER_LINE"
	assert_line --index 1 --regexp '^<!-- lgtm-ci:history:latest sha=headsha111111 run=200 attempt=1 number=2 at=[0-9T:Z-]+ -->$'
	assert_line --index 2 "first result"
}

@test "post-pr-comment: history lists every page with per_page=100" {
	_setup_gh_stub
	export GH_PAGES_FILE="${BATS_TEST_TMPDIR}/pages"
	{
		printf '[%s]\n' "$(_comment 1 'unrelated')"
		printf '[%s]\n' "$(_comment 7 "$(printf '%s\n%s' "$MARKER_LINE" 'old result on page two')")"
	} >"$GH_PAGES_FILE"

	_post "new result"

	assert_success
	grep -q 'action-taken=updated' "$GITHUB_OUTPUT"
	run grep -c -- '--paginate .*/repos/lgtm-hq/consumer/issues/42/comments?per_page=100' "$GH_CALLS"
	assert_output "1"
	run grep -c -- '-X PATCH .*/issues/comments/7' "$GH_CALLS"
	assert_output "1"
	run cat "$GH_BODY"
	assert_output --partial "earlier run (unstamped)"
	assert_output --partial "old result on page two"
}

@test "post-pr-comment: history fails closed when the listing fails" {
	_setup_gh_stub
	export GH_LIST_JSON=""
	export GH_LIST_EXIT=1

	_post "new result"

	assert_failure
	assert_output --partial "Could not list comments"
	run grep -cE -- '-X (POST|PATCH)' "$GH_CALLS"
	assert_output "0"
}

@test "post-pr-comment: duplicate marker comments keep the stamped survivor" {
	_setup_gh_stub
	local stamped
	stamped="$(printf '%s\n%s\n%s' "$MARKER_LINE" \
		"<!-- lgtm-ci:history:latest sha=oldsha run=100 attempt=1 number=1 at=2026-11-04T00:00:00Z -->" \
		"stamped result")"
	export GH_LIST_JSON="[$(_comment 5 "$(printf '%s\nunstamped dup' "$MARKER_LINE")"),$(_comment 6 "$stamped"),$(_comment 8 "$(printf '%s\nnewest unstamped dup' "$MARKER_LINE")")]"
	export GH_DELETE_403="8"

	_post "new result"

	assert_success
	assert_output --partial "Deleted duplicate comment 5"
	assert_output --partial "::warning::Could not delete duplicate comment 8"
	run grep -c -- '-X PATCH .*/issues/comments/6' "$GH_CALLS"
	assert_output "1"
	run cat "$GH_BODY"
	assert_output --partial "run=100 attempt=1 number=1 at=2026-11-04T00:00:00Z -->"
	assert_output --partial "stamped result"
	refute_output --partial "unstamped dup"
	# Duplicates go only after the survivor was written.
	local write_line delete_line
	write_line=$(grep -n -- '^api -X PATCH ' "$GH_CALLS" | head -1 | cut -d: -f1)
	delete_line=$(grep -n -- '^api -X DELETE ' "$GH_CALLS" | head -1 | cut -d: -f1)
	assert [ -n "$write_line" ]
	assert [ -n "$delete_line" ]
	assert [ "$write_line" -lt "$delete_line" ]
}

@test "post-pr-comment: a failed write deletes no duplicate marker comment" {
	_setup_gh_stub
	local stamped
	stamped="$(printf '%s\n%s\n%s' "$MARKER_LINE" \
		"<!-- lgtm-ci:history:latest sha=oldsha run=100 attempt=1 number=1 at=2026-11-04T00:00:00Z -->" \
		"stamped result")"
	export GH_LIST_JSON="[$(_comment 5 "$(printf '%s\nunstamped dup' "$MARKER_LINE")"),$(_comment 6 "$stamped")]"
	export GH_WRITE_FAIL=1

	_post "new result"

	assert_failure
	refute_output --partial "Deleted duplicate comment"
	run grep -c -- '^api -X PATCH .*/issues/comments/6' "$GH_CALLS"
	assert_output "1"
	run grep -c -- '^api -X DELETE ' "$GH_CALLS"
	assert_output "0"
	run grep -c 'action-taken=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "post-pr-comment: duplicate marker comments without a stamp keep the newest" {
	_setup_gh_stub
	export GH_LIST_JSON="[$(_comment 5 "$(printf '%s\nolder' "$MARKER_LINE")"),$(_comment 9 "$(printf '%s\nnewer' "$MARKER_LINE")")]"

	_post "new result"

	assert_success
	assert_output --partial "Deleted duplicate comment 5"
	run grep -c -- '-X PATCH .*/issues/comments/9' "$GH_CALLS"
	assert_output "1"
}

@test "post-pr-comment: delete-on-empty removes the comment and its archive" {
	_setup_gh_stub
	export DELETE_ON_EMPTY="true"
	local archived
	archived="$(printf '%s\n%s\n%s\n\n---\n\n%s\n\n%s\n%s' "$MARKER_LINE" \
		"<!-- lgtm-ci:history:latest sha=s run=200 attempt=1 number=2 at=t -->" "latest" \
		"<details><summary>🕘 Previous runs (1)</summary>" \
		"<!-- lgtm-ci:history:start -->" "<!-- lgtm-ci:history:end -->")"
	export GH_LIST_JSON="[$(_comment 7 "$archived")]"

	_post ""

	assert_success
	assert_output --partial "Deleted comment 7"
	grep -q 'action-taken=deleted' "$GITHUB_OUTPUT"
	run grep -cE -- '-X (POST|PATCH)' "$GH_CALLS"
	assert_output "0"
}

@test "post-pr-comment: update mode without a comment still skips under history" {
	_setup_gh_stub
	export MODE="update"

	_post "new result"

	assert_success
	assert_output --partial "Skipped: no existing comment to update"
	run grep -cE -- '-X (POST|PATCH)' "$GH_CALLS"
	assert_output "0"
}

@test "post-pr-comment: without a choice earlier runs are kept, up to three (#2241)" {
	_setup_gh_stub
	local run unset_or_empty
	for unset_or_empty in "-u HISTORY -u HISTORY_LIMIT" "HISTORY= HISTORY_LIMIT="; do
		GH_LIST_JSON="[$(_comment 7 "$(printf '%s\n%s' "$MARKER_LINE" "before the upgrade")")]"
		for run in 101 102 103 104 105; do
			# shellcheck disable=SC2086 # two words each, on purpose
			run env $unset_or_empty STEP=post EVENT_NAME=pull_request GITHUB_RUN_ID="$run" \
				EVENT_PULL_REQUEST_HEAD_REPO_FULL_NAME=lgtm-hq/consumer \
				BODY_FROM_INPUT="result of $run" bash "$POSTER"
			assert_success
			assert_output --partial "Updated comment 99"
			GH_LIST_JSON="[$(_comment 7 "$(cat "$GH_BODY")")]"
			[[ "$run" != 101 ]] || grep -qF "before the upgrade" "$GH_BODY"
		done
		run cat "$GH_BODY"
		assert_line --index 2 "result of 105"
		assert_line "<details><summary>🕘 Previous runs (3)</summary>"
		assert_equal "$(_entry_runs "$output")" "104,103,102"
	done
	run grep -cE -- '-X (POST|DELETE)' "$GH_CALLS"
	assert_output "0"
}

# The bash of this system when it is macOS's 3.2, first on PATH as on a Mac runner.
_old_bash_first() {
	# shellcheck disable=SC2016 # the old bash expands it
	/bin/bash -c '((BASH_VERSINFO[0] < 4))' || skip "/bin/bash is not older than 4"
	mkdir -p "${BATS_TEST_TMPDIR}/old"
	ln -s /bin/bash "${BATS_TEST_TMPDIR}/old/bash"
	export PATH="${BATS_TEST_TMPDIR}/old:$PATH"
}

@test "post-pr-comment: old bash keeps earlier runs as the new one does (#2241)" {
	_setup_gh_stub
	local run new="" kind
	export LGTM_CI_HISTORY_NOW=2027-01-01T00:00:00Z
	for kind in new old; do
		[[ "$kind" == new ]] || _old_bash_first
		export GH_LIST_JSON='[]'
		for run in 101 102 103 102 104 105; do
			export GITHUB_RUN_ID="$run" HISTORY_SUMMARY="run <$run>"
			_post "$(printf '%s\n' "## Result $run" "<details><summary>in</summary>" "é 🕘" "</details>" "" "---" "")"
			assert_success
			refute_output --partial "unbound variable"
			GH_LIST_JSON="[$(_comment 7 "$(cat "$GH_BODY")")]"
		done
		[[ "$kind" == old ]] || new="$(cat "$GH_BODY")"
	done
	assert_equal "$(cat "$GH_BODY")" "$new"
	assert_equal "$(_entry_runs "$new")" "104,103,102"
}

@test "post-pr-comment: the scripts use nothing that the bash of macOS lacks (#2241)" {
	# The test above runs only where that bash is; this one runs everywhere.
	run grep -nE '^[^#]*(mapfile|readarray|declare -[a-zA-Z]*A|local -n|\[-[0-9]+\]|\$\{[A-Za-z_0-9]+(,,?|\^\^?)[^}]*\}|\|&|&>>)' "$POSTER" "$HELPER"
	assert_failure
	assert_output ""
}

@test "post-pr-comment-history: an earlier run without a number or commit says neither (#2241)" {
	_advance 99 1 unknown "first body"
	_compose 200 1 bbbbbbbbbbbb "second body"
	assert_success
	assert_output --partial '<details><summary>Run · 2026-11-05T12:00:00Z · <a href="https://github.com/lgtm-hq/consumer/actions/runs/99/attempts/1">workflow run</a></summary>'
}

@test "post-pr-comment: an invalid history-limit deletes nothing (#2241)" {
	_setup_gh_stub
	export DELETE_ON_EMPTY="true" GH_LIST_JSON
	GH_LIST_JSON="[$(_comment 7 "$(printf '%s\n%s' "$MARKER_LINE" "old")")]"
	local limit
	for limit in 1000000000 lots -1; do
		HISTORY_LIMIT="$limit" _post ""

		assert_failure
		assert_output --partial "::error::post-pr-comment: HISTORY_LIMIT must be a non-negative integer of at most nine digits, got '${limit}'; nothing is deleted"
	done
	run grep -cE -- '-X (POST|PATCH|DELETE)' "$GH_CALLS"
	assert_output "0"
	HISTORY_LIMIT=lots _post "" false
	assert_success
	assert_output --partial "Deleted comment 7"
}

@test "post-pr-comment: HISTORY=false is unchanged byte for byte" {
	_setup_gh_stub
	local archived
	archived="$(printf '%s\n%s\n%s' "$MARKER_LINE" \
		"<!-- lgtm-ci:history:latest sha=s run=100 attempt=1 number=1 at=t -->" "old")"
	export GH_LIST_JSON="[$(_comment 7 "$archived")]"

	_post "new result" false

	assert_success
	grep -q 'action-taken=updated' "$GITHUB_OUTPUT"
	# Identity, every page of the listing, then one PATCH (#1674).
	run cat "$GH_CALLS"
	assert_line --index 0 --partial "api graphql -f query="
	assert_line --index 1 "api --paginate -H Accept: application/vnd.github+json /repos/lgtm-hq/consumer/issues/42/comments?per_page=100"
	assert_line --index 2 --partial "api -X PATCH -H Accept: application/vnd.github+json /repos/lgtm-hq/consumer/issues/comments/7 -f body="
	run grep -c '^api ' "$GH_CALLS"
	assert_output "3"
	assert_equal "$(cat "$GH_BODY")" "$(printf '%s\n%s' "$MARKER_LINE" "new result")"
}
