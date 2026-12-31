#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Binary download and installation utilities
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/binary.sh"
#   installer_download_binary "url" "checksum_url" "tar.gz" "binary_name"

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_INSTALLER_BINARY_LOADED:-}" ]] && return 0
readonly _LGTM_CI_INSTALLER_BINARY_LOADED=1

# Source shared libraries
_LGTM_CI_INSTALLER_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")/.." && pwd)"

# Source logging (with fallbacks for standalone use)
if [[ -f "$_LGTM_CI_INSTALLER_LIB_DIR/log.sh" ]]; then
	# shellcheck source=../log.sh
	source "$_LGTM_CI_INSTALLER_LIB_DIR/log.sh"
else
	log_verbose() {
		local verbose="${VERBOSE:-}"
		verbose="${verbose,,}" # lowercase for case-insensitive comparison
		[[ "$verbose" == "1" || "$verbose" == "true" || "$verbose" == "yes" ]] && echo "[VERBOSE] $*" >&2 || true
	}
	log_warn() { echo "[WARN] $*" >&2; }
	log_error() { echo "[ERROR] $*" >&2; }
	log_success() { echo "[SUCCESS] $*" >&2; }
fi

# Source filesystem utilities
if [[ -f "$_LGTM_CI_INSTALLER_LIB_DIR/fs.sh" ]]; then
	# shellcheck source=../fs.sh
	source "$_LGTM_CI_INSTALLER_LIB_DIR/fs.sh"
else
	ensure_directory() { [[ -d "$1" ]] || mkdir -p "$1"; }
fi

# Source network utilities
if [[ -f "$_LGTM_CI_INSTALLER_LIB_DIR/network/download.sh" ]]; then
	# shellcheck source=../network/download.sh
	source "$_LGTM_CI_INSTALLER_LIB_DIR/network/download.sh"
fi

if [[ -f "$_LGTM_CI_INSTALLER_LIB_DIR/network/checksum.sh" ]]; then
	# shellcheck source=../network/checksum.sh
	source "$_LGTM_CI_INSTALLER_LIB_DIR/network/checksum.sh"
fi

# Minimal fallbacks if libraries unavailable
# Build hardened curl args into _LGTM_CI_INSTALLER_CURL_ARGS, honoring the
# same opt-in env knobs as network/download.sh (LGTM_CI_CA_BUNDLE,
# LGTM_CI_PINNED_PUBKEY) so pinning is not silently bypassed here.
# Returns 1 (fail closed) if LGTM_CI_CA_BUNDLE is set but not readable.
_lgtm_ci_installer_build_curl_args() {
	local max_time="${1:-300}"
	_LGTM_CI_INSTALLER_CURL_ARGS=(
		-fsSL
		--proto '=https'
		--tlsv1.2
		--connect-timeout 30
		--max-time "$max_time"
	)
	if [[ -n "${LGTM_CI_CA_BUNDLE:-}" ]]; then
		if [[ ! -r "$LGTM_CI_CA_BUNDLE" ]]; then
			log_error "CA bundle not readable: $LGTM_CI_CA_BUNDLE"
			return 1
		fi
		_LGTM_CI_INSTALLER_CURL_ARGS+=(--cacert "$LGTM_CI_CA_BUNDLE")
	fi
	if [[ -n "${LGTM_CI_PINNED_PUBKEY:-}" ]]; then
		_LGTM_CI_INSTALLER_CURL_ARGS+=(--pinnedpubkey "$LGTM_CI_PINNED_PUBKEY")
	fi
	return 0
}

if ! declare -f download_with_retries &>/dev/null; then
	download_with_retries() {
		local url="$1" out="$2" attempts="${3:-3}" i
		_lgtm_ci_installer_build_curl_args 300 || return 1
		for ((i = 1; i <= attempts; i++)); do
			curl "${_LGTM_CI_INSTALLER_CURL_ARGS[@]}" "$url" -o "$out" 2>/dev/null && return 0
		done
		return 1
	}
fi

