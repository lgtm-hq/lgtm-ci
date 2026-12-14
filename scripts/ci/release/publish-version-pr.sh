#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Publish the version PR from exactly the branch state the
# revalidation saw (#1870)
#
# For callers that set bump-change: supersede, and for a run outside its
# release window that keeps an open version PR current; every other run keeps
# the create-pull-request action. That action writes the release branch with
# whatever is there at that moment and opens a pull request when it finds
# none: it cannot be told which head to expect or that it must not create
# one. This step makes the same signed commit and moves the branch only if
# it is still in the state EXPECTED_HEAD names:
#
#   1. The prepared tree is uploaded through the API (one blob per changed
#      file, then the tree) and GitHub's tree must come back as PREPARED_TREE.
#   2. The commit is created through the API on BASE_SHA with the App's
#      token and no custom author or committer, so GitHub signs it, exactly
#      as create-pull-request does with sign-commits. Nothing points at it
#      yet. GitHub's reply must say verified: true. Anything else (false, a
#      missing or malformed verification) stops here, on every server: the
#      branch is not written ("release commit not signed"). A later run
#      could not tell an unsigned commit from one a person wrote with the
#      bot's name, so none is ever published. A server that does not sign
#      the commits an App creates (GitHub Enterprise Server without web
#      commit signing) cannot use this step.
#   3. The commit is fetched and checked again (parent, tree). With PR_NUMBER
#      the pull request is read: it must still be the workflow's own, open,
#      at EXPECTED_HEAD. The branch is then pushed with
#      --force-with-lease=<branch>:<expected>. The server takes the update
#      only while the branch is at <expected> ("absent": only while the
#      branch does not exist), under its own lock: create-only, or
#      compare-and-swap. A branch that moved is refused ("release branch
#      moved") and left as it is. git's own report must name the branch as
#      written: when the branch already points at this very commit (two
#      publications in one second build the same commit), git sends nothing,
#      asks the server for no lease and exits 0. That is a branch someone
#      else wrote, and it is refused like any other.
#   4. With PR_NUMBER that pull request, read once more as own and open,
#      gets the title and body again: an update by number, never a new pull
#      request. Without PR_NUMBER a pull request is opened. Labels are added.
#
# A run outside its release window (WINDOW_REASON=open-candidate) may only
# update the pull request it went on for. It opens one only as the
# replacement of a pull request this same run retired (SUPERSEDED_PR); with
# neither a PR_NUMBER nor a SUPERSEDED_PR it stops before anything is sent.
#
# A failure after step 3 leaves the branch at the new commit without a
# current pull request; "Hold auto-merge off after a failure" finds an own PR
# by the branch, and the next run sees its own signed commit there.
#
# It runs no build code and does not touch the work tree or the index.
#
# Required environment variables:
#   BASE_SHA       - Commit the version and files were computed on
#   PREPARED_TREE  - Tree of BASE_SHA plus the prepared changes
#   DEFAULT_BRANCH - Default branch (the pull request's base)
#   NEXT_VERSION   - Version this run computed
#   BRANCH         - Release branch the PR is published from
#   EXPECTED_HEAD  - "absent", or the commit BRANCH must still point at
#                    (expected-head output of revalidate-version-pr.sh)
#   RELEASE_AUTHOR - Login of the release App's bot
#   GH_TOKEN       - Token for gh, the fetch and the push
#
# Optional environment variables:
#   PR_NUMBER     - The own PR to update (empty: open a new one)
#   PR_BODY       - Pull request body
#   PR_LABELS     - Comma-separated labels to add
#   WINDOW_REASON - reason output of decide-release-window.sh
#   SUPERSEDED_PR - superseded-pr output of revalidate-version-pr.sh
#   REPO          - owner/name (default: GITHUB_REPOSITORY)
#
# Outputs (named as the create-pull-request action names them):
#   pull-request-number, pull-request-url, pull-request-head-sha,
#   pull-request-operation (created | updated),
#   pull-request-commits-verified, failure-reason (on failure)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"
# shellcheck source=../lib/release_prs.sh
source "$LIB_DIR/release_prs.sh"

