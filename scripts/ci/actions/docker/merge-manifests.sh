#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Assemble a multi-arch manifest list from per-platform staging images
#          (build-docker STEP: merge-manifests)
#
# Nothing is written twice (#2192). At times the registry does what it was asked and
# answers with an error all the same. Writing again could then move a tag back that a
# newer release has taken meanwhile. So after such an answer this step only looks: when
# the build's own tag shows the joined image, the write has worked. Else the step fails.
#
# Required environment variables:
#   MATRIX     - JSON matrix from classify step (array of {platform, runner, slug, qemu})
#   REGISTRY   - Container registry URL
#   IMAGE_NAME - Registry-relative image name
#   IMAGE_ID   - Output image-id of record-digest
#   DIGEST_DIR - Folder with the staging-digest artifacts of record-digest, as
#                actions/download-artifact leaves them for a pattern: each in a
#                folder with its name, but one alone directly in this folder
#   TARGET_TAGS - Newline-separated list of final tags to create
# Optional environment variables:
#   VERSION_TAG - Version of a release, as it stands in its own tag
#
# Outputs:
#   digest - Digest of the joined image, for attestation and signature

set -euo pipefail

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=digest-lib.sh
source "$SCRIPT_DIR/digest-lib.sh"
# shellcheck source=push-lib.sh
source "$SCRIPT_DIR/push-lib.sh"

: "${MATRIX:?MATRIX is required}"
: "${REGISTRY:?REGISTRY is required}"
: "${IMAGE_NAME:?IMAGE_NAME is required}"
: "${IMAGE_ID:?IMAGE_ID is required}"
: "${DIGEST_DIR:?DIGEST_DIR is required}"
: "${TARGET_TAGS:?TARGET_TAGS is required}"

image="${REGISTRY}/${IMAGE_NAME}"
target_tags=$(push_tags "$TARGET_TAGS")
[[ -n "$target_tags" ]] || die "No valid tags found in TARGET_TAGS — cannot create manifest"
own=$(own_tag "$target_tags")
tags=()
while IFS= read -r tag; do tags+=(--tag "$tag"); done <<<"$target_tags"

# Exactly the images that were built and checked, by their digests.
slugs=$(jq -er '.[].slug // empty' <<<"$MATRIX") || die "MATRIX names no platform to join"
sources=()
for slug in $slugs; do
	record="$DIGEST_DIR/staging-digest-$IMAGE_ID-$slug/digest.txt"
	[[ "$slugs" != "$slug" || ! -f "$DIGEST_DIR/digest.txt" ]] || record="$DIGEST_DIR/digest.txt"
	source=$(read_staging_image "$record" "$image")
	sources+=("$source")
done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The joined image as Docker means to publish it, to know it after an unclear answer.
# This only reads. Docker prints the image and one line feed of its own.
plan_image() { docker buildx imagetools create --dry-run "${sources[@]}" >"$work/plan"; }
registry_step "Could not read the images to join" plan_image
head -c "$(($(wc -c <"$work/plan") - 1))" "$work/plan" >"$work/index"
joined="sha256:$(file_sha256 "$work/index")"

written=""
join_images() {
	docker buildx imagetools create --progress plain --metadata-file "$work/receipt" \
		"${tags[@]}" "${sources[@]}" 2>"$work/said" && written=yes && return
	cat "$work/said" >&2
	# Docker reads all images before it starts to write, and before its first line of
	# progress. So an error alone, about a read, comes from before any write, and joining
	# again is no second write. An error that names a write never counts as that, whatever
	# else is printed. Names of images are left out. In doubt the step only looks.
	if awk '{ gsub(/[^ ]*\/[^ ]*/, "") }
		!/^ERROR: / || tolower($0) ~ /[^a-z](put|post|patch|push[a-z]*|publish[a-z]*)([^a-z]|$)/ { wrote = 1 }
		END { exit wrote }' "$work/said" || ! registry_may_recover "$work/said"; then return 1; fi
}
log_info "Joining ${#sources[@]} platform(s) into $own"
registry_step "Could not join the images" join_images
if [[ "$written" == yes ]]; then
	# What Docker says it has published counts, should it differ from the plan.
	joined=$(jq -r '."containerimage.descriptor".digest' "$work/receipt")
	valid_manifest_digest "$joined" || publication_error "$own" "Docker did not report a valid digest."
elif ! registry_read tag_has_digest "$own" "$joined"; then
	unconfirmed_image "$own" "$image@$joined"
fi
set_github_output digest "$joined"
log_success "Multi-arch manifest created"
