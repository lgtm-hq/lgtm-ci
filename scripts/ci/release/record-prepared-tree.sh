#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Record the git tree of the prepared release changes (#910)
#
# Runs in a step that holds no token. The tree is the canonical tree git
# itself would commit: `git add -A` into a temporary index seeded from HEAD,
# then `write-tree`, so git's built-in conversions (`text`, `eol`, `crlf`,
# `working-tree-encoding`) are applied exactly as for a commit. No program
# can run while doing so:
#   - git runs through rs_local_git: no global or system config, hooks and
#     fsmonitor off, no token variable;
#   - the step refuses when any filter driver (clean, smudge or process, of
#     any name, including through includes) is configured in the repository
#     config, so a `filter=` attribute selects nothing that could execute.
# The real index and the work tree are left untouched, and
# `.lgtm-ci-tooling/` is left out. Revalidation compares this tree with an
# open version PR's tree as data.
#
# Outputs:
#   tree           - Tree SHA of HEAD plus the prepared changes
#   failure-reason - on failure, the machine-readable reason

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release_state.sh
source "$LIB_DIR/release_state.sh"

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

fail() {
	rs_fail "prepared tree unreadable" "$*"
	exit 1
}

rs_refuse_git_filters || exit 1

index="${work}/index"
GIT_INDEX_FILE="$index" rs_local_git read-tree HEAD ||
	fail "could not read HEAD into a temporary index"
# An exclude pathspec naming a gitignored path makes `git add` exit 1 (the
# consumer's .gitignore may list `/.lgtm-ci-tooling/`), so stage everything and
# then drop the tooling directory from the temporary index. Dropping it after
# the add also keeps the exclusion absolute against a `.gitignore` negation.
# --cached touches only the temporary index; the path is literal, so a wildcard
# in it cannot match files the caller owns. Real staging errors still fail.
GIT_INDEX_FILE="$index" rs_local_git -c advice.addEmbeddedRepo=false add -A -- . >/dev/null ||
	fail "could not stage the prepared files in the temporary index"
GIT_INDEX_FILE="$index" rs_local_git --literal-pathspecs rm -r -q -f --cached --ignore-unmatch -- \
	.lgtm-ci-tooling >/dev/null ||
	fail "could not drop the tooling directory from the temporary index"
tree="$(GIT_INDEX_FILE="$index" rs_local_git write-tree)" ||
	fail "could not write the prepared tree"
rs_valid_sha "$tree" || fail "write-tree returned '${tree}'"

log_info "Prepared tree: ${tree}"
set_github_output "tree" "$tree"
echo "tree=${tree}"
