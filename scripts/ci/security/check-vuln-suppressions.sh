#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# check-vuln-suppressions.sh — Detect stale or expired vulnerability
# suppressions in .osv-scanner.toml. Stale entries (vulnerability resolved)
# are reported or removed via a cleanup PR; expired entries are
# left untouched and flagged for manual review with a non-zero exit.
#
# One cleanup PR per suppression file (#1940): it lives on a fixed branch
# (chore/vuln-suppression-cleanup, with a suffix for a CONFIG_PATH other than
# .osv-scanner.toml) and each run updates it in place. Every other open
# cleanup PR from this check (on that branch, or on the timestamped
# chore/remove-stale-vulns-* branches of earlier releases) is closed with a
# link to the current one, and its branch deleted unless it gained a commit
# after it was checked (#2044) or another open PR uses it. A PR into any base
# but the default branch is never edited, closed or taken for the current one,
# and the fixed branch is not reset while one uses it (#2050). When nothing on
# the default branch is stale any more (removed by hand, the file deleted, or
# needed again), the open cleanup PRs are closed instead. The title gives the
# count and the IDs; the body has one row per advisory (link, package, locked
# versions, why it is stale with evidence, the original reason), built by
# describe_stale_suppressions.py from the OSV record and an osv-scanner
# --all-packages inventory.
#
# The cleanup commit is created through the GitHub API
# (scripts/ci/git/create-signed-commit.sh, reset mode on the default branch
# head), so GitHub signs it and it merges where required_signatures is
# enforced. Nothing is committed or pushed with the git CLI. Labels are added
# after the PR exists and failures only warn; if the PR cannot be created the
# new branch is deleted, unless it moved or an open PR uses it, and the script
# exits non-zero.
#
# Usage:
#   check-vuln-suppressions.sh
#
# Environment:
#   CLEANUP_MODE       - pull-request (default when unset) or report (no edits or GitHub calls)
#   GH_TOKEN           - GitHub token with contents:write and pull-requests:write
#                        (pull-request only; also closes superseded cleanup PRs.
#                        Not required without a suppression file)
#   GITHUB_REPOSITORY  - Target repository (owner/repo); required to open a cleanup PR
#   CONFIG_PATH        - Suppression TOML path (default: .osv-scanner.toml)
#   WORKFLOW_FILE      - Caller workflow filename for PR footer link (optional)
#   CLEANUP_PR_LABELS  - Comma-separated PR labels (default when unset: security,dependencies,automation; empty opts out)
#
# Python: needs Python 3.11 or newer (classify-suppressions.py uses
# tomllib) as python3 on PATH; PYTHON from the environment is ignored,
# because this job holds a contents:write token (lib/python.sh,
# pin_python_from_path). Checked once, after the config and token checks and
# before osv-scanner runs.
#
# Exit status:
#   0   - no suppression file (also when closing its cleanup PRs fails), or
#         nothing expired (a cleanup PR may be open)
#   1   - expired suppressions flagged, or a token, git, API or PR error, or
#         a scan that is refused (nothing removed)
#   69  - python3 is missing or older than 3.11 (one ::error:: line),
#         found before the scan
#   other non-zero - osv-scanner's own status on a scan error (passed
#         through, also when expired suppressions were flagged before it),
#         or the status of a helper (Python, git, gh) that failed
#
# Every Python call runs isolated (-I): PYTHONPATH and the other PYTHON*
# variables are ignored and neither the working directory nor the script's
# directory is importable, so nothing in the scanned checkout or the job's
# environment can add a module to a process that holds the write token.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
	cat <<'EOF'
Usage: check-vuln-suppressions.sh

Detect stale or expired vulnerability suppressions in .osv-scanner.toml.

Runs osv-scanner recursively without suppressions to scan all
supported lockfiles and see which suppressed vulnerabilities are still
present. Keeps one PR, on the fixed branch chore/vuln-suppression-cleanup,
removing entries that are stale (vuln resolved): updated in place on each
run, committed through the GitHub API so the commit is signed by GitHub.
Earlier cleanup PRs are closed in its favour, and all of them are closed
when nothing is stale any more. The body has one row per advisory (link,
package, locked versions, why it is stale, original reason). Labels are
added best-effort.
Expired entries (past ignoreUntil) are left untouched and flagged for
manual review, causing a non-zero exit.

CLEANUP_MODE=pull-request (default) requires GH_TOKEN (contents:write,
pull-requests:write) and GITHUB_REPOSITORY for the cleanup commit and PR.
CLEANUP_MODE=report warns about stale entries without editing the file
or calling GitHub. Expired entries still fail the check.
EOF
	exit 0
fi

SCRIPTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${GITHUB_WORKSPACE:-$(cd "$SCRIPTS_DIR/../../.." && pwd)}"
LIB_DIR="$SCRIPTS_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/python.sh
source "$LIB_DIR/python.sh"

cd "$REPO_ROOT"

# Text from the caller (CONFIG_PATH and other inputs), the scanned repository
# or a tool (IDs, comments, file, branch and package names) must never act as
# a runner command: the runner reads "##[cmd]" anywhere in a line and
# "::cmd::" at its start. Before printing, safe_text turns
# control characters into "?" and breaks up "##[" and "::". Output replayed
# from a tool is also printed between ::stop-commands:: and a random token.
safe_text() {
	local text="$1"
	text="${text//[[:cntrl:]]/?}"
	text="${text//'##['/'#?['}"
	text="${text//'::'/':?'}"
	printf '%s' "$text"
}

log_plain() {
	printf '%s\n' "$(safe_text "$*")" >&2
}

OSV_TOML="${CONFIG_PATH:-.osv-scanner.toml}"
# Default labels only when unset; explicit "" opts out of labeling.
CLEANUP_PR_LABELS="${CLEANUP_PR_LABELS-security,dependencies,automation}"

CLEANUP_MODE="${CLEANUP_MODE-pull-request}"
if [[ "$CLEANUP_MODE" != pull-request && "$CLEANUP_MODE" != report ]]; then
	log_error "CLEANUP_MODE must be pull-request or report"
	exit 1
fi

# Shared with run-lintro-audit.sh (lib/annotation.sh).
replay_untrusted() {
	github_replay_untrusted vuln-suppressions
}

# Run a command whose stderr can hold caller or repository text (gh, git, the
# scanner, the Python scripts): stderr is captured and replayed between
# stop-commands markers, stdout is left to the caller. Returns its status.
run_guarded() {
	local log status=0
	log=$(mktemp)
	"$@" 2>"$log" || status=$?
	if [[ -s "$log" ]]; then
		replay_untrusted <"$log"
	fi
	rm -f "$log"
	return "$status"
}

# As run_guarded, for a command whose stdout is only log text: both streams
# are captured and replayed.
run_logged() {
	local log status=0
	log=$(mktemp)
	"$@" >"$log" 2>&1 || status=$?
	if [[ -s "$log" ]]; then
		replay_untrusted <"$log"
	fi
	rm -f "$log"
	return "$status"
}

# One cleanup branch per suppression file (#1940). The default file keeps
# the plain name; another CONFIG_PATH adds a readable suffix (its letters and
# digits, other runs of characters as one "-", cut to 40) and the first 8
# hex digits of the path's git blob hash, so two files never share a branch
# and the name is always a valid ref (no ".", so no ".." or ".lock").
CLEANUP_BRANCH="chore/vuln-suppression-cleanup"
_config_name="${OSV_TOML#./}"
if [[ "$_config_name" != ".osv-scanner.toml" ]]; then
	_config_suffix=$(printf '%s' "$_config_name" | LC_ALL=C tr -c 'A-Za-z0-9' '-' | LC_ALL=C tr -s '-')
	_config_suffix="${_config_suffix#-}"
	_config_suffix="${_config_suffix:0:40}"
	_config_hash=$(printf '%s' "$_config_name" | git hash-object --stdin)
	CLEANUP_BRANCH="${CLEANUP_BRANCH}-${_config_suffix%-}-${_config_hash:0:8}"
