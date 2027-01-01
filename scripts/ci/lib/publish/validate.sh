#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Package validation utilities for publishing
#
# Provides functions to validate packages before publishing to registries.
#
# Dependencies: Requires logging functions (log_error, log_info, log_warn, log_success)
# to be defined before sourcing. Source scripts/ci/lib/actions.sh first.

# Guard against multiple sourcing
[[ -n "${_PUBLISH_VALIDATE_LOADED:-}" ]] && return 0
readonly _PUBLISH_VALIDATE_LOADED=1
# Exported, because the functions below are too.
LGTM_CI_PACKAGE_JSON_PY="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)/package_json.py"
export LGTM_CI_PACKAGE_JSON_PY

# Validate PyPI package distribution files
# Usage: validate_pypi_package dist/
# Returns 0 if valid, 1 otherwise
validate_pypi_package() {
	local dist_dir="${1:-dist}"

	if [[ ! -d "$dist_dir" ]]; then
		log_error "Distribution directory not found: $dist_dir"
		return 1
	fi

	# Check for wheel or sdist files
	local has_files=false
	if compgen -G "$dist_dir/*.whl" >/dev/null || compgen -G "$dist_dir/*.tar.gz" >/dev/null ||
		compgen -G "$dist_dir/*.zip" >/dev/null; then
		has_files=true
	fi

	if [[ "$has_files" != "true" ]]; then
		log_error "No distribution files found in $dist_dir"
		return 1
	fi

	# Run twine check if available
	if command -v twine >/dev/null 2>&1; then
		log_info "Running twine check..."
		if ! twine check "$dist_dir"/*; then
			log_error "twine check failed"
			return 1
		fi
		log_success "twine check passed"
	elif command -v uv >/dev/null 2>&1; then
		log_info "Running twine check via uv..."
		if ! uv run --with twine twine check "$dist_dir"/*; then
			log_error "twine check failed"
			return 1
		fi
		log_success "twine check passed"
	else
		if [[ "${LGTM_CI_VALIDATE_STRICT-${VALIDATE_STRICT:-false}}" == "true" ]]; then
			log_error "twine and uv unavailable; cannot validate distribution (VALIDATE_STRICT=true)"
			return 1
		fi
		log_warn "twine not available, skipping package validation"
	fi

	return 0
}

# Validate npm package.json has required fields
# Usage: validate_npm_package [path]
# Returns 0 if valid, 1 otherwise
validate_npm_package() {
	local path="${1:-.}"
	local package_json="$path/package.json"

	if [[ ! -f "$package_json" ]]; then
		log_error "package.json not found at $path"
		return 1
	fi

	local errors=0

	# Check required fields
	local name version
	name=$(python3 -I "$LGTM_CI_PACKAGE_JSON_PY" name "$package_json") || (($? == 1)) || {
		log_error "Cannot read $package_json"
		return 1
	}
	version=$(python3 -I "$LGTM_CI_PACKAGE_JSON_PY" version "$package_json") || true

	if [[ -z "$name" ]]; then
		log_error "Missing required field: name"
		((errors++))
	fi

	if [[ -z "$version" ]]; then
		log_error "Missing required field: version"
		((errors++))
	fi

	# Validate package name format (use POSIX character classes for BSD/macOS compatibility)
	if [[ -n "$name" ]]; then
		# npm package names must be lowercase, may contain hyphens/underscores/dots
		if ! echo "$name" | grep -qE '^(@[a-z0-9._-]+/)?[a-z0-9._-]+$'; then
			log_error "Invalid package name format: $name"
			((errors++))
		fi
	fi

	# Validate version format using shared semver validator
	if [[ -n "$version" ]]; then
		if ! validate_version_format "$version"; then
			log_error "Invalid version format: $version (expected semver)"
			((errors++))
		fi
	fi

	if ((errors > 0)); then
		return 1
	fi

	log_success "package.json validation passed"
	return 0
}

# Validate gem package
# Usage: validate_gem_package [gemspec_path]
# Returns 0 if valid, 1 otherwise
validate_gem_package() {
	local path="${1:-.}"
	local gemspec="$path"

	# Auto-detect gemspec if directory provided
	if [[ -d "$path" ]]; then
		gemspec=$(find "$path" -maxdepth 1 -name "*.gemspec" -print -quit 2>/dev/null)
		if [[ -z "$gemspec" ]]; then
			log_error "No gemspec found in $path"
			return 1
		fi
	fi

	if [[ ! -f "$gemspec" ]]; then
		log_error "Gemspec not found: $gemspec"
		return 1
	fi

	# Check required fields exist
	local errors=0
	local name version

	name=$(grep -E '\.(name)[[:space:]]*=' "$gemspec" | head -1 | sed 's/.*=[[:space:]]*["\x27]\([^"\x27]*\)["\x27].*/\1/')
	version=$(grep -E '\.(version)[[:space:]]*=' "$gemspec" | head -1 | sed 's/.*=[[:space:]]*["\x27]\([^"\x27]*\)["\x27].*/\1/')

	if [[ -z "$name" ]]; then
		log_error "Missing required field: name"
		((errors++))
	fi

	if [[ -z "$version" ]]; then
		log_error "Missing required field: version"
		((errors++))
	fi

	# Run gem build --strict to validate
	if command -v gem >/dev/null 2>&1; then
		log_info "Validating gemspec syntax..."
		# Run build in the gemspec's directory
		local gemspec_dir gem_output built_gem build_exit_code
		gemspec_dir=$(dirname "$gemspec")
		gem_output=$(gem build "$gemspec" --strict 2>&1)
		build_exit_code=$?
		if [[ "$build_exit_code" -ne 0 ]]; then
			log_error "gem build failed with exit code $build_exit_code"
			((errors++))
		elif echo "$gem_output" | grep -qiE 'warning|error'; then
			log_warn "gem build validation produced warnings"
		fi
		# Clean up only the specific gem that was just built (extract from output)
		# gem build writes to current directory, not necessarily gemspec_dir
		built_gem=$(echo "$gem_output" | grep -oE 'File: [^ ]+\.gem' | sed 's/File: //' | head -1)
		if [[ -n "$built_gem" ]]; then
			# Try gemspec directory first, then current directory
			if [[ -f "$gemspec_dir/$built_gem" ]]; then
				rm -f "$gemspec_dir/$built_gem"
			elif [[ -f "$built_gem" ]]; then
				rm -f "$built_gem"
			fi
		fi
	fi

	if ((errors > 0)); then
		return 1
	fi

	log_success "Gemspec validation passed"
	return 0
}

