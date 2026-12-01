#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: A gh stub for the tracking-issue scripts (lib/github/tracking_issue.sh)
#
# Usage: In your .bats file:
#   load "../../helpers/gh_issue_stub"
#   setup() { ...; install_gh_issue_stub; }
#
# gh behaves like the real CLI where the scripts depend on it:
# `api --paginate repos/<repo>/issues?state=open&...` splits the open issues of
# STUB_ISSUES (a JSON array; an issue without `state` is open) into 100-issue
# pages, and `...?state=all&since=<t>&...` those of either state whose
# `updated_at` (absent: always) is at or after <t>, and applies the script's
# own --jq filter to each page with jq, as gh does (without --paginate only
# the first page is returned; STUB_PAGE, when set, is the one raw page
# instead); `issue view --json body --jq <filter>` applies the filter to that
# issue's body. A broken filter therefore fails the tests. `api
# repos/<repo>/issues/<n>` prints that issue of STUB_ISSUES as the REST API
# does (state open when absent), or the file STUB_ISSUE_ANSWER when set.
# `api meta` prints $FIXTURE (results-hosts-drift). `api repos/<path>` for
# a release or attestation path prints $STUB_API_DIR/<path with / as _>.json
# when that file exists and fails otherwise (attestation-store-drift).
# STUB_LIST_FAIL makes every listing fail and STUB_LIST_ALL_FAIL the state=all
# one; STUB_CREATE_FAIL, STUB_EDIT_FAIL, STUB_COMMENT_FAIL and STUB_CLOSE_FAIL
# make that issue write fail with 1.
# Every call is logged to GH_CALLS so tests can assert which writes ran.

# Install the stub first on PATH and reset GH_CALLS and STUB_ISSUES.
install_gh_issue_stub() {
	export GH_CALLS="${BATS_TEST_TMPDIR}/gh_calls"
	export STUB_ISSUES="${BATS_TEST_TMPDIR}/issues.json"
	: >"$GH_CALLS"
	echo '[]' >"$STUB_ISSUES"
	mkdir -p "${BATS_TEST_TMPDIR}/bin"
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$GH_CALLS"
filter="" paginate=0 endpoint="" number=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
	case "${args[i]}" in
	--jq | -q) filter="${args[i + 1]}" ;;
	--paginate) paginate=1 ;;
	repos/*) endpoint="${args[i]}" ;;
	esac
done
case "$1 $2" in
"api meta") cat "$FIXTURE" ;;
"api repos/"*"/releases/"* | "api repos/"*"/attestations/"*)
	answer="${STUB_API_DIR:-/nonexistent}/${2//\//_}.json"
	[[ -f "$answer" ]] || exit 1
	cat "$answer"
	;;
"api repos/${GITHUB_REPOSITORY}/issues/"[1-9]*)
	number="${2##*/}"
	if [[ -n "${STUB_ISSUE_ANSWER:-}" ]]; then
		cat "$STUB_ISSUE_ANSWER"
		exit 0
	fi
	jq -ce --argjson n "$number" \
		'.[] | select(.number == $n) | {number, state: (.state // "open"), user, body}' \
		"$STUB_ISSUES"
	;;
"api --paginate" | "api repos/"*)
	listing="repos/${GITHUB_REPOSITORY}/issues?"
	case "$endpoint" in
	"${listing}state=open&per_page=100") select='(.state // "open") == "open"' since="" ;;
	"${listing}state=all&since="*"&per_page=100")
		[[ -z "${STUB_LIST_ALL_FAIL:-}" ]] || exit 1
		select='(.updated_at // "9999-12-31T00:00:00Z") >= $since'
		since="${endpoint#*since=}"
		since="${since%%&*}"
		;;
	*) exit 1 ;;
	esac
	[[ -z "${STUB_LIST_FAIL:-}" ]] || exit 1
	[[ -n "$filter" ]] || exit 1
	if [[ -n "${STUB_PAGE:-}" ]]; then
		jq -r "$filter" "$STUB_PAGE"
		exit
	fi
	issues="$(jq -c --arg since "$since" "[.[] | select(${select})]" "$STUB_ISSUES")"
	total="$(jq length <<<"$issues")"
	pages=$(((total + 99) / 100))
	((pages > 0)) || pages=1
	((paginate)) || pages=1
	for ((p = 0; p < pages; p++)); do
		jq -c --argjson p "$p" '.[$p * 100:($p + 1) * 100]' <<<"$issues" | jq -r "$filter"
	done
	;;
"issue view")
	number="$3"
	jq -c --argjson n "$number" '.[] | select(.number == $n) | {body}' "$STUB_ISSUES" | jq -r "$filter"
	;;
"issue create")
	[[ -z "${STUB_CREATE_FAIL:-}" ]] || exit 1
	echo "https://github.com/lgtm-hq/lgtm-ci/issues/77"
	;;
"issue edit") [[ -z "${STUB_EDIT_FAIL:-}" ]] || exit 1 ;;
"issue comment") [[ -z "${STUB_COMMENT_FAIL:-}" ]] || exit 1 ;;
"issue close") [[ -z "${STUB_CLOSE_FAIL:-}" ]] || exit 1 ;;
*) exit 1 ;;
esac
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:${PATH}"
}

# add_issue <number> <login> <type> <body|null>: append one open issue.
add_issue() {
	local body_json='null'
	[[ "$4" == "null" ]] || body_json="$(jq -Rs . <<<"$4")"
	jq --argjson n "$1" --arg l "$2" --arg t "$3" --argjson b "$body_json" \
		'. + [{number: $n, user: {login: $l, type: $t}, body: $b}]' \
		"$STUB_ISSUES" >"${STUB_ISSUES}.tmp"
	mv "${STUB_ISSUES}.tmp" "$STUB_ISSUES"
}

# add_filler <count>: append unrelated open issues (numbers from 1000).
add_filler() {
	jq --argjson c "$1" \
		'. + [range(1000; 1000 + $c) | {number: ., user: {login: "someone", type: "User"}, body: "unrelated"}]' \
		"$STUB_ISSUES" >"${STUB_ISSUES}.tmp"
	mv "${STUB_ISSUES}.tmp" "$STUB_ISSUES"
}

# assert_new_issue_only: exactly one create, no other issue write or read.
assert_new_issue_only() {
	run grep -c '^issue create' "$GH_CALLS"
	assert_output "1"
	run grep -E '^issue (edit|comment|close|view)' "$GH_CALLS"
	assert_failure
}
