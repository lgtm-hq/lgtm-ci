#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Decide whether the docs site build of one commit may be published
#          to GitHub Pages (.github/workflows/deploy-pages.yml, #1918). Runs
#          as the last job before the deploy, so the decision is as close to
#          the publish as a separate job allows.
#
# Publishes only when both hold:
#   1. the Site quality workflow has a successful run for exactly that
#      commit on the branch, started by a push or a manual run (a pull
#      request run is not enough), and
#   2. nothing the site is built from changed after it: the commit is the
#      branch head, or the head contains it and every file matching
#      SITE_PATHS below has the same blob in both commits' full Git trees.
#      A rerun of an old deploy,
#      or one that lost a race with a newer site change, would otherwise
#      publish an older site over a newer one; a later push that does not
#      touch the site must not leave the checked docs unpublished either,
#      because it starts no Site quality run of its own.
#
# A missing quality run fails the job (red). A superseded commit is not an
# error: publish=false with a warning, and the deploy job is skipped; the
# newer site change has its own Site quality run and deploy.
#
# SITE_PATHS must equal the push paths of .github/workflows/site-quality.yml
# (tests/bats/unit/site/test_check_pages_candidate.bats checks it).
#
# Env:
#   CANDIDATE_SHA     full commit SHA the build job built (required)
#   REPOSITORY        owner/name (required)
#   BRANCH            published branch (default: main)
#   QUALITY_WORKFLOW  workflow file of the quality gate (default: site-quality.yml)
#   GH_TOKEN          token with actions: read and contents: read
#   GITHUB_OUTPUT     step output file; receives publish=true|false
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"

# Globs (bash pattern matching, * crosses /) of the files the site is built from.
SITE_PATHS=(
	'apps/site/*'
	'docs/*'
	'catalog/catalog.yml'
	'CHANGELOG.md'
	'lychee.toml'
	'scripts/ci/lib/egress/presets.sh'
	'scripts/ci/site/*'
	'.github/workflows/reusable-*.yml'
	'.github/actions/*/action.yml'
	'.github/workflows/site-quality.yml'
	'scripts/ci/actions/run-lighthouse.sh'
)

# Succeeds when the repository path is one the site is built from.
site_path() {
	local path="$1" pattern
	for pattern in "${SITE_PATHS[@]}"; do
		# shellcheck disable=SC2053 # pattern match on purpose
		[[ "$path" == $pattern ]] && return 0
	done
	return 1
}

if [[ "${1:-}" == "--print-site-paths" ]]; then
	printf '%s\n' "${SITE_PATHS[@]}"
	exit 0
fi

: "${CANDIDATE_SHA:?CANDIDATE_SHA is required}"
: "${REPOSITORY:?REPOSITORY is required}"
: "${BRANCH:=main}"
: "${QUALITY_WORKFLOW:=site-quality.yml}"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

if [[ ! "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]]; then
	log_error "CANDIDATE_SHA is not a full commit SHA"
	exit 1
fi
if [[ ! "$REPOSITORY" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
	log_error "REPOSITORY is not owner/name"
	exit 1
fi
if [[ ! "$BRANCH" =~ ^[A-Za-z0-9_./-]+$ || ! "$QUALITY_WORKFLOW" =~ ^[A-Za-z0-9_.-]+\.ya?ml$ ]]; then
	log_error "BRANCH or QUALITY_WORKFLOW is malformed"
	exit 1
fi

runs_json="$(mktemp)"
trap 'rm -f "$runs_json"' EXIT
gh api "repos/${REPOSITORY}/actions/workflows/${QUALITY_WORKFLOW}/runs?head_sha=${CANDIDATE_SHA}&branch=${BRANCH}&status=success&per_page=100" >"$runs_json"
passed="$(jq -r --arg sha "$CANDIDATE_SHA" --arg repo "$REPOSITORY" --arg branch "$BRANCH" '
	[.workflow_runs[]?
		| select(.head_sha == $sha and .head_branch == $branch and .conclusion == "success")
		| select(.event == "push" or .event == "workflow_dispatch")
		| select(.head_repository.full_name == $repo)]
	| length' "$runs_json")"
if [[ ! "$passed" =~ ^[0-9]+$ || "$passed" -eq 0 ]]; then
	log_error "No successful ${QUALITY_WORKFLOW} run on ${BRANCH} for ${CANDIDATE_SHA}; not publishing"
	exit 1
fi

head="$(gh api "repos/${REPOSITORY}/git/ref/heads/${BRANCH}" --jq '.object.sha')"
if [[ ! "$head" =~ ^[0-9a-f]{40}$ ]]; then
	log_error "Could not read the head of ${BRANCH}"
	exit 1
fi

superseded() {
	log_warn "$1; ${CANDIDATE_SHA} is not published"
	printf 'publish=false\n' >>"$GITHUB_OUTPUT"
	exit 0
}

# "path<TAB>blob sha" of every site file in one commit, sorted. Read from the
# commit's full recursive tree, never from the compare API's file list, which
# stops at 300 files on its first page. A truncated tree fails closed.
site_tree() {
	local sha="$1" tree_json
	tree_json="$(mktemp)"
	gh api "repos/${REPOSITORY}/git/trees/${sha}?recursive=1" >"$tree_json"
	if [[ "$(jq -r '.truncated' "$tree_json")" != "false" ]]; then
		rm -f "$tree_json"
		log_error "The tree of ${sha} is truncated or unreadable; cannot prove the candidate is current"
		exit 1
	fi
	jq -r '.tree[] | select(.type == "blob") | "\(.path)\t\(.sha)"' "$tree_json" |
		while IFS=$'\t' read -r path blob; do
			if site_path "$path"; then printf '%s\t%s\n' "$path" "$blob"; fi
		done | LC_ALL=C sort
	rm -f "$tree_json"
}

if [[ "$head" != "$CANDIDATE_SHA" ]]; then
	# Ancestry only: a main that does not contain the candidate supersedes it.
	status="$(gh api "repos/${REPOSITORY}/compare/${CANDIDATE_SHA}...${head}" --jq '.status')"
	if [[ "$status" != "ahead" ]]; then
		superseded "${BRANCH} at ${head} is not ahead of the candidate (${status:-unknown})"
	fi
	candidate_files="$(site_tree "$CANDIDATE_SHA")"
	head_files="$(site_tree "$head")"
	if [[ -z "$candidate_files" ]]; then
		log_error "The tree of ${CANDIDATE_SHA} has no site files; refusing to judge it"
		exit 1
	fi
	# diff exits 1 when the lists differ, which is the case being looked for.
	changed="$({ diff <(printf '%s\n' "$candidate_files") <(printf '%s\n' "$head_files") || true; } |
		awk -F '\t' '/^[<>] / { print substr($1, 3) }' | LC_ALL=C sort -u | awk 'NR <= 5' |
		paste -sd ' ' -)"
	if [[ -n "$changed" ]]; then
		superseded "${BRANCH} moved to ${head}, which changed ${changed}"
	fi
	log_info "${BRANCH} moved to ${head}, but no site file differs from the candidate"
fi

log_success "${CANDIDATE_SHA} passed ${QUALITY_WORKFLOW} and is current for ${BRANCH}; publishing"
printf 'publish=true\n' >>"$GITHUB_OUTPUT"
