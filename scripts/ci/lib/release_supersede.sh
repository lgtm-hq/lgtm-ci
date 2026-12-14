#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify that a version PR still holds only what the workflow
# published, and retire one that a higher bump made obsolete (#1870).
#
# Only for callers that set bump-change: supersede. Fail closed like
# release_prs.sh: an API error, a malformed reply or a state that cannot be
# proven is red (rs_fail) and never read as "unmodified" or "retired".
#
# "Unmodified" is what GitHub reports, not a local guess, and it is more than
# an author name: the author of a commit is whatever its writer typed, and a
# person can type the bot's. A commit is the workflow's own only with one of:
#
#   signed   - GitHub verified its signature, and its author and committer
#              are the release App's bot (the committer may be GitHub's
#              web-flow). GitHub signs a commit like that only when it was
#              created through the API with the App's token and no custom
#              author or committer, which is how the workflow publishes.
#   recorded - for an instance that does not sign web commits (GitHub
#              Enterprise Server without web commit signing; never
#              github.com): the commit is unsigned, and GitHub's own event
#              record of the pull request shows that nobody but the App ever
#              moved its head by force, deleted it or restored it. A branch
#              without a pull request has no such record and is never proven
#              there.
#
# Usage:
#   source "$LIB_DIR/release_state.sh"
#   source "$LIB_DIR/release_prs.sh"
#   source "$LIB_DIR/release_supersede.sh"

[[ -n "${_LGTM_CI_RELEASE_SUPERSEDE_LOADED:-}" ]] && return 0
readonly _LGTM_CI_RELEASE_SUPERSEDE_LOADED=1

# jq predicate for one commit object, as the pull request commit list and
# the commit endpoint return it.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_COMMIT_SHAPE='
	type == "object"
	and (.sha | type == "string" and test("^([0-9a-f]{40}|[0-9a-f]{64})$"))
	and (.commit | type == "object") and (.commit.message | type == "string")
	and (.author == null or ((.author | type == "object") and (.author.login | type == "string")))
	and (.committer == null or ((.committer | type == "object") and (.committer.login | type == "string")))
	and (.parents == null or (.parents | type == "array" and all(.[]; type == "object" and (.sha | type == "string"))))
	and (.commit.verification == null or ((.commit.verification | type == "object")
		and (.commit.verification.verified | type == "boolean")
		and (.commit.verification.reason == null or (.commit.verification.reason | type == "string"))))'

