#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Resolve and download GitHub Actions workflow artifacts into a site tree
#
# Manifest JSON schema:
#   {
#     "strict": false,
#     "bundles": [
#       {
#         "id": "vitest-coverage",
#         "workflow": "quality-ci-main",
#         "artifact": "coverage-html",
#         "dest": "coverage",
#         "require_success": true
#       }
#     ]
#   }
#
# The workflow field matches the workflow run display name or workflow file stem
# (e.g. quality-ci-main matches path .../quality-ci-main.yml). Without it the
# artifact is one of this run (#2203); the caller's needs: makes sure it is there.

[[ -n "${_LGTM_CI_BUNDLE_WORKFLOW_ARTIFACTS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_BUNDLE_WORKFLOW_ARTIFACTS_LOADED=1
# shellcheck source=../annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../annotation.sh"
RUN_GH="$(cd "$(dirname "${BASH_SOURCE[0]}")/../github" && pwd)/run-gh"
BUNDLE_PLACES="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../actions" && pwd)/bundle_places.py"

# Load manifest JSON from inline JSON or a .json/.yaml/.yml file path.
# Sets BUNDLE_MANIFEST_JSON.
# Usage: bundle_load_manifest "$ARTIFACT_BUNDLE_MANIFEST"
bundle_load_manifest() {
	local manifest_input="${1:?manifest input is required}"
	BUNDLE_MANIFEST_JSON="" # never a variable of the calling job (#2207)

	if [[ -f "$manifest_input" ]]; then
		case "$manifest_input" in
		*.json)
			BUNDLE_MANIFEST_JSON=$(<"$manifest_input")
			;;
		*.yaml | *.yml)
			if ! command -v ruby >/dev/null 2>&1; then
				log_error "Ruby is required to parse YAML manifests: $manifest_input"
				return 1
			fi
			BUNDLE_MANIFEST_JSON=$(
				ruby -ryaml -rjson -e '
					permitted = [
						Hash, Array, String, Integer, Float, TrueClass, FalseClass, NilClass
					]
					data = YAML.safe_load(
						File.read(ARGV[0]),
						permitted_classes: permitted,
						permitted_symbols: [],
						aliases: false,
					)
					puts JSON.generate(data)
				' "$manifest_input"
			)
			;;
		*)
			log_error "Unsupported manifest file type: $manifest_input"
			return 1
			;;
		esac
	elif [[ "$manifest_input" == \{* ]]; then
		BUNDLE_MANIFEST_JSON="$manifest_input"
	else
		log_error "ARTIFACT_BUNDLE_MANIFEST must be inline JSON or a path to a manifest file"
		return 1
	fi

	if ! jq -e . >/dev/null 2>&1 <<<"$BUNDLE_MANIFEST_JSON"; then
		log_error "Invalid bundle manifest JSON"
		return 1
	fi
}

# Print "RUN_ID ARTIFACT_ID commit|branch" for the report a site may take, or nothing.
# find_report.py says which runs count, and in which order they are asked.
# An empty WORKFLOW_KEY means this run.
# Usage: bundle_find_report WORKFLOW_KEY ARTIFACT_NAME COMMIT_SHA FALLBACK_REF REQUIRE_SUCCESS
bundle_find_report() {
	python3 -I "$(dirname "${BASH_SOURCE[0]}")/find_report.py" --gh "$RUN_GH" --workflow "$1" --artifact "$2" \
		--commit "$3" --branch "$4" --require-success "${5:-true}"
}

# Validate zip member paths and types before extraction (zip-slip / symlink defense).
# Usage: bundle_validate_zip_members TEMP_ZIP ARTIFACT_ID
bundle_validate_zip_members() {
	local temp_zip="$1"
	local artifact_id="$2"
	local entry line perms

	while IFS= read -r entry || [[ -n "$entry" ]]; do
		[[ -z "$entry" ]] && continue
		if [[ "$entry" == /* ]]; then
			log_error "Zip entry is absolute for artifact ${artifact_id}: ${entry}"
			return 1
		fi
		entry="${entry#./}"
		if [[ -z "$entry" ]]; then
			log_error "Zip entry is empty for artifact ${artifact_id}"
			return 1
		fi
		if [[ "$entry" == ".." || "$entry" == ../* || "$entry" == */../* || "$entry" == */.. ]]; then
			log_error "Zip entry contains path traversal for artifact ${artifact_id}: ${entry}"
			return 1
		fi
	done < <(unzip -Z1 "$temp_zip" 2>/dev/null) || {
		log_error "Failed to list zip members for artifact ${artifact_id}"
		return 1
	}

	while IFS= read -r line; do
		[[ "$line" == Archive:* || "$line" == *"Zip file size"* || "$line" == *"----"* ]] && continue
		[[ "$line" =~ ^[[:space:]]*[0-9]+[[:space:]]+files, ]] && break
		[[ -z "${line// /}" ]] && continue
		perms="${line%% *}"
		case "${perms:0:1}" in
		- | d)
			continue
			;;
		l)
			log_error "Zip entry is a symlink for artifact ${artifact_id}: ${line}"
			return 1
			;;
		'?')
			log_error "Zip entry has unsupported type for artifact ${artifact_id}: ${line}"
			return 1
			;;
		*)
			continue
			;;
		esac
	done < <(unzip -Zvl "$temp_zip" 2>/dev/null) || {
		log_error "Failed to inspect zip metadata for artifact ${artifact_id}"
		return 1
	}
}

# Download and extract an artifact zip into a destination directory.
# Usage: bundle_download_artifact ARTIFACT_ID DEST_DIR
bundle_download_artifact() {
	local artifact_id="$1"
	local dest_dir="$2"
	local temp_zip

	if [[ -z "$artifact_id" ]]; then
		return 1
	fi

	# No suffix: mktemp on macOS fills only an X at the end of the name.
	temp_zip="$(mktemp "${TMPDIR:-/tmp}/bundle-artifact.XXXXXX")"
	if ! with_request_errors "$RUN_GH" api "repos/${GITHUB_REPOSITORY}/actions/artifacts/${artifact_id}/zip" >"$temp_zip"; then
		log_error "Failed to download artifact ${artifact_id}"
		rm -f "$temp_zip"
		return 1
	fi
	if [[ ! -s "$temp_zip" ]]; then
		log_error "Downloaded artifact ${artifact_id} is empty"
		rm -f "$temp_zip"
		return 1
	fi
	if ! unzip -tq "$temp_zip" >/dev/null 2>&1; then
		log_error "Downloaded artifact ${artifact_id} is not a valid zip archive"
		rm -f "$temp_zip"
		return 1
	fi
	if ! bundle_validate_zip_members "$temp_zip" "$artifact_id"; then
		rm -f "$temp_zip"
		return 1
	fi
	mkdir -p "$dest_dir"
	if ! unzip -o -q "$temp_zip" -d "$dest_dir/"; then
		log_error "Failed to extract artifact ${artifact_id}"
		rm -f "$temp_zip"
		return 1
	fi
	rm -f "$temp_zip"
}