: "${BASE_SHA:=}"
: "${PREPARED_TREE:=}"
: "${DEFAULT_BRANCH:=}"
: "${NEXT_VERSION:=}"
: "${BRANCH:=}"
: "${EXPECTED_HEAD:=}"
: "${RELEASE_AUTHOR:=}"
: "${PR_NUMBER:=}"
: "${PR_BODY:=}"
: "${PR_LABELS:=}"
: "${WINDOW_REASON:=}"
: "${SUPERSEDED_PR:=}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"
SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"

output() {
	set_github_output "$1" "$2"
	echo "$1=$2"
}

if ! rs_valid_sha "$BASE_SHA" || ! rs_valid_sha "$PREPARED_TREE" || ! rs_valid_version "$NEXT_VERSION" ||
	[[ -z "$BRANCH" || -z "$DEFAULT_BRANCH" ]] || ! rs_local_git check-ref-format "refs/heads/${BRANCH}"; then
	rs_fail "publication misconfigured" "BASE_SHA, PREPARED_TREE, NEXT_VERSION, BRANCH and DEFAULT_BRANCH must be set and well-formed"
	exit 1
fi
if [[ "$EXPECTED_HEAD" != "absent" ]] && ! rs_valid_sha "$EXPECTED_HEAD"; then
	rs_fail "publication misconfigured" "EXPECTED_HEAD '${EXPECTED_HEAD}' is neither absent nor a commit SHA: the revalidation did not say which branch state to write from"
	exit 1
