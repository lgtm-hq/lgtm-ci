#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for create-signed-commit.sh (GraphQL createCommitOnBranch)

load "../../../helpers/common"
load "../../../helpers/github_env"

SCRIPT="${PROJECT_ROOT}/scripts/ci/git/create-signed-commit.sh"
BASE_SHA="deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
HEAD_SHA="c0ffeec0ffeec0ffeec0ffeec0ffeec0ffeec0ff"
# oid returned by the mock createCommitOnBranch response
NEW_OID="abc123abc123abc123abc123abc123abc123abc1"

# Recording gh mock:
#   - logs every invocation (one line of args) to MOCK_GH_LOG
#   - graphql: saves stdin to MOCK_GH_GRAPHQL_PAYLOAD and prints
#     MOCK_GRAPHQL_RESPONSE (default: a successful commit)
#   - branches/<name>: prints MOCK_BRANCH_SHA, or 404s when
#     MOCK_BRANCH_EXISTS=false
#   - target ref move (PATCH, or create of a non-temp ref): fails when
#     MOCK_MOVE_FAIL=true
#   - branches lookup: HTTP 500 when MOCK_BRANCH_LOOKUP_FAIL=true; after a
#     PATCH it prints MOCK_BRANCH_SHA_AFTER_MOVE when that is set
#   - branches lookup: from the second lookup on, prints
#     MOCK_BRANCH_SHA_LATER when that is set (a push in between)
#   - -X DELETE: succeeds (reset cleanup of the temporary branch)
#   - pulls list: applies the --jq filter to MOCK_PRS_JSON (REST shape,
#     default none); HTTP 500 when MOCK_PRS_FAIL=true
#   - repo lookup (--jq .default_branch): prints MOCK_DEFAULT_BRANCH (main),
#     or HTTP 500 when MOCK_DEFAULT_BRANCH_FAIL=true
_mock_gh() {
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cat >"${mock_bin}/gh" <<'MOCK'
#!/usr/bin/env bash
echo "$*" >>"$MOCK_GH_LOG"
args=" $* "
if [[ "$args" == *" graphql "* ]]; then
	cat >"$MOCK_GH_GRAPHQL_PAYLOAD"
	printf '%s\n' "${MOCK_GRAPHQL_RESPONSE:-{\"data\":{\"createCommitOnBranch\":{\"commit\":{\"oid\":\"abc123abc123abc123abc123abc123abc123abc1\",\"url\":\"https://github.com/o/r/commit/abc123\"}}}}}"
	exit "${MOCK_GRAPHQL_EXIT:-0}"
fi
if [[ "$args" == *"--jq .default_branch"* ]]; then
	if [[ "${MOCK_DEFAULT_BRANCH_FAIL:-false}" == "true" ]]; then
		echo "gh: Server Error (HTTP 500)" >&2
		exit 1
	fi
	echo "${MOCK_DEFAULT_BRANCH:-main}"
	exit 0
fi
if [[ "$args" == *"/pulls?"* ]]; then
	if [[ "${MOCK_PRS_FAIL:-false}" == "true" ]]; then
		echo "gh: Server Error (HTTP 500)" >&2
		exit 1
	fi
	for ((i = 1; i < $#; i++)); do
		next=$((i + 1))
		[[ "${!i}" == "--jq" ]] && filter="${!next}"
	done
	jq -r "$filter" <<<"${MOCK_PRS_JSON:-[]}"
	exit $?
fi
if [[ "$args" == *"/branches/"* ]]; then
	if [[ "${MOCK_BRANCH_LOOKUP_FAIL:-false}" == "true" ]]; then
		echo "gh: Server Error (HTTP 500)" >&2
		exit 1
	fi
	if [[ "${MOCK_BRANCH_EXISTS:-true}" != "true" ]]; then
		echo "gh: Branch not found (HTTP 404)" >&2
		exit 1
	fi
	lookups=$(($(cat "${MOCK_GH_LOG}.lookups" 2>/dev/null || echo 0) + 1))
	echo "$lookups" >"${MOCK_GH_LOG}.lookups"
	if [[ -n "${MOCK_BRANCH_SHA_AFTER_MOVE:-}" && -f "${MOCK_GH_LOG}.moved" ]]; then
		echo "${MOCK_BRANCH_SHA_AFTER_MOVE}"
	elif [[ -n "${MOCK_BRANCH_SHA_LATER:-}" && "$lookups" -gt 1 ]]; then
		echo "${MOCK_BRANCH_SHA_LATER}"
	else
		echo "${MOCK_BRANCH_SHA}"
	fi
	exit 0
fi
if [[ "$args" == *" -X DELETE "* ]]; then
	echo '{}'
	exit 0
fi
if [[ "$args" == *" -X PATCH "* ]]; then
	touch "${MOCK_GH_LOG}.moved"
	if [[ "${MOCK_MOVE_FAIL:-false}" == "true" ]]; then
		echo "gh: Reference update failed (HTTP 422)" >&2
		exit 1
	fi
	echo '{}'
	exit 0
fi
if [[ "$args" == *"/git/refs "* ]]; then
	if [[ "${MOCK_MOVE_FAIL:-false}" == "true" && "$args" != *"refs/heads/signed-commit-tmp/"* ]]; then
		echo "gh: Reference already exists (HTTP 422)" >&2
		exit 1
	fi
	echo '{}'
	exit 0
fi
echo "unexpected gh call: $*" >&2
exit 2
MOCK
	chmod +x "${mock_bin}/gh"
	export PATH="${mock_bin}:$PATH"
}

setup() {
	setup_temp_dir
	setup_github_env
	_mock_gh
	export MOCK_GH_LOG="${BATS_TEST_TMPDIR}/gh.log"
	export MOCK_GH_GRAPHQL_PAYLOAD="${BATS_TEST_TMPDIR}/graphql-payload.json"
	export MOCK_BRANCH_SHA="$HEAD_SHA"
	: >"$MOCK_GH_LOG"
	export GITHUB_REPOSITORY="lgtm-hq/example"
	export GH_TOKEN="test-token"

	WORK="${BATS_TEST_TMPDIR}/work"
	mkdir -p "$WORK/Formula"
	printf 'class Lintro < Formula\n  version "1.2.3"\nend\n' >"$WORK/Formula/lintro.rb"
	cd "$WORK"
}

teardown() {
	teardown_github_env
	teardown_temp_dir
}

_input() {
	jq -c '.variables.input' "$MOCK_GH_GRAPHQL_PAYLOAD"
}

# =============================================================================
# append mode
# =============================================================================

@test "create-signed-commit: append sets expectedHeadOid and never touches git/refs" {
	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "chore(deps): pin digest" \
		--file "Formula/lintro.rb"

	assert_success
	assert_output --partial "commit-sha=abc123abc123abc123abc123abc123abc123abc1"
	assert_output --partial "commit-url=https://github.com/o/r/commit/abc123"

	[ "$(_input | jq -r '.expectedHeadOid')" = "$HEAD_SHA" ]
	[ "$(_input | jq -r '.branch.branchName')" = "renovate/foo" ]
	[ "$(_input | jq -r '.branch.repositoryNameWithOwner')" = "lgtm-hq/example" ]
	[ "$(_input | jq -r '.message.headline')" = "chore(deps): pin digest" ]
	[ "$(_input | jq -r '.message | has("body")')" = "false" ]

	run grep -F "git/refs" "$MOCK_GH_LOG"
	assert_failure
	run grep -F -- "-X PATCH" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: append is the default mode" {
	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_success
	run grep -F "repos/lgtm-hq/example/branches/renovate/foo" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: append fails clearly when branch is missing" {
	export MOCK_BRANCH_EXISTS="false"

	run bash "$SCRIPT" \
		--branch "renovate/gone" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "Branch renovate/gone does not exist in lgtm-hq/example"
	[ ! -f "$MOCK_GH_GRAPHQL_PAYLOAD" ]
}

@test "create-signed-commit: append fails when branch head moved" {
	export MOCK_BRANCH_SHA="1111111111111111111111111111111111111111"

	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "head moved: expected ${HEAD_SHA}, found 1111111111111111111111111111111111111111"
	[ ! -f "$MOCK_GH_GRAPHQL_PAYLOAD" ]
}

@test "create-signed-commit: append requires --expected-head" {
	run bash "$SCRIPT" --branch "b" --message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "append mode requires --expected-head"
}

@test "create-signed-commit: append rejects --base" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --base "$BASE_SHA" \
		--message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "--base is only valid with --mode reset"
}

# =============================================================================
# reset mode
# =============================================================================

@test "create-signed-commit: reset commits on a temporary branch, then creates the target at the commit" {
	export MOCK_BRANCH_EXISTS="false"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_success
	assert_output --partial "Created branch homebrew/lintro-1.2.3 at ${NEW_OID}"
	# temporary branch created at base, and the commit targets it
	run grep -qE "api repos/lgtm-hq/example/git/refs -f ref=refs/heads/signed-commit-tmp/[^ ]+ -f sha=${BASE_SHA}" "$MOCK_GH_LOG"
	assert_success
	[[ "$(_input | jq -r '.branch.branchName')" == signed-commit-tmp/* ]]
	[ "$(_input | jq -r '.expectedHeadOid')" = "$BASE_SHA" ]
	# target created directly at the new commit, never at base
	run grep -qF "api repos/lgtm-hq/example/git/refs -f ref=refs/heads/homebrew/lintro-1.2.3 -f sha=${NEW_OID}" "$MOCK_GH_LOG"
	assert_success
	run grep -F "refs/heads/homebrew/lintro-1.2.3 -f sha=${BASE_SHA}" "$MOCK_GH_LOG"
	assert_failure
	# temporary branch cleaned up
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: reset moves an existing branch straight to the new commit" {
	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_success
	assert_output --partial "Moved branch homebrew/lintro-1.2.3 from ${HEAD_SHA} to ${NEW_OID}"
	run grep -qF \
		"api -X PATCH repos/lgtm-hq/example/git/refs/heads/homebrew/lintro-1.2.3 -f sha=${NEW_OID} -F force=true" \
		"$MOCK_GH_LOG"
	assert_success
	run grep -F "refs/heads/homebrew/lintro-1.2.3 -f sha=${BASE_SHA}" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: reset does not overwrite a push made while the commit was created" {
	export MOCK_BRANCH_SHA_LATER="feedfacefeedfacefeedfacefeedfacefeedface"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "moved from ${HEAD_SHA} to feedfacefeedfacefeedfacefeedfacefeedface while the commit was made"
	run grep -F -- "-X PATCH" "$MOCK_GH_LOG"
	assert_failure
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

_reset_with_pr_base() {
	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--require-pr-base main \
		--message "msg" \
		--file "Formula/lintro.rb"
}

_pr_into() {
	printf '{"number":%s,"base":{"ref":"%s"},"head":{"ref":"homebrew/lintro-1.2.3"}}' "$1" "$2"
}

@test "create-signed-commit: --require-pr-base moves the branch when its PRs target that base" {
	export MOCK_PRS_JSON="[$(_pr_into 7 main)]"

	_reset_with_pr_base

	assert_success
	assert_output --partial "Moved branch homebrew/lintro-1.2.3 from ${HEAD_SHA} to ${NEW_OID}"
	# Asked after the commit was made, and before the head is read for the move.
	local commit_line list_line head_line move_line
	commit_line=$(grep -n -- "graphql" "$MOCK_GH_LOG" | cut -d: -f1)
	list_line=$(grep -n -- "/pulls?state=open&head=lgtm-hq%3Ahomebrew%2Flintro-1.2.3&" "$MOCK_GH_LOG" | cut -d: -f1)
	head_line=$(grep -n -- "/branches/" "$MOCK_GH_LOG" | tail -n 1 | cut -d: -f1)
	move_line=$(grep -n -- "-X PATCH" "$MOCK_GH_LOG" | cut -d: -f1)
	[ "$commit_line" -lt "$list_line" ]
	[ "$list_line" -lt "$head_line" ]
	[ "$head_line" -lt "$move_line" ]
}

@test "create-signed-commit: --require-pr-base keeps a branch a PR into another base uses" {
	export MOCK_PRS_JSON="[$(_pr_into 7 main),$(_pr_into 8 release/1.x)]"

	_reset_with_pr_base

	assert_failure
	assert_output --partial "used by an open pull request into another base than main (#8); it was not moved"
	run grep -F -- "-X PATCH" "$MOCK_GH_LOG"
	assert_failure
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: --require-pr-base keeps the branch when the PRs cannot be listed" {
	export MOCK_PRS_FAIL=true

	_reset_with_pr_base

	assert_failure
	assert_output --partial "Failed to list the open pull requests from homebrew/lintro-1.2.3"
	run grep -F -- "-X PATCH" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: --require-pr-base is refused in append mode or without a name" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --require-pr-base main \
		--message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "--require-pr-base is only valid with --mode reset"

	run bash "$SCRIPT" --mode reset --branch "b" --base "$BASE_SHA" --require-pr-base "" \
		--message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "--require-pr-base requires a branch name"
	[ ! -s "$MOCK_GH_LOG" ]
}

@test "create-signed-commit: reset refuses a branch that is not at --expected-head" {
	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--expected-head "feedfacefeedfacefeedfacefeedfacefeedface" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "head moved: expected feedfacefeedfacefeedfacefeedfacefeedface, found ${HEAD_SHA}"
	run grep -E "graphql|git/refs" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: reset with --expected-head none refuses an existing branch" {
	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--expected-head none \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "expected none, found ${HEAD_SHA}"
}

@test "create-signed-commit: reset leaves the target untouched when the commit fails" {
	export MOCK_GRAPHQL_RESPONSE='{"errors":[{"message":"boom"}]}'

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "boom"
	assert_output --partial "homebrew/lintro-1.2.3 was not changed"
	run grep -F "refs/heads/homebrew/lintro-1.2.3" "$MOCK_GH_LOG"
	assert_failure
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: reset fails and reports when the target move fails" {
	export MOCK_MOVE_FAIL="true"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "could not be moved to it; homebrew/lintro-1.2.3 is at ${HEAD_SHA}"
	refute_output --partial "commit-sha="
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: reset treats a failed move as success when the branch is already at the commit" {
	export MOCK_MOVE_FAIL="true"
	export MOCK_BRANCH_SHA_AFTER_MOVE="$NEW_OID"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_success
	assert_output --partial "treating it as moved"
	assert_output --partial "commit-sha=${NEW_OID}"
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: reset fails and reports when a new target cannot be created" {
	export MOCK_BRANCH_EXISTS="false"
	export MOCK_MOVE_FAIL="true"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "could not be moved to it"
	refute_output --partial "commit-sha="
	run grep -qE "api -X DELETE repos/lgtm-hq/example/git/refs/heads/signed-commit-tmp/" "$MOCK_GH_LOG"
	assert_success
}

@test "create-signed-commit: reset aborts before creating any ref when the branch lookup errors" {
	export MOCK_BRANCH_LOOKUP_FAIL="true"

	run bash "$SCRIPT" \
		--mode reset \
		--branch "homebrew/lintro-1.2.3" \
		--base "$BASE_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "Failed to look up branch homebrew/lintro-1.2.3"
	run grep -F "git/refs" "$MOCK_GH_LOG"
	assert_failure
	run grep -F "graphql" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: reset refuses the default branch" {
	export MOCK_DEFAULT_BRANCH="main"

	run bash "$SCRIPT" --mode reset --branch "main" --base "$BASE_SHA" --message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "Refusing to reset main: it is the default branch of lgtm-hq/example"
	run grep -F "git/refs" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: reset aborts when the default branch cannot be read" {
	export MOCK_DEFAULT_BRANCH_FAIL="true"

	run bash "$SCRIPT" --mode reset --branch "homebrew/lintro-1.2.3" --base "$BASE_SHA" --message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "Failed to read the default branch of lgtm-hq/example"
	run grep -F "git/refs" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: reset requires --base" {
	run bash "$SCRIPT" --mode reset --branch "b" --message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "reset mode requires --base"
}

@test "create-signed-commit: rejects invalid mode" {
	run bash "$SCRIPT" --mode rebase --branch "b" --message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "Invalid --mode: rebase"
}

@test "create-signed-commit: rejects abbreviated SHAs" {
	run bash "$SCRIPT" --branch "b" --expected-head "deadbee" --message "msg" \
		--file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "must be a full lowercase commit SHA"
}

# =============================================================================
# File changes and message
# =============================================================================

@test "create-signed-commit: additions base64-encode working-tree contents" {
	printf '\x00\x01binary\xff\n' >"$WORK/blob.bin"
	head -c 200000 /dev/zero | tr '\0' 'x' >"$WORK/large.txt"

	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb" \
		--file "blob.bin" \
		--file "large.txt"

	assert_success
	[ "$(_input | jq -r '.fileChanges.additions | length')" = "3" ]
	[ "$(_input | jq -r '.fileChanges.additions[0].path')" = "Formula/lintro.rb" ]
	_input | jq -r '.fileChanges.additions[0].contents' | base64 -d >"${BATS_TEST_TMPDIR}/decoded0"
	cmp "${BATS_TEST_TMPDIR}/decoded0" "$WORK/Formula/lintro.rb"
	_input | jq -r '.fileChanges.additions[1].contents' | base64 -d >"${BATS_TEST_TMPDIR}/decoded1"
	cmp "${BATS_TEST_TMPDIR}/decoded1" "$WORK/blob.bin"
	_input | jq -r '.fileChanges.additions[2].contents' | base64 -d >"${BATS_TEST_TMPDIR}/decoded2"
	cmp "${BATS_TEST_TMPDIR}/decoded2" "$WORK/large.txt"
	[ "$(_input | jq -r '.fileChanges | has("deletions")')" = "false" ]
}

@test "create-signed-commit: deletions are included" {
	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--file "Formula/lintro.rb" \
		--delete "old/one.txt" \
		--delete "old/two.txt"

	assert_success
	[ "$(_input | jq -c '.fileChanges.deletions')" = '[{"path":"old/one.txt"},{"path":"old/two.txt"}]' ]
}

@test "create-signed-commit: deletions alone are enough to commit" {
	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "msg" \
		--delete "old/one.txt"

	assert_success
	[ "$(_input | jq -r '.fileChanges | has("additions")')" = "false" ]
}

@test "create-signed-commit: body is sent with the headline" {
	run bash "$SCRIPT" \
		--branch "renovate/foo" \
		--expected-head "$HEAD_SHA" \
		--message "chore: headline" \
		--body $'Line one\n\nLine "two" with $dollar' \
		--file "Formula/lintro.rb"

	assert_success
	[ "$(_input | jq -r '.message.body')" = $'Line one\n\nLine "two" with $dollar' ]
}

@test "create-signed-commit: rejects multi-line headline" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" \
		--message $'one\ntwo' --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "single-line headline"
}

@test "create-signed-commit: requires at least one file or deletion" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg"

	assert_failure
	assert_output --partial "Nothing to commit"
}

@test "create-signed-commit: rejects missing file" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" \
		--file "Formula/missing.rb"

	assert_failure
	assert_output --partial "File not found: Formula/missing.rb"
	[ ! -s "$MOCK_GH_LOG" ]
}

@test "create-signed-commit: rejects directory" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" \
		--file "Formula"

	assert_failure
	assert_output --partial "Refusing directory"
	[ ! -s "$MOCK_GH_LOG" ]
}

@test "create-signed-commit: rejects symlink" {
	ln -s "Formula/lintro.rb" "$WORK/link.rb"

	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" \
		--file "link.rb"

	assert_failure
	assert_output --partial "Refusing symlink"
	[ ! -s "$MOCK_GH_LOG" ]
}

@test "create-signed-commit: rejects a file under a parent symlink that leaves the checkout" {
	mkdir -p "${BATS_TEST_TMPDIR}/outside"
	printf 'secret\n' >"${BATS_TEST_TMPDIR}/outside/file.txt"
	ln -s "${BATS_TEST_TMPDIR}/outside" "$WORK/assets"

	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" --file "assets/file.txt"

	assert_failure
	assert_output --partial "resolves outside the working directory: assets/file.txt"
	run grep -F "graphql" "$MOCK_GH_LOG"
	assert_failure
}

@test "create-signed-commit: rejects absolute and parent paths" {
	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" \
		--file "$WORK/Formula/lintro.rb"
	assert_failure
	assert_output --partial "must be repo-relative"

	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" \
		--delete "../outside.txt"
	assert_failure
	assert_output --partial "must not contain '..'"
}

@test "create-signed-commit: rejects '.' and empty path components" {
	for bad in "./Formula/lintro.rb" "Formula//lintro.rb" "Formula/./lintro.rb" "Formula/"; do
		run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" --file "$bad"
		assert_failure
		assert_output --partial "must not contain '.' or empty components"
	done
}

@test "create-signed-commit: accepts a path starting with a dash" {
	mkdir -p "$WORK/-dir"
	printf 'x\n' >"$WORK/-dir/file.txt"

	run bash "$SCRIPT" --branch "b" --expected-head "$HEAD_SHA" --message "msg" --file "-dir/file.txt"

	assert_success
	[ "$(_input | jq -r '.fileChanges.additions[0].path')" = "-dir/file.txt" ]
}

@test "create-signed-commit: rejects unknown argument" {
	run bash "$SCRIPT" --bogus

	assert_failure
	assert_output --partial "Unknown argument: --bogus"
}

# =============================================================================
# Mutation response handling
# =============================================================================

@test "create-signed-commit: GraphQL errors exit non-zero with the error text" {
	export MOCK_GRAPHQL_RESPONSE='{"data":{"createCommitOnBranch":null},"errors":[{"message":"Expected branch to point to \"c0ffee\" but it did not"}]}'
	export MOCK_GRAPHQL_EXIT=1

	run bash "$SCRIPT" --branch "renovate/foo" --expected-head "$HEAD_SHA" \
		--message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "createCommitOnBranch returned no commit"
	assert_output --partial 'Expected branch to point to "c0ffee" but it did not'
	[ ! -s "$GITHUB_OUTPUT" ]
}

@test "create-signed-commit: empty mutation response exits non-zero" {
	export MOCK_GRAPHQL_RESPONSE='{"data":{"createCommitOnBranch":{"commit":null}}}'

	run bash "$SCRIPT" --branch "renovate/foo" --expected-head "$HEAD_SHA" \
		--message "msg" --file "Formula/lintro.rb"

	assert_failure
	assert_output --partial "createCommitOnBranch returned no commit"
	[ ! -s "$GITHUB_OUTPUT" ]
}

@test "create-signed-commit: writes commit-sha and commit-url to GITHUB_OUTPUT" {
	run bash "$SCRIPT" --branch "renovate/foo" --expected-head "$HEAD_SHA" \
		--message "msg" --file "Formula/lintro.rb"

	assert_success
	assert_github_output "commit-sha" "abc123abc123abc123abc123abc123abc123abc1"
	assert_github_output "commit-url" "https://github.com/o/r/commit/abc123"
}

# =============================================================================
# Environment fallbacks (composite action wiring)
# =============================================================================

@test "create-signed-commit: reads inputs from COMMIT_* env with multiline lists" {
	printf 'second\n' >"$WORK/second.txt"

	run env \
		COMMIT_REPOSITORY="other-org/other-repo" \
		COMMIT_BRANCH="bot/branch" \
		COMMIT_MODE="reset" \
		COMMIT_BASE="$BASE_SHA" \
		COMMIT_MESSAGE="chore: from env" \
		COMMIT_BODY="env body" \
		COMMIT_FILES=$'Formula/lintro.rb\n\n  second.txt  \n' \
		COMMIT_DELETE=$'gone.txt\n' \
		bash "$SCRIPT"

	assert_success
	[ "$(_input | jq -r '.branch.repositoryNameWithOwner')" = "other-org/other-repo" ]
	[[ "$(_input | jq -r '.branch.branchName')" == signed-commit-tmp/* ]]
	[ "$(_input | jq -r '.expectedHeadOid')" = "$BASE_SHA" ]
	[ "$(_input | jq -r '.message.body')" = "env body" ]
	[ "$(_input | jq -c '[.fileChanges.additions[].path]')" = '["Formula/lintro.rb","second.txt"]' ]
	[ "$(_input | jq -c '.fileChanges.deletions')" = '[{"path":"gone.txt"}]' ]
	run grep -qF "api -X PATCH repos/other-org/other-repo/git/refs/heads/bot/branch -f sha=${NEW_OID} -F force=true" "$MOCK_GH_LOG"
	assert_success
}
