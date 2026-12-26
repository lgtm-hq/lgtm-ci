#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Shared helpers for the check-vuln-suppressions.sh integration suites
# (test_vuln_suppressions.bats and test_vuln_suppressions_fail_closed.bats):
# a committed suppression repository, osv-scanner and gh mocks, and a runner
# for the real script. Load after common, mocks and github_env.

setup_suppression_repo() {
	setup_mock_git_repo
	(
		cd "$MOCK_GIT_REPO" || exit 1
		printf '' >.osv-scanner.toml
		git add .osv-scanner.toml
		git commit -q -m "chore: add suppressions"
		local bare_dir="${BATS_TEST_TMPDIR}/bare.git"
		git init -q --bare "$bare_dir"
		git -C "$bare_dir" config receive.denyCurrentBranch ignore
		git remote add origin "$bare_dir"
		git push -q origin HEAD:main 2>/dev/null
	)
}

# Print osv-scanner 2.7.1 JSON reporting each argument as a present
# vulnerability (one package and one group per ID); no argument is a clean
# scan. The shape is what `osv-scanner scan --recursive --format json` prints.
probe_json() {
	local packages="" id
	for id in "$@"; do
		packages+="${packages:+,}{\"package\":{\"name\":\"pkg\",\"version\":\"1.0.0\",\"ecosystem\":\"npm\"},\"vulnerabilities\":[{\"id\":\"${id}\"}],\"groups\":[{\"ids\":[\"${id}\"],\"aliases\":[\"${id}\"],\"max_severity\":\"\"}]}"
	done
	if [[ -z "$packages" ]]; then
		printf '{"results":[]}'
		return
	fi
	printf '{"results":[{"source":{"path":"/repo/package-lock.json","type":"lockfile"},"packages":[%s]}]}' "$packages"
}

# osv-scanner mock: every probe scan prints <json> on stdout and <stderr> on
# stderr and exits <status>; the --all-packages inventory scan prints
# inventory.json (write_inventory) or a clean scan, and exits 0. Each call appends its arguments to osv-args. The default status is the one osv-scanner 2.7.1 uses:
# 1 when the JSON reports a vulnerability, otherwise 0.
# Usage: mock_osv_probe <json> [status] [stderr]
mock_osv_probe() {
	local probe_json="$1" status="${2:-}" stderr="${3:-}"
	if [[ -z "$status" ]]; then
		status=0
		[[ "$probe_json" != *'"vulnerabilities"'* ]] || status=1
	fi
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	printf '%s' "$probe_json" >"${BATS_TEST_TMPDIR}/probe.json"
	printf '%s' "$stderr" >"${BATS_TEST_TMPDIR}/probe.stderr"
	cat >"${mock_bin}/osv-scanner" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >>'${BATS_TEST_TMPDIR}/osv-args'
case " \$* " in
*" --all-packages "*)
	cat '${BATS_TEST_TMPDIR}/inventory.json' 2>/dev/null || printf '{"results":[]}'
	exit 0
	;;
*" scan "*)
	cat '${BATS_TEST_TMPDIR}/probe.json'
	cat '${BATS_TEST_TMPDIR}/probe.stderr' >&2
	exit ${status}
	;;
esac
exit 1
EOF
	chmod +x "${mock_bin}/osv-scanner"
	if [[ ":$PATH:" != *":${mock_bin}:"* ]]; then
		export PATH="${mock_bin}:$PATH"
	fi
}

# Optional first argument: bats' expected-status flag, e.g. -127, for runs
# that end in a scanner error. OSV records come from OSV_RECORDS_FILE (see
# write_osv_records); without one the describer finds none and never goes
# to the network.
run_check_script() {
	run "$@" bash -c "
		cd '$MOCK_GIT_REPO'
		export GITHUB_WORKSPACE='$MOCK_GIT_REPO'
		export GH_TOKEN='$GH_TOKEN'
		export CLEANUP_PR_LABELS='${CLEANUP_PR_LABELS-security,dependencies,automation}'
		export OSV_RECORDS_FILE='${OSV_RECORDS_FILE:-${BATS_TEST_TMPDIR}/no-osv-records.json}'
		export PATH='$PATH'
		'$SCRIPT' 2>&1
	"
}

BASE_SHA="deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"

# Recording gh mock covering the cleanup flow, including the gh api calls made
# by the real scripts/ci/git/create-signed-commit.sh (reset mode):
#   - pr list --search (open-trivyignore-pr.sh's open-PR check): none open
#   - api --paginate .../pulls?... (the open cleanup PRs): applies the real
#     --jq filter to MOCK_OPEN_PRS_JSON (REST shape, see mock_open_prs;
#     default: none open). After a pr create attempt, a head= lookup answers
#     MOCK_PR_AFTER_FAIL (a PR that exists despite an error) instead, and
#     fails when MOCK_PR_LIST_HEAD_FAIL=true
#     A head= lookup of a legacy remove-stale-vulns-* branch fails when
#     MOCK_LEGACY_HEAD_LIST_FAIL=true; any head= lookup made after a pr close
#     fails when MOCK_HEAD_LIST_FAIL_AFTER_CLOSE=true. A PR closed in the log
#     is no longer listed, unless MOCK_REOPEN_ON_CLOSE=true (someone reopens it
#     at once). MOCK_PR_AFTER_FAIL_BASE is the base of the MOCK_PR_AFTER_FAIL
#     PR (default: main). A head= lookup after the first one answers
#     MOCK_OPEN_PRS_JSON_LATER, when set
#   - api .../pulls/<n>: that PR of MOCK_OPEN_PRS_JSON as it is now: its state,
#     with the JSON object MOCK_PR_NOW_<n> merged in ("fail" fails). The PR of
#     MOCK_PR_URL (after a pr create) and of MOCK_PR_AFTER_FAIL are answered
#     too, open from the cleanup branch
#   - MOCK_OPEN_PRS_ON_COMMIT, MOCK_OPEN_PRS_ON_NODE_ID and
#     MOCK_OPEN_PRS_ON_EDIT (REST shape): from the createCommitOnBranch call,
#     the node ID lookup or the pr edit --title call on, these are the open
#     PRs, whatever was closed before
#   - api --paginate .../pulls/<n>/files: applies the real --jq filter to
#     MOCK_PR_FILES_<n> (default: .osv-scanner.toml only); "fail" fails
#   - pr close: logged; fails when MOCK_CLOSE_FAIL=true
#   - pr edit --title: saves the title and body to MOCK_PR_EDIT_TITLE and
#     MOCK_PR_EDIT_BODY; fails when MOCK_PR_EDIT_FAIL=true
#   - pr create: prints the PR URL, or fails when MOCK_PR_CREATE_FAIL=true,
#     printing the file MOCK_PR_CREATE_STDERR_FILE (when set) or a generic
#     GraphQL error on stderr
#   - pr edit --add-label: fails for labels listed in MOCK_MISSING_LABELS
#   - api repos/<repo> --jq .default_branch: MOCK_DEFAULT_BRANCH (main), or,
#     when MOCK_DEFAULT_BRANCH_FAIL=true, an error body on stdout and status 1
#   - api .../branches/main: MOCK_BASE_SHA (BASE_SHA), or, when
#     MOCK_BASE_HEAD_FAIL=true, an error body on stdout and status 1;
#     .../branches/<cleanup branch>: the commit this run moved it to, else
#     MOCK_CLEANUP_BRANCH_HEAD, or HTTP 404 when unset; any other branch:
#     HTTP 404
#   - api -X PATCH .../git/refs/heads/<branch> (the reset force-move): succeeds
#   - api .../compare/<base>...<head>: applies the real --jq filter to
#     MOCK_COMPARE_JSON (default: one commit of the check's own: web-flow,
#     verified, bot author, marker line); the legacy head always gets that
#     default
#   - api .../contents/<path>?ref=<cleanup branch>: MOCK_BRANCH_BLOB, or
#     HTTP 404 when unset
#   - api .../contents/<path>: blob SHA of HEAD:<path> in the checkout (HTTP
#     404 when it has none), MOCK_CONTENTS_SHA when set, or a failure printing
#     MOCK_CONTENTS_ERROR
#   - api repos/<repo> --jq .node_id: a repository node ID, or MOCK_NODE_ID
#     when set ("fail" fails)
#   - api .../branches/chore/remove-stale-vulns-*: MOCK_LEGACY_BRANCH_HEAD
#     (default: 40 times "9")
#   - pr close with MOCK_PUSH_ON_CLOSE=<sha>: someone pushes <sha> right after,
#     so later branch lookups and deletes see it; MOCK_PUSH_ON_CREATE=<sha>
#     does the same at the pr create call
#   - api graphql updateRefs (the branch delete): exits 2 unless the query binds
#     each variable to its own field (beforeOid to $before) and after= is the
#     zero ID. Succeeds only when before= is the branch's head, appending the
#     ref to MOCK_DELETED_REFS; fails with GitHub's generic error otherwise, or
#     when MOCK_DELETE_FAIL=true
#   - api graphql (any other): saves the payload to MOCK_GH_GRAPHQL_PAYLOAD
#   - api -X DELETE (create-signed-commit.sh's temporary branch): succeeds
#     unless MOCK_DELETE_FAIL=true
mock_gh_for_cleanup_pr() {
	local pr_url="${1:-https://github.com/test-org/test-repo/pull/1}"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	export MOCK_GH_LOG="${BATS_TEST_TMPDIR}/mock_calls_gh"
	export MOCK_GH_GRAPHQL_PAYLOAD="${BATS_TEST_TMPDIR}/graphql-payload.json"
	export MOCK_PR_URL="$pr_url"
	export MOCK_BASE_SHA="$BASE_SHA"
	export MOCK_PR_EDIT_TITLE="${BATS_TEST_TMPDIR}/pr-edit-title"
	export MOCK_PR_EDIT_BODY="${BATS_TEST_TMPDIR}/pr-edit-body"
	export MOCK_PR_CREATE_BODY="${BATS_TEST_TMPDIR}/pr-create-body"
	export MOCK_PR_CREATE_TITLE="${BATS_TEST_TMPDIR}/pr-create-title"
	export MOCK_DELETED_REFS="${BATS_TEST_TMPDIR}/deleted-refs"
	export MOCK_LEGACY_BRANCH_HEAD="9999999999999999999999999999999999999999"
	: >"$MOCK_GH_LOG"
	: >"$MOCK_DELETED_REFS"

	cat >"${mock_bin}/gh" <<'MOCK'
#!/usr/bin/env bash
echo "$*" >>"$MOCK_GH_LOG"
args=" $* "
filter=""
for ((i = 1; i < $#; i++)); do
	next=$((i + 1))
	[[ "${!i}" == "--jq" ]] && filter="${!next}"
done
# The open PRs after someone changed them mid-run (MOCK_OPEN_PRS_ON_*).
now_open="${BATS_TEST_TMPDIR}/open-prs-now.json"
change_open_prs() {
	[[ -z "$1" ]] || printf '%s' "$1" >"$now_open"
}
# The PRs as they are now.
open_prs() {
	if [[ -f "$now_open" ]]; then
		cat "$now_open"
	else
		printf '%s' "${MOCK_OPEN_PRS_JSON:-[]}"
	fi
}
# A PR of a cleanup branch in the REST shape: <url> <base> [<head>].
cleanup_pr_json() {
	printf '{"number":%s,"html_url":"%s","base":{"ref":"%s"},"head":{"ref":"%s","repo":{"full_name":"test-org/test-repo"}}}' \
		"${1##*/}" "$1" "$2" "${3:-chore/vuln-suppression-cleanup}"
}
# The numbers of the PRs this run closed, as a JSON array.
closed_prs() {
	if [[ "${MOCK_CLOSE_FAIL:-false}" == "true" || "${MOCK_REOPEN_ON_CLOSE:-false}" == "true" ||
		-f "$now_open" ]]; then
		echo '[]'
		return
	fi
	sed -n 's/^pr close \([0-9]*\) .*/\1/p' "$MOCK_GH_LOG" | jq -s .
}
# Print the head of the cleanup branch; empty when it does not exist.
cleanup_head() {
	if [[ -f "${BATS_TEST_TMPDIR}/pushed-head" ]]; then
		cat "${BATS_TEST_TMPDIR}/pushed-head"
	elif [[ -f "${BATS_TEST_TMPDIR}/cleanup-head" ]]; then
		cat "${BATS_TEST_TMPDIR}/cleanup-head"
	else
		printf '%s' "${MOCK_CLEANUP_BRANCH_HEAD:-}"
	fi
}
# The reset creates or moves the cleanup branch.
if [[ "$args" == *" ref=refs/heads/chore/vuln-suppression-cleanup "* ||
	"$args" == *" -X PATCH "*"/git/refs/heads/chore/vuln-suppression-cleanup "* ]]; then
	sha="${args##* sha=}"
	echo "${sha%% *}" >"${BATS_TEST_TMPDIR}/cleanup-head"
fi
case "$args" in
*" pr list "*"--search"*) exit 0 ;;
*"/pulls/"*"/files"*)
	number="${args#*/pulls/}"
	number="${number%%/*}"
	files_var="MOCK_PR_FILES_${number}"
	json='[{"filename":".osv-scanner.toml"}]'
	[[ -z "${!files_var:-}" ]] || json="${!files_var}"
	[[ "$json" != "fail" ]] || exit 1
	jq -r "$filter" <<<"$json"
	exit $?
	;;
*"/pulls/"*)
	number="${args#*/pulls/}"
	number="${number%% *}"
	now_var="MOCK_PR_NOW_${number}"
	now="${!now_var:-}"
	[[ -n "$now" ]] || now='{}'
	if [[ "$now" == "fail" ]]; then
		echo '{"message":"Server Error"}'
		echo "gh: Server Error (HTTP 502)" >&2
		exit 1
	fi
	prs=$(open_prs)
	# A PR this run created, or one that exists despite a create error.
	if [[ -f "${BATS_TEST_TMPDIR}/pr-create-attempted" ]] &&
		! jq -e --argjson n "$number" 'any(.[]; .number == $n)' <<<"$prs" >/dev/null; then
		made=""
		# The pr create mock kept the head it was given.
		head=$(<"${BATS_TEST_TMPDIR}/pr-create-attempted")
		if [[ -n "${MOCK_PR_AFTER_FAIL:-}" && "$number" == "${MOCK_PR_AFTER_FAIL##*/}" ]]; then
			made=$(cleanup_pr_json "$MOCK_PR_AFTER_FAIL" "${MOCK_PR_AFTER_FAIL_BASE:-main}" "$head")
		elif [[ "$number" == "${MOCK_PR_URL##*/}" ]]; then
			made=$(cleanup_pr_json "$MOCK_PR_URL" main "$head")
		fi
		[[ -z "$made" ]] || prs="[${made}]"
	fi
	jq -c --argjson n "$number" --argjson closed "$(closed_prs)" --argjson now "$now" \
		'.[] | select(.number == $n) | .state = (if any($closed[]; . == $n) then "closed" else "open" end) | . * $now' \
		<<<"$prs" | jq -r "$filter"
	exit $?
	;;
