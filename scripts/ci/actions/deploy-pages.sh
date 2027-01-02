#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Prepare static content for GitHub Pages deployment
#
# Required environment variables:
#   STEP - Which step to run: prepare, validate, summary
#
# Optional environment variables:
#   SOURCE_PATH - Path to static content to deploy (default: dist)
#   BUILD_COMMAND - Optional build command to run first
#   ARTIFACT_NAME - Name for the pages artifact (default: github-pages)

set -euo pipefail

: "${STEP:?STEP is required}"

# Source common action libraries
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"

case "$STEP" in
prepare)
	: "${SOURCE_PATH:=dist}"
	: "${BUILD_COMMAND:=}"

	# Run build command if provided
	# Note: BUILD_COMMAND must come from a trusted source (workflow input)
	# Using bash -c is safer than eval as it runs in a subshell
	if [[ -n "$BUILD_COMMAND" ]]; then
		# Don't log full command as it may contain secrets (tokens, passwords)
		log_info "Running build command..."
		bash -c "$BUILD_COMMAND"
	fi

	# Validate source path exists
	if [[ ! -d "$SOURCE_PATH" ]]; then
		log_error "Source path does not exist: $SOURCE_PATH"
		exit 1
	fi

	# Check if source has content
	if [[ -z "$(ls -A "$SOURCE_PATH" 2>/dev/null)" ]]; then
		log_error "Source path is empty: $SOURCE_PATH"
		exit 1
	fi

	# Create .nojekyll file to prevent Jekyll processing
	if [[ ! -f "$SOURCE_PATH/.nojekyll" ]]; then
		touch "$SOURCE_PATH/.nojekyll"
		log_info "Created .nojekyll file"
	fi

	# Verify index.html exists (required for GitHub Pages)
	if [[ ! -f "$SOURCE_PATH/index.html" ]]; then
		log_warn "No index.html found in $SOURCE_PATH"
	fi

	# Count files
	file_count=$(find "$SOURCE_PATH" -type f | wc -l | tr -d ' ')
	log_info "Source path contains $file_count files"

	set_github_output "source-path" "$SOURCE_PATH"
	set_github_output "file-count" "$file_count"

	log_success "Content prepared for deployment from $SOURCE_PATH"
	;;

validate)
	: "${SOURCE_PATH:=dist}"

	# Validate the artifact structure
	if [[ ! -d "$SOURCE_PATH" ]]; then
		log_error "Source path not found: $SOURCE_PATH"
		set_github_output "valid" "false"
		exit 1
	fi

	# Files over 100MB and symbolic links (including a symlinked site root) are not
	# supported by Pages. A directory find cannot read is an issue too; any issue stops upload.
	norm_source="$SOURCE_PATH"
	while [[ "$norm_source" != "/" && "$norm_source" == */ ]]; do norm_source="${norm_source%/}"; done
	issues=()
	unread=0
	if [[ -L "$norm_source" ]]; then
		issues+=("Symbolic links detected (not supported)")
	else
		large_files=$(find "$norm_source" -type f -size +100M) || unread=1
		symlinks=$(find "$norm_source" -type l) || unread=1
		[[ -z "$large_files" ]] || issues+=("Large files detected (>100MB)")
		[[ -z "$symlinks" ]] || issues+=("Symbolic links detected (not supported)")
		[[ "$unread" == 0 ]] || issues+=("Some of $SOURCE_PATH could not be read")
	fi

	if [[ ${#issues[@]} -gt 0 ]]; then
		log_warn "Validation issues found:"
		for issue in "${issues[@]}"; do
			log_warn "  - $issue"
		done
		set_github_output "valid" "false"
		log_error "Content validation failed with ${#issues[@]} issue(s)"
		exit 1
	else
		set_github_output "valid" "true"
		log_success "Content validation passed"
	fi
	;;

summary)
	: "${PAGE_URL:=}"
	: "${SOURCE_PATH:=dist}"
	: "${FILE_COUNT:=0}"

	add_github_summary "## GitHub Pages Deployment"
	add_github_summary ""

	if [[ -n "$PAGE_URL" ]]; then
		add_github_summary ":white_check_mark: **Deployed successfully**"
		add_github_summary ""
		add_github_summary "- **URL:** [$PAGE_URL]($PAGE_URL)"
		add_github_summary "- **Source:** \`$SOURCE_PATH\`"
		add_github_summary "- **Files:** $FILE_COUNT"
	else
		add_github_summary ":hourglass: **Deployment in progress**"
		add_github_summary ""
		add_github_summary "- **Source:** \`$SOURCE_PATH\`"
		add_github_summary "- **Files:** $FILE_COUNT"
	fi

	add_github_summary ""
	;;

*)
	die_unknown_step "$STEP"
	;;
esac
