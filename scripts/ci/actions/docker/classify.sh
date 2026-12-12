#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Classify platforms and determine build strategy (build-docker STEP: classify)
#
# Required environment variables:
#   PLATFORMS  - Comma-separated list of target platforms
#   PUSH       - Whether images will be pushed ("true"/"false")
#
# Optional environment variables:
#   VALIDATE_ON_PR    - Enable split builds without push for PR validation
#   RUNNER_MAP        - JSON object mapping platform → runner label (default: "{}")
#                       Unmapped platforms use the shared standard runner;
#                       non-amd64 platforms require QEMU on that runner.
#                       Example: {"linux/arm64":"ubuntu-24.04-arm"}
#   SMOKE_TEST        - Smoke-test shorthand command (validated only; not used here).
#   SMOKE_TEST_SCRIPT - Smoke-test script path (validated only; not used here).
#                       SMOKE_TEST and SMOKE_TEST_SCRIPT are mutually exclusive.
#   HEALTH_CHECK_CMD  - Optional detached-container health check command.
#   HEALTH_CHECK_PORT - Optional container port to expose and wait for.
#   HEALTH_CHECK_TIMEOUT - Optional wait timeout (default: 30s).
#
# Outputs:
#   use-split - "true" when split per-platform build should be used
#   matrix    - JSON array of {platform, runner, slug, qemu} entries

set -euo pipefail

# shellcheck source=../../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../lib/annotation.sh"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../../lib/actions.sh
source "$SCRIPT_DIR/../../lib/actions.sh"
# shellcheck source=../../lib/docker.sh
source "$SCRIPT_DIR/../../lib/docker.sh"
# shellcheck source=../../lib/standard-runner.sh
source "$SCRIPT_DIR/../../lib/standard-runner.sh"
# shellcheck source=health-lib.sh
source "$SCRIPT_DIR/health-lib.sh"

: "${PLATFORMS:?PLATFORMS is required}"
: "${PUSH:?PUSH is required}"
: "${VALIDATE_ON_PR:=false}"
: "${PROVENANCE:=true}"
: "${SBOM:=true}"

# Release-security policy, section 1: a pushed image MUST carry BuildKit
# provenance and an SBOM, and the GitHub attestation the reusables gate on
# `provenance`. An opt-out is honoured only for a build that does not push;
# on a push it is overridden here, once, with a visible warning, so the
# downstream jobs read one effective value.
effective_provenance="$PROVENANCE"
effective_sbom="$SBOM"
if [[ "$PUSH" == "true" ]]; then
	if [[ "$PROVENANCE" != "true" ]]; then
		github_annotation "::warning title=provenance enforced on push::provenance=${PROVENANCE} ignored: a pushed image must carry build provenance (lgtm-ci release-security policy, section 1); attesting anyway"
		log_warn "provenance=${PROVENANCE} overridden to true for a pushed image (release-security policy)"
		effective_provenance="true"
	fi
	if [[ "$SBOM" != "true" ]]; then
		github_annotation "::warning title=sbom enforced on push::sbom=${SBOM} ignored: a pushed image must carry an SBOM (lgtm-ci release-security policy, section 1); generating anyway"
		log_warn "sbom=${SBOM} overridden to true for a pushed image (release-security policy)"
		effective_sbom="true"
	fi
fi
set_github_output "effective-provenance" "$effective_provenance"
set_github_output "effective-sbom" "$effective_sbom"
if [[ -z "${RUNNER_MAP:-}" ]]; then
	RUNNER_MAP='{}'
fi
: "${SMOKE_TEST:=}"
: "${SMOKE_TEST_SCRIPT:=}"
: "${HEALTH_CHECK_CMD:=}"
: "${HEALTH_CHECK_PORT:=}"
: "${HEALTH_CHECK_TIMEOUT:=30s}"

# Mutex: smoke-test and smoke-test-script cannot both be set
if [[ -n "$SMOKE_TEST" && -n "$SMOKE_TEST_SCRIPT" ]]; then
	die "smoke-test and smoke-test-script are mutually exclusive (set at most one)"
fi

if [[ -n "$HEALTH_CHECK_PORT" && (
	! "$HEALTH_CHECK_PORT" =~ ^[0-9]+$ ||
	"$HEALTH_CHECK_PORT" -eq 0 ||
	"$HEALTH_CHECK_PORT" -gt 65535) ]] \
	; then
	die "health-check-port must be a positive integer (1-65535): ${HEALTH_CHECK_PORT}"
