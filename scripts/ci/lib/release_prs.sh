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
# RS_RETRY_TRANSIENT=1 (hold-auto-merge and run metadata reads) makes a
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
	out="$("$(dirname "${BASH_SOURCE[0]}")/github/run-gh" "$@" 2>"$err")" || rc=$?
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

# List open pull requests, validated: those into base branch <name>, or with
# <field> "head" those from branch <name> of this repository into any base. The
# filter is applied by the API and checked again here. Prints one row per PR:
#   <number> <author> <head-repo|-> <head-ref> <head-sha> <base-ref>
# Usage: rows="$(rs_list_open_prs <repo> base|head <name>)" || return 1
rs_list_open_prs() {
	local repo="$1" field="$2" name="$3" encoded raw rows
	[[ "$repo" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || {
		rs_fail "repository unknown" "'${repo}' is not owner/name"
		return 1
	}
	[[ "$field" == "base" ]] || encoded="${repo%%/*}:"
	encoded="$(jq -rn --arg b "${encoded:-}${name}" '$b | @uri')" || {
		rs_fail "pull request lookup failed" "could not encode the branch name"
		return 1
	}
	raw="$(rs_gh_read "pull request lookup failed" "could not list open pull requests of ${repo}" \
		api --paginate "repos/${repo}/pulls?state=open&${field}=${encoded}&per_page=100")" || return
	# --paginate prints one JSON array per page; every element is checked.
	if ! jq -e --slurp "length > 0 and all(.[]; type == \"array\" and all(.[]; ${RS_PR_SHAPE}))" \
		<<<"$raw" >/dev/null 2>&1; then
		rs_fail "pull request lookup unreadable" "the open pull request list of ${repo} has a malformed page or entry"
		return 1
	fi
	if ! rows="$(jq -r --slurp --arg field "$field" --arg name "$name" --arg repo "$repo" '
		add | .[] | select(.[$field].ref == $name and ($field == "base" or .head.repo.full_name == $repo))
		| [(.number | tostring), .user.login, (.head.repo.full_name // "-"), .head.ref, .head.sha, .base.ref] | join(" ")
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
	rows="$(rs_list_open_prs "$repo" base "$base")" || return
	while read -r number login head_repo ref sha _; do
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

# Fail when a pull request that is not the workflow's own into <base> is open
# from the release branch of this repository, whatever its base is (#2219):
# moving the branch would change it. A lease does not see it, it compares the
# commit only.
# Usage: rs_refuse_branch_collision <repo> <base> <branch> <author>
rs_refuse_branch_collision() {
	local repo="$1" base="$2" branch="$3" author="$4" rows number login into
	rows="$(rs_list_open_prs "$repo" head "$branch")" || return 1
	while read -r number login _ _ _ into; do
		[[ -n "$number" ]] || continue
		if [[ "$login" != "$author" || "$into" != "$base" ]]; then
			rs_fail "release branch occupied" "pull request #${number} by ${login} is open from ${branch} into ${into};" \
				"publishing would change it. Close it or move it to another branch, then re-run all jobs of this run"
			return 1
		fi
	done <<<"$rows"
}

# Read one pull request, validated. Prints:
#   <author> <head-repo|-> <head-ref> <base-ref> <state> <merged> <head-sha> <ready|draft|unknown> <auto-merge on|off>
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
			(.merged | tostring), .head.sha,
			(if .draft == false then \"ready\" elif .draft == true then \"draft\" else \"unknown\" end), (if .auto_merge == null then \"off\" else \"on\" end)]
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
# workflow's own, still open at <head-sha>, no draft, and its branch on origin at
# <branch-sha>: both are the last reads before the close. Every caller says which
# commits it has checked (#2219); an empty one matches nothing and closes nothing.
# Somebody made a draft on purpose, and what replaces it would be open for merging.
# Same read-then-write window as the hold.
# The comment has a marker, so a later step edits it and adds no second one (#2241).
# Usage: rs_close_own_pr <repo> <number> <author> <branch> <base> <comment> <head-sha> <branch-sha>
readonly RS_CLOSED_MARKER=version-pr-closed
rs_close_own_pr() {
	local repo="$1" number="$2" author="$3" branch="$4" base="$5" comment="$6" head="$7" at="$8"
	local detail state merged now draft live
	detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$branch" "$base")" || return 1
	read -r _ _ _ _ state merged now draft _ <<<"$detail"
	live="$(rs_remote_branch_head "$branch")" || live="no commit"
	if [[ "$state" != "open" || "$now" != "$head" || "$live" != "$at" ]]; then
		rs_fail "release branch moved" "version PR #${number} is now ${state} (merged=${merged}) at ${now}, not open at ${head:-no commit}, or ${branch} is at ${live}, not at ${at:-a commit that was checked};" \
			"it was not closed. Look at what is on ${branch}, then re-run all jobs of this run"
		return 1
	fi
	if [[ "$draft" != "ready" ]]; then
		rs_fail "version PR is a draft" "version PR #${number} is a draft, or GitHub did not say whether it is one;" \
			"it was not closed. Mark it as ready for review, or close it, then re-run all jobs of this run"
		return 1
	fi
	rs_gh_read "version PR close failed" "could not close version PR #${number}" \
		pr close "$number" --repo "$repo" --comment "<!-- lgtm-ci:${RS_CLOSED_MARKER} -->"$'\n'"$comment" >/dev/null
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
			"it was not removed from the queue or closed. Remove it from the queue by hand if it must not ship, then re-run all jobs of this run"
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

# Read run metadata with the job token only. The caller removes its export
# before starting any child process. All PR and git operations keep GH_TOKEN.
rs_run_read() {
	GH_TOKEN="$RUN_LOOKUP_TOKEN" RS_RETRY_TRANSIENT=1 rs_retry_transient rs_gh_read \
		"release run unreadable" "could not verify the release run" api "repos/$1/actions/$2"
}

# A workflow ID alone says nothing about which job or inputs will run.
# Accept only an unchanged direct caller with one unconditional, static
# release job, which may pass its secrets by name or with a plain
# "secrets: inherit" (#2110). Reject other YAML shapes, expressions in inputs
# and floating refs. For a local call the reusable workflow must also be unchanged.
rs_same_release_path() {
	local path="$1" head="$2" caller target
	local reusable=".github/workflows/reusable-release-version-pr.yml"
	rs_local_git diff --quiet --no-ext-diff --no-textconv "$GITHUB_SHA" "$head" -- "$path" || return 1
	caller="$(rs_local_git cat-file blob "$head:$path")" || return 1
	target="$(awk '
		# An escaped or commented expression is refused too: inside a block
		# scalar a comment is text, and YAML decodes escapes. An escaped line
		# break (a backslash at the end) can split one over two lines. An
		# alias (*name) can stand for an expression outside the job, so every
		# word that starts with a * is refused.
		jobs && (/\\[uUx]/ || /\\[[:space:]]*$/ || /#.*\$\{\{/) { bad=1 }
		/^[[:space:]]*(#|$)/ { next }
		/^jobs: *$/ { jobs++; next }
		!jobs { next }
		/^  [a-zA-Z_][a-zA-Z0-9_-]*: *$/ { count++; next }
		/^    uses: [^ ]+( +#.*)?$/ { uses++; target=$2; next }
		/^    (with|secrets|permissions): *$/ { section=$1; next }
		/^    secrets: inherit( +#.*)?$/ { section=""; next }
		/^      / && section && !/\$\{\{/ && !/^      (<<:|&)/ && !/(^|[[:space:]:,{[])[*][^[:space:]]/ { next }
		/^      [A-Za-z0-9_]+: \$\{\{ secrets\.[A-Za-z0-9_]+ \}\} *$/ && section == "secrets:" { next }
		{ bad=1 }
		END { if (bad || jobs != 1 || count != 1 || uses != 1) exit 1; print target }
	' <<<"$caller")" || return 1
	if [[ "$target" == "./$reusable" ]]; then
		rs_local_git diff --quiet --no-ext-diff --no-textconv "$GITHUB_SHA" "$head" -- "$reusable" &&
			rs_local_git cat-file -e "$head:$reusable"
	else
		[[ "$target" == */"$reusable"@* ]] && rs_valid_sha "${target##*@}"
	fi
}

# jq: a run that will still do its work. "pending" is the usual state here:
# callers serialize their release runs in one concurrency group, so the newer
# run waits for this one to end.
readonly RS_LIVE_RUN='def live: . == "queued" or . == "pending" or . == "in_progress";'

# On a branch move only, prove a live successor for this release. A push
# outside a window can be a no-op, and dispatch inputs are unknown. Only
# like-for-like pushes without a window or scheduled runs qualify.
# Uses the caller's TAG_PREFIX and NEXT_VERSION for collision checks.
# Usage: rs_handover <repo> <base-branch> <tip> <author> <prefix> "<own rows>"
rs_handover() {
	local repo="$1" base="$2" tip="$3" author="$4" prefix="$5" own="$6"
	local current workflow path encoded runs candidate id head live subject detail number version sha now
	[[ -n "${RUN_LOOKUP_TOKEN:-}" && "${GITHUB_REF:-}" == "refs/heads/$base" &&
		"${GITHUB_RUN_ID:-}" =~ ^[1-9][0-9]*$ && "${GITHUB_RUN_NUMBER:-}" =~ ^[1-9][0-9]*$ ]] || return 1
	rs_valid_sha "${GITHUB_SHA:-}" || return 1
	case "${GITHUB_EVENT_NAME:-}/${WINDOW_REASON:-}" in
	push/ | schedule/ | schedule/scheduled) ;;
	*) return 1 ;;
	esac
	[[ "$own" != *$'\n'* ]] || return 1
	current="$(rs_run_read "$repo" "runs/$GITHUB_RUN_ID")" || return 1
	workflow="$(jq -ers --argjson id "$GITHUB_RUN_ID" --argjson n "$GITHUB_RUN_NUMBER" \
		--arg sha "$GITHUB_SHA" --arg branch "$base" --arg event "$GITHUB_EVENT_NAME" --arg repo "$repo" '
		select(length == 1) | .[0] | select(.id == $id and .run_number == $n
			and .head_sha == $sha and .head_branch == $branch and .event == $event
			and .head_repository.full_name == $repo and .status == "in_progress"
			and has("conclusion") and .conclusion == null
			and (.workflow_id | type == "number" and . > 0 and . == floor and . < 9007199254740992)
			and (.path | test("^\\.github/workflows/[A-Za-z0-9_.-]+\\.ya?ml\\z")))
		| .workflow_id' <<<"$current")" || return 1
	path="$(jq -er '.path' <<<"$current")" || return 1
	encoded="$(jq -rn --arg b "$base" '$b | @uri')" || return 1
	runs="$(rs_run_read "$repo" "workflows/$workflow/runs?branch=$encoded&per_page=100")" || return 1
	# A later attempt could be re-running only failed jobs, without the release.
	candidate="$(jq -ecs --argjson old "$current" '
		def positive: type == "number" and . > 0 and . == floor and . < 9007199254740992;
		'"$RS_LIVE_RUN"'
		select(length == 1) | .[0].workflow_runs
		| select(type == "array" and all(.[]; (.run_number | positive) and (.id | positive)))
		| select(length == (unique_by(.run_number) | length) and length == (unique_by(.id) | length))
		| max_by(.run_number)
		| select(.id != $old.id and .run_attempt == 1
			and .run_number > $old.run_number and .workflow_id == $old.workflow_id
			and .path == $old.path and .event == $old.event and .head_branch == $old.head_branch
			and .head_repository.full_name == $old.head_repository.full_name
			and (.status | live) and has("conclusion") and .conclusion == null
			and (.head_sha | type == "string" and test("^[0-9a-f]{40}\\z")))
		' <<<"$runs")" || return 1
	id="$(jq -r '.id' <<<"$candidate")" || return 1
	head="$(jq -r '.head_sha' <<<"$candidate")" || return 1
	# A second push can have landed during the lookup. Require its head
	# to be the live tip and to include the first move, never a rewrite.
	live="$(rs_fetch_tip "$base")" || return 1
	[[ "$live" == "$head" ]] || return 1
	rs_ancestor "$tip" "$head" || return 1
	rs_same_release_path "$path" "$head" || return 1
	# Do not hide an ambiguous release (such as two release commits for
	# this version), or a push the loop guard will skip.
	subject="$(rs_local_git log -1 --format=%s "$head")" || return 1
	[[ "$subject" != "chore(release):"* && "${SKIP_PATTERNS:-^chore\(release\):}" == '^chore\(release\):' ]] || return 1

	now="$(rs_release_commits "$NEXT_VERSION" "$head" "$TAG_PREFIX")" || return 1
	[[ -z "$now" ]] || return 1
	rs_refuse_branch_collision "$repo" "$base" "$prefix$NEXT_VERSION" "$author" || return 1
	now="$(rs_own_version_prs "$repo" "$base" "$author" "$prefix")" || return 1
	[[ "$now" == "$own" ]] || return 1
	if [[ -n "$own" ]]; then
		read -r number version sha <<<"$own"
		rs_hold_one_outside_queue "$repo" "$number" "$author" "$prefix$version" "$base" || return 1
		detail="$(rs_own_pr_detail "$repo" "$number" "$author" "$prefix$version" "$base")" || return 1
		[[ "$detail" == *" open false $sha "*" off" ]] || return 1
		live="$(rs_remote_branch_head "$prefix$version")" || return 1
		[[ "$live" == "$sha" ]] || return 1
	fi
	# The hold may have taken time. Recheck the exact run at handover.
	now="$(rs_run_read "$repo" "runs/$id")" || return 1
	jq -es --argjson run "$candidate" "$RS_LIVE_RUN"'
		def identity: [.id, .workflow_id, .path, .run_number, .run_attempt, .head_branch, .head_sha, .head_repository.full_name, .event];
		length == 1 and (.[0] | identity == ($run | identity) and has("conclusion")
			and .conclusion == null and (.status | live))
	' <<<"$now" >/dev/null || return 1
	set_github_output handover-run "$id" || return 1
	log_info "The default branch moved. A newer run takes over: ${GITHUB_SERVER_URL:-https://github.com}/$repo/actions/runs/$id"
}
