#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail-closed git reads of the live release state for the version-PR
# workflow (#910): the default-branch tip, the tags, release commits and
# ancestry. The GitHub API reads live in release_prs.sh.
#
# Every function either succeeds with a validated value or prints an
# `::error title=<reason>::` annotation (and a failure-reason step output) and
# returns non-zero. Callers must check the status: a read error is never
# "no tag", "no release commit" or "not moved".
#
# Two git contexts:
#   rs_git       - network calls (ls-remote, fetch). Hooks are disabled; the
#                  token, when GH_TOKEN is set, reaches that one git process
#                  as an HTTP header through GIT_CONFIG_*, never on a command
#                  line or in .git/config. The runner's global and system
#                  config stay (proxies, CA bundles).
#   rs_local_git - everything that reads the object store, the index or the
#                  work tree. No token variable in its environment, no global
#                  or system config, hooks and fsmonitor off. Steps that touch
#                  the work tree run without any token in their environment
#                  (see the workflow), so even a git filter could not see one;
#                  the checkout additionally refuses any configured filter.
#
# Usage:
#   source "$LIB_DIR/release_state.sh"

[[ -n "${_LGTM_CI_RELEASE_STATE_LOADED:-}" ]] && return 0
readonly _LGTM_CI_RELEASE_STATE_LOADED=1

# shellcheck source=annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/annotation.sh"

# shellcheck source=github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/github/output.sh"

# Squash merges append " (#123)"; the version may carry a prerelease.
readonly RS_RELEASE_TITLE_RE='^chore\(release\): version ([0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)( \(#[0-9]+\))?$'
readonly RS_VERSION_RE='^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$'
# What to do about a release commit whose tag never came (#2064).
readonly RS_UNTAGGED_DOC="https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/contract/release-state.md#release-commit-without-a-tag"
readonly RS_SHA_RE='^([0-9a-f]{40}|[0-9a-f]{64})$'

# Print an error annotation with a distinct title, record the title as the
# step's machine-readable failure-reason output, and return 1.
# Usage: rs_fail <title> <message...>
rs_fail() {
	local title="$1" reason
	shift
	# stderr: callers capture stdout, and the runner reads commands on both.
	github_annotation --title "${title}" error "$*" >&2
	reason="$(printf '%s' "$title" | tr '[:upper:] ' '[:lower:]-' | tr -cd 'a-z0-9-')"
	if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
		set_github_output failure-reason "${reason}"
	fi
	return 1
}

# Print the step's last failure-reason output (the value GitHub keeps), or
# nothing.
rs_last_failure_reason() {
	if [[ -n "${GITHUB_OUTPUT:-}" && -f "$GITHUB_OUTPUT" ]]; then
		sed -n 's/^failure-reason=//p' "$GITHUB_OUTPUT" | tail -n 1
	fi
}

# After a cleanup wrote its own failure-reason, write the original first and
# the cleanup's second, so the summary shows why the step failed.
# Usage: rs_keep_first_reason "<original>"
rs_keep_first_reason() {
	local original="$1" now
	now="$(rs_last_failure_reason)"
	if [[ -n "$original" && -n "$now" && "$now" != "$original" && -n "${GITHUB_OUTPUT:-}" ]]; then
		set_github_output failure-reason "${original}, then ${now}"
	fi
}

# Network git: hooks off, token as a per-process header.
# Usage: rs_git <git args...>
rs_git() {
	if [[ -z "${GH_TOKEN:-}" ]]; then
		git -c core.hooksPath=/dev/null "$@"
		return
	fi
	local server="${GITHUB_SERVER_URL:-https://github.com}"
	local basic
	basic="$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')"
	GIT_CONFIG_COUNT=1 \
		GIT_CONFIG_KEY_0="http.${server}/.extraheader" \
		GIT_CONFIG_VALUE_0="AUTHORIZATION: basic ${basic}" \
		git -c core.hooksPath=/dev/null "$@"
}