# Resolve and validate a manifest dest path under SITE_ROOT.
# Prints the absolute target directory on success.
# Usage: bundle_resolve_site_dest SITE_ROOT DEST_SUBDIR
bundle_resolve_site_dest() {
	local site_root="$1"
	local dest_subdir="$2"
	local site_root_abs target_dir

	if [[ -z "$dest_subdir" || "$dest_subdir" == "null" ]]; then
		log_error "Bundle dest is required"
		return 1
	fi
	if [[ "$dest_subdir" == /* ]]; then
		log_error "Bundle dest must be relative to site root: ${dest_subdir}"
		return 1
	fi
	if [[ "$dest_subdir" == *".."* ]]; then
		log_error "Bundle dest must not contain .. segments: ${dest_subdir}"
		return 1
	fi

	site_root_abs=$(python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$site_root")
	target_dir=$(
		python3 -c 'import os, sys; print(os.path.realpath(os.path.join(sys.argv[1], sys.argv[2])))' \
			"$site_root_abs" "$dest_subdir"
	)

	case "$target_dir" in
	"$site_root_abs" | "$site_root_abs"/*)
		printf '%s\n' "$target_dir"
		return 0
		;;
	*)
		log_error "Bundle dest escapes site root: ${dest_subdir}"
		return 1
		;;
	esac
}

# Copy extracted artifact contents into SITE_ROOT/dest.
# Usage: bundle_copy_to_site SOURCE_DIR SITE_ROOT DEST_SUBDIR
bundle_copy_to_site() {
	local source_dir="$1"
	local site_root="$2"
	local dest_subdir="$3"
	local target_dir

	if [[ ! -d "$source_dir" ]] || [[ -z "$(ls -A "$source_dir" 2>/dev/null || true)" ]]; then
		return 1
	fi

	if ! target_dir=$(bundle_resolve_site_dest "$site_root" "$dest_subdir"); then
		return 1
	fi

	mkdir -p "$target_dir"
	cp -R "${source_dir}/." "$target_dir/"
}

__bundle_run_manifest_temp_root=""
__bundle_run_manifest_saved_return_cmd=""

__bundle_run_manifest_on_return() {
	rm -rf "${__bundle_run_manifest_temp_root:-}"
	__bundle_run_manifest_temp_root=""
	if [[ -n "$__bundle_run_manifest_saved_return_cmd" ]]; then
		eval "$__bundle_run_manifest_saved_return_cmd"
	else
		trap - RETURN
	fi
	__bundle_run_manifest_saved_return_cmd=""
}

# Process all manifest bundles.
# Requires: BUNDLE_MANIFEST_JSON, COMMIT_SHA, SITE_ROOT, GITHUB_REPOSITORY
# Optional: FALLBACK_REF, STRICT (true|false)
bundle_run_manifest() {
	local strict="${STRICT:-false}"
	local manifest_strict
	local bundle_count
	local files_bundled=0
	local warnings=0
	local temp_root

	if [[ -z "${BUNDLE_MANIFEST_JSON:-}" ]]; then
		log_error "BUNDLE_MANIFEST_JSON is not set"
		return 1
	fi

	: "${COMMIT_SHA:?COMMIT_SHA is required}"
	: "${SITE_ROOT:?SITE_ROOT is required}"
	: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"

	if ! command -v gh >/dev/null 2>&1; then
		log_error "GitHub CLI (gh) is required but not found"
		return 1
	fi

	if ! command -v jq >/dev/null 2>&1; then
		log_error "jq is required but not found"
		return 1
	fi

	if ! command -v python3 >/dev/null 2>&1; then
		log_error "python3 is required but not found"
		return 1
	fi

	manifest_strict=$(jq -r '.strict // false' <<<"$BUNDLE_MANIFEST_JSON")
	if [[ "$manifest_strict" == "true" ]]; then
		strict=true
	fi

	python3 -I "$BUNDLE_PLACES" folders <<<"$BUNDLE_MANIFEST_JSON" || return 1
	bundle_count=$(jq '.bundles | length' <<<"$BUNDLE_MANIFEST_JSON")
	if ((bundle_count == 0)); then
		log_warn "Bundle manifest contains no entries"
		set_github_output "files-bundled" "0"
		set_github_output "bundles-applied" "0"
		set_github_output "bundle-warnings" "0"
		return 0
	fi

	temp_root="$(mktemp -d "${TMPDIR:-/tmp}/bundle-workflow-artifacts.XXXXXX")"
	__bundle_run_manifest_temp_root="$temp_root"
	__bundle_run_manifest_saved_return_cmd=$(trap -p RETURN 2>/dev/null || true)
	# shellcheck disable=SC2064 # Invoke file-scoped RETURN handler on function exit
	trap '__bundle_run_manifest_on_return' RETURN
	local applied=0
	local index
	for ((index = 0; index < bundle_count; index++)); do
		local bundle_id workflow artifact dest require_success run_id artifact_id found used
		local staging_dir staging_key="bundle-${index}"

		bundle_id=$(jq -r ".bundles[$index].id // \"bundle-${index}\"" <<<"$BUNDLE_MANIFEST_JSON")
		workflow=$(jq -r ".bundles[$index].workflow // \"\"" <<<"$BUNDLE_MANIFEST_JSON")
		artifact=$(jq -r ".bundles[$index].artifact" <<<"$BUNDLE_MANIFEST_JSON")
		dest=$(jq -r ".bundles[$index].dest" <<<"$BUNDLE_MANIFEST_JSON")
		# Not "// true": for jq a false is as good as missing there.
		require_success=$(jq -r '.bundles['"$index"'].require_success | if . == null then true else . end' <<<"$BUNDLE_MANIFEST_JSON")

		if [[ -z "$artifact" || "$artifact" == "null" ]]; then
			log_error "Bundle ${bundle_id}: artifact is required"
			((warnings++)) || true
			[[ "$strict" != "true" ]] || return 1
			continue
		fi
		if [[ -z "$dest" || "$dest" == "null" ]]; then
			log_error "Bundle ${bundle_id}: dest is required"
			((warnings++)) || true
			[[ "$strict" != "true" ]] || return 1
			continue
		fi
		if ! bundle_resolve_site_dest "$SITE_ROOT" "$dest" >/dev/null; then
			log_warn "Bundle ${bundle_id}: invalid dest ${dest}"
			((warnings++)) || true
			[[ "$strict" != "true" ]] || return 1
			continue
		fi

		log_info "Bundle ${bundle_id}: looking for ${artifact} of ${workflow:-this run} for ${COMMIT_SHA}"
		if ! found=$(bundle_find_report "$workflow" "$artifact" "$COMMIT_SHA" "${FALLBACK_REF:-}" "$require_success") ||
			[[ -z "$found" ]]; then
			log_warn "Bundle ${bundle_id}: no workflow run found for ${workflow:-this run} that has ${artifact}"
			((warnings++)) || true
			if [[ "$strict" == "true" ]]; then
				return 1
			fi
			continue
		fi
		read -r run_id artifact_id used <<<"$found"
		if [[ "$used" == "branch" ]]; then
			log_info "Bundle ${bundle_id}: using fallback run ${run_id} from ${FALLBACK_REF}"
		fi

		staging_dir="${temp_root}/${staging_key}"
		mkdir -p "$staging_dir"
		if ! bundle_download_artifact "$artifact_id" "$staging_dir"; then
			log_warn "Bundle ${bundle_id}: failed to download artifact ${artifact_id}"
			((warnings++)) || true
			if [[ "$strict" == "true" ]]; then
				return 1
			fi
			continue
		fi

		if [[ -z "$(ls -A "$staging_dir" 2>/dev/null || true)" ]]; then
			log_warn "Bundle ${bundle_id}: no files copied to ${SITE_ROOT}/${dest}"
			((warnings++)) || true
			[[ "$strict" != "true" ]] || return 1
			continue
		fi
		python3 -I "$BUNDLE_PLACES" files "$staging_dir" "$SITE_ROOT" "$dest" || return 1
		if ! bundle_copy_to_site "$staging_dir" "$SITE_ROOT" "$dest"; then
			log_error "Bundle ${bundle_id}: failed copying files to ${SITE_ROOT}/${dest}"
			return 1
		fi
		local copied
		copied=$(find "$staging_dir" -type f 2>/dev/null | wc -l | tr -d ' ')
		files_bundled=$((files_bundled + copied))
		((applied++)) || true
		log_success "Bundle ${bundle_id}: copied ${copied} file(s) to ${SITE_ROOT}/${dest}"
	done

	set_github_output "files-bundled" "$files_bundled"
	set_github_output "bundles-applied" "$applied"
	set_github_output "bundle-warnings" "$warnings"

	if [[ "$strict" == "true" && "$warnings" -gt 0 ]]; then
		return 1
	fi

	log_success "Bundled ${applied}/${bundle_count} manifest entries (${files_bundled} files)"
	return 0
}

export -f bundle_load_manifest bundle_find_report
export -f bundle_validate_zip_members bundle_download_artifact
export -f bundle_resolve_site_dest bundle_copy_to_site bundle_run_manifest
