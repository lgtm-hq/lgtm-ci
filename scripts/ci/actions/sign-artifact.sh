#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Sign release artifacts using Sigstore/Cosign keyless signing
#
# Required environment variables:
#   STEP - Which step to run: sign, upload-release, summary
#   FILES - Glob pattern(s) for files to sign (space-separated)
#   SIGN_REPOSITORY - OWNER/REPO the release lives in (STEP=upload-release;
#                     a HOST/ part or any other shape is refused)
#
# Optional environment variables (see scripts/ci/lib/cosign.sh):
#   COSIGN_SIGN_MAX_ATTEMPTS - Max signing attempts per blob (default: 3)
#   COSIGN_SIGN_MAX_DELAY    - Cap for the exponential backoff, seconds
#                              (default: 30)

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/cosign.sh
source "$SCRIPT_DIR/../lib/cosign.sh"

case "$STEP" in
sign)
	: "${FILES:?FILES is required}"
	: "${LGTM_CI_SIGNATURES_DIR=${SIGNATURES_DIR:-${RUNNER_TEMP:-/tmp}/cosign-signatures}}"

	cosign_validate_retry_bounds

	if ! command -v cosign >/dev/null 2>&1; then
		die "cosign not found. Install via sigstore/cosign-installer action."
	fi

	mkdir -p "$LGTM_CI_SIGNATURES_DIR"

	# Expand glob patterns into file list
	file_list=()
	for pattern in $FILES; do
		# shellcheck disable=SC2206
		matched=($pattern)
		for f in "${matched[@]}"; do
			if [[ -f "$f" ]]; then
				file_list+=("$f")
			fi
		done
	done

	if [[ ${#file_list[@]} -eq 0 ]]; then
		die "No files matched pattern(s): $FILES"
	fi

	log_info "Signing ${#file_list[@]} file(s) with Cosign keyless signing"

	signatures=""
	certificate=""
	signed_count=0

	for file in "${file_list[@]}"; do
		# Normalize path: strip leading ./ and ../ segments to avoid dotfile names,
		# then replace / with __ to avoid collisions across directories
		sanitized="$(echo "$file" | sed 's|^\(\.\./\)*||; s|^\./||; s|^/||; s|/|__|g')"
		sig_file="${LGTM_CI_SIGNATURES_DIR}/${sanitized}.sig"
		cert_file="${LGTM_CI_SIGNATURES_DIR}/${sanitized}.pem"

		log_info "Signing: $file"

		# Retry per blob, not per batch: a batch-level retry would re-sign
		# blobs that already succeeded.
		cosign_sign_with_retry "cosign sign-blob" "$file" \
			cosign sign-blob --yes \
			--output-signature "$sig_file" \
			--output-certificate "$cert_file" \
			"$file"

		if [[ -f "$sig_file" ]]; then
			signed_count=$((signed_count + 1))
			if [[ -n "$signatures" ]]; then
				signatures="${signatures}"$'\n'"${sig_file}"
			else
				signatures="$sig_file"
			fi
			certificate="$cert_file"
			log_success "Signed: $(basename "$file")"
		else
			log_error "Failed to sign: $file"
		fi
	done

	if [[ $signed_count -eq 0 ]]; then
		die "No files were successfully signed"
	fi

	log_success "Successfully signed $signed_count file(s)"

	# Set outputs
	set_github_output_multiline "signatures" "$signatures"
	set_github_output "certificate" "$certificate"
	set_github_output "signatures-dir" "$LGTM_CI_SIGNATURES_DIR"
	set_github_output "signed-count" "$signed_count"
	;;

upload-release)
	: "${RELEASE_TAG:?RELEASE_TAG is required}"
	: "${LGTM_CI_SIGNATURES_DIR=${SIGNATURES_DIR:-${RUNNER_TEMP:-/tmp}/cosign-signatures}}"

	# gh reads a repository as [HOST/]OWNER/REPO and sends its token to the
	# host a host part names, so the repository input must be exactly
	# OWNER/REPO (#1624). It goes to gh as --repo, so an inherited GH_REPO
	# does not choose the repository either.
	repository="${SIGN_REPOSITORY:-}"
	if [[ ! "$repository" =~ ^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$ ]]; then
		github_annotation "::error::sign-artifact: the repository input must be OWNER/REPO with no host part, got '${repository}'" >&2
		exit 1
	fi

	if [[ ! -d "$LGTM_CI_SIGNATURES_DIR" ]]; then
		die "Signatures directory not found: $LGTM_CI_SIGNATURES_DIR"
	fi

	log_info "Uploading signatures to release: $RELEASE_TAG"

	# Collect .sig and .pem files, guarding against empty glob expansion
	upload_files=()
	for f in "${LGTM_CI_SIGNATURES_DIR}"/*.sig "${LGTM_CI_SIGNATURES_DIR}"/*.pem; do
		[[ -f "$f" ]] && upload_files+=("$f")
	done

	if [[ ${#upload_files[@]} -eq 0 ]]; then
		log_warning "No .sig or .pem files found in ${LGTM_CI_SIGNATURES_DIR}, skipping upload"
	else
		with_request_errors "$SCRIPT_DIR/../lib/github/run-gh" release upload "$RELEASE_TAG" --repo "$repository" --clobber "${upload_files[@]}"
		log_success "Signatures uploaded to release $RELEASE_TAG"
	fi
	;;

summary)
	: "${SIGNED_COUNT:=0}"
	: "${FILES:=}"
	: "${CERTIFICATE:=}"
	: "${SIGNATURES:=}"

	add_github_summary "## Artifact Signing Summary"
	add_github_summary ""

	if [[ "$SIGNED_COUNT" -gt 0 ]]; then
		add_github_summary ":white_check_mark: **$SIGNED_COUNT artifact(s) signed**"
	else
		add_github_summary ":x: **No artifacts signed**"
	fi

	add_github_summary ""
	add_github_summary "| Property | Value |"
	add_github_summary "|----------|-------|"
	add_github_summary "| **Signed Count** | $SIGNED_COUNT |"
	add_github_summary "| **File Pattern(s)** | \`$FILES\` |"

	if [[ -n "$CERTIFICATE" ]]; then
		add_github_summary "| **Certificate** | \`$(basename "$CERTIFICATE")\` |"
	fi

	if [[ -n "$SIGNATURES" ]]; then
		sig_list=""
		while IFS= read -r sig; do
			if [[ -n "$sig" ]]; then
				sig_list="${sig_list}- \`$(basename "$sig")\`"$'\n'
			fi
		done <<<"$SIGNATURES"

		add_github_summary_details "Signature Files" "$sig_list"
	fi

	add_github_summary ""
	add_github_summary "> Signed using [Sigstore Cosign](https://github.com/sigstore/cosign) keyless signing"
	add_github_summary ""
	add_github_summary "**Verify with:**"
	# shellcheck disable=SC1003
	add_github_summary '```bash'
	# shellcheck disable=SC1003
	add_github_summary 'cosign verify-blob --certificate <file>.pem --signature <file>.sig \'
	# shellcheck disable=SC1003
	add_github_summary '  --certificate-identity <workflow-url> \'
	# shellcheck disable=SC1003
	add_github_summary '  --certificate-oidc-issuer https://token.actions.githubusercontent.com \'
	add_github_summary '  <file>'
	add_github_summary '```'
	;;

*)
	die_unknown_step "$STEP"
	;;
esac
