#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify that a version PR still holds only what the workflow
# published, and retire one that a higher bump made obsolete (#1870).
#
# Only for callers that set bump-change: supersede. Fail closed like
# release_prs.sh: an API error, a malformed reply or a state that cannot be
# proven is red (rs_fail) and never read as "unmodified" or "retired".
#
# "Unmodified" is what GitHub reports about the pull request, not a local
# guess: exactly one commit, the PR head, authored by the release App's bot,
# with the release subject for the version. It works the same on GitHub
# Enterprise Server: no signature or committer is required, because an
# instance without web commit signing reports neither.
#
# Usage:
#   source "$LIB_DIR/release_state.sh"
#   source "$LIB_DIR/release_prs.sh"
#   source "$LIB_DIR/release_supersede.sh"

[[ -n "${_LGTM_CI_RELEASE_SUPERSEDE_LOADED:-}" ]] && return 0
readonly _LGTM_CI_RELEASE_SUPERSEDE_LOADED=1

# jq predicate for one entry of a pull request's commit list.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_COMMIT_SHAPE='
	type == "object"
	and (.sha | type == "string" and test("^([0-9a-f]{40}|[0-9a-f]{64})$"))
	and (.commit | type == "object") and (.commit.message | type == "string")
	and (.author == null or ((.author | type == "object") and (.author.login | type == "string")))'

# What to do with a version PR the workflow will not write to.
readonly RS_MODIFIED_RECOVERY="Its branch was not changed. Move the changes it holds to the default branch through their own pull request, close it, then re-run all jobs of this run"

