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
# For every caller (#2219): the release tag and the tag the version starts at must
# be as record-release-baseline.sh saw them (RELEASE_BASELINE, CALCULATION_BASELINE),
# else red ("release baseline changed"). An own PR for the same version is refreshed,
# or reported unchanged, only when it is proven unmodified, else red ("version PR
# modified"). The destination branch is read from origin before anything is retired or
# published. It must be absent, the head of the own PR that is refreshed, or (with no
# pull request on it) provably an earlier release commit of this workflow, else red
# ("release branch occupied"). What was found goes out as expected-head ("absent" or a
# SHA): publish-version-pr.sh moves the branch only from exactly that state.
#
# Opt-in checks (#1870), off unless the caller asks:
#
#   BUMP_CHANGE=supersede - one own PR for a LOWER stable version is retired
#       here, right before publication: proven unmodified, refused while it
#       is in the merge queue, auto-merge turned off and read back, closed
#       with a comment that points at the replacement, read back as closed
#       and not merged. Then publish=true (superseded-pr, superseded-version).
#   PUBLISH_GUARD=true - a release commit of this tag family in the base's
#       history whose tag does not exist yet is a publish in flight: red
#       ("publish in flight"), because a version computed beside it would
#       repeat its changes. A release of another tag family is ignored.
#       The scan covers the newest release commits of the history on both
#       sides of the newest tag: an earlier release that still waits for its
#       tag is found behind a later one that already has its own.
#       RELEASE_BASELINE is then required.
#       With PUBLISH_GUARD=false an untagged release commit after the newest
#       release tag is a warning and the untagged-releases output (#2064).
#   WINDOW_REASON=open-candidate - the run is outside its release window and
#       went on only for the version PRs the window step saw
#       (WINDOW_CANDIDATES). The open own PRs must still be exactly those;
#       otherwise red ("release candidate changed") and nothing is created.
#       Only this step's own retirement of that candidate is followed by a
#       new pull request. A refresh is an update of that one pull request by
#       its number, and publish-version-pr.sh never opens one in its place.
#
#   outcome=handover - no publication or review from here; handover-run
#       names the newer run after the PR hold and live run checks
#
# A version PR that is behind its branch (#2219): GitHub can miss a push, and
# the PR then stays at the earlier commit for good. When they differ, this step
# waits once, before it reads main, the tags and the releases, so that all of
# them are as they are after the wait. The head of the branch must then be
# proven to be the workflow's own release commit. A PR that has caught up is
# used as it is. One that has not, with neither of the two moved, is retired
# like an obsolete one and replaced (superseded-pr, superseded-version), also
# without BUMP_CHANGE: branch and PR are compared with the proven state once
# more right before the close, and the replacement is published by
# publish-version-pr.sh from exactly that commit (expected-head). A commit by
# anybody else on the branch is red and is never overwritten.
#
# Everything else fails red with its own reason (failure-reason output). A
# default branch move without a proven successor is red: the files were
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
#   RUN_LOOKUP_TOKEN - job token for Actions run metadata only
#   KNOWN_PR         - own PR identified by the earlier PR check
#   SKIP_PATTERNS    - caller's release guard patterns
#   TAG_PREFIX        - Tag prefix (default: v)
#   REPO              - owner/name (default: GITHUB_REPOSITORY)
#   GH_TOKEN          - Token for git fetch and gh
#   BUMP_CHANGE       - refuse (default) or supersede
#   PUBLISH_GUARD     - true refuses while another release is unpublished
#                       (default false)
#   RELEASE_BASELINE  - baseline output of record-release-baseline.sh;
#                       required with PUBLISH_GUARD=true, checked when set
#   CALCULATION_BASELINE - its calculation output (default: RELEASE_BASELINE)
#   BUMP_MODE         - The caller's bump input: auto-from-commits (default)
#                       or explicit
#   WINDOW_REASON     - reason output of decide-release-window.sh
#   WINDOW_CANDIDATES - its candidates output
#
# Outputs: publish, outcome, pr-number, pr-head, failure-reason,
# untagged-releases (without PUBLISH_GUARD, when there are any), expected-head (with
# publish=true); when a PR was retired superseded-pr, superseded-version

set -euo pipefail

# Never pass the job token to git or App-authenticated commands.
export -n RUN_LOOKUP_TOKEN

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
: "${RELEASE_BASELINE:=}"
: "${CALCULATION_BASELINE:=$RELEASE_BASELINE}"
: "${BUMP_MODE:=auto-from-commits}"
: "${WINDOW_REASON:=}"
: "${WINDOW_CANDIDATES:=}"
TAG_PREFIX="${TAG_PREFIX-v}"
REPO="${REPO:-${GITHUB_REPOSITORY:-}}"
SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"

