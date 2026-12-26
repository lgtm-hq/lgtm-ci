#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: What report-release-failure.sh accepts and matches (#1768, #1712):
#          the release tag pattern, sanitised job and step names, and acting
#          only on an exact title or tracking key.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/release/report-release-failure.sh"
TITLE="fix(release): tag publish failed: v1.2.3 (publish-python-release)"
KEY="release-failure:publish-python-release:v1.2.3"

setup() {
	setup_temp_dir
	save_path
	export PROJECT_ROOT
	export GH_TOKEN=test-token
	export GITHUB_REPOSITORY=lgtm-hq/lgtm-ci
	export GITHUB_RUN_ID=12345
	export GITHUB_SHA=abc123def456
	export WORKFLOW_KEY=publish-python-release
	export RELEASE_TAG=v1.2.3
	export CHANNELS_JSON='{"npm":{"result":"failure"}}'
	export CALLS="${BATS_TEST_TMPDIR}/calls"
	export BODY="${BATS_TEST_TMPDIR}/issue-body.md"
	export SEARCH_LISTING="[]" PLAIN_LISTING="[]" RUN_JOBS=""
	: >"$CALLS"
	_mock_gh
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Searches answer $SEARCH_LISTING, the listing without --search answers
# $PLAIN_LISTING, and `run view` answers $RUN_JOBS. Every call is logged.
_mock_gh() {
	mock_command_multi "gh" '
		*) echo "$*" >>"$CALLS" ;;&
		*"issue list"*--search*) echo "$SEARCH_LISTING" ;;
		*"issue list"*) echo "$PLAIN_LISTING" ;;
		*"run view"*) echo "$RUN_JOBS" ;;
		*"label list"*) echo release ;;
		*"issue create"*)
			while [[ $# -gt 0 ]]; do
				[[ "$1" != --body-file ]] || cp "$2" "$BODY"
				shift
			done
			echo "https://github.com/lgtm-hq/lgtm-ci/issues/90" ;;
		*"issue comment"* | *"issue close"*) echo ok ;;
		*) exit 1 ;;
	'
}

readonly BOT_AUTHOR='{"is_bot":true,"login":"app/github-actions"}'

# One listed issue: number, title, body, author (default: the notifiers' bot).
_issue() {
	jq -nc --argjson number "$1" --arg title "$2" --arg body "${3:-}" \
		--argjson author "${4:-$BOT_AUTHOR}" \
		'{number: $number, title: $title, body: $body, author: $author}'
}

