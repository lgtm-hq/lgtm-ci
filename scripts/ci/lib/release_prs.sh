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
# RS_RETRY_TRANSIENT=1 (set by the hold-auto-merge job's mode only) makes a
# transient gh failure a warning and exit status 2 (3 for a secondary rate
# limit), so the caller can try once more (rs_retry_transient); unset, every
# gh failure is red with status 1.
#
# Usage:
#   source "$LIB_DIR/release_state.sh"
#   source "$LIB_DIR/release_prs.sh"

[[ -n "${_LGTM_CI_RELEASE_PRS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_RELEASE_PRS_LOADED=1

# shellcheck source=annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/annotation.sh"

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

# What gh's own stderr (never the caller's context) says about a failure,
# classified line by line by the form of each line, never by a word found
# anywhere in it: a repository name, URL or local path can hold spaces and
# any word, and only the line's form tells a cause from a name.
# - Terminal first, on any line: a permission refusal or an authentication
#   error from GitHub, or a local "permission denied" (for example gh's
#   unreadable configuration file).
# - Rate-limited: GitHub's secondary rate limit, a 403 or 429 (200 or 403 for
#   GraphQL) told apart only by its message ("exceeded a secondary rate
#   limit", or the older "abuse detection mechanism"), and only on a line in
#   one of gh's API error forms: "gh: <message>" (gh api), "HTTP <code>:
#   <message> (<url>)" or "GraphQL: <message> (<path>)" (go-gh). With no
#   retry-after header visible through gh, GitHub says to wait at least a
#   minute.
# - Transient: a 5xx in gh's own forms only ("gh: HTTP 5xx", "gh: <message>
#   (HTTP 5xx)" at the end of the line, "HTTP 5xx[: <message>] (<url>)" from
#   the start), or a transport failure in Go's url.Error form
#   '<Method> "<url>": <cause>' (net/url: "%s %q: %s"; gh prints it raw) whose
#   cause ends with a known transport cause: EOF (io.EOF, also "unexpected
#   EOF"), "i/o timeout" (net), "TLS handshake timeout" (net/http), "context
#   deadline exceeded" with or without net/http's " (Client.Timeout exceeded
#   while awaiting headers)", "connection reset by peer" (syscall), or HTTP/2's
#   "http2: server sent GOAWAY and closed the connection"; or a line that is
#   exactly "unexpected EOF": gh prints the response-body read error alone
#   when a response is cut off after its headers (gh api, io.Copy).
# - Anything else is terminal (fail closed): another 4xx, a bare 403 or 429
#   (which cannot be told from a refusal), and GitHub's primary rate limit
#   ("API rate limit exceeded", 403 or 429 with x-ratelimit-remaining 0),
#   which GitHub says not to retry before the reset, up to an hour away.
readonly RS_REFUSAL_RE='Resource not accessible|Bad credentials|Requires authentication|Must have admin rights|permission denied'
readonly RS_API_ERROR_LINE_RE='^(gh: |HTTP [0-9]{3}: |GraphQL: )'
readonly RS_SECONDARY_LIMIT_RE='exceeded a secondary rate limit|abuse detection mechanism'
readonly RS_SERVER_ERROR_RE='^gh: HTTP 5[0-9]{2}$|^gh: .* \(HTTP 5[0-9]{2}\)$|^HTTP 5[0-9]{2}(: .*)? \([^ ]+\)$'
readonly RS_TRANSPORT_LINE_RE='^[A-Z][a-z]+ "[^" ]+": (.+)$'
readonly RS_BODY_READ_RE='^unexpected EOF$'
readonly RS_TRANSPORT_CAUSE_RE='(^| )(EOF|i/o timeout|TLS handshake timeout|context deadline exceeded( \(Client\.Timeout exceeded while awaiting headers\))?|connection reset by peer)$|^http2: server sent GOAWAY and closed the connection(;|$)'

# Print terminal, rate-limited or transient for gh's failure output (its
# stderr, lines kept apart).
# Usage: kind="$(rs_gh_failure_kind "<gh stderr>")"
rs_gh_failure_kind() {
	local stderr="$1" line verdict=terminal
	if [[ "$stderr" =~ $RS_REFUSAL_RE ]]; then
		echo terminal
		return 0
	fi
	while IFS= read -r line; do
		line="${line%$'\r'}"
		if [[ "$line" =~ $RS_API_ERROR_LINE_RE && "$line" =~ $RS_SECONDARY_LIMIT_RE ]]; then
			echo rate-limited
			return 0
		fi
		if [[ "$line" =~ $RS_SERVER_ERROR_RE ]]; then
			verdict=transient
		elif [[ "$line" =~ $RS_TRANSPORT_LINE_RE && "${BASH_REMATCH[1]}" =~ $RS_TRANSPORT_CAUSE_RE ]]; then
			verdict=transient
		elif [[ "$line" =~ $RS_BODY_READ_RE ]]; then
			verdict=transient
		fi
	done <<<"$stderr"
	echo "$verdict"
}

# Run gh, print its stdout, keep stderr apart. Fails with <title> (status 1).
# When RS_RETRY_TRANSIENT=1, a transient failure is a warning with status 2,
# and a secondary rate limit one with status 3 (rs_gh_failure_kind).
# Usage: out="$(rs_gh_read <title> <what> <gh args...>)" || return
rs_gh_read() {
	local title="$1" what="$2" err out reason kind message rc=0
	shift 2
	err="$(mktemp)"
	out="$(gh "$@" 2>"$err")" || rc=$?
	if ((rc != 0)); then
		reason="$(<"$err")"
		rm -f "$err"
		message="${what}: gh exited ${rc}: ${reason//$'\n'/ }"
		if [[ "${RS_RETRY_TRANSIENT:-}" == "1" ]]; then
			kind="$(rs_gh_failure_kind "$reason")"
			if [[ "$kind" == "transient" ]]; then
				github_annotation --title "${title} (transient)" warning "${message}" >&2
				return 2
			fi
			if [[ "$kind" == "rate-limited" ]]; then
				github_annotation --title "${title} (rate limited)" warning "${message}" >&2
				return 3
			fi
		fi
		rs_fail "$title" "$message"
		return 1
	fi
	rm -f "$err"
	printf '%s\n' "$out"
}

# Run <command...> and, when it returns 2 (a transient gh error) or 3 (a
# secondary rate limit), once more: after RS_RETRY_DELAY seconds (default 5),
# or RS_RATE_LIMIT_DELAY seconds (default 60) for a rate limit. Bounded: two
# attempts at most. Prints the last attempt's stdout and returns its status.
# Usage: out="$(rs_retry_transient <command...>)" || status=$?
rs_retry_transient() {
	local out status=0
	out="$("$@")" || status=$?
	if ((status == 2 || status == 3)); then
		if ((status == 3)); then
			sleep "${RS_RATE_LIMIT_DELAY:-60}"
		else
			sleep "${RS_RETRY_DELAY:-5}"
		fi
		status=0
		out="$("$@")" || status=$?
	fi
	[[ -z "$out" ]] || printf '%s\n' "$out"
	return "$status"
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
		api --paginate "repos/${repo}/pulls?state=open&base=${encoded}&per_page=100")" || return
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
# An own PR whose head is <prefix> plus something that is not a version is
# red; with <odd> "list" it is printed as "<number> - <head-sha>" instead, so
# the caller can act on the valid ones first.
# Usage: own="$(rs_own_version_prs <repo> <base> <author> <prefix> [list])" || exit 1
rs_own_version_prs() {
	local repo="$1" base="$2" author="$3" prefix="$4" odd="${5:-}"
	local rows number login head_repo ref sha version
	[[ "$author" =~ $RS_BOT_RE ]] || {
		rs_fail "release identity unknown" "'${author}' is not a release App bot login"
		return 1
	}
	rows="$(rs_list_open_prs "$repo" "$base")" || return
	while read -r number login head_repo ref sha; do
		[[ -n "$number" ]] || continue
		[[ "$login" == "$author" && "$head_repo" == "$repo" && "$ref" == "$prefix"* ]] || continue
		version="${ref#"$prefix"}"
		if ! rs_valid_version "$version" && [[ "$odd" == "list" ]]; then
			printf '%s - %s\n' "$number" "$sha"
			continue
		fi
		if ! rs_valid_version "$version"; then
			rs_fail "pull request lookup unreadable" "own pull request #${number} has head '${ref}', which is not ${prefix}<version>"
			return 1
		fi
		printf '%s %s %s\n' "$number" "$version" "$sha"
	done <<<"$rows"
}

# Print the identity of the own version PRs in <rows> (lines of
# "<number> <version> <head-sha>", as rs_own_version_prs prints them) on one
# line: "<number>:<version>:<head-sha>" entries in number order, separated by
# spaces. Empty for no rows. A row with an odd head keeps its "-" version.
# Usage: ids="$(rs_candidate_ids "<rows>")"
rs_candidate_ids() {
	local rows="$1" number version sha ids=""
	while read -r number version sha; do
		[[ -n "$number" ]] || continue
		ids+="${ids:+ }${number}:${version}:${sha}"
	done < <(sort -n <<<"$rows")
	printf '%s\n' "$ids"
}

# Print candidate identities (rs_candidate_ids) for a message:
# "#41 (1.0.1 at <sha>)", or "none".
rs_describe_candidates() {
	local ids="$1" id text=""
	for id in $ids; do
		text+="${text:+, }#${id%%:*} ($(cut -d: -f2 <<<"$id") at ${id##*:})"
	done
	printf '%s\n' "${text:-none}"
}

# A run outside its release window may go on only to keep the version PR it
# saw open current (#1870): require that the own version PRs open now (<rows>)
# are exactly the ones the window step observed (<observed>, from
# rs_candidate_ids): same numbers, versions and heads. A candidate that was
# closed, merged, replaced or moved in between ends the run: creating a
# version PR is the window's, and only this run's own retirement of the
# observed candidate may be followed by its replacement.
# Usage: rs_require_same_candidates "<observed>" "<rows>"
rs_require_same_candidates() {
	local observed="$1" rows="$2" now
	if [[ -z "$observed" ]]; then
		rs_fail "release candidate unknown" "this run is outside the release window and was handed no open version PR to keep current." \
			"Nothing was published"
		return 1
	fi
	now="$(rs_candidate_ids "$rows")"
	[[ "$now" == "$observed" ]] && return 0
	rs_fail "release candidate changed" "this run is outside the release window and went on only to keep version PR $(rs_describe_candidates "$observed") current;" \
		"the open version PRs are now: $(rs_describe_candidates "$now"). Nothing was published and none was created:" \
		"the next scheduled window, or an authorized urgent dispatch, opens the version PR"
	return 1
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
		api "repos/${repo}/pulls/${number}")" || return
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
	detail="$(rs_pr_detail "$repo" "$number")" || return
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
	detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return
	if [[ "${detail##* }" == "on" ]]; then
		rs_gh_read "auto-merge still on" "could not turn auto-merge off on version PR #${number}" \
			pr merge "$number" --repo "$repo" --disable-auto >/dev/null || return
		detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return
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

# GraphQL read of one pull request's merge-queue entry. Variable names are
# GraphQL's, not shell expansions.
# shellcheck disable=SC2016
readonly RS_QUEUE_QUERY='query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,name:$name){pullRequest(number:$number){number mergeQueueEntry{position state}}}}'

# Print "true" when pull request <number> is in the merge queue, else
# "false". Fails closed: a gh error, a GraphQL error, a reply for another
# number or one without an explicit mergeQueueEntry is red, never "false".
# Usage: queued="$(rs_pr_queued <repo> <number>)" || return 1
rs_pr_queued() {
	local repo="$1" number="$2" raw state
	raw="$(rs_gh_read "merge queue unreadable" "could not read the merge queue state of pull request #${number}" \
		api graphql -f "owner=${repo%%/*}" -f "name=${repo#*/}" -F "number=${number}" \
		-f "query=${RS_QUEUE_QUERY}")" || return
	if ! state="$(jq -er --slurp --argjson n "$number" '
		if length == 1 and (.[0] | type == "object")
			and ((.[0].errors // []) | type == "array" and length == 0)
			and (.[0].data.repository.pullRequest | type == "object")
			and .[0].data.repository.pullRequest.number == $n
			and (.[0].data.repository.pullRequest | has("mergeQueueEntry"))
			and (.[0].data.repository.pullRequest.mergeQueueEntry | type == "null" or type == "object")
		then (.[0].data.repository.pullRequest.mergeQueueEntry != null | tostring)
		else error("malformed") end
		' <<<"$raw" 2>/dev/null)"; then
		rs_fail "merge queue unreadable" "the merge queue state of pull request #${number} came back without the expected fields"
		return 1
	fi
	printf '%s\n' "$state"
}

# One attempt to hold own PR <number> outside the merge queue: queue read,
# hold (identity re-read, write, read-back), queue read again. A PR found
# queued before writing is not written to; queue entry detected after the
# write is reported red. Turning auto-merge off does not take a PR out of the
# queue, and this never dequeues or requeues. Returns 0 when held, 1 when
# red, 2 or 3 on a transient gh error or a secondary rate limit (nothing
# confirmed; safe to repeat, since every attempt re-reads queue, identity and
# state before it writes).
# Usage: rs_hold_one_outside_queue <repo> <number> <author> <branch> <base>
rs_hold_one_outside_queue() {
	local repo="$1" number="$2" author="$3" branch="$4" base="$5" queued
	queued="$(rs_pr_queued "$repo" "$number")" || return
	if [[ "$queued" == "false" ]]; then
		rs_hold_auto_merge_off "$repo" "$number" "$author" "$branch" "$base" || return
		queued="$(rs_pr_queued "$repo" "$number")" || return
	fi
	if [[ "$queued" != "false" ]]; then
		rs_fail "version PR queued" "version PR #${number} is in the merge queue and can still merge from it;" \
			"it was not removed from the queue. Remove it from the queue by hand if it must not ship"
		return 1
	fi
}

# Hold auto-merge off on every own version PR in <rows> (lines of
# "rs_own_version_prs ... list") that is not in the merge queue, each with
# one more attempt after a transient gh error. Rows with version "-" (an own
# PR whose head is not <prefix><version>) are left untouched and red by name
# after the valid ones were held. Tries all of them; returns 1 if any is odd,
# queued, unreadable, no longer the workflow's own or not confirmed off.
# Usage: rs_hold_own_prs_outside_queue <repo> "<rows>" <author> <prefix> <base>
rs_hold_own_prs_outside_queue() {
	local repo="$1" rows="$2" author="$3" prefix="$4" base="$5" number version rest status rc=0
	local -a odd=()
	while read -r number version rest; do
		[[ -n "$number" ]] || continue
		if [[ "$version" == "-" ]]; then
			odd+=("#${number}")
			continue
		fi
		status=0
		rs_retry_transient rs_hold_one_outside_queue "$repo" "$number" "$author" "${prefix}${version}" "$base" ||
			status=$?
		if ((status == 2 || status == 3)); then
			rs_fail "auto-merge state unknown" "version PR #${number}: GitHub failed transiently on both attempts;" \
				"auto-merge may still be on"
		fi
		((status == 0)) || rc=1
	done <<<"$rows"
	if ((${#odd[@]} > 0)); then
		rs_fail "pull request lookup unreadable" "own pull request(s) ${odd[*]} have a head that is ${prefix} plus" \
			"something that is not a version; they were left untouched"
		rc=1
	fi
	return "$rc"
}
