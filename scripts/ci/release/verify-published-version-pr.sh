#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Check a published version PR before review request and
# auto-merge (#910)
#
# Runs after the PR is created, updated or found unchanged, and before
# anything hands it to review or auto-merge. It reads the PR, its branch,
# the default branch and the tags again:
#
#   ready=true head-sha=<sha>    - own PR, open, its head is EXPECTED_HEAD
#       (the commit this run published or found unchanged) and the branch's
#       head, its parent is BASE_SHA, main is still BASE_SHA, the version is
#       not shipped. "Enable auto-merge" binds to head-sha.
#   outcome=merged               - the own PR already merged at EXPECTED_HEAD
#   outcome=closed-tagged        - the tag landed meanwhile on a commit that
#       contains BASE_SHA: the own PR is closed as a duplicate (green)
#   outcome=closed-released      - exactly one release commit for the
#       version landed meanwhile and contains BASE_SHA: the own PR is closed
#
#   outcome=handover - no publication or review from here; handover-run
#       names the newer run after the PR hold and live run checks
#
# Everything else fails red with its own reason. Once the PR is known to be
# the workflow's own, every failing exit turns its auto-merge off and reads it
# back as off. A PR that is not the workflow's own is never closed or
# changed; it is reported in the summary.
#
# This is a snapshot: main or the branch can still move between the last read
# here and the auto-merge call. Binding auto-merge to head-sha closes the
# branch side; only a caller rule (branches must be up to date before merging,
# or a merge queue) closes the base side.
#
# Required environment variables:
#   PR_NUMBER      - Pull request to check
#   EXPECTED_HEAD  - Head commit this run published or found unchanged
#   BASE_SHA       - Commit the PR was built on
#   NEXT_VERSION   - Version the PR releases
#   BRANCH         - Release branch
#   DEFAULT_BRANCH - Default branch
#   RELEASE_AUTHOR - Login of the release App's bot
#
# Optional environment variables:
#   RUN_LOOKUP_TOKEN - job token for Actions run metadata only
#   SKIP_PATTERNS    - caller's release guard patterns
#   WINDOW_REASON  - release window decision
#   PREVIOUS_HEAD  - this PR's recorded head before publishing an update
#   TAG_PREFIX     - Tag prefix (default: v)
#   REPO           - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN       - Token for git fetch and gh
#   REQUIRE_SIGNED - true (#1870, a bump-change: supersede caller or a run
#                    outside its release window): ready=true also needs
#                    GitHub's own record that the PR holds exactly the one
#                    release commit and that its signature is verified for
#                    the release App. An unsigned commit, a verification
#                    GitHub does not report or a commit list that cannot be
#                    read is red ("version PR modified", "version PR
#                    unreadable") on every server, auto-merge is turned off
#                    and no review is requested. Default false: the check is
#                    not made and the outputs are as before.
#
# Outputs: ready, outcome, pr-number, head-sha, failure-reason

set -euo pipefail

# Never pass the job token to git or App-authenticated commands.
export -n RUN_LOOKUP_TOKEN

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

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
# shellcheck source=../lib/release_supersede.sh
source "$LIB_DIR/release_supersede.sh"

: "${REQUIRE_SIGNED:=false}"
: "${PR_NUMBER:=}"
: "${EXPECTED_HEAD:=}"
: "${BASE_SHA:=}"
: "${NEXT_VERSION:=}"
: "${BRANCH:=}"
: "${DEFAULT_BRANCH:=}"
: "${RELEASE_AUTHOR:=}"
TAG_PREFIX="${TAG_PREFIX-v}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"

emit() {
	set_github_output "ready" "$1"
	set_github_output "outcome" "$2"
	set_github_output "pr-number" "$PR_NUMBER"
	set_github_output "head-sha" "${3:-}"
	echo "ready=$1"
	echo "outcome=$2"
	echo "pr-number=$PR_NUMBER"
	echo "head-sha=${3:-}"
}

RERUN="Auto-merge is off and no review was requested. Re-run all jobs of this run (not only the failed jobs) to refresh it on the current ${DEFAULT_BRANCH} tip."

if [[ ! "$PR_NUMBER" =~ ^[1-9][0-9]*$ ]]; then
	rs_fail "version PR unknown" "PR_NUMBER '${PR_NUMBER}' is not a pull request number"
	exit 1
fi
if ! rs_valid_sha "$BASE_SHA" || ! rs_valid_sha "$EXPECTED_HEAD" ||
	! rs_valid_version "$NEXT_VERSION" || [[ -z "$BRANCH" ]]; then
	rs_fail "post-publication check misconfigured" "BASE_SHA, EXPECTED_HEAD, NEXT_VERSION and BRANCH must be set and well-formed"
	exit 1