# Run a command with the environment of local git: no token, no global or
# system config, hooks and fsmonitor off for every git it starts.
# Usage: rs_local_env [NAME=VALUE...] <command...>
rs_local_env() {
	env -u GH_TOKEN -u GITHUB_TOKEN -u GH_ENTERPRISE_TOKEN -u GITHUB_ENTERPRISE_TOKEN \
		-u GIT_CONFIG -u GIT_CONFIG_PARAMETERS -u GIT_ASKPASS -u SSH_ASKPASS \
		-u GIT_EXTERNAL_DIFF -u GIT_EXEC_PATH \
		GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ATTR_NOSYSTEM=1 \
		GIT_TERMINAL_PROMPT=0 \
		GIT_CONFIG_COUNT=2 \
		GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null \
		GIT_CONFIG_KEY_1=core.fsmonitor GIT_CONFIG_VALUE_1=false \
		"$@"
}

# Local git: no token, no global or system config, hooks and fsmonitor off.
# Usage: rs_local_git <git args...>
rs_local_git() {
	rs_local_env git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}

# Fail when any filter driver is configured (repository config and its
# includes; global and system config are not read by rs_local_git). Holds
# for filter names not known in advance.
rs_refuse_git_filters() {
	local found rc=0
	found="$(rs_local_git config --includes --name-only --get-regexp '^filter\.' 2>&1)" || rc=$?
	if ((rc == 0)); then
		rs_fail "git filter configured" "refusing to touch the work tree: filter drivers are configured ($(tr '\n' ' ' <<<"$found"))"
		return 1
	fi
	if ((rc != 1)); then
		rs_fail "git config unreadable" "could not read the repository git config: ${found}"
		return 1
	fi
}

# Return 0 when <a> is an ancestor of (or equal to) <b>, 1 when it is not.
# Anything else prints a failure and returns 2.
# Usage: rs_ancestor <a> <b>; rc=$?
rs_ancestor() {
	local rc=0
	rs_local_git merge-base --is-ancestor "$1" "$2" 2>/dev/null || rc=$?
	case "$rc" in
	0 | 1) return "$rc" ;;
	*)
		rs_fail "history unreadable" "could not decide whether $1 is an ancestor of $2"
		return 2
		;;
	esac
}

# Fail when the repository is shallow: ancestry and release-history
# decisions need the full history.
rs_require_full_history() {
	local shallow
	shallow="$(rs_local_git rev-parse --is-shallow-repository 2>&1)" || {
		rs_fail "history unreadable" "could not tell whether the repository is shallow: ${shallow}"
		return 1
	}
	if [[ "$shallow" != "false" ]]; then
		rs_fail "history incomplete" "the repository is shallow; the release state needs the full history"
		return 1
	fi
}

# Print the SHA of exactly one line "<sha>\t<ref>" in an ls-remote listing.
# Returns 1 when the ref is absent, 2 when the listing is malformed.
rs_listing_sha() {
	local listing="$1" ref="$2" sha name count=0 found=""
	while IFS=$'\t' read -r sha name; do
		[[ -n "$sha$name" ]] || continue
		[[ "$name" == "$ref" ]] || continue
		count=$((count + 1))
		found="$sha"
	done <<<"$listing"
	((count == 0)) && return 1
	if ((count > 1)) || [[ ! "$found" =~ $RS_SHA_RE ]]; then
		return 2
	fi
	printf '%s\n' "$found"
}

