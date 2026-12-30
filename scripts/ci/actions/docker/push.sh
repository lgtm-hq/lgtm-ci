#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Push built image tags to the registry (build-docker STEP: push)
#
# Optional environment variables:
#   TAGS - Tags to push (newline- or comma-separated)
# Outputs:
#   push-digest - Manifest identity reported by Docker for all pushed tags

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=push-lib.sh
source "$SCRIPT_DIR/push-lib.sh"

# Docker prints one "<tag>: digest: sha256:... size: N" on stdout, even
# when all layers already exist. Never take a digest from progress or stderr.
push_log=$(mktemp -d)
trap 'rm -rf "$push_log"' EXIT
push_digest=""
published=()
report_previous_pushes() {
	local previous
	((${#published[@]})) || return 0 # Bash before 4.4 calls an empty array unbound
	for previous in "${published[@]}"; do
		report_publication "$previous" "$1" "$push_digest"
	done
}
tags=$(push_tags "${TAGS:-}")
while IFS= read -r tag; do
	[[ -n "$tag" ]] || continue
	log_info "Pushing: $tag"
	# Progress stays visible, but a line cannot act as a workflow command.
	# stderr is shown only through the filter below.
	if docker push "$tag" 2>"$push_log/err" | tee "$push_log/out" |
		sed -u -e 's/^[[:space:]]*::/: :/' -e 's/##\[/# #[/g'; then
		receipt=$(awk -v label="$(image_tag "$tag"):" '
			$1 == label && $2 == "digest:" && $4 == "size:" && $5 ~ /^[0-9]+$/ && NF == 5 { print $3 }
		' "$push_log/out")
		# Docker also writes notes here, for example that only one platform of
		# a multi-platform image was pushed.
		registry_log "$push_log/err" >&2
	else
		rc=$?
		registry_log "$push_log/err" >&2
		reason="Docker push failed for $tag (exit $rc). $(registry_reason "$push_log/err")"
		report_previous_pushes "$reason"
		if ((${#published[@]} == 0)); then github_annotation "::error::$reason"; fi
		exit "$rc"
	fi
	if ! valid_manifest_digest "$receipt"; then
		report_previous_pushes "No reliable digest for $tag."
		publication_error "$tag" "Docker did not report a unique valid push digest."
	fi
	if [[ -n "$push_digest" && "$push_digest" != "$receipt" ]]; then
		report_previous_pushes "Pushed tags have different digests."
		publication_error "$tag" "Pushed tags have different digests." "$receipt"
	fi
	published+=("$tag")
	push_digest="$receipt"
done <<<"$tags"

if [[ -n "$push_digest" ]]; then
	set_github_output push-digest "$push_digest"
fi
log_success "Push completed"
