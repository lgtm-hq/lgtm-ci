#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Keep the lgtm-ci tooling checkout (.lgtm-ci-tooling) out of SBOMs
#          (#1999) by moving it out of the workspace while Syft scans. Syft's
#          own exclude is not used: --exclude and SYFT_EXCLUDE replace the
#          exclude list in a caller's .syft.yaml.
#
# Source it for sbom_tooling_hide / sbom_tooling_restore, or run it with:
#   STEP=hide     TARGET, TARGET_TYPE; writes the output "aside" if it moved
#   STEP=restore  TOOLING_ASIDE
#
# STEP=hide leaves a copy at $RUNNER_TEMP/move-sbom-tooling.sh, and restore runs
# from that copy because the checkout is gone. So this file sources nothing.

# Sets SBOM_TOOLING_ASIDE to the moved checkout, or to "" if nothing moved.
# Usage: sbom_tooling_hide <target> <target-type>
sbom_tooling_hide() {
	local target="$1" type="$2" scan_dir tooling_dir aside
	local tooling="${GITHUB_WORKSPACE:-$PWD}/.lgtm-ci-tooling"
	SBOM_TOOLING_ASIDE=""

	case "$type" in
	dir | directory) scan_dir="$target" ;;
	file) scan_dir="$(dirname "$target")" ;;
	*) return 0 ;;
	esac
	[[ -d "$tooling" && -d "$scan_dir" ]] || return 0
	scan_dir="$(cd "$scan_dir" && pwd -P)"
	tooling_dir="$(cd "$tooling" && pwd -P)"

	if [[ "$scan_dir/" == "$tooling_dir/"* ]]; then
		echo "::error::The SBOM target is inside .lgtm-ci-tooling," \
			"which is lgtm-ci's own checkout. Point target at your own files." >&2
		return 1
	fi
	[[ "$type" != file && "$tooling_dir/" == "${scan_dir%/}/"* ]] || return 0

	aside="$(mktemp -d "${RUNNER_TEMP:?RUNNER_TEMP is required}/lgtm-ci-tooling.XXXXXXXX")"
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
	staged="${RUNNER_TEMP:?RUNNER_TEMP is required}/move-sbom-tooling.sh"
	if [[ ! "${BASH_SOURCE[0]}" -ef "$staged" ]]; then
		cp "${BASH_SOURCE[0]}" "$staged"
		exec bash "$staged"
	fi
	sbom_tooling_hide "${TARGET:-}" "${TARGET_TYPE:-dir}"
	echo "aside=${SBOM_TOOLING_ASIDE}" >>"${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
	;;
restore)
	sbom_tooling_restore "${TOOLING_ASIDE:-}"
	;;
*)
	echo "::error::Unknown STEP: ${STEP}" >&2
	exit 1
	;;
esac