# jq: one commit object as a TSV row: sha, author login, committer login,
# verified, verification reason, parent count, first parent, message without
# trailing whitespace. No field but the last can be empty.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_COMMIT_ROW='[.sha, (.author.login // "-"), (.committer.login // "-"),
	((.commit.verification.verified // false) | tostring), (.commit.verification.reason // "unsigned"),
	((.parents // []) | length | tostring), ((.parents // [])[0].sha // "-"),
	(.commit.message | sub("[ \t\r\n]+$"; ""))] | @tsv'

# jq predicate for one issue event.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_EVENT_SHAPE='
	type == "object" and (.event | type == "string")
	and (.actor == null or ((.actor | type == "object") and (.actor.login | type == "string")))'

# What to do with a version PR the workflow will not write to.
readonly RS_MODIFIED_RECOVERY="Its branch was not changed. Move the changes it holds to the default branch through their own pull request, close it, then re-run all jobs of this run"

# Print what GitHub's record of one commit proves about who wrote it: signed,
# unsigned (no signature at all, the bot as author) or foreign (anything
# else: another author, a signature GitHub did not verify, or a verified
# signature that is someone else's).
# Usage: rs_commit_evidence <author-login> <committer-login> <verified> <reason> <bot>
rs_commit_evidence() {
	local login="$1" committer="$2" verified="$3" reason="$4" bot="$5"
	if [[ "$login" != "$bot" ]]; then
		echo foreign
	elif [[ "$verified" == "true" && ("$committer" == "$bot" || "$committer" == "web-flow") ]]; then
		echo signed
	elif [[ "$verified" != "true" && "$reason" == "unsigned" ]]; then
		echo unsigned
	else
		echo foreign
	fi
}

# Return 0 when this server signs every commit an App creates through the
# API: github.com. Elsewhere an unsigned commit of the App is possible.
rs_host_signs_app_commits() {
	[[ "${GITHUB_SERVER_URL:-https://github.com}" == "https://github.com" ]]
}

# Require that nobody but <author> ever moved the head of pull request
# <number> by force, deleted it or restored it, from GitHub's event record of
# the pull request. The proof for an unsigned commit on a server that does
# not sign (see the header).
# Usage: rs_require_app_moved_head <repo> <number> <author>
rs_require_app_moved_head() {
	local repo="$1" number="$2" author="$3" raw movers
	raw="$(rs_gh_read "version PR unreadable" "could not list the events of pull request #${number}" \
		api --paginate "repos/${repo}/issues/${number}/events?per_page=100")" || return
	if ! jq -e --slurp "length > 0 and all(.[]; type == \"array\" and all(.[]; ${RS_EVENT_SHAPE}))" \
		<<<"$raw" >/dev/null 2>&1; then
		rs_fail "version PR unreadable" "the event list of pull request #${number} has a malformed page or entry"
		return 1
	fi
	# shellcheck disable=SC2016 # jq program, not shell
	if ! movers="$(jq -r --slurp --arg bot "$author" '
		[add | .[]
			| select(.event == "head_ref_force_pushed" or .event == "head_ref_deleted" or .event == "head_ref_restored")
			| select((.actor.login // "-") != $bot)
			| "\(.event) by \(.actor.login // "an unknown actor")"] | unique | join(", ")
		' <<<"$raw")"; then
		rs_fail "version PR unreadable" "could not read the event list of pull request #${number}"
		return 1
	fi
	if [[ -n "$movers" ]]; then
		rs_fail "version PR modified" "the head of version PR #${number} was moved by someone other than ${author} (${movers})," \
			"and its commit carries no signature that proves the workflow wrote it. ${RS_MODIFIED_RECOVERY}"
		return 1
	fi
}

# Require that own PR <number> holds exactly the one commit this workflow
# publishes for <version>: its head <head-sha>, with the release message and
# nothing after it, and proven to be the App's (signed, or recorded; see the
# header). A PR with a second commit, another message, or a commit that only
# names the bot as author holds changes the workflow did not write and is
# never refreshed, retired or reported as unchanged.
# Usage: rs_require_unmodified_own_pr <repo> <number> <head-sha> <author> <version>
rs_require_unmodified_own_pr() {
	local repo="$1" number="$2" head="$3" author="$4" version="$5"
	local raw rows count=0 sha login committer verified reason message expected
	raw="$(rs_gh_read "version PR unreadable" "could not list the commits of pull request #${number}" \
		api --paginate "repos/${repo}/pulls/${number}/commits?per_page=100")" || return
	# --paginate prints one JSON array per page; every element is checked.
	if ! jq -e --slurp "length > 0 and all(.[]; type == \"array\" and all(.[]; ${RS_COMMIT_SHAPE}))" \
		<<<"$raw" >/dev/null 2>&1; then
		rs_fail "version PR unreadable" "the commit list of pull request #${number} has a malformed page or entry"
		return 1
	fi
	if ! rows="$(jq -r --slurp "add | .[] | ${RS_COMMIT_ROW}" <<<"$raw")"; then
		rs_fail "version PR unreadable" "could not read the commit list of pull request #${number}"
		return 1
	fi
	[[ -n "$rows" ]] && count="$(grep -c . <<<"$rows")"
	if ((count != 1)); then
		rs_fail "version PR modified" "version PR #${number} holds ${count} commits, not the one commit this workflow publishes." \
			"${RS_MODIFIED_RECOVERY}"
		return 1
	fi
	IFS=$'\t' read -r sha login committer verified reason _ _ message <<<"$rows"
	if [[ "$sha" != "$head" ]]; then
		rs_fail "release branch moved" "version PR #${number} changed while it was read: its commit is ${sha}, its head was ${head}." \
			"Re-run all jobs of this run"
		return 1
	fi
	expected="chore(release): version ${version}"
	if [[ "$login" != "$author" || "$message" != "$expected" ]]; then
		# @tsv writes a line break inside the message as the two characters \n.
		rs_fail "version PR modified" "version PR #${number} holds commit ${sha} by ${login} ('${message%%\\n*}')," \
			"not ${author}'s release commit for ${version} with the message '${expected}' alone. ${RS_MODIFIED_RECOVERY}"
		return 1
	fi
	case "$(rs_commit_evidence "$login" "$committer" "$verified" "$reason" "$author")" in
	signed) return 0 ;;
	unsigned)
		if rs_host_signs_app_commits; then
			rs_fail "version PR modified" "commit ${sha} of version PR #${number} names ${author} as its author but is not signed," \
				"and every commit this workflow publishes carries GitHub's verified signature: someone else wrote it. ${RS_MODIFIED_RECOVERY}"
			return 1
		fi
		rs_require_app_moved_head "$repo" "$number" "$author" || return 1
		;;
	*)
		rs_fail "version PR modified" "commit ${sha} of version PR #${number} names ${author} as its author, but GitHub does not attribute it to the release App" \
			"(committer ${committer}, signature ${reason}): someone else wrote it. ${RS_MODIFIED_RECOVERY}"
		return 1
		;;
	esac
}