*"/pulls?"*)
	json="${MOCK_OPEN_PRS_JSON:-[]}"
	if [[ "$args" == *"head="* && -n "${MOCK_OPEN_PRS_JSON_LATER:-}" ]] &&
		[[ "$(grep -c 'pulls?.*head=' "$MOCK_GH_LOG")" -gt 1 ]]; then
		json="$MOCK_OPEN_PRS_JSON_LATER"
	fi
	if [[ "$args" == *"head="* && "${MOCK_HEAD_LIST_FAIL_AFTER_CLOSE:-false}" == "true" ]] &&
		grep -q '^pr close ' "$MOCK_GH_LOG"; then
		echo "gh: Server Error (HTTP 502)" >&2
		exit 1
	fi
	if [[ "$args" == *"head="*"remove-stale-vulns-"* && "${MOCK_LEGACY_HEAD_LIST_FAIL:-false}" == "true" ]]; then
		echo "gh: Server Error (HTTP 502)" >&2
		exit 1
	fi
	if [[ "$args" == *"head="* && -f "${BATS_TEST_TMPDIR}/pr-create-attempted" &&
		(-n "${MOCK_PR_AFTER_FAIL:-}" || "${MOCK_PR_LIST_HEAD_FAIL:-false}" == "true") ]]; then
		if [[ "${MOCK_PR_LIST_HEAD_FAIL:-false}" == "true" ]]; then
			echo "gh: Server Error (HTTP 502)" >&2
			exit 1
		fi
		json="[]"
		if [[ -n "${MOCK_PR_AFTER_FAIL:-}" ]]; then
			json="[$(cleanup_pr_json "$MOCK_PR_AFTER_FAIL" "${MOCK_PR_AFTER_FAIL_BASE:-main}")]"
		fi
	fi
	[[ ! -f "$now_open" ]] || json=$(<"$now_open")
	# Text that is not JSON reaches the filter as it is.
	open=$(jq -c --argjson closed "$(closed_prs)" \
		'map(select(.number as $n | any($closed[]; . == $n) | not))' <<<"$json" 2>/dev/null) || open="$json"
	jq -r "$filter" <<<"$open"
	exit $?
	;;