# Validate version string format (semver)
# Usage: validate_version_format "1.2.3"
# Returns 0 if valid semver, 1 otherwise
validate_version_format() {
	local version="${1:-}"
	version="${version#v}" # Strip optional v prefix

	# SemVer 2.0.0 pattern
	local num='(0|[1-9][0-9]*)'
	local prerelease_id='(0|[1-9][0-9]*|[0-9]*[a-zA-Z-][a-zA-Z0-9-]*)'
	local build_id='[a-zA-Z0-9-]+'

	local pattern="^${num}\\.${num}\\.${num}"
	pattern+="(-${prerelease_id}(\\.${prerelease_id})*)?"
	pattern+="(\\+${build_id}(\\.${build_id})*)?$"

	if [[ "$version" =~ $pattern ]]; then
		return 0
	fi

	return 1
}

# Validate version string format (PEP 440, canonical form)
# Usage: validate_pep440_version_format "1.2.3a1"
# Returns 0 if the version is a canonical PEP 440 public version, 1 otherwise.
#
# Python distributions carry PEP 440 versions, not SemVer: a prerelease is
# 1.2.3a1 / 1.2.3b2 / 1.2.3rc1 (no hyphen), and .postN / .devN suffixes are
# legal. Accepts [N!]N(.N)* with optional {a|b|rc}N, .postN and .devN
# segments in that order; rejects a v prefix, SemVer hyphenated prereleases,
# local (+...) versions and non-canonical spellings (alpha, c, leading zeros,
# an explicit 0! epoch).
validate_pep440_version_format() {
	local version="${1:-}"

	local num='(0|[1-9][0-9]*)'
	local pattern="^([1-9][0-9]*!)?${num}(\\.${num})*"
	pattern+="((a|b|rc)${num})?"
	pattern+="(\\.post${num})?"
	pattern+="(\\.dev${num})?$"

	if [[ "$version" =~ $pattern ]]; then
		return 0
	fi

	return 1
}

# =============================================================================
# Export functions
# =============================================================================
export -f validate_pypi_package validate_npm_package validate_gem_package
export -f validate_version_format validate_pep440_version_format
