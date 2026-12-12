#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when a commit tracks anything under the reserved tooling path
# .lgtm-ci-tooling (#1830).
#
# Reusable workflows check lgtm-ci's tooling out into .lgtm-ci-tooling in the
# caller's workspace. That checkout empties the directory first (through a
# tracked symbolic link, the directory it points at), and a release commit
# leaves the path out, so files a repository tracks there are lost without a
# word. This check names every tracked entry at or under the path, files,
# symbolic links and gitlinks alike, and stops the job. It never moves,
# deletes or restores a file.
#
# The top-level name is compared without regard to ASCII case: on the
# case-insensitive file systems of macOS and Windows runners a tracked
# .LGTM-CI-Tooling is the same directory. Each match is listed by its object
# (`git ls-tree -r <tree>`), so no pathspec or core.ignoreCase decides it.
#
# It reads the commit's tree, not the work tree. Outside the top of a git
# work tree (a job that checks no repository out, or one checked out into a
# subdirectory) the reserved path is not the repository's, and it does
# nothing.
#
# Callers (owner decision on #1851: a repository that keeps its own files
# there is told once on pull requests, where it uses the shared lint
# workflow, and always at release):
#   - The inline "Refuse files under the reserved tooling path" step of the
#     quality job of reusable-quality-lint.yml, and of the prepare,
#     version-update-hook and version-pr jobs of
#     reusable-release-version-pr.yml, each right after the caller checkout
#     and before the tooling is checked out or extracted. They carry a
#     generated copy of the lines between the markers below, with COMMIT
#     unset (HEAD, the commit just checked out): no tooling is on disk yet.
#     scripts/ci/bootstrap/sync_inline_blocks.py writes the copies and fails
#     CI on drift. Keep the body self-contained (git and bash builtins, plus
#     tr), and write no file.
#   - scripts/ci/release/checkout-release-base.sh runs this file on the
#     release base before checking that base out; the base can differ from
#     the triggering commit.
#
# Environment variables:
#   COMMIT - Commit to read: HEAD or a full commit SHA (default HEAD when
#            unset; set but empty is refused)
#
# Exit status: 0, silently, when nothing is tracked there (or there is
# nothing to check); 2 when something is (the error names it); 1 when the
# commit or its tree cannot be read.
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
	exit 0
fi
if [[ ! "${commit}" =~ ^(HEAD|[0-9a-f]{40}|[0-9a-f]{64})$ ]]; then
	# The value is not a commit name, so it may hold any byte.
	commit="${commit//%/%25}"
	commit="${commit//$'\r'/%0D}"
	commit="${commit//$'\n'/%0A}"
	echo "::error title=${title}::COMMIT '${commit}' is neither HEAD nor a full commit SHA"
	exit 1
fi
if [[ "${commit}" == "HEAD" ]] && ! git rev-parse --verify --quiet HEAD >/dev/null; then
	exit 0
fi
if ! sha="$(git rev-parse --verify --quiet "${commit}^{commit}")"; then
	echo "::error title=${title}::cannot read commit ${commit}"
	exit 1
fi
# Listed once to check that it can be, then read; no temporary file.
if ! git ls-tree -z "${sha}" >/dev/null; then
	echo "::error title=${title}::cannot list commit ${sha}"
	exit 1
fi

paths=""
count=0
add_path() {
	local path="$1"
	if [[ "$2" == "commit" ]]; then
		path+=" (gitlink)"
	fi
	# A path may hold any byte; keep it on the one annotation line.
	path="${path//%/%25}"
	path="${path//$'\r'/%0D}"
	path="${path//$'\n'/%0A}"
	paths+="${paths:+, }${path}"
	count=$((count + 1))
}

while IFS= read -r -d '' entry; do
	name="${entry#*$'\t'}"
	if ((${#name} != ${#reserved})); then
		continue
	fi
	if [[ "$(printf '%s' "${name}" | LC_ALL=C tr '[:upper:]' '[:lower:]')" != "${reserved}" ]]; then
		continue
	fi
	read -r _ type object <<<"${entry%%$'\t'*}"
	if [[ "${type}" != "tree" ]]; then
		add_path "${name}" "${type}"
		continue
	fi
	if ! git ls-tree -r -z "${object}" >/dev/null; then
		echo "::error title=${title}::cannot list ${name} in commit ${sha}"
		exit 1
	fi
	while IFS= read -r -d '' inner; do
		read -r _ type _ <<<"${inner%%$'\t'*}"
		add_path "${name}/${inner#*$'\t'}" "${type}"
	done < <(git ls-tree -r -z "${object}")
done < <(git ls-tree -z "${sha}")

if ((count == 0)); then
	exit 0
fi
# The fix comes before the list: a long list may be cut off by the host.
echo "::error title=${title}::commit ${sha} tracks ${count} path(s) under ${reserved}," \
	"which is reserved for the lgtm-ci tooling checkout." \
	"The tooling checkout replaces whatever is there, so the job stops before it." \
	"Move these files out of ${reserved} (git mv; git rm --cached for a gitlink)," \
	"then add /${reserved}/ to .gitignore; ignoring alone does not untrack a file." \
	"See ${docs} Tracked: ${paths}"
exit 2
# lgtm-ci-inline:end refuse-reserved-tooling-path
