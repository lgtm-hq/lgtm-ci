#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify the pushed manifest before signing (build-docker STEP: verify-push)
#
# Required environment variables:
#   PUSH_DIGEST - Manifest digest from docker push or buildx --metadata-file
# Optional environment variables:
#   BUILT_TAGS - Newline-separated tags produced by the build step
#   REGISTRY, IMAGE_NAME - Fallback image when no tags were supplied
# Outputs:
#   digest - Original push digest, only after the registry confirms it

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=push-lib.sh
source "$SCRIPT_DIR/push-lib.sh"

tags=$(push_tags "${BUILT_TAGS:-}")
if [[ -z "$tags" ]]; then
	tags=$(push_tags "${REGISTRY:-ghcr.io}/${IMAGE_NAME:-${GITHUB_REPOSITORY:-}}:latest")
fi
failed=0
while IFS= read -r tag; do
	(verify_tag "$tag" "${PUSH_DIGEST:-}") || failed=1
done <<<"$tags"
((failed == 0)) || exit 1
set_github_output digest "$PUSH_DIGEST"
log_success "Extracted digest: $PUSH_DIGEST"