*"/compare/"*)
	json="${MOCK_COMPARE_JSON:-}"
	# MOCK_COMPARE_JSON describes the cleanup branch, not a legacy one.
	[[ "$args" != *"...$MOCK_LEGACY_BRANCH_HEAD "* ]] || json=""
	[[ -n "$json" ]] || json='{"total_commits":1,"commits":[{"sha":"b1","parents":[{"sha":"base"}],"committer":{"login":"web-flow"},"author":{"login":"github-actions[bot]","type":"Bot"},"commit":{"verification":{"verified":true},"message":"chore(security): x\n\nDetected by the weekly vuln-suppression-check workflow."}}]}'
	jq -r "$filter" <<<"$json"
	exit $?
	;;
*" pr close "*)
	[[ "${MOCK_CLOSE_FAIL:-false}" == "true" ]] && exit 1
	[[ -z "${MOCK_PUSH_ON_CLOSE:-}" ]] || echo "$MOCK_PUSH_ON_CLOSE" >"${BATS_TEST_TMPDIR}/pushed-head"
	exit 0
	;;
*" pr edit "*" --title "*)
	[[ "${MOCK_PR_EDIT_FAIL:-false}" == "true" ]] && exit 1
	while [[ $# -gt 0 ]]; do
		[[ "$1" == "--title" ]] && printf '%s' "$2" >"$MOCK_PR_EDIT_TITLE"
		[[ "$1" == "--body" ]] && printf '%s' "$2" >"$MOCK_PR_EDIT_BODY"
		shift
	done
	change_open_prs "${MOCK_OPEN_PRS_ON_EDIT:-}"
	exit 0
	;;
*" pr create "*)
	: >"${BATS_TEST_TMPDIR}/pr-create-attempted"
	[[ -z "${MOCK_PUSH_ON_CREATE:-}" ]] || echo "$MOCK_PUSH_ON_CREATE" >"${BATS_TEST_TMPDIR}/pushed-head"
	for ((i = 1; i < $#; i++)); do
		next=$((i + 1))
		[[ "${!i}" == "--head" ]] && printf '%s' "${!next}" >"${BATS_TEST_TMPDIR}/pr-create-attempted"
		[[ "${!i}" == "--title" ]] && printf '%s' "${!next}" >"$MOCK_PR_CREATE_TITLE"
		[[ "${!i}" == "--body" ]] && printf '%s' "${!next}" >"$MOCK_PR_CREATE_BODY"
	done
	if [[ "${MOCK_PR_CREATE_FAIL:-false}" == "true" ]]; then
		if [[ -n "${MOCK_PR_CREATE_STDERR_FILE:-}" ]]; then
			cat "$MOCK_PR_CREATE_STDERR_FILE" >&2
			exit 1
		fi
		echo "pull request create failed: GraphQL: something broke" >&2
		exit 1
	fi
	echo "$MOCK_PR_URL"
	exit 0
	;;
*" pr edit "*)
	label="${args##*--add-label }"
	label="${label%% *}"
	if [[ ",${MOCK_MISSING_LABELS:-}," == *",${label},"* ]]; then
		echo "could not add label: '${label}' not found" >&2
		exit 1
	fi
	exit 0
	;;
*" graphql "*"updateRefs"*)
	if [[ "$args" != *'updateRefs(input: {repositoryId: $repo, refUpdates: [{name: $name, beforeOid: $before, afterOid: $after}]})'* ||
		"$args" != *" after=0000000000000000000000000000000000000000 "* ]]; then
		echo "updateRefs does not bind its variables as expected: $*" >&2
		exit 2
	fi
	name="${args##* name=}"
	name="${name%% *}"
	before="${args##* before=}"
	before="${before%% *}"
	head="$MOCK_LEGACY_BRANCH_HEAD"
	[[ ! -f "${BATS_TEST_TMPDIR}/pushed-head" ]] || head=$(<"${BATS_TEST_TMPDIR}/pushed-head")
	[[ "$name" != "refs/heads/chore/vuln-suppression-cleanup" ]] || head=$(cleanup_head)
	if [[ "${MOCK_DELETE_FAIL:-false}" == "true" || "$before" != "$head" ]]; then
		echo "gh: Something went wrong while executing your query" >&2
		exit 1
	fi
	echo "$name" >>"$MOCK_DELETED_REFS"
	echo '{"data":{"updateRefs":{"clientMutationId":null}}}'
	exit 0
	;;
*" graphql "*)
	cat >"$MOCK_GH_GRAPHQL_PAYLOAD"
	change_open_prs "${MOCK_OPEN_PRS_ON_COMMIT:-}"
	echo '{"data":{"createCommitOnBranch":{"commit":{"oid":"abc123abc123abc123abc123abc123abc123abc1","url":"https://github.com/test-org/test-repo/commit/abc123"}}}}'
	exit 0
	;;