# Require that commit <sha>, the head of release branch <branch> that no open
# pull request explains, is the workflow's own release commit for <version>:
# signed by GitHub for the App, the release message alone, and exactly one
# parent that is in the history of <base-sha>. Then the branch holds nothing
# but default-branch history and what an earlier run generated (a PR closed
# by hand, a run that died between the branch write and the pull request),
# and replacing it loses nothing. Anything else is refused and never
# overwritten.
# Usage: rs_require_own_release_commit <repo> <branch> <sha> <author> <version> <base-sha>
rs_require_own_release_commit() {
	local repo="$1" branch="$2" sha="$3" author="$4" version="$5" base="$6"
	local raw row csha login committer verified reason parents parent message why="" rc=0
	local recovery="It was not overwritten and nothing was published. Delete or rename the branch (move anything it holds elsewhere first), then re-run all jobs of this run"
	raw="$(rs_gh_read "release branch unreadable" "could not read commit ${sha}, the head of ${branch}" \
		api "repos/${repo}/commits/${sha}")" || return 1
	if ! row="$(jq -er --slurp "
		if length == 1 and (.[0] | (${RS_COMMIT_SHAPE}) and (.parents | type == \"array\"))
		then .[0] | ${RS_COMMIT_ROW} else error(\"malformed\") end
		" <<<"$raw" 2>/dev/null)"; then
		rs_fail "release branch unreadable" "commit ${sha}, the head of ${branch}, came back without the expected fields"
		return 1
	fi
	IFS=$'\t' read -r csha login committer verified reason parents parent message <<<"$row"
	if [[ "$csha" != "$sha" ]]; then
		rs_fail "release branch unreadable" "asked for commit ${sha} and got ${csha}"
		return 1
	fi
	if [[ "$(rs_commit_evidence "$login" "$committer" "$verified" "$reason" "$author")" != "signed" ]]; then
		why="its head commit is not proven to be the release workflow's (author ${login}, committer ${committer}, signature ${reason})"
	elif [[ "$message" != "chore(release): version ${version}" ]]; then
		# @tsv writes a line break inside the message as the two characters \n.
		why="its head commit is not the release commit for ${version} ('${message%%\\n*}')"
	elif [[ "$parents" != "1" ]]; then
		why="its head commit has ${parents} parents, not one"
	elif ! rs_local_git cat-file -e "${parent}^{commit}" 2>/dev/null; then
		why="its head commit is built on ${parent}, which is not in the history of ${base}"
	else
		rs_ancestor "$parent" "$base" || rc=$?
		((rc == 2)) && return 1
		((rc == 0)) || why="its head commit is built on ${parent}, which is not in the history of ${base}"
	fi
	if [[ -n "$why" ]]; then
		rs_fail "release branch occupied" "branch ${branch} exists at ${sha} with no open version pull request, and ${why}." \
			"${recovery}"
		return 1
	fi
	echo "Branch ${branch} holds an earlier release commit of this workflow (${sha}); it is replaced at exactly that head" >&2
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
# Every page of the association list is read before a release is put down
# as another family's. An API error or a malformed page is red, never
# "nothing in flight".
# Usage: list="$(rs_releases_in_flight <repo> <ref> <tag-prefix> <branch-prefix>)" || exit 1
rs_releases_in_flight() {
	local repo="$1" ref="$2" prefix="$3" branch_prefix="$4" rows sha version raw refs
	rows="$(rs_unpublished_releases "$ref" "$prefix")" || return 1
	while read -r sha version; do
		[[ -n "$sha" ]] || continue
		raw="$(rs_gh_read "release lookup failed" "could not list the pull requests of release commit ${sha}" \
			api --paginate "repos/${repo}/commits/${sha}/pulls?per_page=100")" || return 1
		# --paginate prints one JSON array per page; every element is checked.
		if ! refs="$(jq -r --slurp '
			if length > 0 and all(.[]; type == "array"
				and all(.[]; type == "object" and (.head | type == "object")
					and (.head.ref | type == "string" and length > 0)))
			then add | .[].head.ref else error("malformed") end
			' <<<"$raw" 2>/dev/null)"; then
			rs_fail "release lookup unreadable" "the pull request list of release commit ${sha} has a malformed page or entry"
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
