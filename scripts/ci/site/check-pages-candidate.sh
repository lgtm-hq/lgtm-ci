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
#   2. nothing the site is built from changed after it, judged by
#      scripts/ci/actions/check-pages-commit-current.sh (MODE=decide) from
#      both commits' full Git trees for SITE_PATHS below. A later push that
#      does not touch the site must not leave the checked docs unpublished,
#      because it starts no Site quality run of its own.
#
# A missing quality run fails the job (red). A superseded commit is not an
# error: publish=false with a warning, and the deploy job is skipped; the
# newer site change has its own Site quality run and deploy.
#
# This decision is only admission. The deploy job is admitted only in the
# same run attempt (output `attempt`), and reusable-deploy-pages.yml checks
# the commit again with the same paths (output `paths`) inside its
# serialised publish job, on every attempt, right before publishing.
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
#   GITHUB_RUN_ATTEMPT  set by the runner; written as output attempt
#   GITHUB_OUTPUT     step output file; receives publish, attempt and paths
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"
# shellcheck source=../lib/github/output.sh
source "$SCRIPT_DIR/../lib/github/output.sh"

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
"$SCRIPT_DIR/../lib/github/run-gh" api "repos/${REPOSITORY}/actions/workflows/${QUALITY_WORKFLOW}/runs?head_sha=${CANDIDATE_SHA}&branch=${BRANCH}&status=success&per_page=100" >"$runs_json"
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

# What the deploy job needs from this gate, besides publish: the attempt the
# decision belongs to (the deploy is admitted only in that same attempt, so
# "Re-run failed jobs" cannot reuse it) and the watched paths, which the
# reusable rechecks inside its serialised publish job.
set_github_output attempt "${GITHUB_RUN_ATTEMPT:?GITHUB_RUN_ATTEMPT is required}"
set_github_output_multiline paths "$(printf '%s\n' "${SITE_PATHS[@]}")"

log_info "${CANDIDATE_SHA} passed ${QUALITY_WORKFLOW}; checking it is current for ${BRANCH}"
# Every input is passed explicitly: BRANCH and QUALITY_WORKFLOW may be this
# script's defaults, which are shell variables, not exported ones.
CANDIDATE_SHA="$CANDIDATE_SHA" REPOSITORY="$REPOSITORY" BRANCH="$BRANCH" \
	MODE=decide CURRENT_PATHS="$(printf '%s\n' "${SITE_PATHS[@]}")" \
	exec bash "$SCRIPT_DIR/../actions/check-pages-commit-current.sh"
