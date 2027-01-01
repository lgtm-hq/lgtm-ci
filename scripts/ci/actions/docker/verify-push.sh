#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify the pushed manifest before signing (build-docker STEP: verify-push)
#
# Required environment variables:
#   PUSH_DIGEST - Manifest digest from docker push or buildx --metadata-file
# Optional environment variables:
#   BUILT_TAGS - Newline-separated tags produced by the build step
#   REGISTRY, IMAGE_NAME - Fallback image when no tags were supplied
#   DIGEST_RETRY_DELAY - Seconds between attempts (default: 3)
# Outputs:
#   digest - Original push digest, only after the registry confirms it

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=push-lib.sh
source "$SCRIPT_DIR/push-lib.sh"

verify_push() {
	local tag="$1" expected="$2" attempt observed reason
	if ! valid_manifest_digest "$expected"; then
		publication_error "$tag" "Missing or invalid push digest."
	fi
	local state
	for attempt in 1 2 3; do
		state=""
		if observed=$(docker buildx imagetools inspect "$tag" --format '{{.Manifest.Digest}}' 2>"$inspect_err"); then
			if [[ "$observed" == "$expected" ]]; then
				return 0
			fi
			# A registry can answer from an old copy for a moment. Trying again is
			# safe: only the digest of the push itself is ever accepted.
			reason="Registry returned an invalid digest."
			if valid_manifest_digest "$observed"; then
				state=moved
				reason="The tag points to another image ($observed)."
			fi
		else
			reason="Registry lookup failed (exit $?). $(registry_reason "$inspect_err")"
		fi
		if [[ "$attempt" != 3 ]]; then
			sleep "${LGTM_CI_DIGEST_RETRY_DELAY=${DIGEST_RETRY_DELAY:-3}}"
		fi
	done
	registry_log "$inspect_err" >&2
	publication_error "$tag" "After 3 attempts: $reason" "$expected" "$state"
}

tags=$(push_tags "${BUILT_TAGS:-}")
if [[ -z "$tags" ]]; then
	tags=$(push_tags "${REGISTRY:-ghcr.io}/${IMAGE_NAME:-${GITHUB_REPOSITORY:-}}:latest")
fi
inspect_err=$(mktemp)
trap 'rm -f "$inspect_err"' EXIT
failed=0
while IFS= read -r tag; do
	(verify_push "$tag" "${PUSH_DIGEST:-}") || failed=1
done <<<"$tags"
((failed == 0)) || exit 1
set_github_output digest "$PUSH_DIGEST"
log_success "Extracted digest: $PUSH_DIGEST"