fi
if [[ -n "$HEALTH_CHECK_CMD" ]]; then
	if [[ -z "$HEALTH_CHECK_PORT" ]]; then
		die "health-check-port is required when health-check-cmd is set (command runs on the runner against 127.0.0.1:PORT)"
	fi
	parse_duration_seconds "$HEALTH_CHECK_TIMEOUT" >/dev/null
fi

# Validate RUNNER_MAP is parseable JSON
if ! echo "$RUNNER_MAP" | jq empty 2>/dev/null; then
	die "RUNNER_MAP is not valid JSON: ${RUNNER_MAP}"
fi

# Parse comma-separated platforms into array, trimming whitespace
platforms=()
while IFS= read -r p; do
	p=$(echo "$p" | xargs)
	[[ -n "$p" ]] && platforms+=("$p")
done < <(echo "$PLATFORMS" | tr ',' '\n')

# Deduplicate platform entries (preserve order, drop repeats)
declare -A _seen_platforms=()
deduped_platforms=()
for p in "${platforms[@]}"; do
	if [[ -z "${_seen_platforms[$p]+x}" ]]; then
		_seen_platforms[$p]=1
		deduped_platforms+=("$p")
	fi
done
platforms=("${deduped_platforms[@]}")
unset _seen_platforms deduped_platforms

# Fail fast on empty/whitespace-only PLATFORMS input
if [[ "${#platforms[@]}" -eq 0 ]]; then
	die "PLATFORMS is empty or contains only whitespace"
fi

# push=false and validate-on-pr=false → use the QEMU build job
if [[ "$PUSH" != "true" && "$VALIDATE_ON_PR" != "true" ]]; then
	set_github_output "use-split" "false"
	set_github_output "matrix" "[]"
	log_info "Split disabled: push=${PUSH}, validate-on-pr=${VALIDATE_ON_PR}"
	exit 0
fi

# Single platform: use split only if a native runner is mapped for it
if [[ "${#platforms[@]}" -lt 2 ]]; then
	_single="${platforms[0]}"
	_mapped=$(echo "$RUNNER_MAP" | jq -r --arg p "$_single" '.[$p] // empty')
	if [[ -z "$_mapped" ]]; then
		set_github_output "use-split" "false"
		set_github_output "matrix" "[]"
		log_info "Split disabled: single platform '${_single}' has no runner mapping"
		exit 0
	fi
	log_info "Split enabled: single platform '${_single}' mapped to runner '${_mapped}'"
	unset _single _mapped
fi

# Build matrix JSON array
matrix_json="[]"
for platform in "${platforms[@]}"; do
	# Resolve runner from map; default to the Renovate-managed fixed standard.
	runner=$(echo "$RUNNER_MAP" | jq -r --arg p "$platform" \
		--arg standard_runner "$STANDARD_RUNNER" '.[$p] // $standard_runner')

	# Generate slug: replace all / with - (e.g. linux/arm/v7 → linux-arm-v7)
	slug=$(echo "$platform" | tr '/' '-')

	# Determine runner architecture from label
	runner_arch="amd64"
	if [[ "$runner" == *"-arm"* ]]; then
		runner_arch="arm64"
	fi

	# Extract platform architecture (second path component, strip variant)
	platform_arch="${platform#*/}"       # linux/arm/v7 → arm/v7
	platform_arch="${platform_arch%%/*}" # arm/v7 → arm

	# QEMU not needed when runner and platform architectures match
	qemu=true
	if [[ "$runner_arch" == "amd64" && "$platform_arch" == "amd64" ]]; then
		qemu=false
	elif [[ "$runner_arch" == "arm64" && "$platform_arch" == "arm64" ]]; then
		qemu=false
	fi

	# Build JSON entry and append to matrix array
	entry=$(jq -n \
		--arg platform "$platform" \
		--arg runner "$runner" \
		--arg slug "$slug" \
		--argjson qemu "$qemu" \
		'{platform: $platform, runner: $runner, slug: $slug, qemu: $qemu}')
	matrix_json=$(echo "$matrix_json" | jq --argjson e "$entry" '. + [$e]')
done

set_github_output "use-split" "true"
set_github_output "matrix" "$(echo "$matrix_json" | jq -c .)"
log_info "Split enabled: ${#platforms[@]} platform(s)"
for platform in "${platforms[@]}"; do
	log_info "  ${platform}"
done
