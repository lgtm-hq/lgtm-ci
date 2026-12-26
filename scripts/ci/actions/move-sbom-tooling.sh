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
#   STEP=restore  TOOLING_ASIDE; run from the copy in "stage", which it removes
#
# STEP=hide leaves copies of this file and of sbom_output.py in "stage", a new
# private directory, and later steps run them from there because the checkout is
# gone. So this file sources nothing. The directory name is random: a symbolic
# link checked in by the caller cannot point a later write at a copy (#2048).

# Prints a new directory under RUNNER_TEMP that only this user can enter.
sbom_tooling_private_dir() {
	local dir
	dir="$(mktemp -d "${RUNNER_TEMP:?RUNNER_TEMP is required}/lgtm-ci-tooling.XXXXXXXX")" &&
		chmod 0700 "$dir" && printf '%s\n' "$dir"
}

# Removes a directory sbom_tooling_private_dir made, and nothing else. Failing to
# is not an error: Windows keeps a directory that holds a running script.
sbom_tooling_remove_dir() {
	[[ -n "${RUNNER_TEMP:-}" && "$1" == "$RUNNER_TEMP"/lgtm-ci-tooling.???????? ]] || return 0
	rm -rf -- "$1" || true
}

# Sets SBOM_TOOLING_ASIDE to the moved checkout, or to "" if nothing moved.
# Each command that can fail returns 1 itself: set -e does not apply to a function
# called in a condition.
# Usage: sbom_tooling_hide <target> <target-type>
sbom_tooling_hide() {
	local target="$1" type="$2" scan_path tooling_dir aside
	local tooling="${GITHUB_WORKSPACE:-$PWD}/.lgtm-ci-tooling"
	SBOM_TOOLING_ASIDE=""

	[[ -d "$tooling" ]] || return 0
	case "$type" in
	dir | directory)
		[[ -d "$target" ]] || return 0
		;;
	file)
		[[ -e "$target" ]] || return 0
		;;
	*) return 0 ;;
	esac
	# The target itself, not only its directory: it may be a link (#2048). Not cd,
	# which reads "-" and CDPATH.
	if ! scan_path="$(realpath -- "$target")"; then
		echo "::error::Cannot resolve the SBOM target." >&2
		return 1
	fi
	tooling_dir="$(realpath -- "$tooling")" || return 1

	if [[ "$scan_path/" == "$tooling_dir/"* ]]; then
		echo "::error::The SBOM target is inside .lgtm-ci-tooling," \
			"which is lgtm-ci's own checkout. Point target at your own files." >&2
		return 1
	fi
	[[ "$type" != file && "$tooling_dir/" == "${scan_path%/}/"* ]] || return 0

	aside="$(sbom_tooling_private_dir)" || return 1
	if ! mv -- "$tooling" "$aside/"; then
		# Not rm: a move that stopped half way may have left files here.
		rmdir -- "$aside" 2>/dev/null || true
		return 1
	fi
	SBOM_TOOLING_ASIDE="$aside/.lgtm-ci-tooling"
}

# Usage: sbom_tooling_restore <aside>  (does nothing when <aside> is empty)
sbom_tooling_restore() {
	[[ -n "${1:-}" ]] || return 0
	mv -- "$1" "${GITHUB_WORKSPACE:-$PWD}/.lgtm-ci-tooling" || return 1
	rmdir -- "$(dirname "$1")" 2>/dev/null || true
}

[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0
set -euo pipefail

case "${STEP:?STEP is required}" in
hide)
	# Run from a copy outside the checkout: Windows will not rename a directory
	# that holds a running script.
	if [[ "${1:-}" != staged ]]; then
		source_dir="$(dirname "${BASH_SOURCE[0]}")"
		stage="$(sbom_tooling_private_dir)"
		cp "$source_dir/move-sbom-tooling.sh" "$source_dir/sbom_output.py" "$stage/"
		exec bash "$stage/move-sbom-tooling.sh" staged
	fi
	stage="$(dirname "${BASH_SOURCE[0]}")"
	if ! sbom_tooling_hide "${TARGET:-}" "${TARGET_TYPE:-dir}"; then
		sbom_tooling_remove_dir "$stage"
		exit 1
	fi
	{
		echo "stage=${stage}"
		echo "aside=${SBOM_TOOLING_ASIDE}"
	} >>"${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
	;;
restore)
	status=0
	sbom_tooling_restore "${TOOLING_ASIDE:-}" || status=1
	sbom_tooling_remove_dir "$(dirname "${BASH_SOURCE[0]}")"
	exit "$status"
	;;
*)
	echo "::error::Unknown STEP: ${STEP}" >&2
	exit 1
	;;
esac