fi
if [[ -n "$PR_NUMBER" && ! "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]]; then
	rs_fail "version PR unknown" "PR_NUMBER '${PR_NUMBER}' is not a pull request number"
	exit 1
fi
if [[ -n "$PR_NUMBER" && "$EXPECTED_HEAD" == "absent" ]]; then
	rs_fail "publication misconfigured" "version PR #${PR_NUMBER} is to be updated, but its branch is expected to be absent"
	exit 1
fi
if [[ -n "$SUPERSEDED_PR" && ! "$SUPERSEDED_PR" =~ ^[1-9][0-9]*$ ]]; then
	rs_fail "publication misconfigured" "SUPERSEDED_PR '${SUPERSEDED_PR}' is not a pull request number"
	exit 1
fi
OUTSIDE_WINDOW="false"
[[ "$WINDOW_REASON" == "open-candidate" ]] && OUTSIDE_WINDOW="true"
if [[ "$OUTSIDE_WINDOW" == "true" && -z "$PR_NUMBER" && -z "$SUPERSEDED_PR" ]]; then
	rs_fail "release candidate changed" "this run is outside the release window: it may update the version PR it went on for, or replace one it retired, and it was handed neither." \
		"Nothing was sent and no pull request was created: the next scheduled window, or an authorized urgent dispatch, opens the version PR"
	exit 1
fi
[[ "$RELEASE_AUTHOR" =~ $RS_BOT_RE ]] || {
	rs_fail "release identity unknown" "'${RELEASE_AUTHOR}' is not a release App bot login"
	exit 1
}
[[ "$REPO" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || {
	rs_fail "repository unknown" "'${REPO}' is not owner/name"
	exit 1
}
if ! BASE_TREE="$(rs_local_git rev-parse --verify --quiet "${BASE_SHA}^{tree}")" ||
	! rs_local_git cat-file -e "${PREPARED_TREE}^{tree}" 2>/dev/null; then
	rs_fail "prepared tree unreadable" "the release base ${BASE_SHA} or the prepared tree ${PREPARED_TREE} is not in the checkout"
	exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf -- "$WORK"' EXIT

# Print field <jq filter> of the JSON document in $1, or nothing.
field() {
	jq -er "$2" <<<"$1" 2>/dev/null || true
}

# --- 1. the tree --------------------------------------------------------------

# Every path that differs between the base and the prepared tree. No rename
# detection: each record is one path.
if ! rs_local_git diff-tree -r -z --raw --no-abbrev --no-renames "$BASE_TREE" "$PREPARED_TREE" >"$WORK/changes"; then
	rs_fail "prepared tree unreadable" "could not compare the prepared tree with the release base"
	exit 1
fi
: >"$WORK/entries"
# Read on descriptor 3: nothing the loop runs may eat the list from stdin.
while IFS= read -r -d '' -u 3 META && IFS= read -r -d '' -u 3 FILE; do
	read -r _ MODE _ BLOB STATUS <<<"${META#:}"
	if [[ "$STATUS" == "D" ]]; then
		jq -cn --arg path "$FILE" '{path: $path, mode: "100644", type: "blob", sha: null}' >>"$WORK/entries"
		continue
	fi
	if [[ "$MODE" == "160000" ]]; then
		jq -cn --arg path "$FILE" --arg sha "$BLOB" '{path: $path, mode: "160000", type: "commit", sha: $sha}' >>"$WORK/entries"
		continue
	fi
	if ! rs_local_git cat-file blob "$BLOB" | base64 | tr -d '\n' >"$WORK/blob.b64" ||
		! jq -Rs '{content: ., encoding: "base64"}' "$WORK/blob.b64" >"$WORK/blob.json"; then
		rs_fail "release commit upload failed" "could not read ${FILE} from the prepared tree"
		exit 1
	fi
	REPLY_JSON="$(rs_gh_read "release commit upload failed" "could not upload ${FILE}" \
		api --method POST "repos/${REPO}/git/blobs" --input "$WORK/blob.json")" || exit 1
	UPLOADED="$(field "$REPLY_JSON" '.sha | strings')"
	if [[ "$UPLOADED" != "$BLOB" ]]; then
		rs_fail "release commit upload failed" "GitHub stored ${FILE} as '${UPLOADED}', not as ${BLOB}. Nothing was published"
		exit 1
	fi
	jq -cn --arg path "$FILE" --arg mode "$MODE" --arg sha "$BLOB" \
		'{path: $path, mode: $mode, type: "blob", sha: $sha}' >>"$WORK/entries"
done 3<"$WORK/changes"
if [[ ! -s "$WORK/entries" ]]; then
	rs_fail "nothing to publish" "the prepared tree ${PREPARED_TREE} does not differ from the release base ${BASE_SHA}"
	exit 1
fi
jq -n --arg base "$BASE_TREE" --slurpfile tree "$WORK/entries" '{base_tree: $base, tree: $tree}' >"$WORK/tree.json"
REPLY_JSON="$(rs_gh_read "release commit upload failed" "could not create the release tree" \
	api --method POST "repos/${REPO}/git/trees" --input "$WORK/tree.json")" || exit 1
REMOTE_TREE="$(field "$REPLY_JSON" '.sha | strings')"
if [[ "$REMOTE_TREE" != "$PREPARED_TREE" ]]; then
	rs_fail "prepared tree mismatch" "GitHub built tree '${REMOTE_TREE}' from the uploaded files, not the prepared tree ${PREPARED_TREE}. Nothing was published"
	exit 1
fi

# --- 2. the signed commit -----------------------------------------------------

TITLE="chore(release): version ${NEXT_VERSION}"
# No author and no committer: GitHub then signs the commit for the App.
jq -n --arg message "$TITLE" --arg tree "$PREPARED_TREE" --arg parent "$BASE_SHA" \
	'{message: $message, tree: $tree, parents: [$parent]}' >"$WORK/commit.json"
REPLY_JSON="$(rs_gh_read "release commit failed" "could not create the release commit" \
	api --method POST "repos/${REPO}/git/commits" --input "$WORK/commit.json")" || exit 1
COMMIT="$(field "$REPLY_JSON" '.sha | strings')"
# "true" only for a verification object whose verified is the boolean true.
# A reply without one, or with anything else there, leaves it empty.
VERIFIED="$(field "$REPLY_JSON" '.verification | objects | .verified | booleans | tostring')"
SIGNATURE="$(field "$REPLY_JSON" '.verification | objects | .reason | strings')"
if ! rs_valid_sha "$COMMIT" ||
	[[ "$(field "$REPLY_JSON" '.tree.sha | strings')" != "$PREPARED_TREE" ]] ||
	[[ "$(field "$REPLY_JSON" '.parents | map(.sha) | join(" ")')" != "$BASE_SHA" ]]; then
	rs_fail "release commit failed" "GitHub's reply for the release commit does not name the prepared tree on the release base. Nothing was published"
	exit 1
fi
if [[ "$VERIFIED" != "true" ]]; then
	# Never published (#1870): a later run proves a version PR its own by
	# GitHub's verified signature and by nothing else.
	rs_fail "release commit not signed" "GitHub did not report release commit ${COMMIT} as verified (verified: ${VERIFIED:-unreadable}, reason: ${SIGNATURE:-none given})." \
		"${BRANCH} was not written and nothing was published. This publication needs a server that signs the commits an App creates through the API:" \
		"github.com does; on GitHub Enterprise Server turn on web commit signing, or do not use bump-change: supersede or a release window"
	exit 1
fi

# --- 3. the branch, from the expected state only ------------------------------

# Never wait for a credential prompt: a refused request fails the step.
export GIT_TERMINAL_PROMPT=0
if ! FETCH_LOG="$(rs_git fetch --quiet --no-tags origin "$COMMIT" 2>&1)"; then
	rs_fail "remote unreadable" "could not fetch the release commit ${COMMIT}: ${FETCH_LOG}"
	exit 1
fi
FETCHED_TREE="$(rs_local_git rev-parse --verify --quiet "${COMMIT}^{tree}")" || FETCHED_TREE=""
FETCHED_PARENTS="$(rs_local_git rev-list --parents -n 1 "$COMMIT" 2>/dev/null)" || FETCHED_PARENTS=""
if [[ "$FETCHED_TREE" != "$PREPARED_TREE" || "$FETCHED_PARENTS" != "${COMMIT} ${BASE_SHA}" ]]; then
	rs_fail "release commit failed" "the fetched release commit ${COMMIT} is not the prepared tree on the release base. Nothing was published"
	exit 1
fi

# Read own PR <PR_NUMBER> and require it open; print its head. <when> ends
# the sentence "version PR #n is <state> <when>", <left> says what is left.
# Usage: head="$(require_open_own_pr "<when>" "<left>")" || exit 1
require_open_own_pr() {
	local detail state merged head title="version PR not open"
	detail="$(rs_own_pr_detail "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" "$BRANCH" "$DEFAULT_BRANCH")" || return 1
	read -r _ _ _ _ state merged head _ <<<"$detail"
	if [[ "$state" != "open" ]]; then
		[[ "$OUTSIDE_WINDOW" == "true" ]] && title="release candidate changed"
		rs_fail "$title" "version PR #${PR_NUMBER} is ${state} (merged=${merged}) $1." \
			"No pull request was created or reopened: this step only updates #${PR_NUMBER}. $2"
		return 1
	fi
	printf '%s\n' "$head"
}

LEASE="$EXPECTED_HEAD"
WAS="at ${EXPECTED_HEAD}"
# The flags git reports for a branch it wrote: "+" or " " for one it moved
# (forced or not), "*" for one it created.
WROTE="+ "
if [[ "$EXPECTED_HEAD" == "absent" ]]; then
	LEASE=""
	WAS="absent"
	WROTE="*"
fi
if [[ -n "$PR_NUMBER" ]]; then
	# An update by number (#1870): the pull request must still be there to
	# take it. Read right before the write, so a pull request that was closed
	# since the validation costs its branch nothing.
	PR_AT="$(require_open_own_pr "before its branch was written" "${BRANCH} was not written and nothing was published")" || exit 1
	if [[ "$PR_AT" != "$EXPECTED_HEAD" ]]; then
		rs_fail "release branch moved" "version PR #${PR_NUMBER} is at ${PR_AT}, not at the head this run validated (${EXPECTED_HEAD})." \
			"${BRANCH} was not written and nothing was published. Re-run all jobs of this run"
		exit 1
	fi
fi
# --porcelain: one status line per ref on stdout, "<flag> TAB <from>:<to> TAB
# <summary>". The exit status alone does not say the branch was written: when
# it already points at COMMIT, git prints "=" (up to date), sends nothing,
# never asks the server for the lease and exits 0.
PUSHED="true"
PUSH_LOG="$(rs_git push --porcelain --force-with-lease="refs/heads/${BRANCH}:${LEASE}" \
	origin "${COMMIT}:refs/heads/${BRANCH}" 2>&1)" || PUSHED="false"
if [[ "$PUSHED" == "true" ]]; then
	PUSHED="false"
	while IFS=$'\t' read -r FLAG REFS _; do
		if [[ "$REFS" == "${COMMIT}:refs/heads/${BRANCH}" && ${#FLAG} -eq 1 && "$WROTE" == *"$FLAG"* ]]; then
			PUSHED="true"
		fi
	done <<<"$PUSH_LOG"
fi
if [[ "$PUSHED" != "true" ]]; then
	rc=0
	NOW="$(rs_remote_branch_head "$BRANCH")" || rc=$?
	((rc == 1)) && NOW="absent"
	((rc == 2)) && NOW="unreadable"
	if [[ "$NOW" == "$EXPECTED_HEAD" ]]; then
		rs_fail "release branch write failed" "could not move ${BRANCH} to ${COMMIT}: ${PUSH_LOG//$'\n'/ }. Nothing was published; re-run all jobs of this run"
	else
		rs_fail "release branch moved" "${BRANCH} was ${WAS} when this run validated it and is ${NOW} now: it changed after the validation and was not overwritten." \
			"Nothing was published. Look at what is on ${BRANCH}, then re-run all jobs of this run (git: ${PUSH_LOG//$'\n'/ })"
	fi
	exit 1
fi
log_info "${BRANCH} moved from ${EXPECTED_HEAD} to ${COMMIT}"
output "pull-request-head-sha" "$COMMIT"
output "pull-request-commits-verified" "$VERIFIED"

# --- 4. the pull request ------------------------------------------------------

if [[ -n "$PR_NUMBER" ]]; then
	# Still the workflow's own and open before it is written to. A pull
	# request that was closed while its branch moved is not reopened and not
	# replaced: this path never creates one.
	require_open_own_pr "after ${BRANCH} was moved to ${COMMIT}" \
		"Look at ${BRANCH}, then re-run all jobs of this run" >/dev/null || exit 1
	output "pull-request-number" "$PR_NUMBER"
	jq -n --arg title "$TITLE" --arg body "$PR_BODY" '{title: $title, body: $body}' >"$WORK/pr.json"
	rs_gh_read "version PR update failed" "could not update version PR #${PR_NUMBER}" \
		api --method PATCH "repos/${REPO}/pulls/${PR_NUMBER}" --input "$WORK/pr.json" >/dev/null || exit 1
	OPERATION="updated"
else
	jq -n --arg title "$TITLE" --arg body "$PR_BODY" --arg head "$BRANCH" --arg base "$DEFAULT_BRANCH" \
		'{title: $title, body: $body, head: $head, base: $base}' >"$WORK/pr.json"
	REPLY_JSON="$(rs_gh_read "version PR creation failed" "could not open the version PR from ${BRANCH}" \
		api --method POST "repos/${REPO}/pulls" --input "$WORK/pr.json")" || exit 1
	PR_NUMBER="$(field "$REPLY_JSON" '.number | numbers | tostring')"
	if [[ ! "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]]; then
		rs_fail "version PR creation failed" "GitHub's reply for the new version PR holds no number"
		exit 1
	fi
	output "pull-request-number" "$PR_NUMBER"
	OPERATION="created"
fi
output "pull-request-url" "${SERVER_URL}/${REPO}/pull/${PR_NUMBER}"
output "pull-request-operation" "$OPERATION"

jq -n --arg labels "$PR_LABELS" \
	'{labels: ($labels | split(",") | map(gsub("^\\s+|\\s+$"; "")) | map(select(length > 0)))}' >"$WORK/labels.json"
if jq -e '.labels | length > 0' "$WORK/labels.json" >/dev/null; then
	rs_gh_read "version PR label failed" "could not label version PR #${PR_NUMBER}" \
		api --method POST "repos/${REPO}/issues/${PR_NUMBER}/labels" --input "$WORK/labels.json" >/dev/null || exit 1
fi
log_success "Version PR #${PR_NUMBER} ${OPERATION} at ${COMMIT}"