fi
[[ "$RELEASE_AUTHOR" =~ $RS_BOT_RE ]] || {
	rs_fail "release identity unknown" "'${RELEASE_AUTHOR}' is not a release App bot login"
	exit 1
}
if [[ "$REQUIRE_SIGNED" != "true" && "$REQUIRE_SIGNED" != "false" ]]; then
	rs_fail "post-publication check misconfigured" "REQUIRE_SIGNED must be true or false, not '${REQUIRE_SIGNED}'"
	exit 1
fi

DETAIL="$(rs_pr_detail "$REPO" "$PR_NUMBER")" || exit 1
read -r AUTHOR HEAD_REPO HEAD_REF BASE_REF PR_STATE MERGED PR_HEAD _ <<<"$DETAIL"

if [[ "$AUTHOR" != "$RELEASE_AUTHOR" || "$HEAD_REPO" != "$REPO" || "$HEAD_REF" != "$BRANCH" || "$BASE_REF" != "$DEFAULT_BRANCH" ]]; then
	add_github_summary "- **Post-publication check:** pull request #${PR_NUMBER} is not this workflow's own version PR (author \`${AUTHOR}\`, head \`${HEAD_REPO}:${HEAD_REF}\`, base \`${BASE_REF}\`); it was left untouched"
	rs_fail "not the workflow's own PR" "pull request #${PR_NUMBER} is not authored by ${RELEASE_AUTHOR} from ${REPO}:${BRANCH} into ${DEFAULT_BRANCH}; it was not changed"
	exit 1
fi

if [[ "$PR_STATE" != "open" ]]; then
	if [[ "$MERGED" == "true" && "$PR_HEAD" == "$EXPECTED_HEAD" ]]; then
		log_info "Version PR #${PR_NUMBER} already merged at ${PR_HEAD}"
		emit "false" "merged" "$PR_HEAD"
		exit 0
	fi
	rs_fail "version PR not open" "version PR #${PR_NUMBER} is ${PR_STATE} (merged=${MERGED}, head ${PR_HEAD}, expected ${EXPECTED_HEAD})"
	exit 1
fi

# From here the PR is the workflow's own and open: every failing exit turns
# its auto-merge off, after checking again that it is still the workflow's
# own (a retargeted PR is left untouched). The trap also fires when the step
# is cancelled (INT, TERM); a SIGKILL cannot be trapped.
ID=("$RELEASE_AUTHOR" "$BRANCH" "$DEFAULT_BRANCH")
SETTLED="false"
hold_on_failure() {
	local rc=$? original
	if ((rc != 0)) && [[ "$SETTLED" != "true" ]]; then
		SETTLED="true"
		# A pending or second INT/TERM must not abort the hold itself.
		trap '' INT TERM
		original="$(rs_last_failure_reason)"
		if ! rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "${ID[@]}"; then
			github_annotation "::error title=auto-merge state unknown::could not confirm auto-merge is off on version PR #${PR_NUMBER}" >&2
			rs_keep_first_reason "$original"
		fi
	fi
	exit "$rc"
}
trap hold_on_failure EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# GitHub can still report the pre-update commit. Retry only that exact
# snapshot and only while origin already advertises the expected head.
for delay in 1 2 4; do
	[[ "$PR_HEAD" != "$EXPECTED_HEAD" && "$PR_HEAD" == "${PREVIOUS_HEAD:-}" ]] || break
	LIVE="$(rs_remote_branch_head "$BRANCH")" || break
	[[ "$LIVE" == "$EXPECTED_HEAD" ]] || break
	delay=$((delay * ${RS_RETRY_DELAY:-2}))
	log_info "The PR still shows its previous head. Reading it again in ${delay}s."
	sleep "$delay"
	DETAIL="$(rs_own_pr_detail "$REPO" "$PR_NUMBER" "${ID[@]}")" || exit 1
	read -r _ _ _ _ PR_STATE MERGED PR_HEAD _ <<<"$DETAIL"
	if [[ "$PR_STATE" != open || "$MERGED" != false ]]; then
		rs_fail "version PR not open" "version PR #$PR_NUMBER changed state during verification"
		exit 1
	fi
done
if [[ "$PR_HEAD" != "$EXPECTED_HEAD" ]]; then
	rs_fail "release branch moved" "version PR #${PR_NUMBER} is at ${PR_HEAD}, not the commit this run published (${EXPECTED_HEAD}). ${RERUN}"
	exit 1
fi
if ! LISTING="$(rs_git ls-remote origin "refs/heads/${BRANCH}" 2>&1)"; then
	rs_fail "remote unreadable" "could not read ${BRANCH} from origin: ${LISTING}"
	exit 1