*"--jq .default_branch"*)
	if [[ "${MOCK_DEFAULT_BRANCH_FAIL:-false}" == "true" ]]; then
		echo '{"message":"Server Error"}'
		echo "gh: Server Error (HTTP 502)" >&2
		exit 1
	fi
	echo "${MOCK_DEFAULT_BRANCH:-main}"
	exit 0
	;;
*"/branches/main "*)
	if [[ "${MOCK_BASE_HEAD_FAIL:-false}" == "true" ]]; then
		echo '{"message":"Server Error"}'
		echo "gh: Server Error (HTTP 502)" >&2
		exit 1
	fi
	echo "$MOCK_BASE_SHA"
	exit 0
	;;
*"--jq .node_id"*)
	change_open_prs "${MOCK_OPEN_PRS_ON_NODE_ID:-}"
	[[ "${MOCK_NODE_ID:-}" != "fail" ]] || exit 1
	echo "${MOCK_NODE_ID:-R_test}"
	exit 0
	;;
*"/branches/chore/remove-stale-vulns-"*)
	if [[ -f "${BATS_TEST_TMPDIR}/pushed-head" ]]; then
		cat "${BATS_TEST_TMPDIR}/pushed-head"
		exit 0
	fi
	echo "$MOCK_LEGACY_BRANCH_HEAD"
	exit 0
	;;