fi
# Branches earlier releases opened, one per run. Their names never said which
# suppression file they edit, so one is closed only when it targets the
# default branch and changes nothing but this run's file (#1971).
LEGACY_BRANCH_PATTERN='^chore/remove-stale-vulns-[A-Za-z0-9-]+$'

# The open cleanup PRs of this check, as "number<TAB>branch<TAB>url<TAB>base"
# lines in CLEANUP_PRS, and the one to update in CURRENT_PR_URL (set once
# DEFAULT_BRANCH is known, see current_pr_url). Every lookup reads the REST
# pulls list and keeps only PRs whose head is in this repository before
# anything else, so a fork's PR on a branch of the same name never counts.
# The PR on the fixed branch is asked for by its head; the legacy
# timestamped ones by reading every open PR, page by page. The GitHub search
# the earlier releases used never matched their own title, which is how
# duplicates piled up (#1940).
CLEANUP_PRS=""
CURRENT_PR_URL=""
_PR_ROW='"\(.number)\t\(.head.ref)\t\(.html_url)\t\(.base.ref)"'

# Print the same-repository open PRs whose head matches the jq condition
# <select>; <query> is appended to the pulls URL.
same_repo_prs() {
	local query="$1" select="$2"
	run_guarded "$LIB_DIR/github/run-gh" api --paginate "repos/${REPO}/pulls?state=open&per_page=100${query}" \
		--jq ".[] | select(.head.repo.full_name == \"${REPO}\") | select(${select}) | ${_PR_ROW}"
}

# Print the default branch of REPO. A failed call can print its error body on
# stdout, and a missing field prints "null": neither is ever used as a ref, both
# give status 1.
read_default_branch() {
	local name
	name=$(run_guarded "$LIB_DIR/github/run-gh" api "repos/${REPO}" --jq '.default_branch') || return 1
	[[ -n "$name" && "$name" != null ]] || return 1
	printf '%s\n' "$name"
}

# Print the rows of the open same-repository PRs on CLEANUP_BRANCH.
current_cleanup_prs() {
	same_repo_prs "&head=${REPO%%/*}:${CLEANUP_BRANCH}" ".head.ref == \"${CLEANUP_BRANCH}\""
}

list_cleanup_prs() {
	local current legacy
	current=$(current_cleanup_prs) || return 1
	legacy=$(same_repo_prs "" "(.head.ref | test(\"${LEGACY_BRANCH_PATTERN}\"))") || return 1
	CLEANUP_PRS="${current}${current:+${legacy:+$'\n'}}${legacy}"
}

# Print the URL of the PR this check keeps up to date: the first of the PR
# rows on stdin that is on CLEANUP_BRANCH and targets DEFAULT_BRANCH. One
# opened from the same branch into another base (say a maintenance branch) is
# never the current PR (#2050).
current_pr_url() {
	local _number head url base
	while IFS=$'\t' read -r _number head url base; do
		if [[ -n "${DEFAULT_BRANCH:-}" && -n "$url" && "$head" == "$CLEANUP_BRANCH" && "$base" == "$DEFAULT_BRANCH" ]]; then
			printf '%s\n' "$url"
			return 0
		fi
	done
}

# Print "#<number>" for each PR row on stdin that is on CLEANUP_BRANCH and
# targets another base than DEFAULT_BRANCH, separated by ", ".
other_base_prs() {
	local number head _url base list=""
	while IFS=$'\t' read -r number head _url base; do
		[[ -n "$number" && "$head" == "$CLEANUP_BRANCH" && "$base" != "$DEFAULT_BRANCH" ]] || continue
		list+="${list:+, }#${number}"
	done
	printf '%s' "$list"
}

# Status 0 when PR <number> is, right now, open from <head> in this repository
# into DEFAULT_BRANCH. The PR lists are read early in the run, and a PR can be
# closed or retargeted after that, so this is asked again just before each
# edit or close (#2050). A lookup that fails gives status 1.
pr_is_still_ours() {
	local number="$1" head="$2" now
	[[ "$number" =~ ^[0-9]+$ && -n "${DEFAULT_BRANCH:-}" ]] || return 1
	now=$(run_guarded "$LIB_DIR/github/run-gh" api "repos/${REPO}/pulls/${number}" \
		--jq '"\(.state)\t\(.head.repo.full_name)\t\(.head.ref)\t\(.base.ref)"') || return 1
	[[ "$now" == "open"$'\t'"${REPO}"$'\t'"${head}"$'\t'"${DEFAULT_BRANCH}" ]]
}

# A person's work on a cleanup branch is never reset away, closed or deleted
# (#1940). The check's own commit is made through createCommitOnBranch, so
# GitHub commits it as web-flow, signs it (verified), credits a bot author,
# and its message carries this line.
BOT_COMMIT_MARKER="Detected by the weekly vuln-suppression-check workflow."
# The head branch_is_rewritable saw, or "none" for a branch that does not
# exist; the reset, or the delete of a closed PR's branch, is refused if the
# branch has moved away from it since.
BRANCH_HEAD_SEEN=""