# The state the destination branch must still be in when it is written: "absent",
# or the commit it points at.
EXPECTED_HEAD=""

emit() {
	rs_output "publish" "$1"
	rs_output "outcome" "$2"
	rs_output "pr-number" "$3"
	rs_output "pr-head" "$4"
	if [[ "$1" == "true" ]]; then
		rs_output "expected-head" "$EXPECTED_HEAD"
	fi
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
if [[ -n "$RELEASE_BASELINE" ]] && ! rs_valid_baseline "$RELEASE_BASELINE"; then
	rs_fail "release baseline unreadable" "RELEASE_BASELINE '${RELEASE_BASELINE}' is neither none nor <tag>@<commit>"
	exit 1
fi
if [[ "$PUBLISH_GUARD" == "true" && -z "$RELEASE_BASELINE" ]]; then
	rs_fail "release baseline unreadable" "no release baseline was recorded when the version was computed, so a release tagged since cannot be told. ${RERUN}"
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

# The own PR for this version and its branch, when they differ (#2219): GitHub is
# late, or it missed the push for good. The wait comes before every live check
# below. A branch that cannot be read is reported where it is fetched.
BEHIND=""
read -r PR_NUMBER PR_VERSION PR_HEAD <<<"$OWN"
if [[ "$PR_VERSION" == "$NEXT_VERSION" ]] && AT="$(GITHUB_OUTPUT="" rs_remote_branch_head "$BRANCH" 2>/dev/null)" &&
	[[ "$AT" != "$PR_HEAD" ]]; then
	log_info "${BRANCH} is at ${AT} and version PR #${PR_NUMBER} at ${PR_HEAD}. Reading both again."
	BEHIND="${OWN} ${AT}"
	sleep $((15 * ${RS_RETRY_DELAY:-2}))
	OWN="$(rs_own_version_prs "$REPO" "$DEFAULT_BRANCH" "$RELEASE_AUTHOR" "$BRANCH_PREFIX")" || exit 1
	if [[ "$OWN" != "${PR_NUMBER} ${PR_VERSION} "* ]]; then
		rs_fail "version PR not open" "version PR #${PR_NUMBER} was closed, merged or replaced while this run waited for it to show its branch. ${RERUN}"
		exit 1
	fi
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
	if [[ -z "${KNOWN_PR:-}" || "$OWN" == "${KNOWN_PR:-} "* ]] &&
		rs_handover "$REPO" "$DEFAULT_BRANCH" "$TIP" "$RELEASE_AUTHOR" "$BRANCH_PREFIX" "$OWN"; then
		emit "false" "handover" "" ""
		exit 0
	fi
	rs_fail "default branch moved" "${DEFAULT_BRANCH} moved from ${BASE_SHA} to ${TIP} after version ${NEXT_VERSION} was computed. ${RERUN}"
	exit 1
fi

if [[ -n "$RELEASE_BASELINE" ]]; then
	# The tags were mirrored again above. Every range below starts at the
	# newest release tag, so it must still be the tag the version and the
	# changelog were computed from (#1870): with another one (a release
	# tagged meanwhile, a tag moved or deleted) the ranges would look clean
	# while the prepared files still hold what that release shipped.
	NOW_BASELINE="$(rs_release_baseline "$BASE_SHA" "$TAG_PREFIX")" || exit 1
	if [[ "$NOW_BASELINE" != "$RELEASE_BASELINE" ]]; then
		rs_fail "release baseline changed" "version ${NEXT_VERSION} and its files were computed from release ${RELEASE_BASELINE}, and the newest ${TAG_PREFIX} release tag in the history of ${BASE_SHA} is now ${NOW_BASELINE}:" \
			"a release was tagged, moved or removed while this run prepared, so its changelog and version start from the wrong release. ${RERUN}"
		exit 1
	fi
	case "$BUMP_MODE" in
	explicit) ;;
	auto-from-commits)
		# The tag the automatic version starts from is chosen by name (vX.Y.Z
		# or bare X.Y.Z), not by TAG_PREFIX, so it is compared with itself.
		NOW_CALCULATION="$(rs_calculation_baseline "$BASE_SHA")" || exit 1
		if [[ "$NOW_CALCULATION" != "$CALCULATION_BASELINE" ]]; then
			rs_fail "release baseline changed" "version ${NEXT_VERSION} was computed from release ${CALCULATION_BASELINE}, and the automatic version in the history of ${BASE_SHA} would now be computed from ${NOW_CALCULATION}" \
				"(the newest vX.Y.Z or bare X.Y.Z tag): a version tag arrived, moved or went away while this run prepared. ${RERUN}"
			exit 1
		fi
		;;
	*)
		rs_fail "bump mode unknown" "bump '${BUMP_MODE}' is not supported; use auto-from-commits or explicit"
		exit 1
		;;
	esac
