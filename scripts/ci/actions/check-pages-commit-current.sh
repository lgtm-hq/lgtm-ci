#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Judge whether a commit's Pages site is still current, so an older
#          build never replaces a newer one (#1918). Used twice:
#          - by reusable-deploy-pages.yml (current-commit input) right before
#            actions/deploy-pages, inside the job that holds the shared
#            pages-<repository>-<ref> concurrency group, on every attempt;
#            MODE=enforce fails the job when the commit is superseded;
#          - by scripts/ci/site/check-pages-candidate.sh before admission,
#            MODE=decide, which writes publish=true|false instead.
#
# A commit is current when it is the branch head, or when the head contains
# it (compare status "ahead") and every file matching CURRENT_PATHS has the
# same blob in both commits' full recursive Git trees. With no
# CURRENT_PATHS, only the head itself is current. The compare API is read for
# ancestry only: its file list stops at 300 files on the first page. A
# truncated tree, an unreadable head or malformed input fails closed in both
# modes.
#
# Env:
#   CANDIDATE_SHA   full commit SHA of the site build (required)
#   REPOSITORY      owner/name (required)
#   BRANCH          branch the site is published from (required)
#   CURRENT_PATHS   newline-separated globs of the files the site is built
#                   from (bash patterns, * crosses /); may be empty
#   MODE            enforce (default) or decide
#   GH_TOKEN        token with contents: read
#   GITHUB_OUTPUT   step output file; MODE=decide writes publish=true|false
set -euo pipefail

RUN_GH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib/github" && pwd)/run-gh"
# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${CANDIDATE_SHA:?CANDIDATE_SHA is required}"
: "${REPOSITORY:?REPOSITORY is required}"
: "${BRANCH:?BRANCH is required}"
: "${CURRENT_PATHS:=}"
: "${MODE:=enforce}"

fail() {
	github_annotation --title "Pages commit check" error "$1"
	exit 1
}

if [[ ! "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]; then fail "CANDIDATE_SHA is not a full commit SHA"; fi
if [[ ! "$REPOSITORY" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then fail "REPOSITORY is not owner/name"; fi
if [[ ! "$BRANCH" =~ ^[A-Za-z0-9_./-]+$ ]]; then fail "BRANCH is malformed"; fi
case "$MODE" in
enforce) ;;
decide) : "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required in decide mode}" ;;
*) fail "MODE must be enforce or decide" ;;
esac

patterns=()
while IFS= read -r pattern; do
	pattern="${pattern#"${pattern%%[![:space:]]*}"}"
	pattern="${pattern%"${pattern##*[![:space:]]}"}"
	[[ -n "$pattern" ]] && patterns+=("$pattern")
done <<<"$CURRENT_PATHS"

# Succeeds when the repository path matches one of CURRENT_PATHS.
watched() {
	local path="$1" pattern
	for pattern in "${patterns[@]}"; do
		# shellcheck disable=SC2053 # pattern match on purpose
		[[ "$path" == $pattern ]] && return 0
	done
	return 1
}

current() {
	printf '%s\n' "$1"
	if [[ "$MODE" == decide ]]; then printf 'publish=true\n' >>"$GITHUB_OUTPUT"; fi
	exit 0
}

superseded() {
	if [[ "$MODE" == decide ]]; then
		github_annotation --title "Pages commit superseded" warning "$1; ${CANDIDATE_SHA} is not published"
		printf 'publish=false\n' >>"$GITHUB_OUTPUT"
		exit 0
	fi
	fail "$1; ${CANDIDATE_SHA} is superseded and is not published. Re-run all jobs of the newest deploy run instead"
}

head="$("$RUN_GH" api "repos/${REPOSITORY}/git/ref/heads/${BRANCH}" --jq '.object.sha')"
if [[ ! "$head" =~ ^[0-9a-f]{40}$ ]]; then fail "Could not read the head of ${BRANCH}"; fi
if [[ "$head" == "$CANDIDATE_SHA" ]]; then current "${CANDIDATE_SHA} is the head of ${BRANCH}"; fi
if ((${#patterns[@]} == 0)); then superseded "${BRANCH} moved to ${head}"; fi

# Ancestry only: a head that does not contain the candidate supersedes it.
status="$("$RUN_GH" api "repos/${REPOSITORY}/compare/${CANDIDATE_SHA}...${head}" --jq '.status')"
if [[ "$status" != "ahead" ]]; then
	superseded "${BRANCH} at ${head} is not ahead of the candidate (${status:-unknown})"
fi

# "blob sha<TAB>path" of every watched file in one commit, sorted, from the
# commit's full recursive tree. Putting the SHA first preserves tabs inside
# watched paths; watched paths containing a newline fail closed. Returns 3 for
# a truncated, unreadable, or unsupported tree; the caller fails closed (a
# message here would vanish into the capture).
#
# It runs on the left of ||, where bash ignores errexit, so every status is
# checked by hand: the rows go to a file and are printed only when the whole
# extraction pipeline (pipefail) succeeded. jq stopping halfway through a
# malformed tree must not leave a partial list that compares as complete.
watched_tree() {
	local sha="$1" tree_json rows status=0
	tree_json="$(mktemp)"
	rows="$(mktemp)"
	if ! "$RUN_GH" api "repos/${REPOSITORY}/git/trees/${sha}?recursive=1" >"$tree_json" ||
		[[ "$(jq -r '.truncated' "$tree_json" 2>/dev/null)" != "false" ]]; then
		status=3
	else
		jq -j '.tree[] | select(.type == "blob") | "\(.sha)\u0000\(.path)\u0000"' "$tree_json" |
			while IFS= read -r -d '' blob && IFS= read -r -d '' path; do
				if [[ -z "$blob" || "$blob" == *$'\t'* || "$blob" == *$'\n'* ]]; then
					exit 3
				fi
				if watched "$path"; then
					if [[ "$path" == *$'\n'* ]]; then exit 3; fi
					printf '%s\t%s\n' "$blob" "$path"
				fi
			done | LC_ALL=C sort >"$rows" || status=3
	fi
	if ((status == 0)); then cat "$rows" || status=3; fi
	rm -f "$tree_json" "$rows"
	return "$status"
}

truncated="is truncated or unreadable; cannot prove the candidate is current"
candidate_files="$(watched_tree "$CANDIDATE_SHA")" || fail "The tree of ${CANDIDATE_SHA} ${truncated}"
head_files="$(watched_tree "$head")" || fail "The tree of ${head} ${truncated}"
if [[ -z "$candidate_files" ]]; then
	fail "The tree of ${CANDIDATE_SHA} has no file matching CURRENT_PATHS; refusing to judge it"
fi
# Paths whose blob differs, or that exist in only one commit: each line is
# "<sha>\t<path>" so splitting at the first tab preserves tabs inside paths.
changed="$(awk '
	length($0) == 0 { next }
	{
		tab = index($0, "\t")
		if (tab == 0) next
		sha = substr($0, 1, tab - 1)
		path = substr($0, tab + 1)
	}
	FNR == NR { blob[path] = sha; next }
	{ if (!(path in blob) || blob[path] != sha) print path; delete blob[path] }
	END { for (path in blob) print path }
' <(printf '%s\n' "$candidate_files") <(printf '%s\n' "$head_files") |
	LC_ALL=C sort -u | awk 'NR <= 5' | paste -sd ' ' -)"
if [[ -n "$changed" ]]; then superseded "${BRANCH} moved to ${head}, which changed ${changed}"; fi
current "${BRANCH} moved to ${head}, but no site file differs from the candidate"