fi
rc=0
LISTED="$(rs_listing_sha "$LISTING" "refs/heads/${BRANCH}")" || rc=$?
if ((rc == 1)); then
	rs_fail "release branch missing" "${BRANCH} does not exist on origin after publication"
	exit 1
elif ((rc != 0)); then
	rs_fail "remote unreadable" "unexpected ls-remote listing for ${BRANCH}"
	exit 1
fi
if [[ "$LISTED" != "$PR_HEAD" ]]; then
	rs_fail "release branch moved" "${BRANCH} is at ${LISTED}, not the PR head ${PR_HEAD}. ${RERUN}"
	exit 1
fi
if ! FETCH_LOG="$(rs_git fetch --quiet --no-tags origin "$PR_HEAD" 2>&1)"; then
	rs_fail "remote unreadable" "could not fetch the head of version PR #${PR_NUMBER}: ${FETCH_LOG}"
	exit 1
fi
PARENT="$(rs_local_git rev-parse --verify --quiet "${PR_HEAD}^1")" || PARENT=""
if [[ "$PARENT" != "$BASE_SHA" ]]; then
	rs_fail "version PR on wrong base" "the head of version PR #${PR_NUMBER} has parent ${PARENT:-none}, not the validated base ${BASE_SHA}. ${RERUN}"
	exit 1
fi

TIP="$(rs_fetch_tip "$DEFAULT_BRANCH")" || exit 1
TAG="${TAG_PREFIX}${NEXT_VERSION}"
rc=0
TAG_SHA="$(rs_tag_commit "$TAG")" || rc=$?
((rc == 2)) && exit 1
if ((rc == 0)); then
	rc=0
	rs_ancestor "$BASE_SHA" "$TAG_SHA" || rc=$?
	((rc == 2)) && exit 1
	if ((rc == 1)); then
		rs_fail "version tagged elsewhere" "${TAG} landed at ${TAG_SHA}, which does not contain ${BASE_SHA}. ${RERUN}"
		exit 1
	fi
	rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "${ID[@]}" || exit 1
	rs_close_own_pr "$REPO" "$PR_NUMBER" "${ID[@]}" \
		"Closed by the release workflow: ${TAG} was tagged on a commit that contains this PR's base." || exit 1
	SETTLED="true"
	emit "false" "closed-tagged" ""
	exit 0
fi
if [[ "$TIP" != "$BASE_SHA" ]]; then
	rc=0
	rs_ancestor "$BASE_SHA" "$TIP" || rc=$?
	((rc == 2)) && exit 1
	if ((rc == 1)); then
		rs_fail "default branch rewritten" "${DEFAULT_BRANCH} is now ${TIP}, which does not contain ${BASE_SHA}. ${RERUN}"
		exit 1
	fi
	rc=0
	RELEASE="$(rs_release_contains_base "$NEXT_VERSION" "$BASE_SHA" "$TIP" "$TAG_PREFIX")" || rc=$?
	((rc == 2)) && exit 1
	if ((rc == 0)); then
		rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "${ID[@]}" || exit 1
		rs_close_own_pr "$REPO" "$PR_NUMBER" "${ID[@]}" \
			"Closed by the release workflow: release commit ${RELEASE} for ${NEXT_VERSION} landed and contains this PR's base." || exit 1
		SETTLED="true"
		emit "false" "closed-released" ""
		exit 0
	fi
	if rs_handover "$REPO" "$DEFAULT_BRANCH" "$TIP" "$RELEASE_AUTHOR" "${BRANCH%"$NEXT_VERSION"}" \
		"$PR_NUMBER $NEXT_VERSION $PR_HEAD"; then
		emit "false" "handover" ""
		exit 0
	fi
	rs_fail "default branch moved" "${DEFAULT_BRANCH} moved from ${BASE_SHA} to ${TIP} after version PR #${PR_NUMBER} was published. ${RERUN}"
	exit 1
fi

if [[ "$REQUIRE_SIGNED" == "true" ]]; then
	# Last, right before the PR is handed to review and auto-merge (#1870):
	# what GitHub itself reports for the PR's commits must be the one release
	# commit, verified as signed by the release App. A failure here is red
	# and the trap turns auto-merge off; nothing is read as "ready".
	rs_require_unmodified_own_pr "$REPO" "$PR_NUMBER" "$PR_HEAD" "$RELEASE_AUTHOR" "$NEXT_VERSION" || exit 1
fi

SETTLED="true"
log_success "Version PR #${PR_NUMBER} is ${PR_HEAD} on ${BASE_SHA}, and ${DEFAULT_BRANCH} has not moved"
emit "true" "ready" "$PR_HEAD"
