#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Persist a build-push-action digest to a file (build-docker STEP: record-digest)
#
# Required environment variables:
#   REGISTRY    - Container registry URL
#   IMAGE_NAME  - Effective registry-relative image name
#   DIGEST      - Image digest emitted by build-push-action (sha256:...)
#   DIGEST_FILE - Path for the immutable registry/image@digest reference
#
# Outputs:
#   image-id    - SHA-256 of registry/image for the per-platform artifact

set -euo pipefail

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=../../lib/docker.sh
source "$SCRIPT_DIR/../../lib/docker.sh"

: "${DIGEST:?DIGEST is required}"
: "${DIGEST_FILE:?DIGEST_FILE is required}"
: "${REGISTRY:?REGISTRY is required}"
: "${IMAGE_NAME:?IMAGE_NAME is required}"

if ! [[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]]; then
	die "DIGEST is not a valid sha256 digest"
fi

image="${REGISTRY}/${IMAGE_NAME}"
if [[ "$image" =~ [@[:space:][:cntrl:]] ]]; then
	die "Invalid staging image identity"
fi

# Hash only the image so every platform and rerun uses the same namespace.
if command -v sha256sum >/dev/null 2>&1; then
	checksum=$(printf '%s' "$image" | sha256sum)
else
	checksum=$(printf '%s' "$image" | shasum -a 256)
fi
image_id=${checksum%% *}
[[ "$image_id" =~ ^[0-9a-f]{64}$ ]] || die "Invalid staging image ID"
set_github_output image-id "$image_id"

mkdir -p "$(dirname "$DIGEST_FILE")"
printf '%s@%s\n' "$image" "$DIGEST" >"$DIGEST_FILE"
log_info "Recorded digest to ${DIGEST_FILE}"
