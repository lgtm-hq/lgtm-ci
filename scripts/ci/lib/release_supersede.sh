#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify that a version PR still holds only what the workflow
# published, and retire one that a higher bump made obsolete (#1870).
#
# For callers that set bump-change: supersede, and for a run outside its
# release window that keeps an open version PR current. Fail closed like
# release_prs.sh: an API error, a malformed reply or a state that cannot be
# proven is red (rs_fail) and never read as "unmodified" or "retired".
#
# "Unmodified" is what GitHub reports, not a local guess, and it is more than
# an author name: the author of a commit is whatever its writer typed, and a
# person can type the bot's. A commit is the workflow's own only when GitHub
# verified its signature and its author and committer are the release App's
# bot (the committer may be GitHub's web-flow). GitHub signs a commit like
# that only when it was created through the API with the App's token and no
# custom author or committer, which is how the workflow publishes.
#
# On github.com and *.ghe.com there is no second kind of proof. An unsigned commit, a
# commit whose verification GitHub did not report, and a pull request with an empty or
# clean event history prove nothing about who wrote the head: a writer can put an
# unsigned commit with the bot's name and the release subject on the branch before the
# pull request exists, and no event of that pull request records it.
#
# Another server may not sign the commits an App creates (GitHub Enterprise Server
# without web commit signing). There, and only when it reports a commit as unsigned, the
# author and the committer must both be the App's bot account, by its id (#2219). This
# keeps a person's commit from being overwritten by mistake. It is no proof against
# somebody with write access who pretends to be the bot.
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
# verified, verification reason, parent count, first parent, author id, committer
# id, message without trailing whitespace. No field but the last can be empty. Only an explicit
# "verified": true prints true; a commit without a verification object is
# "false" with the reason "not-reported", never something that counts.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_COMMIT_ROW='[.sha, (.author.login // "-"), (.committer.login // "-"),
	((.commit.verification.verified == true) | tostring),
	(if .commit.verification == null then "not-reported" else (.commit.verification.reason // "no-reason") end),
	((.parents // []) | length | tostring), ((.parents // [])[0].sha // "-"),
	((.author.id // 0) | tostring), ((.committer.id // 0) | tostring),
	(.commit.message | sub("[ \t\r\n]+$"; ""))] | @tsv'

# What to do with a version PR the workflow will not write to.
readonly RS_MODIFIED_RECOVERY="Its branch was not changed. Move the changes it holds to the default branch through their own pull request, close it, delete or rename its branch, then re-run all jobs of this run"

# What counts as the workflow's own commit.
readonly RS_UNSIGNED_NOTE="A commit counts as the workflow's own only with GitHub's verified signature for the release App or, on a server other than github.com and *.ghe.com that reports it as unsigned, when the App's bot account is its author and committer"

# Return 0 when the server of this run signs the commits an App creates.
rs_server_signs() {
	local server="${GITHUB_SERVER_URL:-https://github.com}"
	[[ "${server%/}" == "https://github.com" || "${server%/}" == https://*.ghe.com ]]
}

# Learn the id of <bot> in RS_APP_ACCOUNT where the server may not sign, once. Fails when
# the server cannot tell it: then nobody can say whose an unsigned commit is.
# Usage: rs_learn_bot <bot> || exit 1
RS_APP_ACCOUNT=""
rs_learn_bot() {
	local bot="$1" raw
	if rs_server_signs || [[ -n "$RS_APP_ACCOUNT" ]]; then
		return 0
	fi
	raw="$(rs_gh_read "release identity unknown" "could not read the account of ${bot}" api "users/$(jq -rn --arg b "$bot" '$b | @uri')")" || return 1
	if ! RS_APP_ACCOUNT="$(jq -er --arg b "$bot" 'select(.login == $b and .type == "Bot") | .id | select(type == "number" and . > 0)' <<<"$raw" 2>/dev/null)"; then
		rs_fail "release identity unknown" "this server does not say which account ${bot} is, and it may not sign commits, so nobody can tell the workflow's commits from others. Nothing was published"
		return 1
	fi
}

# Return 0 only when GitHub's record of one commit says that the release App
# <bot> wrote it: the signature is verified, the author is <bot> and the committer
# is <bot> or GitHub's web-flow. On a server that does not sign, a commit it reports
# as unsigned counts when both accounts are the bot's by id (rs_learn_bot first);
# RS_UNSIGNED then is true. Everything else returns 1: another author, a signature
# GitHub did not verify, or one that is someone else's.
# Usage: rs_commit_is_apps <author-login> <committer-login> <verified> <bot> <reason> <author-id> <committer-id>
RS_UNSIGNED=false
rs_commit_is_apps() {
	local login="$1" committer="$2" verified="$3" bot="$4" reason="$5" author_id="$6" committer_id="$7"
	if [[ "$verified" == "true" ]]; then
		[[ "$login" == "$bot" && ("$committer" == "$bot" || "$committer" == "web-flow") ]]
		return
	fi
	[[ -n "$RS_APP_ACCOUNT" && "$reason" == "unsigned" && "$author_id" == "$RS_APP_ACCOUNT" && "$committer_id" == "$RS_APP_ACCOUNT" ]] || return 1
	RS_UNSIGNED=true
}

# Require that own PR <number> holds exactly the one commit this workflow
# publishes for <version>: its head <head-sha>, with the release message and
# nothing after it, and proven to be the App's by GitHub's verified signature
# (see the header). A PR with a second commit, another message, or a commit
# that only names the bot as author holds changes the workflow did not write
# and is never refreshed, retired or reported as unchanged.
# Usage: rs_require_unmodified_own_pr <repo> <number> <head-sha> <author> <version>
rs_require_unmodified_own_pr() {
	local repo="$1" number="$2" head="$3" author="$4" version="$5"
	local raw rows count=0 sha login committer verified reason author_id committer_id message expected
	rs_learn_bot "$author" || return 1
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
	IFS=$'\t' read -r sha login committer verified reason _ _ author_id committer_id message <<<"$rows"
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
	if ! rs_commit_is_apps "$login" "$committer" "$verified" "$author" "$reason" "$author_id" "$committer_id"; then
		rs_fail "version PR modified" "commit ${sha} of version PR #${number} names ${author} as its author, but GitHub does not report it as signed by the release App" \
			"(committer ${committer}, verified ${verified}, signature ${reason}): it is not proven to be the workflow's. ${RS_UNSIGNED_NOTE}. ${RS_MODIFIED_RECOVERY}"
		return 1
	fi
}

# Require that commit <sha>, the head of release branch <branch> that no open
# pull request explains, is the workflow's own release commit for <version>:
# signed by GitHub for the App, the release message alone, and exactly one
# parent that is in the history of <base-sha>. Then the branch holds nothing
# but default-branch history and what an earlier run generated (a PR closed
# by hand, a run that died between the branch write and the pull request),
# and replacing it loses nothing. Anything else is refused and never
# overwritten. With <where> a pull request is open and does not show <sha>
# (#2219): the refusal then says so and is a "release branch moved".
# Usage: rs_require_own_release_commit <repo> <branch> <sha> <author> <version> <base-sha> [<where>]
rs_require_own_release_commit() {
	local repo="$1" branch="$2" sha="$3" author="$4" version="$5" base="$6"
	local raw row csha login committer verified reason parents parent author_id committer_id message why="" rc=0 title="release branch occupied"
	rs_learn_bot "$author" || return 1
	[[ -z "${7:-}" ]] || title="release branch moved"
	local recovery="Delete or rename the branch (move anything it holds elsewhere first)"
	# The branch of an open pull request cannot be deleted on GitHub's page.
	[[ -z "${7:-}" ]] || recovery="Move anything the branch holds elsewhere, close that pull request, then delete or rename the branch"
	raw="$(rs_gh_read "release branch unreadable" "could not read commit ${sha}, the head of ${branch}" \
		api "repos/${repo}/commits/${sha}")" || return 1
	if ! row="$(jq -er --slurp "
		if length == 1 and (.[0] | (${RS_COMMIT_SHAPE}) and (.parents | type == \"array\"))
		then .[0] | ${RS_COMMIT_ROW} else error(\"malformed\") end
		" <<<"$raw" 2>/dev/null)"; then
		rs_fail "release branch unreadable" "commit ${sha}, the head of ${branch}, came back without the expected fields"
		return 1
	fi
	IFS=$'\t' read -r csha login committer verified reason parents parent author_id committer_id message <<<"$row"
	if [[ "$csha" != "$sha" ]]; then
		rs_fail "release branch unreadable" "asked for commit ${sha} and got ${csha}"
		return 1
	fi
	if ! rs_commit_is_apps "$login" "$committer" "$verified" "$author" "$reason" "$author_id" "$committer_id"; then
		why="its head commit is not proven to be the release workflow's (author ${login}, committer ${committer}, verified ${verified}, signature ${reason}). ${RS_UNSIGNED_NOTE}"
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
		rs_fail "$title" "branch ${branch} exists at ${sha} ${7:-with no open version pull request}, and ${why}." \
			"It was not overwritten and nothing was published. ${recovery}, then re-run all jobs of this run"
		return 1
	fi
	echo "Branch ${branch} holds an earlier release commit of this workflow (${sha}); it is replaced at exactly that head" >&2
}

# Print "<sha> <version>" for every release of THIS tag family that is merged
# and not tagged yet: a publish in flight. Starts from the newest release
# commits in the history that have no <tag-prefix><version> tag
# (rs_unpublished_releases: a bounded number, on either side of the newest
# tag, so an earlier release that is still waiting for its tag is found
# behind a later one that already has its own) and asks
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
# off, read the queue once more, check it is still open at <head-sha> and no draft,
# and that its branch is at <branch-sha> (#2219), close it with <comment>, and read it back as closed and not merged.
# Nothing is published before every step passed, so an obsolete PR can never merge
# beside its replacement. Repeating it after an interruption is safe: every write is
# preceded by a fresh read.
# Usage: rs_retire_obsolete_pr <repo> <number> <head-sha> <author> <branch> <base> <version> <comment> <branch-sha>
rs_retire_obsolete_pr() {
	local repo="$1" number="$2" head="$3" author="$4" branch="$5" base="$6" version="$7" comment="$8"
	local detail state merged
	rs_require_unmodified_own_pr "$repo" "$number" "$head" "$author" "$version" || return 1
	rs_hold_one_outside_queue "$repo" "$number" "$author" "$branch" "$base" || return 1
	rs_close_own_pr "$repo" "$number" "$author" "$branch" "$base" "$comment" "$head" "$9" || return 1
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
