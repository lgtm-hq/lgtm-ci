#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify a just-published multi-arch image is complete in the registry
#          (build-docker STEP: verify-published)
#
# Holds the version's tag to the digest that merge-manifests published, pulls that index
# back FROM THE REGISTRY, by its digest, and asserts that every
# expected per-platform child manifest resolves. This is the non-skippable gate
# that prevents a dangling index (child manifests 404) from publishing as green.
#
# Required environment variables:
#   REGISTRY    - Container registry URL (e.g. ghcr.io)
#   IMAGE_NAME  - Registry-relative image name (e.g. org/repo)
#   MATRIX      - JSON matrix from classify (array of {platform, slug, ...})
#   TARGET_TAGS - Newline-separated final image refs (docker metadata output)
#   DIGEST      - Digest of the joined image, from merge-manifests
# Optional environment variables:
#   VERSION_TAG - Version of a release, as it stands in its own tag

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=../../lib/docker.sh
source "$SCRIPT_DIR/../../lib/docker.sh"
# shellcheck source=push-lib.sh
source "$SCRIPT_DIR/push-lib.sh"

: "${REGISTRY:?REGISTRY is required}"
: "${IMAGE_NAME:?IMAGE_NAME is required}"
: "${MATRIX:?MATRIX is required}"
: "${TARGET_TAGS:?TARGET_TAGS is required}"

# A tag is never the source of a digest. The version's own tag has to show the published
# image. Any other one may show a newer build already, which is worth a note and no more:
# the proof, the attestation and the signature are for the digest.
tags=$(push_tags "$TARGET_TAGS")
[[ -n "$tags" ]] || die "No target tag found in TARGET_TAGS — cannot verify published image"
valid_manifest_digest "${DIGEST:-}" || die "DIGEST has to be the digest of the joined image"
while IFS= read -r tag; do
	if [[ -n "${VERSION_TAG:-}" && "$tag" == "$(own_tag "$tags")" ]]; then
		(verify_tag "$tag" "$DIGEST") || exit 1
	elif ! registry_read tag_has_digest "$tag" "$DIGEST"; then
		note_moved_tag "$tag" "$DIGEST"
	fi
done <<<"$tags"
ref="${REGISTRY}/${IMAGE_NAME}@${DIGEST}"
log_info "Verifying published manifest: ${ref}"

# Parse the expected platforms up front and fail CLOSED on a malformed MATRIX:
# a bad matrix must never let the loop run zero times and pass vacuously (this
# is a release gate).
if ! echo "$MATRIX" | jq -e 'type == "array" and length > 0' >/dev/null 2>&1; then
	die "MATRIX must be a non-empty JSON array of platform objects: ${MATRIX}"
fi
mapfile -t expected_platforms < <(echo "$MATRIX" | jq -r '.[].platform // empty')
if [[ "${#expected_platforms[@]}" -eq 0 ]]; then
	die "MATRIX entries expose no .platform values: ${MATRIX}"
fi

# Pull the index manifest back from the registry (authoritative, not a local image).
# It can lag its push briefly, and registry_read asks again for that. A genuine
# dangling child never resolves, so asking again cannot hide one.
index_json=""
read_index() { index_json=$(docker buildx imagetools inspect --raw "$ref"); }
if ! registry_read read_index || [[ -z "$index_json" ]]; then
	die "Published manifest not resolvable in registry: ${ref}: $REGISTRY_SAID"
fi

# A complete multi-arch publish is an image index / manifest list with children.
child_count=$(echo "$index_json" | jq '(.manifests // []) | length')
[[ "$child_count" -gt 0 ]] || die "Published ref ${ref} is not a multi-arch index (no child manifests)"

# Assert every expected platform has a child manifest whose digest resolves in
# the registry. Iterating expected platforms (not the index's own list) catches
# both missing children and children that 404 when pulled by digest.
missing=0
for platform in "${expected_platforms[@]}"; do
	# platform is os/arch or os/arch/variant (e.g. linux/amd64, linux/arm/v7).
	# OCI stores the variant separately (architecture: "arm", variant: "v7").
	IFS=/ read -r os arch variant <<<"$platform"

	digest=$(echo "$index_json" | jq -r \
		--arg os "$os" --arg arch "$arch" --arg variant "$variant" \
		'(.manifests // [])[]
		 | select(.platform.os == $os
		          and .platform.architecture == $arch
		          and ((.platform.variant // "") == $variant))
		 | .digest' | head -1)

	if [[ -z "$digest" || "$digest" == "null" ]]; then
		log_error "Index ${ref} has no child manifest for platform ${platform}"
		missing=$((missing + 1))
		continue
	fi

	# Registry pull-back by digest: a dangling child never resolves (even after
	# retries); a lagging-but-present child resolves once propagation catches up.
	if registry_read docker buildx imagetools inspect "${REGISTRY}/${IMAGE_NAME}@${digest}" >/dev/null; then
		log_success "Child manifest resolves: ${platform} -> ${digest}"
	else
		log_error "Child manifest for ${platform} does not resolve in registry: ${digest}. $REGISTRY_SAID"
		missing=$((missing + 1))
	fi
done

[[ "$missing" -eq 0 ]] ||
	die "Published image ${ref} is incomplete: ${missing} platform child manifest(s) missing or unresolvable"

log_success "Published image verified: all platform children resolve in the registry"