*"/branches/chore/vuln-suppression-cleanup "*)
	head=$(cleanup_head)
	if [[ -n "$head" ]]; then
		echo "$head"
		exit 0
	fi
	echo "gh: Branch not found (HTTP 404)" >&2
	exit 1
	;;
*" -X PATCH "*"/git/refs/heads/"*)
	echo '{}'
	exit 0
	;;
*"/branches/"*)
	echo "gh: Branch not found (HTTP 404)" >&2
	exit 1
	;;
*"/contents/"*"?ref=chore/"*)
	if [[ -n "${MOCK_BRANCH_BLOB:-}" ]]; then
		echo "$MOCK_BRANCH_BLOB"
		exit 0
	fi
	echo "gh: Not Found (HTTP 404)" >&2
	exit 1
	;;
*"/contents/"*)
	if [[ -n "${MOCK_CONTENTS_ERROR:-}" ]]; then
		echo "$MOCK_CONTENTS_ERROR" >&2
		exit 1
	fi
	if [[ -n "${MOCK_CONTENTS_SHA:-}" ]]; then
		echo "$MOCK_CONTENTS_SHA"
		exit 0
	fi
	path="${args#*/contents/}"
	path="${path%%\?*}"
	path="${path%% -f *}"
	git rev-parse --verify -q "HEAD:${path}" && exit 0
	echo "gh: Not Found (HTTP 404)" >&2
	exit 1
	;;
*" -X DELETE "*)
	[[ "${MOCK_DELETE_FAIL:-false}" == "true" ]] && exit 1
	echo '{}'
	exit 0
	;;
*"/git/refs "*)
	echo '{}'
	exit 0
	;;
esac
echo "unexpected gh call: $*" >&2
exit 2
MOCK
	chmod +x "${mock_bin}/gh"

	if [[ ":$PATH:" != *":${mock_bin}:"* ]]; then
		export PATH="${mock_bin}:$PATH"
	fi
}

_commit_input() {
	jq -c '.variables.input' "$MOCK_GH_GRAPHQL_PAYLOAD"
}

# Replace the committed suppression file with stdin (#1613).
commit_toml() {
	cat >"$MOCK_GIT_REPO/.osv-scanner.toml"
	(
		cd "$MOCK_GIT_REPO" || exit 1
		git add .osv-scanner.toml
		git commit -q --amend --no-edit
	)
}