if ! declare -f download_and_run_installer &>/dev/null; then
	download_and_run_installer() {
		local url="$1"
		shift
		# Skip optional checksum arg (64 hex chars) for signature parity
		# with network/download.sh; the fallback cannot verify it
		if [[ $# -gt 0 && "$1" =~ ^[a-fA-F0-9]{64}$ ]]; then
			shift
		fi
		(
			local tmpdir
			tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/lgtm-installer.XXXXXXXXXX") || exit 1
			trap 'rm -rf "$tmpdir"' EXIT
			local script_file="$tmpdir/installer.sh"
			_lgtm_ci_installer_build_curl_args 120 || exit 1
			curl "${_LGTM_CI_INSTALLER_CURL_ARGS[@]}" "$url" -o "$script_file" || exit 1
			chmod +x "$script_file" || exit 1
			"$script_file" "$@"
		)
	}
fi

if ! declare -f verify_checksum &>/dev/null; then
	verify_checksum() {
		local file="$1" expected="$2" actual
		if command -v sha256sum &>/dev/null; then
			actual=$(sha256sum "$file" | awk '{print $1}')
		elif command -v shasum &>/dev/null; then
			actual=$(shasum -a 256 "$file" | awk '{print $1}')
		else
			# No checksum tool available - honor LGTM_CI_ALLOW_UNVERIFIED
			if [[ "${LGTM_CI_ALLOW_UNVERIFIED:-0}" == "1" ]]; then
				log_warn "No checksum tool available, skipping verification (LGTM_CI_ALLOW_UNVERIFIED=1)"
				return 0
			fi
			return 1
		fi
		[[ "$actual" == "$expected" ]]
	}
fi

# =============================================================================
# Binary installation
# =============================================================================

# Download, verify, and install a binary
# Usage: installer_download_binary URL CHECKSUM_URL ARCHIVE_TYPE [BINARY_NAME]
# ARCHIVE_TYPE: "tar.gz", "tar.xz", "zip", or "binary" (raw binary)
# BINARY_NAME defaults to $TOOL_NAME if not provided
# Returns: 0 on success, 1 on failure
# Note: Uses subshell with trap for automatic cleanup on any exit
installer_download_binary() {
	local url="$1"
	local checksum_url="${2:-}"
	local archive_type="${3:-tar.gz}"
	local binary_name="${4:-$TOOL_NAME}"

	# Use subshell for automatic cleanup via trap
	(
		local tmpdir
		# Portable mktemp with template (works on BSD/macOS/GNU)
		# Fallback to mkdir-based approach if mktemp fails
		tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/lgtm-binary.XXXXXXXXXX" 2>/dev/null) || {
			tmpdir="${TMPDIR:-/tmp}/lgtm-binary.$$.$RANDOM"
			mkdir -p "$tmpdir" || {
				log_error "Failed to create temporary directory"
				exit 1
			}
		}
		# Cleanup trap - removes tmpdir on any exit
		trap 'rm -rf "$tmpdir"' EXIT

		ensure_directory "${BIN_DIR:-$HOME/.local/bin}"

		local archive_file="$tmpdir/archive"
		if ! download_with_retries "$url" "$archive_file" 3; then
			exit 1
		fi

		# Verify checksum if URL provided
		if [[ -n "$checksum_url" ]]; then
			local checksum_file="$tmpdir/checksums"
			if download_with_retries "$checksum_url" "$checksum_file" 3; then
				local expected_checksum
				if [[ -f "$checksum_file" ]]; then
					expected_checksum=$(grep -F "$(basename "$url")" "$checksum_file" 2>/dev/null | awk '{print $1}' | head -1)
					if [[ -z "$expected_checksum" ]]; then
						expected_checksum=$(head -1 "$checksum_file" | awk '{print $1}')
					fi
				fi

				if [[ -n "$expected_checksum" ]]; then
					if ! verify_checksum "$archive_file" "$expected_checksum"; then
						log_error "Checksum verification failed"
						exit 1
					fi
					log_verbose "Checksum verified"
				else
					if [[ "${LGTM_CI_ALLOW_UNVERIFIED:-0}" == "1" ]]; then
						log_warn "Could not parse checksum, skipping verification (LGTM_CI_ALLOW_UNVERIFIED=1)"
					else
						log_error "Could not parse checksum from $(download_display_url "$checksum_url")"
						exit 1
					fi
				fi
			else
				if [[ "${LGTM_CI_ALLOW_UNVERIFIED:-0}" == "1" ]]; then
					log_warn "Could not download checksum, skipping verification (LGTM_CI_ALLOW_UNVERIFIED=1)"
				else
					log_error "Could not download checksum from $(download_display_url "$checksum_url")"
					exit 1
				fi
			fi
		fi

		# Extract or copy binary
		case "$archive_type" in
		tar.gz | tgz)
			tar -xzf "$archive_file" -C "$tmpdir" 2>/dev/null || {
				log_error "tar.gz extraction failed"
				exit 1
			}
			;;
		tar.xz)
			tar -xJf "$archive_file" -C "$tmpdir" 2>/dev/null || {
				log_error "tar.xz extraction failed"
				exit 1
			}
			;;
		zip)
			unzip -q "$archive_file" -d "$tmpdir" 2>/dev/null || {
				log_error "zip extraction failed"
				exit 1
			}
			;;
		binary)
			cp "$archive_file" "$tmpdir/$binary_name"
			;;
		*)
			log_error "Unknown archive type: $archive_type"
			exit 1
			;;
		esac

		# Find and install binary
		local binary_path
		binary_path=$(find "$tmpdir" -name "$binary_name" -type f -perm -u+x 2>/dev/null | head -1)
		if [[ -z "$binary_path" ]]; then
			binary_path=$(find "$tmpdir" -name "$binary_name" -type f 2>/dev/null | head -1)
		fi

		if [[ -n "$binary_path" && -f "$binary_path" ]]; then
			cp "$binary_path" "${BIN_DIR:-$HOME/.local/bin}/$binary_name"
			chmod +x "${BIN_DIR:-$HOME/.local/bin}/$binary_name"

			# Verify binary is executable (check file is executable, not --version)
			if [[ -x "${BIN_DIR:-$HOME/.local/bin}/$binary_name" ]]; then
				log_success "${binary_name} installed to ${BIN_DIR:-$HOME/.local/bin}/$binary_name"
				exit 0
			fi
		fi

		exit 1
	)
}

