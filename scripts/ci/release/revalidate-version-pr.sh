#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Re-read the live release state right before a version PR is
# published (#910)
#
# Runs in the token-bearing job. It runs no build code and does not touch the
# work tree or the index: the prepared tree comes in as data (PREPARED_TREE,
# from record-prepared-tree.sh in a step without a token), and every other
# git call reads objects and refs only.
#
# The run computed NEXT_VERSION and its files on BASE_SHA. This step reads
# the default branch, the tags and the open pull requests again and decides:
#
#   publish=true                          - main is still BASE_SHA, the
#       version is not released, no other PR sits on the release branch, and
#       no equivalent own PR exists: create, or update the own PR (pr-number;
#       its auto-merge is turned off and read back as off first)
#   publish=false outcome=already-tagged   - the tag for NEXT_VERSION is on a
#       commit that contains BASE_SHA
#   publish=false outcome=already-released - exactly one release commit for
#       NEXT_VERSION landed after BASE_SHA and contains it
#   publish=false outcome=unchanged       - the own PR for NEXT_VERSION already
#       has BASE_SHA as parent and PREPARED_TREE as tree (pr-number, pr-head)
#
# Opt-in checks (#1870), off unless the caller asks:
#
#   BUMP_CHANGE=supersede - one own PR for a LOWER stable version is retired
#       here, right before publication: proven unmodified, refused while it
#       is in the merge queue, auto-merge turned off and read back, closed
#       with a comment that points at the replacement, read back as closed
#       and not merged. Then publish=true (superseded-pr, superseded-version).
#       An own PR for the same version is refreshed only when it is proven
#       unmodified; one that holds anything the workflow did not write is
#       refused ("version PR modified") and its branch is never overwritten.
#   PUBLISH_GUARD=true - a release commit of this tag family in the base's
#       history whose tag does not exist yet is a publish in flight: red
#       ("publish in flight"), because a version computed beside it would
#       repeat its changes. A release of another tag family is ignored.
#
# Everything else fails red with its own reason (failure-reason output). A
# default branch that moved by an ordinary commit is red: the files were
# built on BASE_SHA and are never published onto a newer main, and this job
# does not rebuild. "Re-run all jobs" recomputes from prepare on the new tip.
#
# Required environment variables:
#   BASE_SHA       - Commit the version and files were computed on
#   PREPARED_TREE  - Tree of BASE_SHA plus the prepared changes
#   DEFAULT_BRANCH - Default branch
#   NEXT_VERSION   - Version this run computed
#   BRANCH_PREFIX  - release-branch-prefix followed by tag-prefix
#   BRANCH         - Release branch the PR is published from
#   RELEASE_AUTHOR - Login of the release App's bot
#
# Optional environment variables:
#   TAG_PREFIX    - Tag prefix (default: v)
#   REPO          - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN      - Token for git fetch and gh
#   BUMP_CHANGE   - refuse (default) or supersede
#   PUBLISH_GUARD - true refuses while another release is unpublished
#                   (default false)
#
# Outputs: publish, outcome, pr-number, pr-head, failure-reason, and with
# BUMP_CHANGE=supersede superseded-pr, superseded-version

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
# shellcheck source=../lib/release_supersede.sh
source "$LIB_DIR/release_supersede.sh"

: "${BASE_SHA:=}"
: "${PREPARED_TREE:=}"
: "${DEFAULT_BRANCH:=}"
: "${NEXT_VERSION:=}"
: "${BRANCH_PREFIX:=}"
: "${BRANCH:=}"
: "${RELEASE_AUTHOR:=}"
: "${BUMP_CHANGE:=refuse}"
: "${PUBLISH_GUARD:=false}"
TAG_PREFIX="${TAG_PREFIX-v}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"
SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"

emit() {
	set_github_output "publish" "$1"
	set_github_output "outcome" "$2"
	set_github_output "pr-number" "$3"
	set_github_output "pr-head" "$4"
	echo "publish=$1"
	echo "outcome=$2"
	echo "pr-number=$3"
	echo "pr-head=$4"
}

RERUN="Nothing was published. Re-run all jobs of this run (not only the failed jobs): it recomputes on the current ${DEFAULT_BRANCH} tip."

if ! rs_valid_sha "$BASE_SHA"; then
	rs_fail "release base unreadable" "BASE_SHA '${BASE_SHA}' is not a commit SHA"
	exit 1
fi
if ! rs_valid_sha "$PREPARED_TREE"; then
	rs_fail "prepared tree unreadable" "PREPARED_TREE '${PREPARED_TREE}' is not a tree SHA"
	exit 1
fi
if ! rs_valid_version "$NEXT_VERSION"; then
	rs_fail "malformed next version" "'${NEXT_VERSION}' is not a release version"
	exit 1
fi
if [[ -z "$BRANCH_PREFIX" || "$BRANCH" != "${BRANCH_PREFIX}${NEXT_VERSION}" ]] ||
	! rs_local_git check-ref-format "refs/heads/${BRANCH}"; then
	rs_fail "release branch mismatch" "branch '${BRANCH}' is not '${BRANCH_PREFIX}${NEXT_VERSION}'"
	exit 1
