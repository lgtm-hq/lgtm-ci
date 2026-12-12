#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Check the hook-bun-version-file of the version-update-hook job (#1753)
#
# Runs in the version-update-hook job of reusable-release-version-pr.yml after
# the checkout and before oven-sh/setup-bun installs Bun. The inline input
# validator (scripts/ci/bootstrap/validate-hook-inputs.sh) already refused
# absolute paths, `.` and `..` segments and file names setup-bun does not
# read; this check needs the checkout: the path must name a regular file,
# and neither the file nor any directory on the way to it may be a symlink,
# so setup-bun cannot be pointed at a file outside the checkout. Then the
# file must yield an exact Bun version X.Y.Z, read as setup-bun reads it
# (scripts/ci/release/read_bun_version.py). That version is written as the
# step output `version`, which the workflow passes to setup-bun as
# bun-version: setup-bun never reads the file, so it cannot fall back to a
# range, an alias, another file or the latest release (#1753, fix round 1).
#
# Environment variables:
#   VERSION_FILE  - inputs.hook-bun-version-file, relative to the working
#                   directory (the caller's checkout)
#   GITHUB_OUTPUT - Step output file; receives version=X.Y.Z
#
# Exit: 0 when the file is acceptable; 1 otherwise.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${VERSION_FILE:?VERSION_FILE is required}"

refuse() {
	github_annotation "::error title=hook-bun-version-file refused::'${VERSION_FILE}' $1" >&2
	exit 1
}

case "/${VERSION_FILE}/" in
//*) refuse "is an absolute path" ;;
*/./* | */../* | *//*) refuse "has an empty, . or .. segment" ;;
esac

# Every prefix of the path, the file itself last, must not be a symlink.
prefix=""
IFS='/' read -r -a parts <<<"$VERSION_FILE"
for part in "${parts[@]}"; do
	prefix="${prefix:+${prefix}/}${part}"
	if [[ -L "$prefix" ]]; then
		refuse "reaches ${prefix}, a symlink"
	fi
done

if [[ ! -f "$VERSION_FILE" ]]; then
	refuse "is not a regular file in the checkout"
fi

echo "${VERSION_FILE} is a regular file in the checkout"

: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
if ! reading="$(python3 -I "$SCRIPT_DIR/read_bun_version.py" "$VERSION_FILE" 2>&1)"; then
	refuse "${reading}"
fi
echo "${VERSION_FILE} names Bun ${reading}"
printf 'version=%s\n' "$reading" >>"$GITHUB_OUTPUT"
