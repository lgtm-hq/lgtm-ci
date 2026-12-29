#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Compare current and previous versions for auto-tag skip logic
#
# A target tag that exists is skipped at HEAD or on an ancestor of HEAD. It
# fails when it is proven wrong (#2064): outside this history, not a commit,
# or on a commit that releases another version. A tag commit whose version
# cannot be told is no such proof. A tag or an ancestry that cannot be read (a
# shallow clone) fails too.
#
# Required environment variables:
#   CURRENT_VERSION - Version to tag
#
# Optional environment variables:
#   PREVIOUS_VERSION - Version from latest tag (empty when no prior tag)
#   TAG_PREFIX       - Tag prefix for direct existence check (default: v)
#   VERSION_SOURCE   - How the tag commit's version is resolved: commit
#                      (default) or cargo; input when the caller gave
#                      CURRENT_VERSION, which no commit can confirm
#   VERSION_FILE     - Cargo manifest path when VERSION_SOURCE is cargo
#
# Outputs (none on failure):
#   unchanged  - true when versions match (not when the target tag already exists)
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
classify_existing_tag "$target_tag" ||
	refuse "Tag $target_tag exists and is not a release in this history, or it cannot be read (the log above says why)."

if [[ "$EXISTING_TAG_STATE" == "ancestor" ]]; then
	if ! tag_version=$(version_at_commit "$EXISTING_TAG_COMMIT" 2>/dev/null); then
		# The resolver refuses 1.2.3-rc.1, which is still not 1.2.3.
		longer='^chore\(release\): (version |prepare v)([0-9]+\.[0-9]+\.[0-9]+[^[:space:]]+)'
		subject=$(git log -1 --format='%s' "$EXISTING_TAG_COMMIT")
		if [[ "$VERSION_SOURCE" == "commit" && "$subject" =~ $longer ]]; then
			refuse "Tag $target_tag is on commit $EXISTING_TAG_COMMIT, which releases ${BASH_REMATCH[2]}."
		fi
		log_info "The version at the tag commit cannot be told"
	elif [[ "$tag_version" != "$CURRENT_VERSION" ]]; then
		refuse "Tag $target_tag is on commit $EXISTING_TAG_COMMIT, which releases $tag_version."
	fi
fi

if [[ "$EXISTING_TAG_STATE" != "absent" ]]; then
	log_info "Tag $target_tag already exists at $EXISTING_TAG_COMMIT; skipping"
	emit "false" "false" "true"
elif [[ "$CURRENT_VERSION" == "$PREVIOUS_VERSION" ]]; then
	log_info "Version unchanged: $CURRENT_VERSION"
	emit "true" "false" "false"
else
	log_info "Version changed: ${PREVIOUS_VERSION:-no previous tag} -> $CURRENT_VERSION"
	emit "false" "true" "false"
fi