# =============================================================================
# Anchore Tool Installation
# =============================================================================

# Install an Anchore tool (Syft, Grype) using official installer
# Usage: install_anchore_tool "syft" ["latest"]
# Args:
#   $1 - tool name (syft, grype)
#   $2 - version (optional, default: latest)
# Returns: 0 on success, 1 on failure
install_anchore_tool() {
	local tool="$1"
	local version="${2:-latest}"
	local bin_dir="${BIN_DIR:-/usr/local/bin}"

	# Validate tool name
	case "$tool" in
	syft | grype) ;;
	*)
		log_error "Unknown Anchore tool: $tool (supported: syft, grype)"
		return 1
		;;
	esac

	# Check if already installed
	if command -v "$tool" >/dev/null 2>&1; then
		local current_version
		current_version=$("$tool" version 2>/dev/null | head -1 || echo "unknown")
		# If version matches or 'latest' requested, skip install
		if [[ "$version" == "latest" ]] || [[ "$current_version" == *"$version"* ]]; then
			log_info "$tool already installed: $current_version"
			return 0
		else
			log_warn "$tool version mismatch: installed=$current_version, requested=$version - reinstalling"
		fi
	fi

	log_info "Installing $tool ${version}..."

	# Resolve 'latest' to a concrete release tag so the installer script can
	# be pinned to that tag instead of executing main-branch code
	local resolved_version="$version"
	if [[ "$version" == "latest" ]]; then
		local latest_url
		_lgtm_ci_installer_build_curl_args 60 || return 1
		if ! latest_url=$(curl "${_LGTM_CI_INSTALLER_CURL_ARGS[@]}" \
			-o /dev/null -w '%{url_effective}' \
			"https://github.com/anchore/${tool}/releases/latest"); then
			log_error "Failed to resolve latest release for $tool"
			return 1
		fi
		resolved_version="${latest_url##*/}"
		if [[ ! "$resolved_version" =~ ^v[0-9] ]]; then
			log_error "Could not determine latest version for $tool (got: ${resolved_version:-empty})"
			return 1
		fi
	fi
	local tag="v${resolved_version#v}"

	# Tag-pinned installer script (never main-branch). Anchore does not
	# publish checksums for install.sh itself, so the script is downloaded
	# to a temp file and executed (no curl|sh); the installer verifies the
	# release binary checksums internally.
	local installer_url="https://raw.githubusercontent.com/anchore/${tool}/${tag}/install.sh"

	if ! download_and_run_installer "$installer_url" -b "$bin_dir" "$tag"; then
		log_error "Failed to install $tool"
		return 1
	fi

	# Verify installation
	if command -v "$tool" >/dev/null 2>&1; then
		local installed_version
		installed_version=$("$tool" version 2>/dev/null | head -1 || echo "unknown")
		log_success "$tool installed: $installed_version"
		return 0
	else
		log_error "Installation completed but $tool not found in PATH"
		return 1
	fi
}

# =============================================================================
# Export functions
# =============================================================================
export -f installer_download_binary install_anchore_tool
