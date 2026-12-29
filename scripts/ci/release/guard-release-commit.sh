#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Guard against infinite release loops
#
# Checks if the last commit on HEAD matches a skip pattern. Used by release
# workflows to prevent release/version commits from re-triggering Stage 1.
#
# Optional environment variables:
#   SKIP_PATTERNS     - Comma-separated subject patterns (default: release)
#   RELEASE_TIP_CHECK - true classifies a matching "chore(release): version"
#                       commit against the tags (#910); see below
#   TAG_PREFIX        - Tag prefix for that classification (default: v)
#
# Outputs:
#   is-release-commit - true if last commit should skip release-version work
#   release-reason    - with RELEASE_TIP_CHECK: already-tagged,
#                       release-pending, late-duplicate or skip-pattern

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

# Source libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

# shellcheck source=../lib/log.sh
source "$LIB_DIR/log.sh"
# shellcheck source=../lib/github.sh
source "$LIB_DIR/github.sh"

: "${SKIP_PATTERNS:=^chore\\(release\\):}"

LAST_COMMIT_MSG=$(git log -1 --format='%s' HEAD)
log_info "Last commit: $LAST_COMMIT_MSG"

IS_RELEASE_COMMIT="false"
IFS=',' read -ra PATTERNS <<<"$SKIP_PATTERNS"
for pattern in "${PATTERNS[@]}"; do
	pattern="$(echo "$pattern" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
	if [[ -z "$pattern" ]]; then
		continue
	fi
	if grep -qE "$pattern" <<<"$LAST_COMMIT_MSG"; then
		IS_RELEASE_COMMIT="true"
		log_info "Commit matches skip pattern '$pattern' — version PR workflow will be skipped"
		break
	fi
done

if [[ "$IS_RELEASE_COMMIT" == "false" ]]; then
	log_info "No skip pattern matched — version PR workflow will proceed"
fi

# Release-commit classification (#910), on when RELEASE_TIP_CHECK=true.
# A skip is kept only on a positive finding: the tag is on this commit, or
# this is the one release commit for its version and the tag will land here.
# A late duplicate (the tag is on an earlier commit) does not skip: the
# changes after the tag need the next version. An ambiguous or divergent
# state fails red (exit 1) with the reason.
RELEASE_REASON=""
if [[ "$IS_RELEASE_COMMIT" == "true" && "${RELEASE_TIP_CHECK:-false}" == "true" ]]; then
	# shellcheck source=../lib/release_state.sh
	source "$LIB_DIR/release_state.sh"
	CLASS="$(rs_classify_release_tip HEAD "${TAG_PREFIX-v}")" || exit 1
	case "$CLASS" in
	"tagged "*)
		RELEASE_REASON="already-tagged"
		github_annotation "::notice title=already released::${TAG_PREFIX-v}${CLASS#* } is tagged on this commit; nothing to do"
		;;
	"pending "*)
		RELEASE_REASON="release-pending"
		github_annotation "::notice title=release pending::this commit is the only release commit for ${CLASS#* }; its tag will include every change before it. If ${TAG_PREFIX-v}${CLASS#* } does not follow, see ${RS_UNTAGGED_DOC}"
		;;
	"late-duplicate "*)
		RELEASE_REASON="late-duplicate"
		IS_RELEASE_COMMIT="false"
		github_annotation "::notice title=late duplicate release commit::${TAG_PREFIX-v}${CLASS#* } is already tagged on an earlier commit; computing the next version from this commit"
		;;
	*) RELEASE_REASON="skip-pattern" ;;
	esac
	set_github_output "release-reason" "$RELEASE_REASON"
	echo "release-reason=$RELEASE_REASON"
fi

set_github_output "is-release-commit" "$IS_RELEASE_COMMIT"
echo "is-release-commit=$IS_RELEASE_COMMIT"

# Exit 0 — use the output variable for conditional logic in the workflow.
# Only the RELEASE_TIP_CHECK classification above can fail the step.
exit 0
