#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Read an exact Bun version from a caller's Bun version file (#1753, #1779)
#
# Runs after the caller's checkout and before oven-sh/setup-bun installs Bun:
# in the version-update-hook job of reusable-release-version-pr.yml for
# hook-bun-version-file, and (through scripts/ci/actions/resolve-bun-version.sh)
# in the prepare job of the Node test facades for bun-version-file. The path
# must name a regular file inside the checkout: relative, without a control
# character or an empty, `.` or `..` segment, and neither the file nor any
# directory on the way to it may be a symlink, so setup-bun cannot be pointed
# at a file outside the checkout. Then the file must yield an exact Bun
# version X.Y.Z, read as setup-bun reads it
# (scripts/ci/lib/node/read_bun_version.py). That version is written as the
# step output `version`, which the workflow passes to setup-bun as
# bun-version: setup-bun never reads the file, so it cannot fall back to a
# range, an alias, another file or the latest release (#1753, fix round 1).
#
# Environment variables:
#   VERSION_FILE  - The input's value, relative to the working directory (the
#                   caller's checkout)
#   INPUT_NAME    - The input's name, used in the error title
#                   (hook-bun-version-file or bun-version-file)
#   GITHUB_OUTPUT - Step output file; receives version=X.Y.Z
#
# Exit: 0 when the file is acceptable; 1 otherwise.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${INPUT_NAME:?INPUT_NAME is required}"
: "${VERSION_FILE:?VERSION_FILE is required}"

refuse() {
	printf '::error title=%s refused::%s\n' "$INPUT_NAME" "$1" >&2
	exit 1
}

# A control character (a newline above all) could start a workflow command in
# the messages below. Byte semantics for the class, in this function only.
has_control_character() {
	local LC_ALL=C
	[[ "$1" == *[[:cntrl:]]* ]]
}

if has_control_character "$VERSION_FILE"; then
	refuse "the path holds a control character"
fi

case "/${VERSION_FILE}/" in
//*) refuse "'${VERSION_FILE}' is an absolute path" ;;
*/./* | */../* | *//*) refuse "'${VERSION_FILE}' has an empty, . or .. segment" ;;
esac

# Every prefix of the path, the file itself last, must not be a symlink.
prefix=""
IFS='/' read -r -a parts <<<"$VERSION_FILE"
for part in "${parts[@]}"; do
	prefix="${prefix:+${prefix}/}${part}"
	if [[ -L "$prefix" ]]; then
		refuse "'${VERSION_FILE}' reaches ${prefix}, a symlink"
	fi
done

if [[ ! -f "$VERSION_FILE" ]]; then
	refuse "'${VERSION_FILE}' is not a regular file in the checkout"
fi

echo "${VERSION_FILE} is a regular file in the checkout"

: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
if ! reading="$(python3 -I "$SCRIPT_DIR/../lib/node/read_bun_version.py" "$VERSION_FILE" 2>&1)"; then
	refuse "'${VERSION_FILE}' ${reading}"
fi
echo "${VERSION_FILE} names Bun ${reading}"
printf 'version=%s\n' "$reading" >>"$GITHUB_OUTPUT"