fi

PENDING="$(rs_release_commits "$NEXT_VERSION" "$BASE_SHA" "$TAG_PREFIX")" || exit 1
if [[ -n "$PENDING" ]]; then
	rs_fail "release pending" "commit $(tr '\n' ' ' <<<"$PENDING")already releases ${NEXT_VERSION} and ${TAG} does not exist yet." \
		"Nothing was published. Re-run all jobs of this run once ${TAG} exists. If it does not follow, see ${RS_UNTAGGED_DOC}"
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
			"Nothing was published. Re-run all jobs of this run once the tag exists. If it does not follow, see ${RS_UNTAGGED_DOC}"
		exit 1
	fi
else
	# Without an opt-in the same finding is reported, not refused (#2064): a
	# repository may hold old release commits that were never tagged, so one
	# behind the newest release tag is left out. An API error here only leaves
	# open whose release it is.
	LAST_TAG="$(rs_latest_stable_tag "$BASE_SHA" "$TAG_PREFIX")" || exit 1
	WHOSE=""
	if ! UNTAGGED="$(GITHUB_OUTPUT="" rs_releases_in_flight "$REPO" "$BASE_SHA" "$TAG_PREFIX" "$BRANCH_PREFIX" 2>/dev/null)"; then
		UNTAGGED="$(rs_unpublished_releases "$BASE_SHA" "$TAG_PREFIX")" || exit 1
		WHOSE=" Their pull requests could not be read, so some may belong to another tag family."
	fi
	NAMES=""
	while read -r UNTAGGED_SHA UNTAGGED_VERSION; do
		[[ -n "$UNTAGGED_SHA" ]] || continue
		[[ -n "$LAST_TAG" ]] && rs_local_git merge-base --is-ancestor "$UNTAGGED_SHA" "refs/tags/${LAST_TAG}" && continue
		NAMES+="${NAMES:+, }${TAG_PREFIX}${UNTAGGED_VERSION} (${UNTAGGED_SHA})"
	done <<<"$UNTAGGED"
	if [[ -n "$NAMES" ]]; then
		github_annotation --title "release without a tag" warning "${NAMES}: merged as a release, and the tag does not exist." \
			"A version PR may repeat these changes.${WHOSE} What to do: ${RS_UNTAGGED_DOC}"
		set_github_output "untagged-releases" "$NAMES"
	fi
fi

rs_refuse_branch_collision "$REPO" "$DEFAULT_BRANCH" "$BRANCH" "$RELEASE_AUTHOR" || exit 1

if [[ "$WINDOW_REASON" == "open-candidate" ]]; then
	# Outside the window (#1870) this run may refresh or retire the version
	# PR it was let through for, and nothing else. A candidate that was
	# closed, merged or replaced since must not turn into a new pull request.
	rs_require_same_candidates "$WINDOW_CANDIDATES" "$OWN" || exit 1
fi

# The destination branch as it is on origin now, read before anything is retired
# or published. Empty: origin has no such branch.
rc=0
DESTINATION="$(rs_remote_branch_head "$BRANCH")" || rc=$?
((rc == 2)) && exit 1

# With no own PR on the destination branch (a new pull request is about to
# be opened from it): the branch must not exist, or hold nothing but an
# earlier release commit of this workflow. Sets EXPECTED_HEAD.
require_free_destination() {
	if [[ -z "$DESTINATION" ]]; then
		EXPECTED_HEAD="absent"
		return 0
	fi
	rs_require_own_release_commit "$REPO" "$BRANCH" "$DESTINATION" "$RELEASE_AUTHOR" "$NEXT_VERSION" "$BASE_SHA" || exit 1
	EXPECTED_HEAD="$DESTINATION"
}

