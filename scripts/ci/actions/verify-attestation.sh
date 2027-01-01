#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Verify build attestations using gh attestation verify
#
# Required environment variables:
#   STEP - Which step to run: verify, parse, summary
#   TARGET - Target to verify (file path or image reference)
#   TARGET_TYPE - Type of target (file, image, container)
#   OWNER - Repository owner for attestation lookup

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
	: "${OWNER:=${GITHUB_REPOSITORY_OWNER:-}}"
	: "${REPO:=}"
	: "${LGTM_CI_VERIFICATION_OUTPUT=${VERIFICATION_OUTPUT:-${RUNNER_TEMP:-/tmp}/attestation-verification.json}}"

	if [[ -z "$OWNER" ]]; then
		log_error "OWNER is required (set OWNER or GITHUB_REPOSITORY_OWNER)"
		exit 1
	fi

	# Build gh attestation verify command
	GH_ARGS=(attestation verify)

	case "$TARGET_TYPE" in
	file)
		if [[ ! -f "$TARGET" ]]; then
			log_error "File not found: $TARGET"
			exit 1
		fi
		GH_ARGS+=("$TARGET")
		;;
	image | container)
		GH_ARGS+=("$TARGET")
		;;
	*)
		log_error "Unsupported target type: $TARGET_TYPE"
		exit 1
		;;
	esac

	GH_ARGS+=(--owner "$OWNER")

	if [[ -n "$REPO" ]]; then
		"$SCRIPT_DIR/../lib/github/check-input" repository REPO "$REPO"
		GH_ARGS+=(--repo "$REPO")
	fi

	GH_ARGS+=(--format json)

	log_info "Verifying attestation for: $TARGET"
	log_info "Owner: $OWNER"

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
