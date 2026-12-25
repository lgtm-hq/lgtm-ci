#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Generate multi-format SBOMs for release-asset mode.
#
# Required environment variables:
#   SBOM_SYFT_BIN - Verified executable from the install step (generate only)
#
# Optional environment variables:
#   TARGET       - Scan target (default: .)
#   TARGET_TYPE  - dir | image | file (default: dir)
#   FORMATS      - Comma/space/newline-separated Syft formats
#                  (default: spdx-json,cyclonedx-json)
#   OUTPUT_DIR   - Directory for generated SBOM files (default: sbom)
#   OUTPUT_ROOT  - When set, ignore OUTPUT_DIR and generate into a new private
#                  directory under it (mktemp -d), so no file already in the
#                  checkout can join the release set (#1960)
#   STEP         - install | generate | parse-formats (default: generate)
#
# parse-formats prints one canonical format per line (for tests / callers).

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${STEP:=generate}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"
# shellcheck source=move-sbom-tooling.sh
source "$SCRIPT_DIR/move-sbom-tooling.sh"

# Parse FORMATS into canonical Syft format names (one per line).
# Usage: parse_sbom_format_list "spdx-json, cyclonedx-json"
parse_sbom_format_list() {
	local raw="${1:-}"
	local token
	local -a formats=()
	local normalized

	raw="${raw//,/ }"
	raw="${raw//$'\n'/ }"

	for token in ${raw}; do
		[[ -z "${token}" ]] && continue
		normalized="$(normalize_sbom_format "${token}")"
		if ! validate_sbom_format "${normalized}"; then
			github_annotation "::error::Unsupported SBOM format: ${token}" >&2
			return 1
		fi
		formats+=("${normalized}")
	done

	if [[ ${#formats[@]} -eq 0 ]]; then
		echo "::error::formats must list at least one SBOM format" >&2
		return 1
	fi

	printf '%s\n' "${formats[@]}"
}

# Map a format to a stable release-asset filename under OUTPUT_DIR.
sbom_release_filename() {
	local format="$1"
	local output_dir="$2"

	case "${format}" in
	spdx-json)
		echo "${output_dir}/sbom.spdx.json"
		;;
	cyclonedx-json)
		echo "${output_dir}/sbom.cyclonedx.json"
		;;
	cyclonedx-xml)
		echo "${output_dir}/sbom.cyclonedx.xml"
		;;
	spdx-tag-value)
		echo "${output_dir}/sbom.spdx"
		;;
	syft-json)
		echo "${output_dir}/sbom.syft.json"
		;;
	*)
		echo "${output_dir}/sbom$(get_sbom_extension "${format}")"
		;;
	esac
}

case "${STEP}" in
parse-formats)
	: "${FORMATS:=spdx-json,cyclonedx-json}"
	parse_sbom_format_list "${FORMATS}"
	;;

install)
	exec bash "$SCRIPT_DIR/prime-syft-tool-cache.sh" --direct
	;;

generate)
	: "${TARGET:=.}"
	: "${TARGET_TYPE:=dir}"
	: "${FORMATS:=spdx-json,cyclonedx-json}"
	: "${OUTPUT_DIR:=sbom}"

	if [[ -n "${OUTPUT_ROOT:-}" ]]; then
		OUTPUT_DIR="$(mktemp -d "${OUTPUT_ROOT}/lgtm-ci-sbom.XXXXXXXX")"
	else
		mkdir -p "${OUTPUT_DIR}"
	fi

	# Process substitution does not propagate non-zero exit under mapfile;
	# capture first so invalid FORMATS fail the step.
	_fmt_out="$(parse_sbom_format_list "${FORMATS}")" || exit 1
	mapfile -t format_list <<<"${_fmt_out}"
	if [[ ${#format_list[@]} -eq 0 ]]; then
		echo "::error::No valid SBOM formats parsed from FORMATS" >&2
		exit 1
	fi

	if ! validate_scan_target "${TARGET}" "${TARGET_TYPE}"; then
		log_error "Invalid target for type ${TARGET_TYPE}: ${TARGET}"
		exit 1
	fi

	if ! SYFT_TARGET="$(resolve_scan_target "${TARGET}" "${TARGET_TYPE}")"; then
		log_error "Unsupported target type: ${TARGET_TYPE}"
		exit 1
	fi

	# lgtm-ci's own checkout is not part of the caller's software (#1999).
	sbom_tooling_hide "${TARGET}" "${TARGET_TYPE}"
	trap 'sbom_tooling_restore "${SBOM_TOOLING_ASIDE}"' EXIT

	generated=()
	for format in "${format_list[@]}"; do
		outfile="$(sbom_release_filename "${format}" "${OUTPUT_DIR}")"
		log_info "Generating ${format} -> ${outfile}"
		if [[ -e "${outfile}" || -L "${outfile}" ]]; then
			log_error "Refusing to reuse an existing file: ${outfile}"
			exit 1
		fi
		"${SBOM_SYFT_BIN:?Missing verified Syft path}" "${SYFT_TARGET}" -o "${format}=${outfile}"
		if [[ ! -f "${outfile}" || -L "${outfile}" ]]; then
			log_error "Failed to generate SBOM as a regular file: ${outfile}"
			exit 1
		fi
		generated+=("${outfile}")
	done

	log_success "Generated ${#generated[@]} SBOM file(s) in ${OUTPUT_DIR}"
	set_github_output "sbom-dir" "${OUTPUT_DIR}"
	set_github_output "sbom-count" "${#generated[@]}"
	set_github_output_multiline "sbom-files" "$(printf '%s\n' "${generated[@]}")"
	;;

*)
	die_unknown_step "${STEP}"
	;;
esac
