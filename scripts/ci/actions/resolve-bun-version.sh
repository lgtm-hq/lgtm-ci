#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Resolve the Bun version of the Node test facades (#1779)
#
# Runs in the prepare job of reusable-test-node.yml (and its generated
# variants) after the caller's checkout, before any test job installs Bun.
# The result is the step output `version`, which the test job passes to
# oven-sh/setup-bun as bun-version, so setup-bun never resolves a range, an
# alias, a file or the latest release itself:
#
#   - bun-version and bun-version-file together are refused;
#   - either of them with a package-manager other than bun is refused: Bun is
#     installed for package-manager bun only, so the input would do nothing;
#   - bun-version must be an exact X.Y.Z (a range, an alias such as latest, a
#     v prefix or a build suffix such as corepack's hash is refused);
#   - bun-version-file is read by scripts/ci/actions/check-bun-version-file.sh
#     (a regular file inside the checkout, reached without a symlink, that
#     yields an exact X.Y.Z as setup-bun reads it);
#   - with neither, the pinned default is used, as before #1779. A default
#     that is not an exact X.Y.Z fails the step (unreadable default) rather
#     than letting setup-bun resolve it.
#
# Every rule on a version is the one of scripts/ci/lib/node/read_bun_version.py.
#
# Environment variables:
#   PACKAGE_MANAGER        - inputs.package-manager
#   REQUESTED_VERSION      - inputs.bun-version (may be empty)
#   REQUESTED_VERSION_FILE - inputs.bun-version-file (may be empty), relative to
#                            the working directory (the caller's checkout root)
#   DEFAULT_BUN_VERSION    - The pinned default Bun version
#   GITHUB_OUTPUT          - Step output file; receives version=X.Y.Z
#
# Exit: 0 with the version written; 1 with a ::error naming the reason.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
READER="$SCRIPT_DIR/../lib/node/read_bun_version.py"

: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

bun="${REQUESTED_VERSION:-}"
bun_file="${REQUESTED_VERSION_FILE:-}"
package_manager="${PACKAGE_MANAGER:-}"

refuse() {
	printf '::error title=%s::%s\n' "$1" "$2" >&2
	exit 1
}

# Print the exact version VALUE names, or fail with TITLE and the reason
# (the reader escapes the value, so a newline in it cannot start a command).
exact() {
	local title="$1" name="$2" value="$3" reading
	if ! reading="$(python3 -I "$READER" --exact "$value" 2>&1)"; then
		refuse "$title" "${name} ${reading}"
	fi
	printf '%s' "$reading"
}

if [[ -n "$bun" && -n "$bun_file" ]]; then
	refuse "bun-version refused" "set bun-version or bun-version-file, not both"
fi
if [[ (-n "$bun" || -n "$bun_file") && "$package_manager" != bun ]]; then
	refuse "bun-version refused" \
		"bun-version and bun-version-file apply only with package-manager: bun"
fi

if [[ -n "$bun_file" ]]; then
	VERSION_FILE="$bun_file" INPUT_NAME=bun-version-file \
		bash "$SCRIPT_DIR/check-bun-version-file.sh"
	exit 0
fi

if [[ -n "$bun" ]]; then
	version="$(exact "bun-version refused" bun-version "$bun")"
	source="bun-version"
else
	version="$(exact "default Bun version unreadable" "the default" \
		"${DEFAULT_BUN_VERSION:-}")"
	source="the pinned default"
fi
echo "Bun ${version} (from ${source})"
printf 'version=%s\n' "$version" >>"$GITHUB_OUTPUT"
