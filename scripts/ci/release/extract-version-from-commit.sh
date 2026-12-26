#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Extract version from a release commit message
#
# Parses the version number from a commit message matching
# 'chore(release): version X.Y.Z', or exactly 'chore(release): prepare vX.Y.Z'
# with an optional numeric ' (#PR)' suffix. Used by the auto-tag workflow
# to determine which version to tag.
#
# X.Y.Z must end the subject or be followed by whitespace: a longer version
# (1.2.3-rc.1, 1.2.3+build, 1.2.3.1, 1.2.3rc1) fails instead of being
# truncated to 1.2.3.
#
# Optional environment variables:
#   COMMIT_MESSAGE - Override commit message (default: HEAD commit subject)
#
# Outputs:
#   version - Extracted version number (e.g., 1.2.3)
#   found   - true if version was extracted successfully

set -euo pipefail

# Source libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"
# shellcheck source=../lib/release.sh
source "$LIB_DIR/release.sh"

: "${COMMIT_MESSAGE:=$(git log -1 --format='%s' HEAD)}"

log_info "Extracting version from commit: $COMMIT_MESSAGE"

VERSION_PATTERN='^chore\(release\): version ([0-9]+\.[0-9]+\.[0-9]+)([[:space:]]|$)'
PREPARE_PATTERN='^chore\(release\): prepare v([0-9]+\.[0-9]+\.[0-9]+)( \(#[0-9]+\))?$'

if [[ "$COMMIT_MESSAGE" =~ $VERSION_PATTERN ||
	"$COMMIT_MESSAGE" =~ $PREPARE_PATTERN ]]; then
	EXTRACTED_VERSION="${BASH_REMATCH[1]}"

	if ! validate_semver "$EXTRACTED_VERSION"; then
		log_error "Extracted version is not valid semver: $EXTRACTED_VERSION"
		set_github_output "version" ""
		set_github_output "found" "false"
		exit 1
	fi

	log_success "Extracted version: $EXTRACTED_VERSION"
	set_github_output "version" "$EXTRACTED_VERSION"
	set_github_output "found" "true"
	echo "version=$EXTRACTED_VERSION"
	echo "found=true"
else
	log_error "Could not extract version from commit message: $COMMIT_MESSAGE"
	set_github_output "version" ""
	set_github_output "found" "false"
	echo "version="
	echo "found=false"
	exit 1
fi
