#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail-closed GitHub API reads and the auto-merge hold for the
# version-PR workflow (#910).
#
# Every reply is validated field by field before it is used; gh's stderr is
# kept out of the parsed JSON and quoted in the error. An API error, a
# malformed entry or a missing field fails (rs_fail) and is never read as
# "no PR" or "auto-merge off".
#
# Usage:
#   source "$LIB_DIR/release_state.sh"
#   source "$LIB_DIR/release_prs.sh"

[[ -n "${_LGTM_CI_RELEASE_PRS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_RELEASE_PRS_LOADED=1

# <app-slug>[bot]; an empty slug would match nothing and fail open.
readonly RS_BOT_RE='^[A-Za-z0-9][A-Za-z0-9-]*\[bot\]$'

# jq predicate for one pull request object as this library uses it.
# shellcheck disable=SC2016 # jq program, not shell
readonly RS_PR_SHAPE='
	def str: type == "string" and length > 0 and (test("\\s") | not);
	type == "object"
	and (.number | type == "number" and . > 0 and . == floor)
	and (.user | type == "object") and (.user.login | str)
	and (.head | type == "object") and (.head.ref | str)
	and (.head.sha | type == "string" and test("^([0-9a-f]{40}|[0-9a-f]{64})$"))
	and (.head.repo == null or ((.head.repo | type == "object") and (.head.repo.full_name | str)))
	and (.base | type == "object") and (.base.ref | str)'

# Run gh, print its stdout, keep stderr apart. Fails with <title>.
# Usage: out="$(rs_gh_read <title> <what> <gh args...>)" || return 1
rs_gh_read() {
	local title="$1" what="$2" err out rc=0
	shift 2
	err="$(mktemp)"
	out="$(gh "$@" 2>"$err")" || rc=$?
	if ((rc != 0)); then
		rs_fail "$title" "${what}: gh exited ${rc}: $(tr '\n' ' ' <"$err")"
		rm -f "$err"
		return 1
	fi
	rm -f "$err"
	printf '%s\n' "$out"
}

# List open pull requests into <base>, validated. The base filter is applied
# by the API and checked again here. Prints one row per PR:
#   <number> <author> <head-repo|-> <head-ref> <head-sha>
# Usage: rows="$(rs_list_open_prs <repo> <base>)" || return 1
rs_list_open_prs() {
	local repo="$1" base="$2" encoded raw rows
	[[ "$repo" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || {
		rs_fail "repository unknown" "'${repo}' is not owner/name"
		return 1
	}
	encoded="$(jq -rn --arg b "$base" '$b | @uri')" || {
		rs_fail "pull request lookup failed" "could not encode the base branch name"
		return 1
	}
	raw="$(rs_gh_read "pull request lookup failed" "could not list open pull requests of ${repo}" \
		api --paginate "repos/${repo}/pulls?state=open&base=${encoded}&per_page=100")" || return 1
	# --paginate prints one JSON array per page; every element is checked.
	if ! jq -e --slurp "length > 0 and all(.[]; type == \"array\" and all(.[]; ${RS_PR_SHAPE}))" \
		<<<"$raw" >/dev/null 2>&1; then
		rs_fail "pull request lookup unreadable" "the open pull request list of ${repo} has a malformed page or entry"
		return 1
	fi
	if ! rows="$(jq -r --slurp --arg base "$base" '
		add | .[] | select(.base.ref == $base)
		| [(.number | tostring), .user.login, (.head.repo.full_name // "-"), .head.ref, .head.sha] | join(" ")
		' <<<"$raw")"; then
		rs_fail "pull request lookup unreadable" "could not read the open pull request list of ${repo}"
		return 1
	fi
	[[ -n "$rows" ]] && printf '%s\n' "$rows"
	return 0
}

# Print "<number> <version> <head-sha>" for each of the workflow's own open
# version PRs: author <author>, head <prefix><version> in <repo>, base <base>.
# Usage: own="$(rs_own_version_prs <repo> <base> <author> <prefix>)" || exit 1
rs_own_version_prs() {
	local repo="$1" base="$2" author="$3" prefix="$4" rows number login head_repo ref sha version
	[[ "$author" =~ $RS_BOT_RE ]] || {
		rs_fail "release identity unknown" "'${author}' is not a release App bot login"
		return 1
	}
	rows="$(rs_list_open_prs "$repo" "$base")" || return 1
	while read -r number login head_repo ref sha; do
		[[ -n "$number" ]] || continue
		[[ "$login" == "$author" && "$head_repo" == "$repo" && "$ref" == "$prefix"* ]] || continue
		version="${ref#"$prefix"}"
		if ! rs_valid_version "$version"; then
			rs_fail "pull request lookup unreadable" "own pull request #${number} has head '${ref}', which is not ${prefix}<version>"
			return 1
		fi
		printf '%s %s %s\n' "$number" "$version" "$sha"
	done <<<"$rows"
}

# Fail when a pull request that is not the workflow's own sits on the
# release branch of this repository into <base>: the publication action
# would update it regardless of its author.
# Usage: rs_refuse_branch_collision <repo> <base> <branch> <author>
rs_refuse_branch_collision() {
	local repo="$1" base="$2" branch="$3" author="$4" rows number login head_repo ref sha
	rows="$(rs_list_open_prs "$repo" "$base")" || return 1
	while read -r number login head_repo ref sha; do
		[[ -n "$number" ]] || continue
		if [[ "$head_repo" == "$repo" && "$ref" == "$branch" && "$login" != "$author" ]]; then
			rs_fail "release branch occupied" "pull request #${number} by ${login} is open from ${branch} into ${base};" \
				"publishing would change it. Close it or move it to another branch, then re-run all jobs of this run"
			return 1
		fi
	done <<<"$rows"
}

# Read one pull request, validated. Prints:
#   <author> <head-repo|-> <head-ref> <base-ref> <state> <merged> <head-sha> <auto-merge on|off>
# Usage: detail="$(rs_pr_detail <repo> <number>)" || exit 1
rs_pr_detail() {
	local repo="$1" number="$2" raw detail
	raw="$(rs_gh_read "version PR unreadable" "could not read pull request #${number}" \
		api "repos/${repo}/pulls/${number}")" || return 1
	# Exactly one JSON document, an object, for the requested number.
	if ! detail="$(jq -er --slurp --argjson n "$number" "
		if length == 1 then .[0] else error(\"not one document\") end
		| if (${RS_PR_SHAPE}) and .number == \$n
			and (.state | type == \"string\" and (. == \"open\" or . == \"closed\"))
			and (.merged | type == \"boolean\")
			and has(\"auto_merge\") and (.auto_merge == null or (.auto_merge | type == \"object\"))
		then [.user.login, (.head.repo.full_name // \"-\"), .head.ref, .base.ref, .state,
			(.merged | tostring), .head.sha, (if .auto_merge == null then \"off\" else \"on\" end)]
			| join(\" \")
		else error(\"malformed\") end
		" <<<"$raw" 2>/dev/null)"; then
		rs_fail "version PR unreadable" "pull request #${number} came back without the expected fields"
		return 1
	fi
	printf '%s\n' "$detail"
}

# Read <number> and require that it is still the workflow's own: author
# <author>, head <repo>:<branch>, base <base>. Prints the detail row. A PR
# that has become someone else's (retargeted, re-authored, moved) is never
# written to: this fails red instead.
# Usage: detail="$(rs_own_pr_detail <repo> <number> <author> <branch> <base>)" || return 1
rs_own_pr_detail() {
	local repo="$1" number="$2" author="$3" branch="$4" base="$5" detail
	local login head_repo head_ref base_ref
	detail="$(rs_pr_detail "$repo" "$number")" || return 1
	read -r login head_repo head_ref base_ref _ <<<"$detail"
	if [[ "$login" != "$author" || "$head_repo" != "$repo" || "$head_ref" != "$branch" || "$base_ref" != "$base" ]]; then
		rs_fail "not the workflow's own PR" "pull request #${number} is now ${login} ${head_repo}:${head_ref} into ${base_ref}," \
			"not ${author} ${repo}:${branch} into ${base}; it was left untouched"
		return 1
	fi
	printf '%s\n' "$detail"
}

# Turn auto-merge off on own PR <number> when it is on, then read it back as
# off. Ownership is checked on every read before the write; the read and the
# write are still separate requests, so a retarget in between cannot be
# excluded.
# Usage: rs_hold_auto_merge_off <repo> <number> <author> <branch> <base>
rs_hold_auto_merge_off() {
	local repo="$1" number="$2" author="$3" branch="$4" base="$5" detail
	detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return 1
	if [[ "${detail##* }" == "on" ]]; then
		rs_gh_read "auto-merge still on" "could not turn auto-merge off on version PR #${number}" \
			pr merge "$number" --repo "$repo" --disable-auto >/dev/null || return 1
		detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return 1
	fi
	if [[ "${detail##* }" != "off" ]]; then
		rs_fail "auto-merge still on" "auto-merge is still enabled on version PR #${number} after turning it off"
		return 1
	fi
	echo "Auto-merge is off on version PR #${number}" >&2
}

# Close own PR <number> with <comment> after checking it is still the
# workflow's own. Same read-then-write window as the hold.
# Usage: rs_close_own_pr <repo> <number> <author> <branch> <base> <comment>
rs_close_own_pr() {
	local repo="$1" number="$2" author="$3" branch="$4" base="$5" comment="$6"
	rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base" >/dev/null || return 1
	rs_gh_read "version PR close failed" "could not close version PR #${number}" \
		pr close "$number" --repo "$repo" --comment "$comment" >/dev/null
}

# Hold auto-merge off on every own version PR in <rows> (lines of
# "<number> <version> <head-sha>" from rs_own_version_prs); each one's
# expected head is <prefix><version>. Tries all of them; returns 1 if any
# could not be confirmed off or is no longer the workflow's own.
# Usage: rs_hold_own_prs <repo> "<rows>" <author> <prefix> <base>
rs_hold_own_prs() {
	local repo="$1" rows="$2" author="$3" prefix="$4" base="$5" number version rest rc=0
	while read -r number version rest; do
		[[ -n "$number" ]] || continue
		rs_hold_auto_merge_off "$repo" "$number" "$author" "${prefix}${version}" "$base" || rc=1
	done <<<"$rows"
	return "$rc"
}