fi
if [[ "$(rs_local_git rev-parse --verify HEAD 2>/dev/null)" != "$BASE_SHA" ]]; then
	rs_fail "release base mismatch" "the workspace is not on the release base ${BASE_SHA}"
	exit 1
fi
if [[ "$BUMP_CHANGE" != "refuse" && "$BUMP_CHANGE" != "supersede" ]]; then
	rs_fail "bump-change unknown" "bump-change '${BUMP_CHANGE}' is not supported; use refuse or supersede"
	exit 1
fi
if [[ "$PUBLISH_GUARD" != "true" && "$PUBLISH_GUARD" != "false" ]]; then
	rs_fail "publish guard unknown" "PUBLISH_GUARD must be true or false, not '${PUBLISH_GUARD}'"
	exit 1
fi

# The workflow's own version PRs are known from here. Invariant (#910): no
# red exit of this step leaves auto-merge on for any of them. The trap also
# fires when the step is cancelled (INT, TERM); a SIGKILL cannot be trapped.
OWN="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX")" || exit 1
SETTLED="false"
hold_on_failure() {
	local rc=$? original
	if ((rc != 0)) && [[ "$SETTLED" != "true" && -n "$OWN" ]]; then
		SETTLED="true"
		# A pending or second INT/TERM must not abort the hold itself.
		trap '' INT TERM
		original="$(rs_last_failure_reason)"
		if ! rs_hold_own_prs "$REPO" "$OWN" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$DEFAULT_BRANCH"; then
			echo "::error title=auto-merge state unknown::could not confirm auto-merge is off on every own version PR" >&2
			rs_keep_first_reason "$original"
		fi
	fi
	exit "$rc"
}
trap hold_on_failure EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Hold every own PR off now, then fail with <title> <message...>.
hold_then_fail() {
	rs_hold_own_prs "$REPO" "$OWN" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$DEFAULT_BRANCH" || exit 1
	SETTLED="true"
	rs_fail "$@"
	exit 1
}

TIP="$(rs_fetch_tip "$DEFAULT_BRANCH")" || exit 1
TAG="${TAG_PREFIX}${NEXT_VERSION}"

rc=0
TAG_SHA="$(rs_tag_commit "$TAG")" || rc=$?
((rc == 2)) && exit 1
if ((rc == 0)); then
	rc=0
	rs_ancestor "$BASE_SHA" "$TAG_SHA" || rc=$?
	((rc == 2)) && exit 1
	if ((rc == 0)); then
		log_info "${TAG} already exists at ${TAG_SHA}, which contains ${BASE_SHA}"
		emit "false" "already-tagged" "" ""
		exit 0
	fi
	rs_fail "version tagged elsewhere" "${TAG} exists at ${TAG_SHA}, which does not contain ${BASE_SHA}. ${RERUN}"
	exit 1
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
		log_info "Release commit ${RELEASE} for ${NEXT_VERSION} landed after ${BASE_SHA} and contains it"
		emit "false" "already-released" "" ""
		exit 0
	fi
	rs_fail "default branch moved" "${DEFAULT_BRANCH} moved from ${BASE_SHA} to ${TIP} after version ${NEXT_VERSION} was computed. ${RERUN}"
	exit 1
fi

PENDING="$(rs_release_commits "$NEXT_VERSION" "$BASE_SHA" "$TAG_PREFIX")" || exit 1
if [[ -n "$PENDING" ]]; then
	rs_fail "release pending" "commit $(tr '\n' ' ' <<<"$PENDING")already releases ${NEXT_VERSION} and ${TAG} does not exist yet." \
		"Nothing was published. Re-run all jobs of this run once ${TAG} exists"
	exit 1
fi

if [[ "$PUBLISH_GUARD" == "true" ]]; then
	# Another version's release commit of this tag family without its tag
	# (#1870): its publication has not finished, and a version computed now
	# from the last tag would list its changes a second time. Another
	# family's release (its own prefix and schedule) is not looked at.
	IN_FLIGHT="$(rs_releases_in_flight "$REPO" "$BASE_SHA" "$TAG_PREFIX" "$BRANCH_PREFIX")" || exit 1
	if [[ -n "$IN_FLIGHT" ]]; then
		# Joined in the shell: a tag prefix may hold "/" (cli/v), which a
		# sed replacement would read as its delimiter.
		VERSIONS=""
		while read -r _ IN_FLIGHT_VERSION; do
			[[ -n "$IN_FLIGHT_VERSION" ]] && VERSIONS+="${TAG_PREFIX}${IN_FLIGHT_VERSION} "
		done <<<"$IN_FLIGHT"
		rs_fail "publish in flight" "the release of ${VERSIONS}is merged and its tag does not exist yet, so version ${NEXT_VERSION} would repeat its changes." \
			"Nothing was published. Re-run all jobs of this run once the tag exists"
		exit 1
	fi
fi

rs_refuse_branch_collision "$REPO" "$DEFAULT_BRANCH" "$BRANCH" "$RELEASE_AUTHOR" || exit 1
if [[ -z "$OWN" ]]; then
	emit "true" "publish" "" ""
	exit 0