# Near matches of the v1.2.3 issue: a longer tag in the title and in the key.
_near_matches() {
	local rc_title="fix(release): tag publish failed: v1.2.3-rc.1 (publish-python-release)"
	printf '[%s,%s]' \
		"$(_issue 11 "$rc_title" "**Tracking key:** \`${KEY}-rc.1\`")" \
		"$(_issue 12 "Re: ${TITLE}" "see \`${KEY}\` for context")"
}

@test "release tag: a tag outside the pattern is refused before any call" {
	local tag command
	local too_long
	too_long="v$(printf '1%.0s' {1..128})"
	for tag in 'v1.0.0"' 'v1.0.0`id`' 'v1.0.0@someone' '@scope/pkg@1.0.0' \
		'v1.0.0 in:body' 'v1#2' '-v1' $'v1\nv2' 'vé' "$too_long"; do
		for command in classify_release_failure notify_release_failure close_release_failure; do
			export RELEASE_TAG="$tag"
			run bash "$SCRIPT" "$command"
			assert_failure
			assert_output --partial "RELEASE_TAG refused"
			[[ "$output" != *"$tag"* ]]
		done
	done
	[[ ! -s "$CALLS" ]]
}

@test "release tag: an empty tag is refused by classify" {
	export RELEASE_TAG=""
	run bash "$SCRIPT" classify_release_failure
	assert_failure
	assert_output --partial "RELEASE_TAG is required"
	[[ ! -s "$CALLS" ]]
}

@test "release tag: ordinary tags pass" {
	local tag
	export CHANNELS_JSON='{"npm":{"result":"success"}}'
	for tag in v1.2.3 1.2.3 v1.2.3-rc.1+build.5 crate/v1.2.3 my_pkg-v0.1.0 2026.12.25; do
		export RELEASE_TAG="$tag"
		run bash "$SCRIPT" classify_release_failure
		assert_success
		assert_output --partial "success"
	done
}

@test "issue match: a near match is never commented on" {
	SEARCH_LISTING="$(_near_matches)"
	export SEARCH_LISTING PLAIN_LISTING="$SEARCH_LISTING"

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "Created release failure issue"
	run grep -F "issue comment" "$CALLS"
	assert_failure
}

@test "issue match: a near match is never closed" {
	SEARCH_LISTING="$(_near_matches)"
	export SEARCH_LISTING PLAIN_LISTING="$SEARCH_LISTING"

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "nothing to close"
	run grep -F "issue close" "$CALLS"
	assert_failure
}

@test "issue match: the exact title wins over hits ranked before it" {
	SEARCH_LISTING="$(jq -c --argjson exact "$(_issue 13 "$TITLE")" '. + [$exact]' <<<"$(_near_matches)")"
	export SEARCH_LISTING

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "Closed release failure issue #13"
}

@test "issue match: a retitled issue is found by its exact tracking key line" {
	SEARCH_LISTING="[$(_issue 14 "renamed by hand" $'intro\r\n**Tracking key:** `'"$KEY"$'`\r\n')]"
	export SEARCH_LISTING

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "Closed release failure issue #14"
}

@test "issue match: search index lag does not hide a filed issue" {
	PLAIN_LISTING="[$(_issue 15 "$TITLE")]"
	export PLAIN_LISTING

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "Updated release failure issue #15"
	run grep -F "issue create" "$CALLS"
	assert_failure
}

@test "failed steps: job and step names are sanitised" {
	RUN_JOBS="$(jq -nc '{jobs: [
		{name: "build @someone", conclusion: "failure",
			steps: [{name: "run `x` for #12", conclusion: "failure"},
				{name: "ok", conclusion: "success"}]},
		{name: "[link](https://e.example)", conclusion: "failure", steps: []},
		{name: "green", conclusion: "success", steps: []}]}')"
	export RUN_JOBS

	run bash "$SCRIPT" notify_release_failure
	assert_success
	run cat "$BODY"
	assert_output --partial '- **Job:** build @&#8203;someone'
	assert_output --partial '**Step:** run \`x\` for \#&#8203;12'
	assert_output --partial '- **Job:** \[link\](https&#8203;://e.example)'
	assert_output --partial '**Step:** unavailable'
	refute_output --partial '@someone'
	refute_output --partial 'green'
}

@test "failed steps: unreadable job data leaves the details out" {
	export RUN_JOBS="not json @someone"

	run bash "$SCRIPT" notify_release_failure
	assert_success
	run cat "$BODY"
	assert_output --partial "Failed job and step details unavailable. See the run logs."
	refute_output --partial "@someone"
}

# Issues carrying the exact title and tracking key that no notifier filed.
_hijack_listing() {
	local body="**Tracking key:** \`${KEY}\`"
	printf '[%s,%s,%s,%s,%s]' \
		"$(_issue 21 "$TITLE" "$body" '{"is_bot":false,"login":"someone"}')" \
		"$(_issue 22 "$TITLE" "$body" '{"is_bot":false,"login":"app/github-actions"}')" \
		"$(_issue 23 "$TITLE" "$body" '{"is_bot":true,"login":"app/another-bot"}')" \
		"$(_issue 24 "$TITLE" "$body" '{"login":"app/github-actions"}')" \
		"$(_issue 25 "renamed by hand" "$body" 'null')"
}

@test "issue author: another author's exact match is never commented on (#2051)" {
	SEARCH_LISTING="$(_hijack_listing)"
	export SEARCH_LISTING PLAIN_LISTING="$SEARCH_LISTING"

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_output --partial "Created release failure issue"
	run grep -F "issue comment" "$CALLS"
	assert_failure
}

@test "issue author: another author's exact match is never closed (#2051)" {
	SEARCH_LISTING="$(_hijack_listing)"
	export SEARCH_LISTING PLAIN_LISTING="$SEARCH_LISTING"

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "nothing to close"
	run grep -F "issue close" "$CALLS"
	assert_failure
}

@test "issue author: the bot's issue wins over copies listed before it (#2051)" {
	SEARCH_LISTING="$(jq -c --argjson bot "$(_issue 26 "$TITLE")" '. + [$bot]' <<<"$(_hijack_listing)")"
	export SEARCH_LISTING

	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_output --partial "Closed release failure issue #26"
}

@test "issue author: only the searches filter by app (#2051)" {
	run bash "$SCRIPT" close_release_failure
	assert_success
	assert_equal "2" "$(grep -c -- "issue list .*--app github-actions --search" "$CALLS")"
	assert_equal "1" "$(grep "issue list" "$CALLS" | grep -vc -- "--app")"
}

# Listings that are not exactly one JSON array, NUL separated. Where it can,
# each holds an issue that would match if the documents were read one by one.
_bad_listings() {
	local match
	match="[$(_issue 31 "$TITLE")]"
	printf '%s\0' "[] ${match}" "${match}${match}" "${match} not-json" \
		"{\"items\":${match}}" "{}" "" "[\"${TITLE}\"]"
}

@test "issue listing: a malformed or concatenated listing is never acted on (#2051)" {
	local listing
	while IFS= read -r -d '' listing; do
		export SEARCH_LISTING="$listing" PLAIN_LISTING="$listing"
		: >"$CALLS"

		run bash "$SCRIPT" close_release_failure
		assert_success
		assert_output --partial "leaving it open"

		run bash "$SCRIPT" notify_release_failure
		assert_failure
		assert_output --partial "Could not search for existing release failure issues"
		run grep -E "issue (close|comment|create)" "$CALLS"
		assert_failure
	done < <(_bad_listings)
}

@test "channels: concatenated documents never read as success (#2051)" {
	local failed='{"npm":{"result":"failure"}}'
	local passed='{"npm":{"result":"success"}}'
	local payload
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	for payload in "${failed} ${passed}" "${failed}${passed}" "${passed}"$'\n'"${passed}" \
		'[{"name":"npm","result":"failure"}] [{"name":"npm","result":"success"}]' \
		"${passed} not-json" ' '; do
		export CHANNELS_JSON="$payload"
		: >"$GITHUB_OUTPUT"
		run bash "$SCRIPT" classify_release_failure
		assert_success
		assert_file_contains_literal "$GITHUB_OUTPUT" "verdict=failure"
		assert_file_contains_literal "$GITHUB_OUTPUT" "reason=channels-invalid"
	done
}

@test "channels: a concatenated payload is not rendered as channel rows (#2051)" {
	export CHANNELS_JSON='{"npm":{"result":"failure"}} {"npm":{"result":"success"}}'

	run bash "$SCRIPT" notify_release_failure
	assert_success
	assert_file_contains_literal "$BODY" "unparseable channel payload"
	run grep -F "| npm |" "$BODY"
	assert_failure
}

# Payloads jq reads as success that the strict parse refuses, NUL separated.
_lenient_payloads() {
	local ok='"result":"success"'
	local bad='"result":"failure"'
	printf '%s\0' \
		"{\"npm\":{${ok},\"probe\":NaN}}" \
		"{\"npm\":{${ok},\"probe\":Infinity}}" \
		"{\"npm\":{${ok},\"probe\":-Infinity}}" \
		"{\"npm\":{${ok},\"probe\":01}}" \
		"[{\"name\":\"npm\",${ok},\"probe\":NaN}]" \
		"{\"npm\":{${bad},${ok}}}" \
		"[{\"name\":\"npm\",${bad},${ok}}]" \
		"{\"npm\":{${bad}},\"npm\":{${ok}}}" \
		"{\"npm\":{${bad}},\"\\u006epm\":{${ok}}}" \
		"{\"npm\":{${ok},\"outputs\":{\"a\":\"1\",\"a\":\"2\"}}}" \
		"{\"\\udc00\":{${bad}},\"\\udc01\":{${ok}}}"
}

@test "channels: non-standard JSON and repeated names never read as success (#2051)" {
	local payload
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	while IFS= read -r -d '' payload; do
		export CHANNELS_JSON="$payload"
		: >"$GITHUB_OUTPUT"
		run bash "$SCRIPT" classify_release_failure
		assert_success
		assert_file_contains_literal "$GITHUB_OUTPUT" "verdict=failure"
		assert_file_contains_literal "$GITHUB_OUTPUT" "reason=channels-invalid"
	done < <(_lenient_payloads)
}

@test "channels: a lone surrogate in a string value never reads as success (#2051)" {
	local ok='"result":"success"'
	local payload
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	for payload in \
		"[{\"name\":\"\\udc00\",${ok}}]" \
		"[{\"name\":\"\\ud800\",${ok}}]" \
		"{\"npm\":{${ok},\"url\":\"a\\udfffb\"}}" \
		"{\"npm\":{${ok},\"outputs\":{\"note\":\"\\udc00\"}}}" \
		"[{\"name\":\"npm\",${ok},\"outputs\":{\"notes\":[\"a\",[\"\\udbff\"]]}}]" \
		"{\"npm\":{${ok},\"outputs\":[{\"\\udc00\":1}]}}" \
		"{\"npm\":{${ok},\"probe\":\"\\udc00\\ud800\"}}"; do
		export CHANNELS_JSON="$payload"
		: >"$GITHUB_OUTPUT"
		rm -f "$BODY"

		run bash "$SCRIPT" classify_release_failure
		assert_success
		assert_file_contains_literal "$GITHUB_OUTPUT" "verdict=failure"
		assert_file_contains_literal "$GITHUB_OUTPUT" "reason=channels-invalid"

		run bash "$SCRIPT" notify_release_failure
		assert_success
		assert_file_contains_literal "$BODY" "unparseable channel payload"
	done
}

@test "channels: a valid surrogate pair is still accepted (#2051)" {
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export CHANNELS_JSON='[{"name":"\ud83d\ude00","result":"success","outputs":{"\ud83d\ude00":["\udbff\udfff"]}}]'

	run bash "$SCRIPT" classify_release_failure
	assert_success
	assert_file_contains_literal "$GITHUB_OUTPUT" "verdict=success"
}

@test "channels: an escaped spelling of result is a repeated name (#2051)" {
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	export CHANNELS_JSON='{"npm":{"result":"failure","\u0072esult":"success"}}'

	run bash "$SCRIPT" classify_release_failure
	assert_success
	assert_file_contains_literal "$GITHUB_OUTPUT" "verdict=failure"
	assert_file_contains_literal "$GITHUB_OUTPUT" "reason=channels-invalid"
}

@test "channels: a refused payload is filed without channel rows (#2051)" {
	local payload
	while IFS= read -r -d '' payload; do
		export CHANNELS_JSON="$payload"
		rm -f "$BODY"
		run bash "$SCRIPT" notify_release_failure
		assert_success
		assert_output --partial "Created release failure issue"
		assert_file_contains_literal "$BODY" "unparseable channel payload"
		run grep -F "| npm |" "$BODY"
		assert_failure
	done < <(_lenient_payloads)
}