# Status 0 when <branch> may be rewritten or deleted: it does not exist, or
# the commits it has beyond <base> are at most one commit of the check's own
# (web-flow, verified, bot author, marker line) and merges GitHub made with
# "Update branch" (web-flow, verified, every other parent on <base>). An
# amended or hand-made commit, a local merge (it is not web-flow verified,
# so it may carry edits or a conflict resolution), a merge that brings in
# branch-only work, a second bot commit, a comparison too long to list, or a
# lookup that fails gives status 1. The comparison is pinned to the head
# read first, which BRANCH_HEAD_SEEN keeps for the reset or the delete.
branch_is_rewritable() {
	local base="$1" branch="$2" err head others
	BRANCH_HEAD_SEEN=""
	err=$(mktemp)
	if ! head=$("$LIB_DIR/github/run-gh" api "repos/${REPO}/branches/${branch}" --jq '.commit.sha' 2>"$err"); then
		if grep -qiE 'not found|HTTP 404' "$err"; then
			rm -f "$err"
			BRANCH_HEAD_SEEN=none
			return 0
		fi
		rm -f "$err"
		return 1
	fi
	rm -f "$err"
	[[ "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
	others=$("$LIB_DIR/github/run-gh" api "repos/${REPO}/compare/${base}...${head}" --jq "
		def web: (.committer.login // \"\") == \"web-flow\" and .commit.verification.verified == true;
		def ours: (.parents | length) == 1 and web and (.author.type // \"\") == \"Bot\"
			and (.commit.message | contains(\"${BOT_COMMIT_MARKER}\"));
		if .total_commits > (.commits | length) then \"unknown\" else
		[.commits[].sha] as \$own
		| ([.commits[] | select(ours)] | length) as \$bots
		| [.commits[] | select(
			if (.parents | length) > 1
			then (web | not) or any(.parents[1:][].sha; . as \$p | any(\$own[]; . == \$p))
			else (ours | not) end)]
		| if \$bots > 1 then \"many\" else length end end" 2>/dev/null) || return 1
	[[ "$others" == 0 ]] || return 1
	BRANCH_HEAD_SEEN="$head"
}

# The comment on a superseded PR. A legacy branch never named its file, so
# the comment does not claim the current PR covers the same one.
superseded_comment() {
	printf 'Closed by the vulnerability suppression check: its cleanup PRs now live on one fixed branch per suppression file and are updated in place (lgtm-hq/lgtm-ci#1940). The current cleanup PR for %s is %s.' "$COMMIT_PATH_SHOWN" "$1"
}
COMMIT_PATH_SHOWN="${OSV_TOML#./}"

# Status 0 when cleanup PR <number> on <head> with base <base> belongs to this
# run's suppression file: it targets DEFAULT_BRANCH (#2050) and, on a legacy
# branch, its only changed file is COMMIT_PATH_SHOWN (CLEANUP_BRANCH is
# already named after the file). Another file's PR, another base, more files
# or a lookup that fails gives status 1, so the PR is left alone (#1971).
cleanup_pr_is_ours() {
	local number="$1" head="$2" base="$3" files
	[[ -n "${DEFAULT_BRANCH:-}" && "$base" == "$DEFAULT_BRANCH" ]] || return 1
	[[ "$head" != "$CLEANUP_BRANCH" ]] || return 0
	files=$("$LIB_DIR/github/run-gh" api --paginate "repos/${REPO}/pulls/${number}/files?per_page=100" \
		--jq '.[].filename' 2>/dev/null) || return 1
	[[ "$files" == "$COMMIT_PATH_SHOWN" ]]
}

# Status 0 when no open same-repository PR has head <branch>, on any base. The
# PR just closed counts too: listed as open, it was reopened, and deleting its
# branch would close it again (#2050). A lookup that fails gives status 1, so
# a branch another PR still uses (say one targeting a maintenance branch) is
# kept (#1971).
branch_has_no_open_prs() {
	local branch="$1" rows
	rows=$(same_repo_prs "&head=${REPO%%/*}:${branch}" ".head.ref == \"${branch}\"") || return 1
	[[ -z "$rows" ]]
}

# Look up the repository's node ID once and keep it in REPO_NODE_ID. A delete
# calls this before it lists the open PRs, so no request sits between that
# list and the delete: a PR reopened during the lookup is still seen (#2050).
# Call it directly, not in $(...), or the value is lost.
REPO_NODE_ID=""
resolve_repo_node_id() {
	local repo_id
	[[ -z "$REPO_NODE_ID" ]] || return 0
	repo_id=$(run_guarded "$LIB_DIR/github/run-gh" api "repos/${REPO}" --jq '.node_id') || return 1
	[[ -n "$repo_id" && "$repo_id" != null ]] || return 1
	REPO_NODE_ID="$repo_id"
}

# Delete <branch> only while it still points at <sha>. The REST ref delete is
# unconditional; updateRefs compares beforeOid and deletes in one step, so a
# commit pushed after the check is never dropped (#2044). It goes through gh
# with GH_TOKEN: the checkout keeps no git credentials. Without a node ID
# (resolve_repo_node_id) nothing is deleted.
delete_branch_at() {
	local branch="$1" sha="$2"
	[[ -n "$REPO_NODE_ID" ]] || return 1
	# shellcheck disable=SC2016 # GraphQL variables, not shell
	run_guarded "$LIB_DIR/github/run-gh" api graphql \
		-f query='mutation($repo: ID!, $name: GitRefname!, $before: GitObjectID!, $after: GitObjectID!) { updateRefs(input: {repositoryId: $repo, refUpdates: [{name: $name, beforeOid: $before, afterOid: $after}]}) { clientMutationId } }' \
		-f repo="$REPO_NODE_ID" -f name="refs/heads/${branch}" -f before="$sha" \
		-f after=0000000000000000000000000000000000000000 >/dev/null
}

# Status 0 when <branch> exists and points at another commit than <sha>. A
# refused delete does not say why, so the head is read again.
branch_moved_from() {
	local branch="$1" sha="$2" now
	now=$("$LIB_DIR/github/run-gh" api "repos/${REPO}/branches/${branch}" --jq '.commit.sha' 2>/dev/null) || return 1
	[[ "$now" =~ ^[0-9a-f]{40}$ && "$now" != "$sha" ]]
}

# Close every listed cleanup PR except <keep-url>, with <comment>, and delete
# its branch if it is still at the head that was checked. A PR into another
# base than DEFAULT_BRANCH, or whose branch holds a person's commits (compared
# with <base>), is left open, as is one that changed since it was listed. The
# cleanup branch is never deleted while a PR on it is kept, and any branch only
# once no open PR uses it. Failures only warn: the cleanup itself already
# succeeded.
close_cleanup_prs() {
	local comment="$1" base="$2" keep="${3:-}" number head url pr_base checked_sha reason
	[[ -n "$CLEANUP_PRS" ]] || return 0
	while IFS=$'\t' read -r number head url pr_base; do
		[[ -n "$number" && "$url" != "$keep" ]] || continue
		if ! [[ "$number" =~ ^[0-9]+$ ]] ||
			! [[ "$head" == "$CLEANUP_BRANCH" || "$head" =~ $LEGACY_BRANCH_PATTERN ]]; then
			continue
		fi
		if ! cleanup_pr_is_ours "$number" "$head" "$pr_base"; then
			reason="it does not target the default branch"
			if [[ "$pr_base" == "$DEFAULT_BRANCH" ]]; then
				reason="it does not change only ${COMMIT_PATH_SHOWN}, or its files could not be listed"
			fi
			log_plain "[INFO] Left cleanup PR #${number} (${head}) open: ${reason}"
			continue
		fi
		if ! branch_is_rewritable "$base" "$head"; then
			github_annotation "::warning::Cleanup PR #${number} has commits besides the check's own, so it was left open; close or merge it by hand"
			continue
		fi
		checked_sha="$BRANCH_HEAD_SEEN"
		if ! pr_is_still_ours "$number" "$head"; then
			log_plain "[INFO] Left cleanup PR #${number} (${head}) alone: it was closed or retargeted during this run, or could not be read again"
			continue
		fi
		# Nor is it closed in favour of a PR that is no longer the current one.
		if [[ -n "$keep" ]] && ! pr_is_still_ours "${keep##*/}" "$CLEANUP_BRANCH"; then
			github_annotation "::warning::Cleanup PR ${keep} was closed or retargeted during this run, or could not be read again, so no other PR was closed in its favour"
			return 0
		fi
		if run_guarded "$LIB_DIR/github/run-gh" pr close "$number" --repo "$REPO" --comment "$comment" >/dev/null; then
			log_plain "[INFO] Closed cleanup PR #${number} (${head})"
		else
			github_annotation "::warning::Could not close the earlier cleanup PR #${number}; close it by hand"
			continue
		fi
		if [[ -n "$keep" && "$head" == "$CLEANUP_BRANCH" ]]; then
			continue
		fi
		# Before the list below. A failed lookup makes the delete fail and warn.
		if [[ "$checked_sha" != none ]]; then
			resolve_repo_node_id || true
		fi
		if ! branch_has_no_open_prs "$head"; then
			log_plain "[INFO] Kept branch ${head} of the closed PR #${number}: an open PR uses it, or the open PRs could not be listed"
			continue
		fi
		# "none": the branch did not exist when checked, so there is nothing
		# of the check's to delete.
		[[ "$checked_sha" != none ]] || continue
		if ! delete_branch_at "$head" "$checked_sha"; then
			if branch_moved_from "$head" "$checked_sha"; then
				github_annotation "::warning::Branch ${head} of the closed PR #${number} moved after it was checked, so it was kept; review its new commits"
			else
				log_plain "[WARN] Could not delete branch ${head} of the closed PR #${number}"
			fi
		fi
	done <<<"$CLEANUP_PRS"
}

# The last suppression may have been removed by deleting the file. Its open
# cleanup PRs then propose only removals already on the default branch, so
# they are closed (#1940). The checkout can be behind or on another ref, so
# only the default branch answering 404 for the file counts. Failures only
# warn: there is nothing to check.
close_prs_of_deleted_file() {
	local default_branch err unchecked
	[[ "$CLEANUP_MODE" == pull-request && -n "${GH_TOKEN:-}" && -n "${GITHUB_REPOSITORY:-}" ]] || return 0
	REPO="$GITHUB_REPOSITORY"
	if ! list_cleanup_prs; then
		github_annotation "::warning::Could not list the open cleanup PRs; any that are left are not closed"
		return 0
	fi
	[[ -n "$CLEANUP_PRS" ]] || return 0
	unchecked="::warning::Could not check $(safe_text "$COMMIT_PATH_SHOWN") on the default branch; open cleanup PRs are not closed"
	if ! default_branch=$(read_default_branch); then
		github_annotation "$unchecked"
		return 0
	fi
	err=$(mktemp)
	if "$LIB_DIR/github/run-gh" api -X GET "repos/${REPO}/contents/${COMMIT_PATH_SHOWN}" -f "ref=${default_branch}" >/dev/null 2>"$err"; then
		rm -f "$err"
		return 0
	fi
	if ! grep -qF 'HTTP 404' "$err"; then
		replay_untrusted <"$err"
		rm -f "$err"
		github_annotation "$unchecked"
		return 0
	fi
	rm -f "$err"
	DEFAULT_BRANCH="$default_branch"
	close_cleanup_prs "Closed: ${COMMIT_PATH_SHOWN} no longer exists on the default branch, so nothing in this PR is left to remove." "$default_branch"
}

if [[ ! -f "$OSV_TOML" ]]; then
	log_plain "[SUCCESS] No $OSV_TOML found. Nothing to check."
	close_prs_of_deleted_file
	exit 0
fi

if [[ "$CLEANUP_MODE" == pull-request && -z "${GH_TOKEN:-}" ]]; then
	log_error "GH_TOKEN is required"
	exit 1
fi

# This job holds a contents:write token: the interpreter never comes from
# the environment. python3 from PATH is checked once (3.11 or newer) and
# pinned to its absolute path for every run_python below (#1591).
pin_python_from_path || exit $?

# The probe ignores the caller's config. From osv-scanner 2.4.0 the Go
# toolchain version in go.mod is only scanned with ScanGoModVersion = true;
# without it a suppressed Go stdlib advisory looks resolved and would be
# removed as stale. Older releases scan it by default but reject the key as
# unknown, so the probe tries the key first and falls back to an empty config
# only on that error. No version parsing, so no version string can make the
# probe skip the key on a scanner that needs it.
PROBE_STDERR=""
CLASSIFIER_LOG=""
FIRST_PASS_FILE=""
REMOVE_IDS_FILE=""
REMOVER_LOG=""
PR_CREATE_LOG=""
COMMIT_OUTPUT=""
CLASSIFICATION_FILE=""
INVENTORY_FILE=""
DESCRIBE_DIR=""
PROBE_CONFIG=$(mktemp)
trap 'rm -f "$PROBE_CONFIG" ${PROBE_STDERR:+"$PROBE_STDERR"} ${CLASSIFIER_LOG:+"$CLASSIFIER_LOG"} ${FIRST_PASS_FILE:+"$FIRST_PASS_FILE"} ${REMOVE_IDS_FILE:+"$REMOVE_IDS_FILE"} ${REMOVER_LOG:+"$REMOVER_LOG"} ${PR_CREATE_LOG:+"$PR_CREATE_LOG"} ${COMMIT_OUTPUT:+"$COMMIT_OUTPUT"} ${CLASSIFICATION_FILE:+"$CLASSIFICATION_FILE"} ${INVENTORY_FILE:+"$INVENTORY_FILE"}; [[ -z "$DESCRIBE_DIR" ]] || rm -rf "$DESCRIBE_DIR"' EXIT
PROBE_STDERR=$(mktemp)
printf 'ScanGoModVersion = true\n' >"$PROBE_CONFIG"

# Sets PROBE_OUTPUT and PROBE_EXIT and leaves the scanner's stderr in
# PROBE_STDERR for the caller to check and replay.
run_probe() {
	PROBE_EXIT=0
	PROBE_OUTPUT=$(
		osv-scanner scan --recursive --format json --no-call-analysis=all --config "$1" \
			. 2>"$PROBE_STDERR"
	) || PROBE_EXIT=$?
}

export CONFIG_PATH="$OSV_TOML"

STALE_IDS=()
EXPIRED_IDS=()
ACTIVE_IDS=()
NOT_UNDERSTOOD=()
declare -A EXPIRED_UNTIL=()

# Read classify-suppressions.py --rows output on stdin into the arrays above,
# keeping only the categories named as arguments.
read_rows() {
	local wanted=" $* " category vid expire_date
	while IFS=$'\t' read -r category vid expire_date; do
		[[ "$wanted" == *" ${category} "* ]] || continue
		case "$category" in
		STALE) STALE_IDS+=("$vid") ;;
		EXPIRED)
			[[ -z "${EXPIRED_UNTIL[$vid]+set}" ]] || continue
			EXPIRED_IDS+=("$vid")
			EXPIRED_UNTIL["$vid"]="$expire_date"
			;;
		ACTIVE) ACTIVE_IDS+=("$vid") ;;
		NOT_UNDERSTOOD) NOT_UNDERSTOOD+=("$vid") ;;
		esac
	done
}

# Lists in the job summary and the PR body stop after this many items, so a
# huge file cannot push the PR body past GitHub's size limit; the job log
# above lists every item.
LIST_LIMIT=50

# Entries the classifier does not read exactly as osv-scanner does are never
# removed. They do not fail the job (the scanner may read them fine); the
# summary lists them for a person to check.
report_not_understood() {
	[[ ${#NOT_UNDERSTOOD[@]} -gt 0 && -n "${GITHUB_STEP_SUMMARY:-}" ]] || return 0
	local text listed=0
	{
		printf '## Vulnerability suppressions left alone (not understood)\n\n'
		# shellcheck disable=SC2016 # the backticks are Markdown, not a command
		printf 'These entries in `%s` use a key, a value type or an ID form that this check does not read exactly as osv-scanner does. They were not classified and are never removed automatically, and they do not fail this job. Check each one by hand.\n\n' "$OSV_TOML"
		for text in "${NOT_UNDERSTOOD[@]}"; do
			if [[ "$listed" -ge "$LIST_LIMIT" ]]; then
				printf -- '- ... and %d more; the job log lists every one\n' "$((${#NOT_UNDERSTOOD[@]} - listed))"
				break
			fi
			# shellcheck disable=SC2016 # the backticks are Markdown, not a command
			printf -- '- `%s`\n' "$text"
			listed=$((listed + 1))
		done
		printf '\n'
	} >>"$GITHUB_STEP_SUMMARY"
}

# Emit expired suppressions to the log and job summary. Called once, before
# any cleanup step can stop the run, so the summary is written on every path;
# every later exit path stays non-zero while expired entries exist.
flag_expired_suppressions() {
	log_plain "[ERROR] Expired suppression(s) require manual review (left untouched in $OSV_TOML):"
	local summary
	summary="## Expired vulnerability suppressions require manual review

The following suppressions in \`${OSV_TOML}\` are past their timebox
(\`effectiveUntil\`, or \`ignoreUntil\` when that is not set) and were
**left untouched**. Expiry means the timebox lapsed, not that the
vulnerability is resolved. Re-evaluate each entry and either remediate the
vulnerability or renew the suppression with a new \`effectiveUntil\`.

| ID | Expired at | Required action |
| --- | --- | --- |
"
	local id expire_date listed=0 from="${1:-0}"
	for id in "${EXPIRED_IDS[@]:from}"; do
		expire_date="${EXPIRED_UNTIL[$id]:-unknown}"
		log_plain "[ERROR]   - ${id} (until ${expire_date}) — remediate the vulnerability or renew the suppression"
		if [[ "$listed" -lt "$LIST_LIMIT" ]]; then
			summary="${summary}| \`${id}\` | ${expire_date} | Remediate the vulnerability or renew the suppression |
"
		fi
		listed=$((listed + 1))
	done
	if [[ "$listed" -gt "$LIST_LIMIT" ]]; then
		summary="${summary}
... and $((listed - LIST_LIMIT)) more; the job log lists every one.
"
	fi
	if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
		printf '%s\n' "$summary" >>"$GITHUB_STEP_SUMMARY"
	fi
}

# The clock is read once: every classifier step decides expiry at this one
# instant (UTC), so two steps can never disagree about an entry's timebox.
export CHECK_NOW
CHECK_NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)

# Expiry depends only on the file and the clock, so expired and
# not-understood entries are reported first, from the file alone: a scan that
# is refused below (a path with a control character, a scanner failure, an
# unknown stderr line, an inconsistent exit status) still leaves them
# flagged, and every exit after this point is non-zero while one is expired.
# This first pass is kept: the remove list is checked against it.
FIRST_PASS_FILE=$(mktemp)
run_guarded run_python -I "$SCRIPTS_DIR/classify-suppressions.py" --expired >"$FIRST_PASS_FILE"
FILE_ROWS=$(run_guarded run_python -I "$SCRIPTS_DIR/classify-suppressions.py" --rows <"$FIRST_PASS_FILE")
read_rows EXPIRED NOT_UNDERSTOOD <<<"$FILE_ROWS"
for text in "${NOT_UNDERSTOOD[@]+"${NOT_UNDERSTOOD[@]}"}"; do
	log_plain "[WARN] Left alone, not understood: $text"
done
report_not_understood
if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
	flag_expired_suppressions
fi

# osv-scanner prints file paths raw: a path with a control character could
# split one of its messages into lines the repository controls, so such a
# tree is refused before the scan and nothing is removed. Call analysis is
# off for the probe (--no-call-analysis=all): classification only needs the
# vulnerabilities, every one of them counts as present, and without analysis
# osv-scanner counts each as called, so its exit status stays reconstructible.
if ! run_guarded run_python -I "$SCRIPTS_DIR/classify-suppressions.py" --check-paths .; then
	log_error "Suppressions were not classified; nothing was removed"
	exit 1
fi

log_info "Probing osv-scanner without suppressions..."
PROBE_USED_CONFIG="$PROBE_CONFIG"
run_probe "$PROBE_CONFIG"
if [[ "$PROBE_EXIT" -gt 1 ]] && grep -q 'unknown keys in config file' "$PROBE_STDERR"; then
	log_info "osv-scanner rejected ScanGoModVersion (releases before 2.4.0 scan go.mod by default); probing again with an empty config"
	PROBE_USED_CONFIG=/dev/null
	run_probe /dev/null
fi
replay_untrusted <"$PROBE_STDERR"

if [[ "$PROBE_EXIT" -gt 1 ]]; then
	log_plain "[ERROR] osv-scanner failed with exit code $PROBE_EXIT"
	printf '%s\n' "$PROBE_OUTPUT" | replay_untrusted
	exit "$PROBE_EXIT"
fi

# The classifier also checks the probe run: an exit status its output does
# not imply, or a stderr line naming an error (osv-scanner keeps exit status
# 1 when an extractor or enricher failed), means the scan may be incomplete,
# so nothing is classified or removed and the job fails.
log_info "Classifying suppressions..."
CLASSIFIER_LOG=$(mktemp)
CLASSIFY_EXIT=0
CLASSIFICATION_JSON=$(printf '%s\n' "$PROBE_OUTPUT" |
	PROBE_EXIT="$PROBE_EXIT" PROBE_STDERR_FILE="$PROBE_STDERR" \
		run_python -I "$SCRIPTS_DIR/classify-suppressions.py" 2>"$CLASSIFIER_LOG") || CLASSIFY_EXIT=$?
replay_untrusted <"$CLASSIFIER_LOG"
if [[ "$CLASSIFY_EXIT" -ne 0 ]]; then
	log_error "Suppressions were not classified; nothing was removed"
	exit "$CLASSIFY_EXIT"
fi

# The remove list is the classifier's own stale array, passed on as JSON in a
# file (a long list would not fit in the environment): no text rows,
# splitting or trimming sit between the classification and the removal, so
# an ID with whitespace, a tab or a newline cannot turn into another ID. A
# conversion that fails stops the script here (set -e, pipefail); a loop that
# read nothing would report "all suppressions are active".
REMOVE_IDS_FILE=$(mktemp)
# --stale-json also refuses (one ERROR line, nothing removed) when an ID is
# expired or held back in either pass and stale in this one.
printf '%s\n' "$CLASSIFICATION_JSON" | run_guarded run_python -I "$SCRIPTS_DIR/classify-suppressions.py" --stale-json "$FIRST_PASS_FILE" >"$REMOVE_IDS_FILE"

# Rows for logs, the job summary and the PR body only. Every value in them is
# in a printable form (see classify-suppressions.py's shown): no tab, newline
# or other control character, nothing that breaks a Markdown code span or
# table, and nothing a runner reads as a command. Nothing read from these
# rows decides what is removed.
CLASSIFIED_ROWS=$(printf '%s\n' "$CLASSIFICATION_JSON" | run_guarded run_python -I "$SCRIPTS_DIR/classify-suppressions.py" --rows)

# Expired IDs are the union of both passes: one that only this pass found
# expired is flagged too.
EXPIRED_BEFORE=${#EXPIRED_IDS[@]}
read_rows STALE ACTIVE EXPIRED <<<"$CLASSIFIED_ROWS"
if [[ ${#EXPIRED_IDS[@]} -gt "$EXPIRED_BEFORE" ]]; then
	flag_expired_suppressions "$EXPIRED_BEFORE"
fi

# Only stale suppressions are auto-removed. Expired entries are left untouched
# and flagged for manual review (see issue #377): expiry means the timebox
# lapsed and a human must re-evaluate, not that the vulnerability is gone.

for id in "${ACTIVE_IDS[@]+"${ACTIVE_IDS[@]}"}"; do
	log_plain "[SUCCESS] Active: $id"
done
for id in "${STALE_IDS[@]+"${STALE_IDS[@]}"}"; do
	log_plain "[WARN] Stale: $id"
done

if [[ "$(<"$REMOVE_IDS_FILE")" == "[]" ]]; then
	# Nothing on the default branch is stale any more: every open cleanup PR
	# proposes removals that are already done there, or entries that are
	# needed again, so each one is closed (#1940), unless a person pushed to
	# it.
	if [[ "$CLEANUP_MODE" == pull-request ]]; then
		REPO="${GITHUB_REPOSITORY:-}"
		if [[ -z "$REPO" ]]; then
			log_plain "[WARN] GITHUB_REPOSITORY is not set; open cleanup PRs were not checked"
		elif ! _default_branch=$(read_default_branch); then
			github_annotation "::warning::Could not read the default branch; open cleanup PRs are not closed"
		elif ! list_cleanup_prs; then
			github_annotation "::warning::Could not list the open cleanup PRs; any that are left are not closed"
		else
			DEFAULT_BRANCH="$_default_branch"
			close_cleanup_prs "Closed: nothing in this PR is still stale on the default branch. Its suppressions were already removed there, or osv-scanner reports their vulnerabilities again." "$_default_branch"
		fi
	fi
	if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
		exit 1
	fi
	if [[ ${#NOT_UNDERSTOOD[@]} -gt 0 ]]; then
		log_plain "[SUCCESS] No stale suppressions to remove; ${#NOT_UNDERSTOOD[@]} left alone because they are not understood (see the job summary)."
	else
		log_success "All suppressions are active. Nothing to do."
	fi
	exit 0
fi

# Both the report and the cleanup PR use the same bounded, printable rows.
STALE_LIST=""
listed=0
for id in "${STALE_IDS[@]+"${STALE_IDS[@]}"}"; do
	if [[ "$listed" -ge "$LIST_LIMIT" ]]; then
		STALE_LIST="${STALE_LIST}- ... and $((${#STALE_IDS[@]} - listed)) more; the job log lists every one
"
		break
	fi
	STALE_LIST="${STALE_LIST}- \`${id}\` (stale — vulnerability resolved)
"
	listed=$((listed + 1))
done

# The title and the per-advisory table (#1940). Display only: nothing here
# decides what is removed. The inventory scan lists every locked package (no
# vulnerability filter) with the config the probe used; it is read only for
# the "Locked here" column, so its stderr is dropped and a failed scan only
# makes that column "unknown". A failed description falls back to the plain
# list above.
COMMIT_HEADLINE="chore(security): remove stale vulnerability suppressions"
DESCRIPTION="### Removed suppressions

${STALE_LIST}"
describe_stale() {
	DESCRIBE_DIR=$(mktemp -d)
	INVENTORY_FILE=$(mktemp)
	CLASSIFICATION_FILE=$(mktemp)
	printf '%s\n' "$CLASSIFICATION_JSON" >"$CLASSIFICATION_FILE"
	osv-scanner scan --recursive --format json --all-packages --no-call-analysis=all \
		--config "$PROBE_USED_CONFIG" . >"$INVENTORY_FILE" 2>/dev/null || true
	# The describer fetches OSV records over the network: it never sees a
	# GitHub token.
	if ! (
		unset GH_TOKEN GITHUB_TOKEN
		CLASSIFICATION_FILE="$CLASSIFICATION_FILE" INVENTORY_FILE="$INVENTORY_FILE" \
			REMOVE_IDS_FILE="$REMOVE_IDS_FILE" \
			run_guarded run_python -I "$SCRIPTS_DIR/describe_stale_suppressions.py" "$DESCRIBE_DIR"
	); then
		log_plain "[WARN] Could not describe the stale suppressions; the PR lists their IDs only"
		return 0
	fi
	COMMIT_HEADLINE=$(head -n 1 "$DESCRIBE_DIR/title.txt")
	DESCRIPTION=$(<"$DESCRIBE_DIR/table.md")
}
describe_stale

if [[ "$CLEANUP_MODE" == report ]]; then
	github_annotation "::warning::Stale vulnerability suppressions found. This run only reports them and leaves the file unchanged."
	if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
		printf '## Stale vulnerability suppressions (report only)\n\n%s\n' "$DESCRIPTION" >>"$GITHUB_STEP_SUMMARY"
	fi
	if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
		exit 1
	fi
	exit 0
fi

REPO="${GITHUB_REPOSITORY:-}"
if [[ -z "$REPO" ]]; then
	log_error "GITHUB_REPOSITORY is required to create the cleanup commit"
	exit 1
fi

# Every open cleanup PR from this check, before anything is written: a list
# that cannot be read stops the run, so it never opens a second PR.
if ! list_cleanup_prs; then
	log_plain "[ERROR] Could not list the open cleanup PRs of ${REPO}; nothing was changed"
	exit 1
fi

# Base the commit on the default branch head as GitHub sees it, not on the
# local checkout: a workflow_dispatch run may be checked out on another ref.
# Resolved before the suppression file is edited, so a failed lookup leaves
# the checkout as it was.
if ! DEFAULT_BRANCH=$(read_default_branch) ||
	! BASE_SHA=$(run_guarded "$LIB_DIR/github/run-gh" api "repos/${REPO}/branches/${DEFAULT_BRANCH}" --jq '.commit.sha') ||
	[[ ! "$BASE_SHA" =~ ^[0-9a-f]{40}$ ]]; then
	log_plain "[ERROR] Could not resolve the default branch head of ${REPO}"
	exit 1
fi
CURRENT_PR_URL=$(current_pr_url <<<"$CLEANUP_PRS")

# The remover's stderr is kept to replay it and to list, in the PR body, the
# comments the edit deleted ("Removed comment line N: <JSON string>") and the
# kept comments that touch a removed table ("Kept comment line N: ..."). On a
# refusal it has written nothing and printed one ERROR line.
REMOVER_LOG=$(mktemp)
REMOVER_EXIT=0
REMOVE_IDS_FILE="$REMOVE_IDS_FILE" run_python -I "$SCRIPTS_DIR/remove_stale_suppressions.py" "$OSV_TOML" 2>"$REMOVER_LOG" || REMOVER_EXIT=$?
replay_untrusted <"$REMOVER_LOG"
if [[ "$REMOVER_EXIT" -ne 0 ]]; then
	log_plain "[ERROR] Stale suppressions were not removed; $OSV_TOML is unchanged"
	exit "$REMOVER_EXIT"
fi
# Each line reads 'line N: "<text>"', cut to 300 characters: it starts with
# "line" (or "..."), so it cannot close the fenced block it is shown in, and
# the JSON string holds no control characters, "##[" or "::".
comment_lines() {
	awk -v max="$LIST_LIMIT" -v prefix="$1" '
		index($0, prefix) == 1 { n++; if (n <= max) print substr(substr($0, length(prefix) - 4), 1, 300) }
		END { if (n > max) printf "... and %d more comment lines; the job log lists every one\n", n - max }
	' "$REMOVER_LOG"
}
REMOVED_COMMENTS=$(comment_lines "Removed comment line ")
KEPT_COMMENTS=$(comment_lines "Kept comment line ")

# Delete the file only when nothing but whitespace is left: a kept file
# header or section comment stays, so no comment is lost without a report.
if [[ -f "$OSV_TOML" ]] && ! grep -q '[^[:space:]]' "$OSV_TOML"; then
	log_plain "[INFO] Nothing left in $OSV_TOML, removing file"
	rm -f "$OSV_TOML"
fi

# Record the branch name and, while the branch still exists, a compare URL in
# the job summary so a failed cleanup never leaves an untracked branch behind.
# The stale IDs the run would have removed are listed from STALE_LIST (bounded
# by LIST_LIMIT, printable rows only) so they can be removed by hand.
write_cleanup_failure_summary() {
	local reason="$1"
	local branch_state="$2"
	[[ -n "${GITHUB_STEP_SUMMARY:-}" ]] || return 0
	{
		printf '## Stale vulnerability suppression cleanup failed\n\n'
		printf '%s\n\n' "$reason"
		printf -- "- Branch: \`%s\` (%s)\n" "$BRANCH" "$branch_state"
		if [[ "$branch_state" != "deleted" ]]; then
			printf -- '- Open the PR manually or delete the branch: %s\n' "$COMPARE_URL"
		fi
		if [[ -n "$STALE_LIST" ]]; then
			printf '\n### Stale entries this run would have removed\n\n%s' "$STALE_LIST"
		fi
	} >>"$GITHUB_STEP_SUMMARY"
}

# git diff --quiet exits 1 when the file changed; any higher status is an
# error and stops the script.
DIFF_STATUS=0
run_guarded git diff --quiet || DIFF_STATUS=$?
if [[ "$DIFF_STATUS" -gt 1 ]]; then
	log_plain "[ERROR] git diff failed with exit code $DIFF_STATUS"
	exit "$DIFF_STATUS"
fi

if [[ "$DIFF_STATUS" -eq 1 ]]; then
	SERVER_URL="${GITHUB_SERVER_URL:-https://github.com}"
	# createCommitOnBranch takes plain repo-relative paths.
	COMMIT_PATH="${OSV_TOML#./}"
	# Same rules as create-signed-commit.sh's validate_repo_path.
	if [[ "$COMMIT_PATH" == /* || "/${COMMIT_PATH}/" == */../* ||
		"/${COMMIT_PATH}/" == */./* || "$COMMIT_PATH" == *//* || "$COMMIT_PATH" == */ ]]; then
		log_plain "[ERROR] The suppression file must be a plain repo-relative path (no absolute path, '..', '.' or empty components) to be cleaned up automatically: $OSV_TOML"
		exit 1
	fi

	# The commit uploads the whole edited file, so the edit must start from the
	# version the base holds. If the default branch changed the file since
	# checkout (or the run is on another ref), stop instead of clobbering it.
	LOCAL_BLOB=$(git rev-parse "HEAD:${COMMIT_PATH}" 2>/dev/null || true)
	BASE_BLOB=$("$LIB_DIR/github/run-gh" api "repos/${REPO}/contents/${COMMIT_PATH}?ref=${BASE_SHA}" --jq '.sha' 2>/dev/null || true)
	if [[ -z "$LOCAL_BLOB" || "$LOCAL_BLOB" != "$BASE_BLOB" ]]; then
		log_plain "[ERROR] ${COMMIT_PATH} on ${DEFAULT_BRANCH} (${BASE_SHA}) differs from the checked-out version; rerun on the current ${DEFAULT_BRANCH}"
		exit 1
	fi

	# One branch per suppression file (#1940): every run resets it to the
	# default branch head plus this edit, and an open PR on it is updated in
	# place. The concurrency group keeps two writers from running at once.
	BRANCH="$CLEANUP_BRANCH"
	COMPARE_URL="${SERVER_URL}/${REPO}/compare/${DEFAULT_BRANCH}...${BRANCH}?expand=1"
	COMMIT_BODY="The following suppressions are no longer needed:
${STALE_LIST}
Detected by the weekly vuln-suppression-check workflow."

	# The open PR already carries this exact edit: no new commit, so its
	# checks and reviews are not restarted. Only a file the branch still has
	# can be compared; a deletion is always committed again.
	SAME_EDIT=false
	if [[ -n "$CURRENT_PR_URL" && -f "$OSV_TOML" ]]; then
		BRANCH_BLOB=$("$LIB_DIR/github/run-gh" api "repos/${REPO}/contents/${COMMIT_PATH}?ref=${BRANCH}" --jq '.sha' 2>/dev/null || true)
		EDIT_BLOB=$(git hash-object -- "$OSV_TOML")
		if [[ -n "$BRANCH_BLOB" && "$BRANCH_BLOB" == "$EDIT_BLOB" ]]; then
			SAME_EDIT=true
		fi
	fi

	# A person pushed to the cleanup branch, with or without an open PR on
	# it: resetting would drop their work, so the branch and its PR are left
	# as they are (branch_is_rewritable; "Update branch" merges do not count).
	# When the branch already has this edit nothing is reset, but a person's
	# commits there mean the PR text may no longer describe it, so its title
	# and body are kept (#1971). An open PR from the branch into another base
	# would have its commits rewritten by a reset, so that stops it too (#2050).
	# The PRs are listed again for this, last, so one opened or retargeted
	# during the run counts, and once more by create-signed-commit.sh after the
	# commit exists, right before it moves the branch (--require-pr-base).
	KEEP_PR_TEXT=false
	RESET_REFUSED=""
	if [[ "$SAME_EDIT" == true ]]; then
		if ! branch_is_rewritable "$BASE_SHA" "$BRANCH"; then
			KEEP_PR_TEXT=true
		fi
	elif ! branch_is_rewritable "$BASE_SHA" "$BRANCH"; then
		RESET_REFUSED="has commits besides the check's own, so it was left unchanged. Merge or close its PR, or delete the branch, to let the check update it again."
	elif ! PR_ROWS=$(current_cleanup_prs); then
		log_plain "[ERROR] Could not list the open PRs on ${BRANCH}; it was not changed"
		exit 1
	else
		CURRENT_PR_URL=$(current_pr_url <<<"$PR_ROWS")
		OTHER_BASE_PRS=$(other_base_prs <<<"$PR_ROWS")
		if [[ -n "$OTHER_BASE_PRS" ]]; then
			RESET_REFUSED="is used by an open PR into another base than the default branch (${OTHER_BASE_PRS}), so it was left unchanged. Merge or close that PR to let the check update it again."
		fi
	fi
	if [[ -n "$RESET_REFUSED" ]]; then
		github_annotation "::warning::The cleanup branch ${BRANCH} ${RESET_REFUSED}"
		if [[ -n "$CURRENT_PR_URL" ]]; then
			close_cleanup_prs "$(superseded_comment "$CURRENT_PR_URL")" "$BASE_SHA" "$CURRENT_PR_URL"
		fi
		if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
			exit 1
		fi
		exit 0
	fi

	CREATED_SHA=""
	if [[ "$SAME_EDIT" == true ]]; then
		log_plain "[INFO] Cleanup PR ${CURRENT_PR_URL} already has this edit; no new commit"
	else
		commit_args=(
			--repository "$REPO"
			--branch "$BRANCH"
			--mode reset
			--base "$BASE_SHA"
			--expected-head "${BRANCH_HEAD_SEEN:-none}"
			# Asked again right before the branch moves (#2050).
			--require-pr-base "$DEFAULT_BRANCH"
			--message "$COMMIT_HEADLINE"
			--body "$COMMIT_BODY"
		)
		if [[ -f "$OSV_TOML" ]]; then
			commit_args+=(--file "$COMMIT_PATH")
		else
			commit_args+=(--delete "$COMMIT_PATH")
		fi

		# GitHub creates and signs the commit (createCommitOnBranch), so it
		# merges where required_signatures is enforced. Reset mode moves the
		# branch only once the commit exists, so a failed commit never leaves a
		# branch behind or changes an open PR.
		# Its outputs go to a file of their own: the SHA is what a delete after a
		# failed PR creation is pinned to.
		COMMIT_OUTPUT=$(mktemp)
		if ! run_logged env GITHUB_OUTPUT="$COMMIT_OUTPUT" \
			bash "$SCRIPTS_DIR/../git/create-signed-commit.sh" "${commit_args[@]}"; then
			log_error "Failed to create the signed cleanup commit; ${BRANCH} was not changed"
			exit 1
		fi
		CREATED_SHA=$(sed -n 's/^commit-sha=//p' "$COMMIT_OUTPUT")
	fi

	WF_URL="${SERVER_URL}/${REPO}/actions"
	if [[ -n "${WORKFLOW_FILE:-}" ]]; then
		WF_URL="${WF_URL}/workflows/${WORKFLOW_FILE}"
	fi

	PR_BODY="## Summary
- Remove ${#STALE_IDS[@]} vulnerability suppression(s) from \`${COMMIT_PATH}\` that osv-scanner no longer needs
- This PR is updated in place by each run of the check; earlier cleanup PRs are closed in its favour

${DESCRIPTION}
"
	if [[ -n "$REMOVED_COMMENTS" ]]; then
		PR_BODY="${PR_BODY}
### Comment lines removed with these entries
Only comments inside a removed table go. Check that none of them explained an entry that is still in the file.

\`\`\`text
${REMOVED_COMMENTS}
\`\`\`
"
	fi
	if [[ -n "$KEPT_COMMENTS" ]]; then
		PR_BODY="${PR_BODY}
### Comment lines next to removed entries (left in place)
These comments touch a removed table but are outside it, so they were kept. Delete any that only described a removed entry.

\`\`\`text
${KEPT_COMMENTS}
\`\`\`
"
	fi
	PR_BODY="${PR_BODY}
## Before merging
This job removes an entry when osv-scanner no longer reports its
vulnerability. osv-scanner does not see every way a dependency can be
declared (for example a direct URL, an editable or VCS reference, a
local-file dependency, a gitignored or symlinked file, or a manifest it
cannot read), so a vulnerability can be present without being reported.
Before merging, check that the package behind each removed entry is really
gone or fixed. See [what this check can and cannot see](https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/reusable-workflows.md#vulnerability-suppression-check-osv-scanner).

## Test plan
- [ ] CI security audit passes without these suppressions
- [ ] osv-scanner scan passes without these suppressions

---
*Auto-created by [vuln-suppression-check](${WF_URL}).*"

	# Stop before PR <url> is changed again when it is no longer ours: closed or
	# retargeted since it was listed or created. It is neither edited nor
	# labelled further, and no other PR is closed in its favour. The next run
	# starts from a new list.
	stop_unless_pr_is_ours() {
		local url="$1" outcome="$2"
		pr_is_still_ours "${url##*/}" "$BRANCH" && return 0
		github_annotation "::warning::Cleanup PR ${url} was closed or retargeted during this run, or could not be read again, so ${outcome}"
		if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
			exit 1
		fi
		exit 0
	}

	if [[ -n "$CURRENT_PR_URL" ]]; then
		stop_unless_pr_is_ours "$CURRENT_PR_URL" "it was not edited"
	fi

	if [[ "$KEEP_PR_TEXT" == true ]]; then
		PR_URL="$CURRENT_PR_URL"
		github_annotation "::warning::The cleanup branch ${BRANCH} has commits besides the check's own, so the title and body of ${PR_URL} were left unchanged"
	elif [[ -n "$CURRENT_PR_URL" ]]; then
		if ! run_guarded "$LIB_DIR/github/run-gh" pr edit "$CURRENT_PR_URL" --repo "$REPO" \
			--title "$COMMIT_HEADLINE" --body "$PR_BODY" >/dev/null; then
			log_plain "[ERROR] Could not update the title and body of ${CURRENT_PR_URL}; its branch has the current edit"
			exit 1
		fi
		PR_URL="$CURRENT_PR_URL"
		log_plain "[SUCCESS] Cleanup PR updated in place on branch $BRANCH: $PR_URL"
	else
		# Labels are applied after creation so a missing label can never block
		# the PR (creating a PR with an unknown label rejects the whole command).
		# The create call's stderr is kept (the EXIT trap removes it) so a
		# refusal can be recognised. It is still only shown through
		# replay_untrusted, and it only chooses between the fixed messages
		# below; none of its text is used.
		PR_URL=""
		PR_CREATE_EXIT=0
		PR_CREATE_LOG=$(mktemp)
		PR_URL=$("$LIB_DIR/github/run-gh" pr create \
			--repo "$REPO" \
			--head "$BRANCH" \
			--base "$DEFAULT_BRANCH" \
			--title "$COMMIT_HEADLINE" \
			--body "$PR_BODY" 2>"$PR_CREATE_LOG") || PR_CREATE_EXIT=$?
		if [[ -s "$PR_CREATE_LOG" ]]; then
			replay_untrusted <"$PR_CREATE_LOG"
		fi
		if [[ "$PR_CREATE_EXIT" -ne 0 ]]; then
			# GitHub's refusal when the repository or organisation setting "Allow
			# GitHub Actions to create and approve pull requests" is off. A re-run
			# meets the same refusal, so no message suggests one.
			if grep -qF 'not permitted to create or approve pull requests' "$PR_CREATE_LOG"; then
				CREATE_CAUSE="GitHub refused to create the cleanup PR: this repository (or its organisation) does not allow GitHub Actions to create pull requests. Turn on \"Allow GitHub Actions to create and approve pull requests\" in the repository's Actions settings (and first in the organisation's, when it is off there), or set \`cleanup-app-token: true\` and pass the App secrets to open the PR with an App token. Without one of these changes every run fails the same way."
			else
				CREATE_CAUSE="Creating the cleanup PR failed; the job log shows gh's error. Fix the cause it names before running the workflow again."
			fi
			# The PR may exist even though gh reported an error; never delete its
			# branch. If the lookup itself fails we cannot tell, so leave the branch.
			# The node ID is looked up first, so nothing sits between that list and
			# the delete.
			if [[ "$CREATED_SHA" =~ ^[0-9a-f]{40}$ ]]; then
				resolve_repo_node_id || true
			fi
			if ! PR_ROWS=$(current_cleanup_prs); then
				github_annotation "::error::$CREATE_CAUSE" >&2
				log_plain "[ERROR] Creating the cleanup PR failed and checking for an existing PR on $BRANCH also failed; leaving the branch in place: $COMPARE_URL"
				write_cleanup_failure_summary "$CREATE_CAUSE It could not be verified whether a PR exists, so the branch was left in place." "left in place"
				exit 1
			fi
			PR_URL=$(current_pr_url <<<"$PR_ROWS")
			if [[ -z "$PR_URL" ]]; then
				github_annotation "::error::$CREATE_CAUSE" >&2
				# Only PRs into other bases use the branch; deleting it would
				# close them (#2050).
				if [[ -n "$PR_ROWS" ]]; then
					log_plain "[ERROR] Failed to create the cleanup PR; another open PR uses branch $BRANCH, so it was left in place: $COMPARE_URL"
					write_cleanup_failure_summary "$CREATE_CAUSE Another open PR uses the branch, so it was left in place." "left in place"
					exit 1
				fi
				log_plain "[ERROR] Failed to create the cleanup PR for branch $BRANCH"
				# Only while it is still at this run's commit: a commit pushed
				# since is never dropped (#2050).
				if [[ "$CREATED_SHA" =~ ^[0-9a-f]{40}$ ]] && delete_branch_at "$BRANCH" "$CREATED_SHA"; then
					log_plain "[INFO] Deleted branch $BRANCH"
					write_cleanup_failure_summary "$CREATE_CAUSE The branch was deleted." "deleted"
				elif [[ "$CREATED_SHA" =~ ^[0-9a-f]{40}$ ]] && branch_moved_from "$BRANCH" "$CREATED_SHA"; then
					log_plain "[ERROR] Branch $BRANCH moved after the cleanup commit, so it was left in place; review its new commits: $COMPARE_URL"
					write_cleanup_failure_summary "$CREATE_CAUSE The branch moved after the cleanup commit, so it was left in place." "left in place"
				else
					log_plain "[ERROR] Could not delete branch $BRANCH; open the PR or delete it manually: $COMPARE_URL"
					write_cleanup_failure_summary "$CREATE_CAUSE The branch could not be deleted." "left in place"
				fi
				exit 1
			fi
			log_plain "[WARN] PR creation reported an error, but $PR_URL exists for $BRANCH"
		fi
		log_plain "[SUCCESS] Cleanup PR created on branch $BRANCH: $PR_URL"
	fi

	if [[ -n "${CLEANUP_PR_LABELS}" ]]; then
		IFS=',' read -ra _cleanup_labels <<<"${CLEANUP_PR_LABELS}"
		for label in "${_cleanup_labels[@]}"; do
			label="${label#"${label%%[![:space:]]*}"}"
			label="${label%"${label##*[![:space:]]}"}"
			[[ -n "$label" ]] || continue
			# Before each label: a label is added by a call of its own, and the
			# PR (also one found after a failed create) can change in between.
			stop_unless_pr_is_ours "$PR_URL" "no more labels were added and no other PR was closed"
			if ! run_guarded "$LIB_DIR/github/run-gh" pr edit "$PR_URL" --repo "$REPO" --add-label "$label" >/dev/null; then
				log_plain "[WARN] Could not add label '$label' to $PR_URL (missing in ${REPO}?); continuing"
			fi
		done
	fi

	close_cleanup_prs "$(superseded_comment "$PR_URL")" "$BASE_SHA" "$PR_URL"
else
	log_info "No file changes needed."
fi

# Expired suppressions are left untouched and were flagged above. Fail the
# workflow so the team re-evaluates each one, independent of any stale
# cleanup PR.
if [[ ${#EXPIRED_IDS[@]} -gt 0 ]]; then
	exit 1
fi
