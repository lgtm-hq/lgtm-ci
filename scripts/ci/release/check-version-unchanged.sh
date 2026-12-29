#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Compare current and previous versions for auto-tag skip logic
#
# An existing target tag is skipped only when it is this release, by the rule
# create-tag.sh uses (#2064): it points at HEAD, or at an ancestor of HEAD and
# both commits resolve to CURRENT_VERSION. Any other tag, and a tag that
# cannot be judged (shallow clone), fails.
#
# Required environment variables:
#   CURRENT_VERSION - Version to tag
#
# Optional environment variables:
#   PREVIOUS_VERSION - Version from latest tag (empty when no prior tag)
#   TAG_PREFIX       - Tag prefix for direct existence check (default: v)
#   VERSION_SOURCE   - How CURRENT_VERSION was resolved: commit (default) or cargo
#   VERSION_FILE     - Cargo manifest path when VERSION_SOURCE is cargo
#
# Outputs (none on failure):
#   unchanged  - true when the versions match
#   should-tag - false when tagging should be skipped
#   tag-exists - true when the target tag is already present

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/annotation.sh
source "$LIB_DIR/annotation.sh"
# shellcheck source=../lib/release/existing_tag.sh
source "$LIB_DIR/release/existing_tag.sh"

: "${CURRENT_VERSION:?CURRENT_VERSION is required}"
: "${PREVIOUS_VERSION:=}"
: "${TAG_PREFIX:=v}"
: "${VERSION_SOURCE:=commit}"
: "${VERSION_FILE:=Cargo.toml}"

# Usage: emit <unchanged> <should-tag> <tag-exists>
emit() {
	set_github_output "unchanged" "$1"
	set_github_output "should-tag" "$2"
	set_github_output "tag-exists" "$3"
	# Also echo to stdout for BATS test assertions
	echo "unchanged=$1"
	echo "should-tag=$2"
	echo "tag-exists=$3"
}

# Usage: refuse <reason>
refuse() {
	github_annotation --title "existing tag refused" error "$1 Nothing was tagged or published." \
		"Check where $target_tag points: correct a wrong tag, or raise the version when that release is real, then re-run this job"
	exit 1
}

target_tag="${TAG_PREFIX}${CURRENT_VERSION}"
unchanged="false"
[[ "$CURRENT_VERSION" == "$PREVIOUS_VERSION" ]] && unchanged="true"

classify_existing_tag "$target_tag" "$CURRENT_VERSION" ||
	refuse "Tag $target_tag exists and is not proven to be this release (the log above says why)."

if [[ "$EXISTING_TAG_STATE" != "absent" ]]; then
	log_info "Tag $target_tag already exists at $EXISTING_TAG_COMMIT for this release; skipping"
	emit "$unchanged" "false" "true"
elif [[ "$unchanged" == "true" ]]; then
	# The latest tag was read as this version a moment ago: neither a skip
	# nor a second tag is proven right.
	refuse "The latest tag has version $CURRENT_VERSION, but $target_tag cannot be read."
else
	log_info "Version changed: ${PREVIOUS_VERSION:-no previous tag} -> $CURRENT_VERSION"
	emit "false" "true" "false"
fi
