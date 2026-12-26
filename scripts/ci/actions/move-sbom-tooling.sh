#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Keep the lgtm-ci tooling checkout (.lgtm-ci-tooling) out of SBOMs
#          (#1999) by moving it out of the workspace while Syft scans. Syft's
#          own exclude is not used: --exclude and SYFT_EXCLUDE replace the
#          exclude list in a caller's .syft.yaml.
#
# Source it for sbom_tooling_hide / sbom_tooling_restore, or run it with:
#   STEP=hide     TARGET, TARGET_TYPE; writes the outputs "stage" and "aside"
#                 (aside is empty if nothing moved)
#   STEP=restore  TOOLING_ASIDE
#
# STEP=hide leaves a copy of this file in "stage", a new private directory, and
# restore runs from that copy because the checkout is gone. So this file sources
# nothing. The directory name is random: a symbolic link checked in by the
# caller cannot point a later write at the copy (#2048).

# Prints a new directory under RUNNER_TEMP that only this user can enter.
sbom_tooling_private_dir() {
	local dir
	dir="$(mktemp -d "${RUNNER_TEMP:?RUNNER_TEMP is required}/lgtm-ci-tooling.XXXXXXXX")" &&
		chmod 0700 "$dir" && printf '%s\n' "$dir"
}

# Sets SBOM_TOOLING_ASIDE to the moved checkout, or to "" if nothing moved.
# Usage: sbom_tooling_hide <target> <target-type>
sbom_tooling_hide() {
	local target="$1" type="$2" scan_path tooling_dir aside
	local tooling="${GITHUB_WORKSPACE:-$PWD}/.lgtm-ci-tooling"
	SBOM_TOOLING_ASIDE=""

	[[ -d "$tooling" ]] || return 0
	case "$type" in
	dir | directory)
		[[ -d "$target" ]] || return 0
		scan_path="$(cd "$target" && pwd -P)"
		;;
	file)
		[[ -e "$target" ]] || return 0
		# The file itself, not only its directory: it may be a link (#2048).
		if ! scan_path="$(realpath -- "$target")"; then
			echo "::error::Cannot resolve the SBOM target file." >&2
			return 1
		fi
		;;
	*) return 0 ;;
	esac
	tooling_dir="$(cd "$tooling" && pwd -P)"

	if [[ "$scan_path/" == "$tooling_dir/"* ]]; then
		echo "::error::The SBOM target is inside .lgtm-ci-tooling," \
			"which is lgtm-ci's own checkout. Point target at your own files." >&2
		return 1
	fi
	[[ "$type" != file && "$tooling_dir/" == "${scan_path%/}/"* ]] || return 0

	aside="$(sbom_tooling_private_dir)" || return 1
	mv "$tooling" "$aside/"
	SBOM_TOOLING_ASIDE="$aside/.lgtm-ci-tooling"
}

# Usage: sbom_tooling_restore <aside>  (does nothing when <aside> is empty)
sbom_tooling_restore() {
	[[ -n "${1:-}" ]] || return 0
	mv "$1" "${GITHUB_WORKSPACE:-$PWD}/.lgtm-ci-tooling"
}

[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0
set -euo pipefail

case "${STEP:?STEP is required}" in
hide)
	# Run from a copy outside the checkout: Windows will not rename a directory
	# that holds a running script.
	if [[ "${1:-}" != staged ]]; then
		stage="$(sbom_tooling_private_dir)"
		cp "${BASH_SOURCE[0]}" "$stage/move-sbom-tooling.sh"
		exec bash "$stage/move-sbom-tooling.sh" staged
	fi
	sbom_tooling_hide "${TARGET:-}" "${TARGET_TYPE:-dir}"
	{
		echo "stage=$(dirname "${BASH_SOURCE[0]}")"
		echo "aside=${SBOM_TOOLING_ASIDE}"
	} >>"${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
	;;
restore)
	sbom_tooling_restore "${TOOLING_ASIDE:-}"
	;;
*)
	echo "::error::Unknown STEP: ${STEP}" >&2
	exit 1
	;;
esac