fi
if [[ "$(grep -c . <<<"$OWN")" != 1 ]]; then
	NUMBERS="$(cut -d' ' -f1 <<<"$OWN" | sed 's/^/#/' | tr '\n' ' ')"
	hold_then_fail "several version PRs open" "more than one open version PR of ${RELEASE_AUTHOR}: ${NUMBERS}-" \
		"auto-merge was turned off on all of them; close all but one, then re-run all jobs of this run"
fi
read -r PR_NUMBER PR_VERSION PR_HEAD <<<"$OWN"
if [[ "$PR_VERSION" != "$NEXT_VERSION" && "$BUMP_CHANGE" == "supersede" ]] &&
	rs_stable_version_higher "$NEXT_VERSION" "$PR_VERSION"; then
	# The bump grew (#1870): the open PR would ship the newer commits under
	# its lower version. It is retired first, and only then is one
	# replacement published; a failure on the way leaves nothing published
	# and the old PR with auto-merge off (hold_on_failure).
	ENCODED_BRANCH="$(jq -rn --arg b "$BRANCH" '$b | @uri')" || ENCODED_BRANCH="$BRANCH"
	RETIRED="Superseded by the release workflow: the changes on \`${DEFAULT_BRANCH}\` now need version ${NEXT_VERSION}, a higher bump than ${PR_VERSION}, so this pull request must not merge."
	RETIRED+=" Auto-merge was turned off before it was closed. Its replacement is published from \`${BRANCH}\`: ${SERVER_URL}/${REPO}/pulls?q=is%3Apr+head%3A${ENCODED_BRANCH}"
	if [[ -n "${GITHUB_RUN_ID:-}" ]]; then
		RETIRED+=" (run ${SERVER_URL}/${REPO}/actions/runs/${GITHUB_RUN_ID})"
	fi
	rs_retire_obsolete_pr "$REPO" "$PR_NUMBER" "$PR_HEAD" "$RELEASE_AUTHOR" "${BRANCH_PREFIX}${PR_VERSION}" \
		"$DEFAULT_BRANCH" "$PR_VERSION" "$RETIRED" || exit 1
	SETTLED="true"
	log_info "Version PR #${PR_NUMBER} for ${PR_VERSION} was retired; publishing ${NEXT_VERSION}"
	emit "true" "publish" "" ""
	set_github_output "superseded-pr" "$PR_NUMBER"
	set_github_output "superseded-version" "$PR_VERSION"
	echo "superseded-pr=$PR_NUMBER"
	echo "superseded-version=$PR_VERSION"
	exit 0
fi
if [[ "$PR_VERSION" != "$NEXT_VERSION" ]]; then
	hold_then_fail "other version PR open" "version PR #${PR_NUMBER} for ${PR_VERSION} is open and this run computed ${NEXT_VERSION};" \
		"it does not hold the commits since its base, and merging it would ship them as ${PR_VERSION}:" \
		"auto-merge was turned off on #${PR_NUMBER}; close #${PR_NUMBER} and re-run all jobs of this run"
fi

if ! FETCH_LOG="$(rs_git fetch --quiet --no-tags --force origin "+refs/heads/${BRANCH}:refs/remotes/origin/${BRANCH}" 2>&1)"; then
	rs_fail "release branch unreadable" "could not fetch ${BRANCH} of version PR #${PR_NUMBER}: ${FETCH_LOG}"
	exit 1
fi
if [[ "$(rs_local_git rev-parse --verify --quiet "refs/remotes/origin/${BRANCH}^{commit}")" != "$PR_HEAD" ]]; then
	rs_fail "release branch moved" "${BRANCH} changed while version PR #${PR_NUMBER} was read. ${RERUN}"
	exit 1
fi
PARENT="$(rs_local_git rev-parse --verify --quiet "${PR_HEAD}^1")" || PARENT=""
if ! PR_TREE="$(rs_local_git rev-parse --verify --quiet "${PR_HEAD}^{tree}")"; then
	rs_fail "release branch unreadable" "could not read the tree of ${PR_HEAD}"
	exit 1
fi
if [[ "$PARENT" == "$BASE_SHA" && "$PR_TREE" == "$PREPARED_TREE" ]]; then
	log_info "Version PR #${PR_NUMBER} already holds these changes on ${BASE_SHA}"
	emit "false" "unchanged" "$PR_NUMBER" "$PR_HEAD"
	exit 0
fi
if [[ "$BUMP_CHANGE" == "supersede" ]]; then
	# Never overwrite what the workflow did not write (#1870).
	rs_require_unmodified_own_pr "$REPO" "$PR_NUMBER" "$PR_HEAD" "$RELEASE_AUTHOR" "$NEXT_VERSION" || exit 1
fi
# The PR's branch is about to change: no earlier auto-merge may act on it.
rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" "$BRANCH" "$DEFAULT_BRANCH" || exit 1
SETTLED="true"
log_info "Version PR #${PR_NUMBER} is stale; it will be updated"
emit "true" "publish" "$PR_NUMBER" "$PR_HEAD"