_committed_toml() {
	_commit_input | jq -r '.fileChanges.additions[0].contents' | base64 -d
}

# Open PRs for the cleanup-PR lookup, in the REST pulls shape: each
# argument is "number:branch", "number:branch:fork" for a PR from a fork, or
# "number:branch::base" for a PR into a base other than main. Sets
# MOCK_OPEN_PRS_JSON. A PR's changed files (gh api .../pulls/<n>/files) are
# MOCK_PR_FILES_<n> (REST shape, or "fail"); by default .osv-scanner.toml.
mock_open_prs() {
	local spec number branch fork base owner items=""
	for spec in "$@"; do
		IFS=: read -r number branch fork base <<<"$spec"
		owner="test-org"
		[[ -z "$fork" ]] || owner="someone-else"
		items+="${items:+,}{\"number\":${number},\"html_url\":\"https://github.com/test-org/test-repo/pull/${number}\",\"base\":{\"ref\":\"${base:-main}\"},\"head\":{\"ref\":\"${branch}\",\"repo\":{\"full_name\":\"${owner}/test-repo\"}}}"
	done
	export MOCK_OPEN_PRS_JSON="[${items}]"
}

# The check's own cleanup commit as the compare API lists it.
BOT_COMPARE_COMMIT='{"sha":"b1","parents":[{"sha":"base"}],"committer":{"login":"web-flow"},"author":{"login":"github-actions[bot]","type":"Bot"},"commit":{"verification":{"verified":true},"message":"chore(security): x\n\nDetected by the weekly vuln-suppression-check workflow."}}'

# A compare payload for the cleanup branch guard: the check's own commit
# (unless MOCK_COMPARE_NO_BOT=true) followed by the given commits, each
# "sha:parent[,parent]:message[:who]". who is "web" for a commit GitHub made
# (web-flow, verified, user author), "bot" for one shaped like the check's
# own, and anything else (default) for a local commit pushed by a person.
mock_compare_commits() {
	local spec sha parents message who items="" list p committer verified author
	[[ "${MOCK_COMPARE_NO_BOT:-false}" == "true" ]] || items="$BOT_COMPARE_COMMIT"
	for spec in "$@"; do
		IFS=: read -r sha parents message who <<<"$spec"
		list=""
		IFS=, read -ra _parents <<<"$parents"
		for p in "${_parents[@]}"; do
			list+="${list:+,}{\"sha\":\"${p}\"}"
		done
		committer="a-person" verified=false author='{"login":"a-person","type":"User"}'
		case "$who" in
		web) committer="web-flow" verified=true ;;
		bot) committer="web-flow" verified=true author='{"login":"github-actions[bot]","type":"Bot"}' ;;
		esac
		items+="${items:+,}{\"sha\":\"${sha}\",\"parents\":[${list}],\"committer\":{\"login\":\"${committer}\"},\"author\":${author},\"commit\":{\"verification\":{\"verified\":${verified}},\"message\":\"${message}\"}}"
	done
	export MOCK_COMPARE_JSON="{\"total_commits\":$#,\"commits\":[${items}]}"
	[[ "${MOCK_COMPARE_NO_BOT:-false}" == "true" ]] ||
		MOCK_COMPARE_JSON="{\"total_commits\":$((1 + $#)),\"commits\":[${items}]}"
}

# Inventory for the --all-packages scan: each argument is
# "ecosystem:name:version".
write_inventory() {
	local spec eco name version packages=""
	for spec in "$@"; do
		IFS=: read -r eco name version <<<"$spec"
		packages+="${packages:+,}{\"package\":{\"name\":\"${name}\",\"version\":\"${version}\",\"ecosystem\":\"${eco}\"}}"
	done
	printf '{"results":[{"source":{"path":"/repo/package-lock.json","type":"lockfile"},"packages":[%s]}]}' \
		"$packages" >"${BATS_TEST_TMPDIR}/inventory.json"
}

# OSV records the describer reads instead of the API: stdin is a JSON object
# of ID to record. Sets OSV_RECORDS_FILE.
write_osv_records() {
	export OSV_RECORDS_FILE="${BATS_TEST_TMPDIR}/osv-records.json"
	cat >"$OSV_RECORDS_FILE"
}