# Retire own PR <PR_NUMBER>, say <why> and where its replacement comes from,
# and end the step: the next one publishes that replacement. The PR's branch
# must be at <branch-sha> right before the close. A failure on the way leaves
# nothing published and the PR with auto-merge off (hold_on_failure).
# Usage: retire_and_publish <why> <branch-sha>
retire_and_publish() {
	local encoded comment="$1"
	encoded="$(jq -rn --arg b "$BRANCH" '$b | @uri')" || encoded="$BRANCH"
	comment+=" Auto-merge was turned off before it was closed. Its replacement is published from \`${BRANCH}\`: ${SERVER_URL}/${REPO}/pulls?q=is%3Apr+head%3A${encoded}"
	if [[ -n "${GITHUB_RUN_ID:-}" ]]; then
		comment+=" (run ${SERVER_URL}/${REPO}/actions/runs/${GITHUB_RUN_ID})"
	fi
	rs_retire_obsolete_pr "$REPO" "$PR_NUMBER" "$PR_HEAD" "$RELEASE_AUTHOR" "${BRANCH_PREFIX}${PR_VERSION}" \
		"$DEFAULT_BRANCH" "$PR_VERSION" "$comment" "$2" || exit 1
	SETTLED="true"
	log_info "Version PR #${PR_NUMBER} for ${PR_VERSION} was retired; publishing ${NEXT_VERSION}"
	emit "true" "publish" "" ""
	rs_output "superseded-pr" "$PR_NUMBER"
	rs_output "superseded-version" "$PR_VERSION"
	exit 0
}

if [[ -z "$OWN" ]]; then
	require_free_destination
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
	# replacement published. The replacement's branch is checked before the
	# old PR is touched: a branch someone else holds must not cost the open
	# PR its place.
	require_free_destination
	# The branch of the old PR can be ahead of it, when GitHub missed a push
	# (#2219). Only the workflow's own commit may be there.
	OLD_BRANCH="${BRANCH_PREFIX}${PR_VERSION}"
	AT="$(rs_remote_branch_head "$OLD_BRANCH")" || [[ $? == 1 ]] || exit 1
	if [[ -n "$AT" && "$AT" != "$PR_HEAD" ]]; then
		rs_require_own_release_commit "$REPO" "$OLD_BRANCH" "$AT" "$RELEASE_AUTHOR" "$PR_VERSION" "$BASE_SHA" \
			"while version PR #${PR_NUMBER} is at ${PR_HEAD}" || exit 1
	fi
	retire_and_publish "Superseded by the release workflow: the changes on \`${DEFAULT_BRANCH}\` now need version ${NEXT_VERSION}, a higher bump than ${PR_VERSION}, so this pull request must not merge." "$AT"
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
AT="$(rs_local_git rev-parse --verify --quiet "refs/remotes/origin/${BRANCH}^{commit}")" || AT=""
if [[ "$AT" != "$PR_HEAD" && "$BEHIND" != "${OWN} ${AT}" ]]; then
	rs_fail "release branch moved" "${BRANCH} changed while version PR #${PR_NUMBER} was read. ${RERUN}"
	exit 1
fi
if [[ -n "$BEHIND" ]]; then
	rs_require_own_release_commit "$REPO" "$BRANCH" "$AT" "$RELEASE_AUTHOR" "$NEXT_VERSION" "$BASE_SHA" \
		"while version PR #${PR_NUMBER} is at ${PR_HEAD}" || exit 1
fi
if [[ "$AT" != "$PR_HEAD" ]]; then
	EXPECTED_HEAD="$AT"
	retire_and_publish "Out of date: GitHub missed a push to \`${BRANCH}\`. The branch is at ${AT}, and this pull request stayed at ${PR_HEAD}, so it must not merge." "$AT"
fi
if [[ "$DESTINATION" != "$PR_HEAD" ]]; then
	rs_fail "release branch moved" "${BRANCH} was at ${DESTINATION:-no commit} and is at ${PR_HEAD} now: it changed while version PR #${PR_NUMBER} was read. ${RERUN}"
	exit 1
fi
# Never overwrite what the workflow did not write (#1870), and never call it
# unchanged either: a head with this run's parent and tree can still be someone
# else's commit (an amended message, another author), and "unchanged" hands the PR
# to review and auto-merge as it is.
rs_require_unmodified_own_pr "$REPO" "$PR_NUMBER" "$PR_HEAD" "$RELEASE_AUTHOR" "$NEXT_VERSION" || exit 1
EXPECTED_HEAD="$PR_HEAD"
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
# The PR's branch is about to change: no earlier auto-merge may act on it.
rs_hold_auto_merge_off "$REPO" "$PR_NUMBER" "$RELEASE_AUTHOR" "$BRANCH" "$DEFAULT_BRANCH" || exit 1
SETTLED="true"
log_info "Version PR #${PR_NUMBER} is stale; it will be updated"
emit "true" "publish" "$PR_NUMBER" "$PR_HEAD"