# Require that own PR <number> holds exactly the one commit this workflow
# publishes for <version>: its head <head-sha>, authored by <author>. A PR
# with a second commit, a commit by anyone else or another subject holds
# changes the workflow did not write and is never refreshed or retired.
# Usage: rs_require_unmodified_own_pr <repo> <number> <head-sha> <author> <version>
rs_require_unmodified_own_pr() {
	local repo="$1" number="$2" head="$3" author="$4" version="$5"
	local raw rows count=0 sha login subject
	raw="$(rs_gh_read "version PR unreadable" "could not list the commits of pull request #${number}" \
		api --paginate "repos/${repo}/pulls/${number}/commits?per_page=100")" || return
	# --paginate prints one JSON array per page; every element is checked.
	if ! jq -e --slurp "length > 0 and all(.[]; type == \"array\" and all(.[]; ${RS_COMMIT_SHAPE}))" \
		<<<"$raw" >/dev/null 2>&1; then
		rs_fail "version PR unreadable" "the commit list of pull request #${number} has a malformed page or entry"
		return 1
	fi
	if ! rows="$(jq -r --slurp '
		add | .[] | [.sha, (.author.login // "-"), (.commit.message | split("\n")[0])] | @tsv
		' <<<"$raw")"; then
		rs_fail "version PR unreadable" "could not read the commit list of pull request #${number}"
		return 1
	fi
	[[ -n "$rows" ]] && count="$(grep -c . <<<"$rows")"
	if ((count != 1)); then
		rs_fail "version PR modified" "version PR #${number} holds ${count} commits, not the one commit this workflow publishes." \
			"${RS_MODIFIED_RECOVERY}"
		return 1
	fi
	IFS=$'\t' read -r sha login subject <<<"$rows"
	if [[ "$sha" != "$head" ]]; then
		rs_fail "release branch moved" "version PR #${number} changed while it was read: its commit is ${sha}, its head was ${head}." \
			"Re-run all jobs of this run"
		return 1
	fi
	if [[ "$login" != "$author" || "$subject" != "chore(release): version ${version}" ]]; then
		rs_fail "version PR modified" "version PR #${number} holds commit ${sha} by ${login} ('${subject}')," \
			"not ${author}'s release commit for ${version}. ${RS_MODIFIED_RECOVERY}"
		return 1
	fi
}

# Print "<sha> <version>" for every release of THIS tag family that is merged
# and not tagged yet: a publish in flight. Starts from the release commits
# without a <tag-prefix><version> tag (rs_unpublished_releases) and asks
# GitHub which pull request each one came from, because the subject
# "chore(release): version X" does not say which family it belongs to:
#   - a pull request from <branch-prefix><version>  -> this family, in flight
#   - pull requests from other branches only        -> another tag family's
#     release (its own tag, its own schedule): not this workflow's business
#   - no pull request at all                        -> cannot be told apart:
#     reported as in flight (fail closed)
# An API error or a malformed reply is red, never "nothing in flight".
# Usage: list="$(rs_releases_in_flight <repo> <ref> <tag-prefix> <branch-prefix>)" || exit 1
rs_releases_in_flight() {
	local repo="$1" ref="$2" prefix="$3" branch_prefix="$4" rows sha version raw refs
	rows="$(rs_unpublished_releases "$ref" "$prefix")" || return 1
	while read -r sha version; do
		[[ -n "$sha" ]] || continue
		raw="$(rs_gh_read "release lookup failed" "could not list the pull requests of release commit ${sha}" \
			api "repos/${repo}/commits/${sha}/pulls?per_page=100")" || return 1
		if ! refs="$(jq -r --slurp '
			if length == 1 and (.[0] | type == "array")
				and all(.[0][]; type == "object" and (.head | type == "object")
					and (.head.ref | type == "string" and length > 0))
			then .[0][].head.ref else error("malformed") end
			' <<<"$raw" 2>/dev/null)"; then
			rs_fail "release lookup unreadable" "the pull request list of release commit ${sha} came back without the expected fields"
			return 1
		fi
		if [[ -z "$refs" ]] || grep -qxF -- "${branch_prefix}${version}" <<<"$refs"; then
			printf '%s %s\n' "$sha" "$version"
		fi
	done <<<"$rows"
}

# Retire own PR <number> for <version>, which a higher bump made obsolete, in
# this order: prove it unmodified, refuse it while it is in the merge queue
# (it can still merge from there), turn auto-merge off and read it back as
# off, read the queue once more, check it is still open at <head-sha>, close
# it with <comment>, and read
# it back as closed and not merged. Nothing is published before every step
# passed, so an obsolete PR can never merge beside its replacement. Repeating
# it after an interruption is safe: every write is preceded by a fresh read.
# Usage: rs_retire_obsolete_pr <repo> <number> <head-sha> <author> <branch> <base> <version> <comment>
rs_retire_obsolete_pr() {
	local repo="$1" number="$2" head="$3" author="$4" branch="$5" base="$6" version="$7" comment="$8"
	local queued detail state merged now
	rs_require_unmodified_own_pr "$repo" "$number" "$head" "$author" "$version" || return 1
	queued="$(rs_pr_queued "$repo" "$number")" || return 1
	if [[ "$queued" != "false" ]]; then
		rs_fail "version PR queued" "obsolete version PR #${number} for ${version} is in the merge queue and can still merge from it;" \
			"it was not removed from the queue or closed. Remove it from the queue by hand, then re-run all jobs of this run"
		return 1
	fi
	rs_hold_auto_merge_off "$repo" "$number" "$author" "$branch" "$base" || return 1
	# Read again, as rs_hold_one_outside_queue does: auto-merge may have
	# queued it between the first read and the write, and turning auto-merge
	# off does not take a pull request out of the queue.
	queued="$(rs_pr_queued "$repo" "$number")" || return 1
	if [[ "$queued" != "false" ]]; then
		rs_fail "version PR queued" "obsolete version PR #${number} for ${version} entered the merge queue while it was being retired and can still merge from it;" \
			"auto-merge is off and it was not closed. Remove it from the queue by hand, then re-run all jobs of this run"
		return 1
	fi
	detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return 1
	read -r _ _ _ _ state merged now _ <<<"$detail"
	if [[ "$state" != "open" || "$now" != "$head" ]]; then
		rs_fail "release branch moved" "obsolete version PR #${number} is now ${state} (merged=${merged}) at ${now}, not open at ${head};" \
			"it was not closed. Re-run all jobs of this run"
		return 1
	fi
	rs_close_own_pr "$repo" "$number" "$author" "$branch" "$base" "$comment" || return 1
	detail="$(rs_pr_detail "$repo" "$number")" || return 1
	read -r _ _ _ _ state merged _ <<<"$detail"
	if [[ "$merged" == "true" ]]; then
		rs_fail "obsolete version PR merged" "version PR #${number} for ${version} merged while it was being retired." \
			"Nothing was published. Re-run all jobs of this run once its tag exists"
		return 1
	fi
	if [[ "$state" != "closed" ]]; then
		rs_fail "version PR close failed" "obsolete version PR #${number} for ${version} is still ${state} after closing it"
		return 1
	fi
	echo "Retired obsolete version PR #${number} for ${version}" >&2
}
