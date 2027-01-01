#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify build attestations using gh attestation verify
#
# Required environment variables:
#   STEP - Which step to run: verify, parse, summary
#   TARGET - Target to verify (file path or image reference)
#   TARGET_TYPE - Type of target (file, image, container)
#   OWNER - Who has to have signed it (default: GITHUB_REPOSITORY_OWNER)
#   REPO - owner/name of the one repository that has to have signed it (optional)

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=../lib/annotation.sh
source "$SCRIPT_DIR/../lib/annotation.sh"

case "$STEP" in
verify)
	: "${TARGET:?TARGET is required}"
	: "${TARGET_TYPE:=file}"
	: "${OWNER:=}"
	: "${REPO:=}"
	: "${LGTM_CI_VERIFICATION_OUTPUT=${VERIFICATION_OUTPUT:-${RUNNER_TEMP:-/tmp}/attestation-verification.json}}"

	# gh takes an owner or a repository, never both. A repository names its owner.
	if [[ -n "$REPO" ]]; then
		"$SCRIPT_DIR/../lib/github/check-input" repository REPO "$REPO"
		[[ "$REPO" =~ ^[A-Za-z0-9_-]+/[A-Za-z0-9._-]+$ ]] || die "repo has to be owner/name, got: $REPO"
		(shopt -s nocasematch && [[ -z "$OWNER" || "$OWNER" == "${REPO%%/*}" ]]) ||
			die "owner is $OWNER, but repo is $REPO: leave owner out, or name the same one"
		signer=(--repo "$REPO")
	else
		: "${OWNER:=${GITHUB_REPOSITORY_OWNER:-}}"
		[[ -n "$OWNER" ]] || die "OWNER is required (set OWNER or GITHUB_REPOSITORY_OWNER)"
		signer=(--owner "$OWNER")
	fi

	case "$TARGET_TYPE" in
	file) [[ -f "$TARGET" ]] || die "File not found: $TARGET" ;;
	image | container) ;;
	*) die "Unsupported target type: $TARGET_TYPE" ;;
	esac
	GH_ARGS=(attestation verify "$TARGET" "${signer[@]}" --format json)

	log_info "Verifying attestation for: $TARGET"
	log_info "Signed for ${signer[0]#--}: ${signer[1]}"

	# Run verification (separate stdout JSON from stderr errors)
	verify_exit_code=0
	with_request_errors "$SCRIPT_DIR/../lib/github/run-gh" "${GH_ARGS[@]}" >"$LGTM_CI_VERIFICATION_OUTPUT" || verify_exit_code=$?

	verified="false"
	signer_identity=""

	if [[ $verify_exit_code -eq 0 ]]; then
		verified="true"
		log_success "Attestation verified successfully"

		# Parse signer identity from output
		if command -v jq >/dev/null 2>&1 && [[ -f "$LGTM_CI_VERIFICATION_OUTPUT" ]]; then
			signer_identity=$(jq -r '.[0].verificationResult.signature.certificate.subjectAlternativeName // ""' "$LGTM_CI_VERIFICATION_OUTPUT" 2>/dev/null || echo "")
		fi
	else
		log_error "Attestation verification failed"
	fi

	# Set outputs
	set_github_output "verified" "$verified"
	set_github_output "signer-identity" "$signer_identity"
	set_github_output "verification-output" "$LGTM_CI_VERIFICATION_OUTPUT"

	exit $verify_exit_code
	;;

parse)
	: "${LGTM_CI_VERIFICATION_OUTPUT=${VERIFICATION_OUTPUT:-${RUNNER_TEMP:-/tmp}/attestation-verification.json}}"

	if [[ ! -f "$LGTM_CI_VERIFICATION_OUTPUT" ]]; then
		log_warn "Verification output not found: $LGTM_CI_VERIFICATION_OUTPUT"
		exit 0
	fi

	if ! command -v jq >/dev/null 2>&1; then
		log_warn "jq not available, skipping parse"
		cat "$LGTM_CI_VERIFICATION_OUTPUT"
		exit 0
	fi

	log_info "Attestation Details:"
	jq -r '
		.[0] |
		"Subject: \(.verificationResult.statement.subject[0].name // "unknown")",
		"Digest: \(.verificationResult.statement.subject[0].digest.sha256 // "unknown")",
		"Build Type: \(.verificationResult.statement.predicateType // "unknown")",
		"Signer: \(.verificationResult.signature.certificate.subjectAlternativeName // "unknown")"
	' "$LGTM_CI_VERIFICATION_OUTPUT" 2>/dev/null || cat "$LGTM_CI_VERIFICATION_OUTPUT"
	;;

summary)
	: "${VERIFIED:=false}"
	: "${SIGNER_IDENTITY:=}"
	: "${TARGET:=}"
	: "${TARGET_TYPE:=file}"

	add_github_summary "## Attestation Verification Summary"
	add_github_summary ""

	if [[ "$VERIFIED" == "true" ]]; then
		add_github_summary ":white_check_mark: **Attestation Verified**"
	else
		add_github_summary ":x: **Attestation Verification Failed**"
	fi

	add_github_summary ""
	add_github_summary "| Property | Value |"
	add_github_summary "|----------|-------|"
	add_github_summary "| **Target** | \`$TARGET\` |"
	add_github_summary "| **Type** | $TARGET_TYPE |"
	add_github_summary "| **Verified** | $VERIFIED |"

	if [[ -n "$SIGNER_IDENTITY" ]]; then
		add_github_summary "| **Signer** | \`$SIGNER_IDENTITY\` |"
	fi

	add_github_summary ""
	add_github_summary "> Verified using \`gh attestation verify\`"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac
