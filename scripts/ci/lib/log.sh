#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Logging utilities for CI scripts
#
# Usage:
#   source "$(dirname "${BASH_SOURCE:-$0}")/log.sh"
#   log_info "Starting process..."

# Prevent multiple sourcing
[[ -n "${_LGTM_CI_LOG_LOADED:-}" ]] && return 0
readonly _LGTM_CI_LOG_LOADED=1

# =============================================================================
# Color codes for terminal output
# =============================================================================
readonly LGTM_CI_RED=$'\033[0;31m'
readonly LGTM_CI_GREEN=$'\033[0;32m'
readonly LGTM_CI_YELLOW=$'\033[1;33m'
readonly LGTM_CI_BLUE=$'\033[0;34m'
readonly LGTM_CI_NC=$'\033[0m' # No Color

# =============================================================================
# Logging functions
# =============================================================================

# Only the colour constants contain intentional escapes. Exported functions
# also run in child shells without those constants, where the prefix is plain.
_log_line() {
	local IFS=' '
	local colour="$1" level="$2"
	shift 2
	local message="$*"
	message="${message//$'\r'/\\r}"
	message="${message//$'\n'/\\n}"
	# The runner also reads the legacy `##[cmd]` form anywhere in a line, and a
	# message can quote a job or step name its author chose.
	local legacy='##['
	message="${message//"$legacy"/# #[}"
	printf '%s[%s]%s %s\n' "$colour" "$level" "${colour:+${LGTM_CI_NC-}}" "$message" >&2
}

log_info() {
	_log_line "${LGTM_CI_BLUE-}" INFO "$@"
}

log_success() {
	_log_line "${LGTM_CI_GREEN-}" SUCCESS "$@"
}

log_warn() {
	_log_line "${LGTM_CI_YELLOW-}" WARN "$@"
}

# Alias for backwards compatibility
log_warning() {
	log_warn "$@"
}

log_error() {
	_log_line "${LGTM_CI_RED-}" ERROR "$@"
}

log_verbose() {
	# Use string comparison to handle non-numeric VERBOSE values
	# Check for "1" first, then lowercase the value to check for "true"
	local verbose_val="${VERBOSE:-}"
	local verbose_lower
	verbose_lower=$(printf '%s' "$verbose_val" | tr '[:upper:]' '[:lower:]')
	[[ "$verbose_val" == "1" || "$verbose_lower" == "true" ]] && _log_line "${LGTM_CI_BLUE-}" VERBOSE "$@" || true
}

# Exit with error message
die() {
	log_error "$@"
	exit 1
}

# Exit with unknown step error (for STEP-based action scripts)
# Usage: die_unknown_step "$STEP"
die_unknown_step() {
	local step="${1:-unknown}"
	log_error "Unknown step: $step"
	exit 1
}

# =============================================================================
# Export functions
# =============================================================================
export -f _log_line log_info log_success log_warn log_warning log_error log_verbose die
export -f die_unknown_step
