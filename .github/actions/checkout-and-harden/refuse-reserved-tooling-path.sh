#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when a commit tracks anything under the reserved tooling path
# .lgtm-ci-tooling (#1830).
#
# Reusable workflows check lgtm-ci's tooling out into .lgtm-ci-tooling in the
# caller's workspace. That checkout empties the directory first, and a release
# commit leaves the path out, so files a repository tracks there are lost
# without a word. This check names every tracked entry at or under the path,
# files, symbolic links and gitlinks alike (`git ls-tree -r`), and stops the
# job. It never moves, deletes or restores a file.
#
# It reads the commit's tree, not the work tree, so it gives the same answer
# before and after the tooling checkout. Outside the top of a git work tree
# (a job that checks no repository out, or one checked out into a
# subdirectory) the reserved path is not the repository's, and it does
# nothing.
#
# Callers:
#   - The checkout-and-harden composite next to this file runs it for every
#     reusable that uses it, from its bootstrap checkout, with COMMIT unset
#     (HEAD, the checked-out commit).
#   - scripts/ci/release/checkout-release-base.sh runs it on the release base
#     before checking that base out; the base can differ from the triggering
#     commit.
#   - The inline "Refuse files under the reserved tooling path" steps of the
#     prepare, version-update-hook and version-pr jobs carry a generated copy
#     of the lines between the markers below: they run before the tooling is
#     on disk. scripts/ci/bootstrap/sync_inline_blocks.py writes the copies
#     and fails CI on drift. Keep the body self-contained.
#
# Environment variables:
#   COMMIT - Commit to read: HEAD or a full commit SHA (default HEAD when
#            unset; set but empty is refused)
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

# lgtm-ci-inline:begin refuse-reserved-tooling-path
set -euo pipefail

reserved=".lgtm-ci-tooling"
title="reserved tooling path"
docs="https://github.com/lgtm-hq/lgtm-ci/blob/main/docs/workflow-contract.md#reserved-tooling-path"
commit="${COMMIT-HEAD}"

if [[ "$(git rev-parse --is-inside-work-tree 2>/dev/null || true)" != "true" ]] ||
	[[ -n "$(git rev-parse --show-prefix 2>/dev/null || true)" ]]; then
	echo "not at the top of a git work tree; nothing to check under ${reserved}"
	exit 0
fi
if [[ ! "${commit}" =~ ^(HEAD|[0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
	echo "::error title=${title}::COMMIT '${commit}' is neither HEAD nor a full commit SHA"
	exit 1
fi
if [[ "${commit}" == "HEAD" ]] && ! git rev-parse --verify --quiet HEAD >/dev/null; then
	echo "HEAD has no commit yet; nothing to check under ${reserved}"
	exit 0
fi
if ! sha="$(git rev-parse --verify --quiet "${commit}^{commit}")"; then
	echo "::error title=${title}::cannot read commit ${commit}"
	exit 1
fi

listing="$(mktemp "${RUNNER_TEMP:-/tmp}/reserved-path.XXXXXX")"
trap 'rm -f -- "${listing}"' EXIT
if ! git ls-tree -r -z "${sha}" -- "${reserved}" >"${listing}"; then
	echo "::error title=${title}::cannot list ${reserved} in commit ${sha}"
	exit 1
fi

paths=""
count=0
while IFS= read -r -d '' entry; do
	path="${entry#*$'\t'}"
	read -r _ type _ <<<"${entry%%$'\t'*}"
	if [[ "${type}" == "commit" ]]; then
		path+=" (gitlink)"
	fi
	# A path may hold any byte; keep it on the one annotation line.
	path="${path//%/%25}"
	path="${path//$'\r'/%0D}"
	path="${path//$'\n'/%0A}"
	paths+="${paths:+, }${path}"
	count=$((count + 1))
done <"${listing}"

if ((count == 0)); then
	echo "commit ${sha} tracks nothing under ${reserved}"
	exit 0
fi
echo "::error title=${title}::commit ${sha} tracks ${count} path(s) under ${reserved}," \
	"which is reserved for the lgtm-ci tooling checkout: ${paths}." \
	"The tooling checkout replaces whatever is there, so the job stops before it." \
	"Move these files out of ${reserved} (git mv; git rm --cached for a gitlink)," \
	"then add /${reserved}/ to .gitignore; ignoring alone does not untrack a file." \
	"See ${docs}"
exit 1
# lgtm-ci-inline:end refuse-reserved-tooling-path