# Fetch the default branch tip and mirror every remote tag in one fetch,
# deepening a shallow repository. Prints the tip SHA. Local tags are made to
# match origin (added, moved or pruned); nothing is written to origin.
# Usage: tip="$(rs_fetch_tip <branch>)" || exit 1
rs_fetch_tip() {
	local branch="$1" listing listed rc=0 deepen=() fetch_log shallow tip
	[[ -n "$branch" ]] || {
		rs_fail "default branch unknown" "no default branch name was given"
		return 1
	}
	if ! rs_local_git check-ref-format "refs/heads/${branch}"; then
		rs_fail "default branch unreadable" "'${branch}' is not a valid branch name"
		return 1
	fi
	if ! listing="$(rs_git ls-remote origin "refs/heads/${branch}" 2>&1)"; then
		rs_fail "remote unreadable" "could not read refs/heads/${branch} from origin: ${listing}"
		return 1
	fi
	listed="$(rs_listing_sha "$listing" "refs/heads/${branch}")" || rc=$?
	if ((rc == 1)); then
		rs_fail "default branch missing" "origin has no branch ${branch}"
		return 1
	elif ((rc != 0)); then
		rs_fail "remote unreadable" "unexpected ls-remote listing for refs/heads/${branch}"
		return 1
	fi
	shallow="$(rs_local_git rev-parse --is-shallow-repository 2>/dev/null)" || shallow="unknown"
	[[ "$shallow" == "true" ]] && deepen=(--unshallow)
	if ! fetch_log="$(rs_git fetch --quiet --no-tags --force --prune "${deepen[@]}" origin \
		"+refs/heads/${branch}:refs/remotes/origin/${branch}" \
		"+refs/tags/*:refs/tags/*" 2>&1)"; then
		rs_fail "remote unreadable" "could not fetch ${branch} and tags from origin: ${fetch_log}"
		return 1
	fi
	rs_require_full_history || return 1
	tip="$(rs_local_git rev-parse --verify --quiet "refs/remotes/origin/${branch}^{commit}")" || tip=""
	if [[ ! "$tip" =~ $RS_SHA_RE ]]; then
		rs_fail "default branch unreadable" "the fetched ${branch} tip is not a commit"
		return 1
	fi
	printf '%s\n' "$tip"
}

# Print the commit a tag points at. Returns 0 when the tag exists and peels
# to a commit, 1 when the tag is absent, 2 (after a failure) when it exists
# but cannot be read or is not a commit.
# Usage: sha="$(rs_tag_commit <tag>)"; rc=$?
rs_tag_commit() {
	local tag="$1" rc=0 sha
	rs_local_git show-ref --verify --quiet "refs/tags/${tag}" || rc=$?
	if ((rc == 1)); then
		return 1
	elif ((rc != 0)); then
		rs_fail "release tag unreadable" "could not read refs/tags/${tag}"
		return 2
	fi
	if ! sha="$(rs_local_git rev-parse --verify --quiet "refs/tags/${tag}^{commit}")" ||
		[[ ! "$sha" =~ $RS_SHA_RE ]]; then
		rs_fail "release tag unreadable" "tag ${tag} does not point at a commit"
		return 2
	fi
	printf '%s\n' "$sha"
}

# Print the version a release commit subject carries, or nothing.
# Usage: rs_release_version "<subject>"
rs_release_version() {
	if [[ "$1" =~ $RS_RELEASE_TITLE_RE ]]; then
		printf '%s\n' "${BASH_REMATCH[1]}"
	fi
}

# Return 0 when the value is a plain release version (X.Y.Z[-pre]).
rs_valid_version() {
	[[ "$1" =~ $RS_VERSION_RE ]]
}

# Return 0 when the value is a full commit SHA.
rs_valid_sha() {
	[[ "$1" =~ $RS_SHA_RE ]]
}

# Compare two digit-only strings as decimal numbers of any length. Prints gt,
# lt or eq. No shell arithmetic on the values: a component beyond the signed
# 64-bit range would wrap there. Leading zeros are dropped, the longer number
# is the greater, and numbers of one length compare digit by digit, which for
# ASCII digits in the C locale is their numeric order.
# Usage: order="$(rs_decimal_order <a> <b>)"
rs_decimal_order() {
	local a="$1" b="$2"
	local LC_ALL=C
	while [[ "$a" == 0?* ]]; do a="${a#0}"; done
	while [[ "$b" == 0?* ]]; do b="${b#0}"; done
	if ((${#a} > ${#b})); then
		echo gt
	elif ((${#a} < ${#b})); then
		echo lt
	elif [[ "$a" > "$b" ]]; then
		echo gt
	elif [[ "$a" < "$b" ]]; then
		echo lt
	else
		echo eq
	fi
}

# Return 0 when stable version <a> is higher than stable version <b>, 1 when
# it is not. A version with a prerelease on either side is never "higher": a
# prerelease is not a bump of the stable line (#1870). Components of any
# length compare correctly (rs_decimal_order).
# Usage: rs_stable_version_higher <a> <b>
rs_stable_version_higher() {
	local a="$1" b="$2" i
	local -a x y
	local stable='^[0-9]+\.[0-9]+\.[0-9]+$'
	[[ "$a" =~ $stable && "$b" =~ $stable ]] || return 1
	IFS=. read -r -a x <<<"$a"
	IFS=. read -r -a y <<<"$b"
	for i in 0 1 2; do
		case "$(rs_decimal_order "${x[i]}" "${y[i]}")" in
		gt) return 0 ;;
		lt) return 1 ;;
		esac
	done
	return 1
}

# Print the newest stable <prefix>X.Y.Z tag reachable from <ref>, or nothing.
# Fails on a read error.
rs_latest_stable_tag() {
	local ref="$1" prefix="$2" tags tag re
	if ! tags="$(rs_local_git tag --merged "$ref" --sort=-v:refname 2>&1)"; then
		rs_fail "history unreadable" "could not list the tags merged into ${ref}: ${tags}"
		return 1
	fi
	re="^${prefix//./\\.}[0-9]+\.[0-9]+\.[0-9]+$"
	while IFS= read -r tag; do
		if [[ "$tag" =~ $re ]]; then
			printf '%s\n' "$tag"
			return 0
		fi
	done <<<"$tags"
}

# Print the release baseline of <ref> (#1870): "<tag>@<commit>" for the newest
# stable <prefix>X.Y.Z tag reachable from it, with the commit the tag peels
# to, or "none" when no such tag is reachable. The version, the changelog and
# every "since the last release" range of a run start at this tag, so a run
# records it when it computes and compares it again before it publishes: a
# tag that appeared, moved or went away in between means the prepared content
# was built from another starting point. Fails on a read error.
# Usage: baseline="$(rs_release_baseline <ref> <tag-prefix>)" || exit 1
rs_release_baseline() {
	local ref="$1" prefix="$2" tag sha rc=0
	tag="$(rs_latest_stable_tag "$ref" "$prefix")" || return 1
	if [[ -z "$tag" ]]; then
		echo none
		return 0
	fi
	sha="$(rs_tag_commit "$tag")" || rc=$?
	if ((rc == 1)); then
		rs_fail "release tag unreadable" "tag ${tag} went away while it was read"
	fi
	((rc == 0)) || return 1
	printf '%s@%s\n' "$tag" "$sha"
}

# Print the tag the automatic version is computed from at <ref>, or nothing:
# the selection of calculate-version.sh (latest_stable_tag in lib/git.sh with
# its default pattern), which is NOT the configured tag prefix: the newest
# stable tag named vX.Y.Z or bare X.Y.Z among the tags merged into <ref>, in
# git's descending version order of the names. Kept in step with that
# function by tests/bats/unit/release/test_record_release_baseline.bats. Fails
# on a read error, as does the calculation.
# Usage: tag="$(rs_calculation_tag <ref>)" || exit 1
rs_calculation_tag() {
	local ref="$1" tags tag
	if ! tags="$(rs_local_git tag --merged "$ref" --sort=-v:refname 2>&1)"; then
		rs_fail "history unreadable" "could not list the tags merged into ${ref}: ${tags}"
		return 1
	fi
	while IFS= read -r tag; do
		if [[ "$tag" =~ ^v?[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
			printf '%s\n' "$tag"
			return 0
		fi
	done <<<"$tags"
}

# Print the calculation baseline of <ref> (#1870): "<tag>@<commit>" for the
# tag rs_calculation_tag selects, with the commit it peels to, or "none".
# Fails on a read error.
# Usage: baseline="$(rs_calculation_baseline <ref>)" || exit 1
rs_calculation_baseline() {
	local ref="$1" tag sha rc=0
	tag="$(rs_calculation_tag "$ref")" || return 1
	if [[ -z "$tag" ]]; then
		echo none
		return 0
	fi
	sha="$(rs_tag_commit "$tag")" || rc=$?
	if ((rc == 1)); then
		rs_fail "release tag unreadable" "tag ${tag} went away while it was read"
	fi
	((rc == 0)) || return 1
	printf '%s@%s\n' "$tag" "$sha"
}

# Print the one baseline a run with a release window or bump-change:
# supersede computes from (#1870), or fail. <bump> is the caller's bump
# input:
#   explicit          - the version is given, no tag enters it: the baseline
#                       is the tag family's (rs_release_baseline).
#   auto-from-commits - the version is computed from the calculation tag
#                       (rs_calculation_tag), while the changelog and every
#                       release check start at the family's newest tag. The
#                       two must be the same tag at the same commit (or both
#                       absent); that one value is the baseline. Anything else
#                       is refused ("release baseline unsupported"): the
#                       version and the checks would start from different
#                       releases, and a tag arriving in one set would not
#                       show in the other. It is never assumed that the
#                       prefix makes them equal.
# Usage: baseline="$(rs_run_baseline <ref> <tag-prefix> <bump>)" || exit 1
rs_run_baseline() {
	local ref="$1" prefix="$2" bump="$3" family calculation
	family="$(rs_release_baseline "$ref" "$prefix")" || return 1
	case "$bump" in
	explicit) ;;
	auto-from-commits)
		calculation="$(rs_calculation_baseline "$ref")" || return 1
		if [[ "$calculation" != "$family" ]]; then
			rs_fail "release baseline unsupported" "the automatic version is computed from ${calculation} (the newest vX.Y.Z or bare X.Y.Z tag)," \
				"and the newest release tag with tag-prefix '${prefix}' is ${family}: with a release window or bump-change: supersede" \
				"both must be the same tag. Nothing was published. Tag releases as ${prefix}X.Y.Z only when the prefix is v, or give the version with bump: explicit"
			return 1
		fi
		;;
	*)
		rs_fail "bump mode unknown" "bump '${bump}' is not supported; use auto-from-commits or explicit"
		return 1
		;;
	esac
	printf '%s\n' "$family"
}

# Return 0 when the value is a release baseline as rs_release_baseline prints
# it: "none", or "<tag>@<full commit SHA>".
rs_valid_baseline() {
	[[ "$1" == "none" ]] && return 0
	[[ "$1" == ?*@* ]] && rs_valid_sha "${1##*@}"
}

# Write one step output and show it in the log. Usage: rs_output <name> <value>
rs_output() {
	set_github_output "$1" "$2"
	echo "$1=$2"
}

# Print the commit branch <branch> points at on origin, read live. Returns 0
# with the SHA, 1 when origin has no such branch, 2 (after a failure) when
# origin or its reply cannot be read.
# Usage: head="$(rs_remote_branch_head <branch>)"; rc=$?
rs_remote_branch_head() {
	local branch="$1" listing sha rc=0
	if ! listing="$(rs_git ls-remote origin "refs/heads/${branch}" 2>&1)"; then
		rs_fail "remote unreadable" "could not read refs/heads/${branch} from origin: ${listing}"
		return 2
	fi
	sha="$(rs_listing_sha "$listing" "refs/heads/${branch}")" || rc=$?
	((rc == 1)) && return 1
	if ((rc != 0)); then
		rs_fail "remote unreadable" "unexpected ls-remote listing for refs/heads/${branch}"
		return 2
	fi
	printf '%s\n' "$sha"
}

# Print the commits after the newest stable tag up to and including <ref>
# whose subject releases <version>, newest first. Fails on a read error.
# Usage: list="$(rs_release_commits <version> <ref> <tag-prefix>)" || exit 1
rs_release_commits() {
	local version="$1" ref="$2" prefix="$3" last range history sha subject
	last="$(rs_latest_stable_tag "$ref" "$prefix")" || return 1
	range="$ref"
	[[ -n "$last" ]] && range="${last}..${ref}"
	if ! history="$(rs_local_git log --format='%H %s' "$range" 2>&1)"; then
		rs_fail "history unreadable" "could not read the history ${range}: ${history}"
		return 1
	fi
	while IFS=' ' read -r sha subject; do
		[[ -n "$sha" ]] || continue
		if [[ "$(rs_release_version "$subject")" == "$version" ]]; then
			printf '%s\n' "$sha"
		fi
	done <<<"$history"
}

# How many of the newest release commits in a history rs_unpublished_releases
# looks at. A bound, so that a history of any length costs the same and an
# old release from before the tags were named this way stays out of it.
readonly RS_RELEASE_SCAN_LIMIT=10

# Print "<sha> <version>" for each of the newest RS_RELEASE_SCAN_LIMIT release
# commits in the history of <ref> whose tag <prefix><version> does not exist:
# a release whose publication has not finished (#1870). The newest stable tag
# is no cutoff: a later release that is tagged proves nothing about an
# earlier one, which can still be waiting for its tag. A release commit
# whose tag exists is published, wherever the tag is: a tag outside this
# history is the other checks' finding. A release commit older than the
# newest RS_RELEASE_SCAN_LIMIT is not looked at. Fails on a read error.
# Usage: list="$(rs_unpublished_releases <ref> <tag-prefix>)" || exit 1
rs_unpublished_releases() {
	local ref="$1" prefix="$2" history sha subject version rc seen=0
	# Subjects only, read whole before anything is filtered: a pipe that is
	# closed early would turn a short read into "no more release commits".
	if ! history="$(rs_local_git log --format='%H %s' "$ref" 2>&1)"; then
		rs_fail "history unreadable" "could not read the history of ${ref}: ${history}"
		return 1
	fi
	while IFS=' ' read -r sha subject; do
		# Matched here, not through rs_release_version: one subshell per
		# commit of a long history would take seconds.
		[[ "$subject" =~ $RS_RELEASE_TITLE_RE ]] || continue
		version="${BASH_REMATCH[1]}"
		if ! rs_valid_sha "$sha"; then
			rs_fail "history unreadable" "the history of ${ref} holds '${sha}' where a commit was expected"
			return 1
		fi
		seen=$((seen + 1))
		((seen > RS_RELEASE_SCAN_LIMIT)) && break
		rc=0
		rs_tag_commit "${prefix}${version}" >/dev/null || rc=$?
		((rc == 2)) && return 1
		((rc == 0)) && continue
		printf '%s %s\n' "$sha" "$version"
	done <<<"$history"
}

# Return 0 when exactly one release commit for <version> exists between the
# last stable tag and <tip>, it is not in <base>'s history, and it contains
# <base>: tagging it releases everything in <base>. 1 when not; 2 on error.
# Prints the release commit on success.
# Usage: rs_release_contains_base <version> <base> <tip> <prefix>
rs_release_contains_base() {
	local version="$1" base="$2" tip="$3" prefix="$4" releases rc=0
	releases="$(rs_release_commits "$version" "$tip" "$prefix")" || return 2
	[[ -n "$releases" && "$(grep -c . <<<"$releases")" == 1 ]] || return 1
	rs_ancestor "$releases" "$base" || rc=$?
	((rc == 2)) && return 2
	((rc == 0)) && return 1
	rc=0
	rs_ancestor "$base" "$releases" || rc=$?
	((rc == 0)) && printf '%s\n' "$releases"
	return "$rc"
}

# Classify the commit at <ref> for the release-commit guard. Prints one of:
#   ordinary            - not a version release commit
#   tagged <v>          - releases <v>, and the tag is on this commit
#   pending <v>         - releases <v>, untagged, the only release commit
#                         for <v> since the last tag (the tag will land here)
#   late-duplicate <v>  - releases <v>, but the tag is on an earlier commit
# Fails red on a tag outside this history, an unreadable tag or history, or
# a second untagged release commit for the same version.
# Usage: class="$(rs_classify_release_tip <ref> <tag-prefix>)" || exit 1
rs_classify_release_tip() {
	local ref="$1" prefix="$2"
	local sha subject version tag_sha rc others
	rs_require_full_history || return 1
	sha="$(rs_local_git rev-parse --verify "${ref}^{commit}" 2>/dev/null)" || {
		rs_fail "release base unreadable" "cannot resolve ${ref}"
		return 1
	}
	if ! subject="$(rs_local_git log -1 --format=%s "$sha" 2>&1)"; then
		rs_fail "history unreadable" "could not read the subject of ${sha}: ${subject}"
		return 1
	fi
	version="$(rs_release_version "$subject")"
	if [[ -z "$version" ]]; then
		echo "ordinary"
		return 0
	fi
	rc=0
	tag_sha="$(rs_tag_commit "${prefix}${version}")" || rc=$?
	((rc == 2)) && return 1
	if ((rc == 0)); then
		if [[ "$tag_sha" == "$sha" ]]; then
			echo "tagged ${version}"
			return 0
		fi
		rc=0
		rs_ancestor "$tag_sha" "$sha" || rc=$?
		if ((rc == 0)); then
			echo "late-duplicate ${version}"
			return 0
		fi
		((rc == 2)) && return 1
		rs_fail "divergent release tag" "tag ${prefix}${version} points at ${tag_sha}," \
			"which is not in the history of ${sha}; fix the tag, then re-run all jobs of this run"
		return 1
	fi
	# Every release commit for the version since the last tag, on any
	# parent of a merge, other than this one.
	others="$(rs_release_commits "$version" "$sha" "$prefix")" || return 1
	others="$(grep -vx -- "$sha" <<<"$others" || true)"
	if [[ -n "$others" ]]; then
		rs_fail "ambiguous release" "commits $(tr '\n' ' ' <<<"$others")and ${sha} both release ${version}" \
			"and ${prefix}${version} does not exist yet, so it is unknown which commit the tag" \
			"will mark. Re-run all jobs of this run once tag ${prefix}${version} exists"
		return 1
	fi
	echo "pending ${version}"
}
