#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Record Lintro provenance before a review, check or scan can time out.

# shellcheck source=github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/github/output.sh"
# shellcheck source=bounded-run.sh
source "$(dirname "${BASH_SOURCE[0]}")/bounded-run.sh"

lintro_summary_append() {
	if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
		printf '%s\n' "$1" 2>/dev/null >>"$GITHUB_STEP_SUMMARY" ||
			echo "::warning::Could not append to the job summary"
	fi
}

lintro_valid_version() {
	local LC_ALL=C
	[[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
}

_lintro_valid_source() {
	[[ "$1" == "caller override" || "$1" == "workflow default" ]]
}

# Only an installed release or a successfully pulled image has an effective
# version. Leave both outputs unset for skipped or rejected requests.
_lintro_outputs() {
	if ! set_github_output lintro-version "$1" || ! set_github_output lintro-source "$2"; then
		echo "::warning::Could not write Lintro provenance outputs"
	fi
}

lintro_summary_pypi() {
	local version="$1" source="$2" default="$3" suffix=""
	if ! _lintro_valid_source "$source"; then
		echo "::warning::Invalid Lintro source"
		return 0
	fi
	if ! lintro_valid_version "$version"; then
		version=unknown
	fi
	if [[ "${4:-}" == rejected || "$version" == unknown ]]; then
		lintro_summary_append "Lintro requested $version · $source · rejected"
		return 0
	fi
	if [[ "$source" == "caller override" ]]; then
		if lintro_valid_version "$default"; then
			suffix=" (workflow default $default)"
			# Stable numeric keys compare decimal components, including leading zeros.
			if ! printf '%s\n' "$default" "$version" | LC_ALL=C sort -s -C -t. -k1,1n -k2,2n -k3,3n; then
				github_annotation "::notice::Lintro caller override $version is older than workflow default $default"
			fi
		else
			echo "::warning::Invalid Lintro workflow default"
		fi
	fi
	lintro_summary_append "Lintro $version · $source$suffix"
	_lintro_outputs "$version" "$source"
}

# Accept only a complete release label or the CLI's version line. The fallback
# runs the already pulled image without a network, credentials or workspace.
_lintro_image_version() {
	local version
	if version="$(bounded_run 10 2 docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.version" }}' "$1" 2>/dev/null)" &&
		lintro_valid_version "${version#v}"; then
		printf '%s' "${version#v}"
		return 0
	fi
	version="$(bounded_run 10 2 docker run --rm --pull=never --network none "$1" lintro --version 2>/dev/null)" || return 1
	case "$version" in
	"python -m lintro, version "*) version="${version#python -m lintro, version }" ;;
	"lintro, version "*) version="${version#lintro, version }" ;;
	esac
	lintro_valid_version "$version" || return 1
	printf '%s' "$version"
}

lintro_summary_image() {
	local LC_ALL=C image="$1" source="$2" version=unknown
	if ! _lintro_valid_source "$source"; then
		echo "::warning::Invalid Lintro source"
		return 0
	fi
	# Legacy tag overrides still run, but never probe or print a noncanonical
	# reference. In particular, never extract just the digest from an input.
	if [[ ! "$image" =~ ^ghcr\.io/lgtm-hq/py-lintro@sha256:[0-9a-f]{64}$ ]]; then
		echo "::warning::Cannot report an unrecognized Lintro image or digest"
		image=unknown
	elif ! version="$(_lintro_image_version "$image")"; then
		echo "::warning::Could not determine the Lintro version inside the image"
		version=unknown
	fi
	lintro_summary_append "Lintro $version · $source · $image"
	_lintro_outputs "$version" "$source"
}

# Docker diagnostics can repeat a caller-supplied reference or registry URL.
# Preserve the pull verdict without copying its output into the job log.
lintro_pull_image() {
	local status
	if docker pull -- "$1" >/dev/null 2>&1; then
		lintro_summary_image "$1" "$2"
	else
		status=$?
		log_error "Failed to pull Lintro image (exit $status)"
		lintro_summary_append "Lintro not run (image pull failed)"
		return "$status"
	fi
}
