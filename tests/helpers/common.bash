#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Common test utilities for BATS tests
#
# Usage: In your .bats file:
#   load "../helpers/common"

# =============================================================================
# Path setup
# =============================================================================
# Find project root by looking for .git directory or tests directory
_find_project_root() {
	local dir

	# Safely determine starting directory
	if [[ -n "${BATS_TEST_DIRNAME:-}" ]] && [[ -d "$BATS_TEST_DIRNAME" ]]; then
		dir="$BATS_TEST_DIRNAME"
	else
		dir="$(pwd)"
	fi

	while [[ "$dir" != "/" ]]; do
		if [[ -d "$dir/.git" ]] || [[ -d "$dir/scripts/ci/lib" ]]; then
			echo "$dir"
			return 0
		fi
		local parent
		parent="$(dirname "$dir" 2>/dev/null)" || {
			echo "Error: Failed to get parent directory of $dir" >&2
			return 1
		}
		# Prevent infinite loop if dirname returns same value
		if [[ "$parent" == "$dir" ]]; then
			break
		fi
		dir="$parent"
	done

	# Fallback: try to use BATS_TEST_DIRNAME parent or current directory
	if [[ -n "${BATS_TEST_DIRNAME:-}" ]]; then
		local fallback_dir
		fallback_dir="$(cd "$(dirname "${BATS_TEST_DIRNAME}")/../.." 2>/dev/null && pwd)" || {
			echo "Error: Could not find project root" >&2
			return 1
		}
		echo "$fallback_dir"
		return 0
	fi

	echo "Error: Could not find project root (BATS_TEST_DIRNAME not set)" >&2
	return 1
}

export PROJECT_ROOT="${PROJECT_ROOT:-$(_find_project_root)}"

# Validate PROJECT_ROOT before computing dependent paths
if [[ -z "$PROJECT_ROOT" ]] || [[ ! -d "$PROJECT_ROOT" ]]; then
	echo "ERROR: PROJECT_ROOT is invalid or does not exist: '${PROJECT_ROOT:-<empty>}'" >&2
	echo "ERROR: _find_project_root failed to locate the project directory" >&2
	exit 1
fi

export LIB_DIR="${PROJECT_ROOT}/scripts/ci/lib"
export FIXTURES_DIR="${PROJECT_ROOT}/tests/fixtures"
export HELPERS_DIR="${PROJECT_ROOT}/tests/helpers"

# =============================================================================
# Fixture helpers
# =============================================================================
# Copy a committed sample input from tests/fixtures/ into a test workspace path.
# Usage: install_fixture <relative-path-under-fixtures> <destination-path>
install_fixture() {
	local relative="$1"
	local dest="$2"
	local src="${FIXTURES_DIR}/${relative}"

	if [[ ! -f "$src" ]]; then
		echo "ERROR: fixture not found: ${src}" >&2
		return 1
	fi

	local dest_dir
	dest_dir="$(dirname -- "$dest")"
	if [[ "$dest_dir" != "." ]]; then
		mkdir -p "$dest_dir"
	fi
	cp "$src" "$dest"
}

# =============================================================================
# Bash 4+ detection and usage
# =============================================================================
# Find bash 4+ for tests that require modern bash features
_find_modern_bash() {
	# Check Homebrew bash first (macOS)
	for path in /opt/homebrew/bin/bash /usr/local/bin/bash; do
		if [[ -x "$path" ]]; then
			local ver
			# shellcheck disable=SC2016 # Intentionally not expanding - evaluated by spawned bash
			ver=$("$path" -c 'echo "${BASH_VERSINFO[0]}"' 2>/dev/null)
			if [[ "${ver:-0}" -ge 4 ]]; then
				echo "$path"
				return 0
			fi
		fi
	done
	# Fall back to system bash if it's 4+
	local sys_ver
	sys_ver=$(bash -c 'echo "${BASH_VERSINFO[0]}"' 2>/dev/null)
	if [[ "${sys_ver:-0}" -ge 4 ]]; then
		echo "bash"
		return 0
	fi
	return 1
}

# Export MODERN_BASH if available (bash 4+)
if MODERN_BASH=$(_find_modern_bash 2>/dev/null); then
	export MODERN_BASH
	export BASH4_AVAILABLE=1
else
	export BASH4_AVAILABLE=0
fi

# Helper to check if bash 4+ is available
bash4_available() {
	[[ "${BASH4_AVAILABLE:-0}" -eq 1 ]]
}

# Skip test if bash 4+ is not available (for tests that use bash 4+ syntax)
# Usage: require_bash4 (at start of test)
require_bash4() {
	if ! bash4_available; then
		skip "bash 3 detected - requires bash 4+ (macOS system bash is outdated)"
	fi
}

# Run command with modern bash (use in tests that need bash 4+ features)
# Usage: run_with_modern_bash 'source "$LIB_DIR/log.sh" && log_verbose "test"'
# Usage: require_python_yaml (at start of test); sets PY to a python with PyYAML.
# PyYAML: system python3 on GitHub-hosted runners, the dev venv locally.
require_python_yaml() {
	PY=""
	local candidate
	for candidate in python3 "${PROJECT_ROOT}/.venv/bin/python"; do
		if command -v "${candidate}" >/dev/null 2>&1 && "${candidate}" -c 'import yaml' 2>/dev/null; then
			PY="${candidate}"
			break
		fi
	done
	if [[ -z "${PY}" ]]; then
		# Skipping in CI would hide the whole contract suite.
		if [[ "${CI:-}" == "true" || "${GITHUB_ACTIONS:-}" == "true" ]]; then
			fail "no python3 with PyYAML in CI"
		fi
		skip "no python3 with PyYAML (install the dev extra)"
	fi
}

# Read Renovate-managed runner expectations for workflow contract tests.
load_runner_contract() {
	STANDARD_RUNNER="$(sed -n 's/^STANDARD_RUNNER="\(ubuntu-[0-9][0-9]*\.[0-9][0-9]*\)"$/\1/p' \
		"${PROJECT_ROOT}/scripts/ci/lib/standard-runner.sh")"
	: "${STANDARD_RUNNER:?STANDARD_RUNNER missing from the runner contract}"
	RUNNER_IMAGE_RUNS_ON="\${{ inputs.runner-image || vars.LGTM_CI_RUNNER || '${STANDARD_RUNNER}' }}"
	export STANDARD_RUNNER="${STANDARD_RUNNER}" RUNNER_IMAGE_RUNS_ON="${RUNNER_IMAGE_RUNS_ON}"
}

run_with_modern_bash() {
	if bash4_available; then
		run "$MODERN_BASH" -c "$1"
	else
		skip "requires bash 4+"
	fi
}

# =============================================================================
# Load bats helper libraries
# =============================================================================
# These are loaded via bats-core's built-in support when available
# Fallback paths for local installations

_load_bats_library() {
	local name="$1"
	local paths=(
		# bats-core standard locations
		"${BATS_TEST_DIRNAME}/../../node_modules/bats-${name}/load.bash"
		"${BATS_TEST_DIRNAME}/../../../node_modules/bats-${name}/load.bash"
		# Homebrew on macOS
		"/opt/homebrew/lib/bats-${name}/load.bash"
		"/usr/local/lib/bats-${name}/load.bash"
		# Linux system paths
		"/usr/lib/bats-${name}/load.bash"
		"/usr/share/bats-${name}/load.bash"
		# npm global
		"/usr/local/lib/node_modules/bats-${name}/load.bash"
	)

	for path in "${paths[@]}"; do
		if [[ -f "$path" ]]; then
			# shellcheck disable=SC1090
			source "$path"
			return 0
		fi
	done

	# If library not found, provide stub implementations
	return 1
}

# Load bats-support (provides core test utilities)
if ! _load_bats_library "support"; then
	# Minimal fallback for bats-support (fail function only)
	fail() {
		echo "# $*" >&2
		return 1
	}
fi

# Load bats-assert (provides assertion functions)
if ! _load_bats_library "assert"; then
	# In CI, fail fast - libraries should be installed
	if [[ "${CI:-}" == "true" ]] || [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
		echo "ERROR: bats-assert library not found. Install with the CI workflow." >&2
		exit 1
	fi

	# For local development, provide minimal fallback implementations
	echo "# WARNING: bats-assert not found, using fallback implementations" >&2

	assert_success() {
		if [[ "$status" -ne 0 ]]; then
			echo "# Expected success (exit 0), got exit $status" >&2
			echo "# Output: $output" >&2
			return 1
		fi
	}

	assert_failure() {
		local expected_code="${1:-}"
		if [[ -n "$expected_code" ]]; then
			# Specific exit code requested
			if [[ "$status" -ne "$expected_code" ]]; then
				echo "# Expected exit code $expected_code, got $status" >&2
				echo "# Output: $output" >&2
				return 1
			fi
		else
			# Any non-zero exit code
			if [[ "$status" -eq 0 ]]; then
				echo "# Expected failure (exit != 0), got exit 0" >&2
				echo "# Output: $output" >&2
				return 1
			fi
		fi
	}

	assert_output() {
		local expected
		if [[ "$1" == "--partial" ]]; then
			expected="$2"
			if [[ "$output" != *"$expected"* ]]; then
				echo "# Expected output to contain: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		elif [[ "$1" == "--regexp" ]]; then
			expected="$2"
			if ! [[ "$output" =~ $expected ]]; then
				echo "# Expected output to match regex: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		else
			expected="$1"
			if [[ "$output" != "$expected" ]]; then
				echo "# Expected output: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		fi
	}

	assert_line() {
		local index=""
		local partial=""
		local expected

		# Parse flags
		while [[ $# -gt 1 ]]; do
			case "$1" in
			--index)
				if [[ -z "${2:-}" ]] || ! [[ "$2" =~ ^[0-9]+$ ]]; then
					echo "# assert_line --index requires a numeric argument" >&2
					return 1
				fi
				index="$2"
				shift 2
				;;
			--partial)
				partial=1
				shift
				;;
			*)
				break
				;;
			esac
		done
		if [[ $# -eq 0 ]] || [[ "$1" == --* ]]; then
			echo "# assert_line requires an expected value" >&2
			return 1
		fi
		expected="$1"

		if [[ -n "$index" ]]; then
			# Index-based: check specific line
			local actual_line
			actual_line=$(echo "$output" | sed -n "$((index + 1))p")
			if [[ -n "$partial" ]]; then
				if [[ "$actual_line" != *"$expected"* ]]; then
					echo "# Expected line $index to contain: $expected" >&2
					echo "# Actual line $index: $actual_line" >&2
					echo "# Full output: $output" >&2
					return 1
				fi
			else
				if [[ "$actual_line" != "$expected" ]]; then
					echo "# Expected line $index: $expected" >&2
					echo "# Actual line $index: $actual_line" >&2
					echo "# Full output: $output" >&2
					return 1
				fi
			fi
		elif [[ -n "$partial" ]]; then
			local found=0
			while IFS= read -r line; do
				if [[ "$line" == *"$expected"* ]]; then
					found=1
					break
				fi
			done <<<"$output"
			if [[ $found -eq 0 ]]; then
				echo "# Expected a line containing: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		else
			local found=0
			while IFS= read -r line; do
				if [[ "$line" == "$expected" ]]; then
					found=1
					break
				fi
			done <<<"$output"
			if [[ $found -eq 0 ]]; then
				echo "# Expected line: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		fi
	}

	refute_output() {
		local partial=""
		local expected=""

		if [[ "${1:-}" == "--partial" ]]; then
			partial=1
			expected="${2:-}"
		else
			expected="${1:-}"
		fi

		if [[ -n "$partial" ]] && [[ -n "$expected" ]]; then
			if [[ "$output" == *"$expected"* ]]; then
				echo "# Expected output to NOT contain: $expected" >&2
				echo "# Actual output: $output" >&2
				return 1
			fi
		else
			if [[ -n "$output" ]]; then
				echo "# Expected no output, got: $output" >&2
				return 1
			fi
		fi
	}

	assert_equal() {
		local expected="$1"
		local actual="$2"
		if [[ "$expected" != "$actual" ]]; then
			echo "# Expected: $expected" >&2
			echo "# Actual:   $actual" >&2
			return 1
		fi
	}

	assert() {
		if ! "$@"; then
			echo "# Expected command to succeed: $*" >&2
			return 1
		fi
	}
fi

# Load bats-file (provides file assertion functions)
if ! _load_bats_library "file"; then
	# In CI, fail fast - libraries should be installed
	if [[ "${CI:-}" == "true" ]] || [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
		echo "ERROR: bats-file library not found. Install with the CI workflow." >&2
		exit 1
	fi

	# For local development, provide minimal fallback implementations
	echo "# WARNING: bats-file not found, using fallback implementations" >&2

	assert_file_exists() {
		local file="$1"
		if [[ ! -f "$file" ]]; then
			echo "# Expected file to exist: $file" >&2
			return 1
		fi
	}

	assert_dir_exists() {
		local dir="$1"
		if [[ ! -d "$dir" ]]; then
			echo "# Expected directory to exist: $dir" >&2
			return 1
		fi
	}

	assert_file_not_exists() {
		local file="$1"
		if [[ -f "$file" ]]; then
			echo "# Expected file to NOT exist: $file" >&2
			return 1
		fi
	}

fi

# Override bats-file assert_file_contains: keep the existing regex semantics, but pass
# "--" so patterns that start with "-" are not parsed as grep options.
assert_file_contains() {
	local file="$1"
	local expected="$2"
	if ! grep -qE -- "$expected" "$file" 2>/dev/null; then
		echo "# Expected file '$file' to contain: $expected" >&2
		return 1
	fi
}

assert_file_contains_literal() {
	local file="$1"
	local expected="$2"
	if ! grep -qF -- "$expected" "$file" 2>/dev/null; then
		echo "# Expected file '$file' to contain literal: $expected" >&2
		return 1
	fi
}

# =============================================================================
# Temporary directory management
# =============================================================================

# Setup a temporary directory for the test
# Usage: setup_temp_dir (in setup function)
# Creates BATS_TEST_TMPDIR that is auto-cleaned in teardown
setup_temp_dir() {
	BATS_TEST_TMPDIR=$(mktemp -d "${TMPDIR:-/tmp}/bats-test.XXXXXXXXXX")
	export BATS_TEST_TMPDIR
}

# Teardown temporary directory
# Usage: teardown_temp_dir (in teardown function)
teardown_temp_dir() {
	if [[ -n "${BATS_TEST_TMPDIR:-}" ]] && [[ -d "$BATS_TEST_TMPDIR" ]]; then
		rm -rf "$BATS_TEST_TMPDIR"
	fi
}

# =============================================================================
# CI step isolation (#1531)
# =============================================================================

# Variables a CI step exports that run-bats-tests.sh, the results.v1 helpers
# and the shard completion checker read. A sharded coverage job runs these
# tests inside its own run-coverage step, which exports COVERAGE_DIR as the
# absolute path of the job's real coverage-report, plus SHARD_*, GITHUB_*
# and more; a test that inherits them reads and writes the real job's files
# (it once wrote shard-complete.json into the real coverage-report).
LGTM_CI_STEP_ENV_VARS=(
	STEP BATS_VERSION BATS_CORE_COMMIT KCOV_VERSION KCOV_COMMIT
	TEST_PATH TEST_FILTER PARALLEL SHARD_INDEX SHARD_TOTAL SHARD_PLAN WORKING_DIRECTORY
	BATS_DURATIONS_FILE GITHUB_WORKSPACE
	COVERAGE_DIR KCOV_SUITE_TIMEOUT_MINUTES COVERAGE_INCLUDE_PATHS
	COVERAGE_ON_EMPTY COVERAGE_PERCENT COVERAGE_THRESHOLD
	COVERAGE_LINES COVERAGE_BRANCHES COVERAGE_FUNCTIONS
	SHARD_ARTIFACTS_DIR EXPECTED_SHARDS SHARD_MANIFEST_DIR SHARD_COVERAGE_DIR
	SHARD_ARTIFACTS_DOWNLOAD_OUTCOME SHARD_ARTIFACTS_PATTERN
	SHARD_COVERAGE_DOWNLOAD_OUTCOME SHARD_COVERAGE_PATTERN
	MERGED_COVERAGE_FILE EXIT_CODE INTERRUPTED RESULTS_OUTPUT
	RESULTS_INCOMPLETE RESULTS_TAP_PLANNED RESULTS_TAP_REPORTED RESULTS_TOOL
	RESULTS_RUNNER RESULTS_SOURCE_VERSION RESULTS_PARSE_STATUS RESULTS_STATUS
	RESULTS_ARTIFACTS MATRIX_KEY MATRIX_VALUE TESTS_PASSED TESTS_FAILED
	TESTS_SKIPPED TESTS_TOTAL TESTS_DURATION_MS LGTM_CI_TOOLING_SHA
	GITHUB_RUN_ID GITHUB_RUN_ATTEMPT GITHUB_SHA GITHUB_OUTPUT
	GITHUB_STEP_SUMMARY TIMEOUT_MOCK_EXIT RESULTS_V1_SCHEMA
	BATS_INSTALL_NO_SUDO BATS_INSTALL_PREFIX BATS_INSTALL_SRC
)

# Unset every CI step variable above, then point the outputs at temp files.
# Tests set the inputs they need explicitly.
# Usage: scrub_ci_step_env (in setup, after setup_temp_dir)
scrub_ci_step_env() {
	local name
	for name in "${LGTM_CI_STEP_ENV_VARS[@]}"; do
		unset "$name"
	done
	export GITHUB_OUTPUT="$BATS_TEST_TMPDIR/github_output"
	export GITHUB_STEP_SUMMARY="$BATS_TEST_TMPDIR/step_summary"
	: >"$GITHUB_OUTPUT"
	: >"$GITHUB_STEP_SUMMARY"
}

# kcov traces a nested bash through the variables it injects: its preamble in
# BASH_ENV, the trace descriptor in BASH_XTRACEFD and KCOV_BASH_XTRACEFD, its
# exec redirector in LD_PRELOAD, and KCOV_BASH_USE_DEBUG_TRAP (the same set
# tests/bats/integration/test_kcov_bash_coverage.bats removes to isolate its
# own collector). A test that runs a script under `env -i` drops them, so the
# script is never measured (#1672: verify-harden-runner-agent.sh,
# recheck-harden-runner-agent.sh and egress-profile-notice.sh stood at 0%).
# This fills KCOV_TRACE_ENV with NAME=value for each one that is set, but only
# while kcov is collecting: KCOV_BASH_XTRACEFD, which only kcov sets, must hold
# a file descriptor number. Outside kcov the list stays empty, so a developer's
# own BASH_ENV or LD_PRELOAD never reaches the script and `env -i` isolates the
# test as before.
# Usage: kcov_trace_env (in setup), then run env -i "${KCOV_TRACE_ENV[@]}" ...
kcov_trace_env() {
	local name
	KCOV_TRACE_ENV=()
	[[ "${KCOV_BASH_XTRACEFD:-}" =~ ^[0-9]+$ ]] || return 0
	for name in BASH_ENV BASH_XTRACEFD KCOV_BASH_XTRACEFD LD_PRELOAD KCOV_BASH_USE_DEBUG_TRAP; do
		if [[ -n "${!name+set}" ]]; then
			KCOV_TRACE_ENV+=("${name}=${!name}")
		fi
	done
}

# Print "<dir> <checksum|absent>" for the real shard-complete.json of the
# repository's coverage-report and of an inherited COVERAGE_DIR.
_real_manifest_state() {
	local dir
	for dir in "$PROJECT_ROOT/coverage-report" ${LGTM_CI_INHERITED_COVERAGE_DIR:+"$LGTM_CI_INHERITED_COVERAGE_DIR"}; do
		if [[ -f "$dir/shard-complete.json" ]]; then
			printf '%s %s\n' "$dir" "$(cksum <"$dir/shard-complete.json")"
		else
			printf '%s absent\n' "$dir"
		fi
	done
}

# Snapshot the real manifests before a file's tests run (in setup_file).
snapshot_real_manifests() {
	export LGTM_CI_INHERITED_COVERAGE_DIR="${COVERAGE_DIR:-}"
	export LGTM_CI_MANIFEST_SNAPSHOT="$BATS_FILE_TMPDIR/real-manifests"
	_real_manifest_state >"$LGTM_CI_MANIFEST_SNAPSHOT"
}

# Fail when a test created, changed or removed a real shard-complete.json
# (in teardown_file).
assert_real_manifests_untouched() {
	local now
	now="$(_real_manifest_state)"
	if [[ "$now" != "$(cat "$LGTM_CI_MANIFEST_SNAPSHOT")" ]]; then
		echo "a test touched a real shard-complete.json:" >&2
		diff <(cat "$LGTM_CI_MANIFEST_SNAPSHOT") <(printf '%s\n' "$now") >&2
		return 1
	fi
}

# =============================================================================
# Library sourcing utilities
# =============================================================================

# Source a library file with clean environment
# Usage: source_lib "log.sh"
# Usage: source_lib "github/output.sh"
source_lib() {
	local lib_path="$1"

	# Handle both absolute and relative paths
	if [[ "$lib_path" = /* ]]; then
		# Absolute path
		# shellcheck disable=SC1090
		source "$lib_path"
	else
		# Relative to LIB_DIR
		# shellcheck disable=SC1090
		source "${LIB_DIR}/${lib_path}"
	fi
}

# Reset library load guards to allow re-sourcing
# Usage: reset_lib_guards
#
# NOTE: The library guard variables are declared readonly, which means they
# cannot be unset within the same process. This function is a NO-OP that exists
# for documentation purposes.
#
# To test library re-sourcing behavior, use subshell isolation instead:
#   run bash -c 'source "$LIB_DIR/log.sh" && ...'
#
# Each subshell starts with a fresh environment where guards are not set.
reset_lib_guards() {
	# The following guards are readonly and cannot be unset in-process:
	# - _LGTM_CI_LOG_LOADED
	# - _LGTM_CI_PLATFORM_LOADED
	# - _LGTM_CI_FS_LOADED
	# - _LGTM_CI_GIT_LOADED
	# - _LGTM_CI_GITHUB_OUTPUT_LOADED
	# - _RELEASE_VERSION_LOADED
	# - _LGTM_CI_NETWORK_CHECKSUM_LOADED
	#
	# Use subshell isolation (bash -c '...') in tests that need fresh state.
	:
}

# =============================================================================
# Test isolation helpers
# =============================================================================

# Run a command capturing both stdout and stderr
# Usage: run_capture_all command args...
# Sets: output (combined), stdout, stderr, status
run_capture_all() {
	local tmp_stdout tmp_stderr
	tmp_stdout=$(mktemp)
	tmp_stderr=$(mktemp)

	set +e
	"$@" >"$tmp_stdout" 2>"$tmp_stderr"
	status=$?
	set -e

	stdout=$(cat "$tmp_stdout")
	stderr=$(cat "$tmp_stderr")
	output="${stdout}${stderr}"

	rm -f "$tmp_stdout" "$tmp_stderr"
}

# =============================================================================
# Assertion helpers
# =============================================================================

# Assert that a function is exported
# Usage: assert_function_exported "log_info"
assert_function_exported() {
	local func_name="$1"
	if ! declare -F "$func_name" &>/dev/null; then
		echo "# Function not defined: $func_name" >&2
		return 1
	fi
	# Check if exported (visible in subshell)
	if ! bash -c "declare -F $func_name" &>/dev/null; then
		echo "# Function not exported: $func_name" >&2
		return 1
	fi
}

# Assert that a variable is set and readonly
# Usage: assert_readonly_var "LGTM_CI_RED"
assert_readonly_var() {
	local var_name="$1"
	if ! declare -p "$var_name" &>/dev/null; then
		echo "# Variable not defined: $var_name" >&2
		return 1
	fi
	# Use regex to ensure -r is in the flags field (e.g., "declare -r" or "declare -xr")
	# This avoids false positives from values/names containing "-r"
	if [[ ! "$(declare -p "$var_name")" =~ ^declare\ -[^[:space:]]*r ]]; then
		echo "# Variable not readonly: $var_name" >&2
		return 1
	fi
}

# Assert harden → repository → tooling → resolve/cah step order (#412 egress
# contract). Harden must be first so step-security main applies the allowlist
# before checkout. Also accepts the checkout-and-harden composite form (#379)
# after the tooling bootstrap.
# Usage: egress_tooling_checkout_order_ok "$workflow" [job-name]
egress_tooling_checkout_order_ok() {
	local workflow="$1"
	local job="${2:-}"
	awk -v job="$job" '
		function active_job() {
			return job == "" || in_job
		}
		job != "" && $0 ~ "^  " job ":" {
			in_job = 1
			in_steps = 0
			repo = tooling = resolve = harden = cah = 0
			next
		}
		job != "" && in_job && /^  [a-zA-Z0-9_-]+:/ && $0 !~ "^  " job ":" {
			in_job = 0
			in_steps = 0
		}
		active_job() && /^    steps:/ { in_steps = 1 }
		active_job() && in_steps && /^      - name: Checkout repository/ { repo = NR }
		active_job() && in_steps && /^      - name: Checkout lgtm-ci/ {
			if (tooling == 0 || NR < tooling) {
				tooling = NR
			}
		}
		active_job() && in_steps && /^      - name: Checkout and harden/ { cah = NR }
		active_job() && in_steps && /^      - name: Resolve egress allowlist/ { resolve = NR }
		active_job() && in_steps && /^      - name: Harden runner/ { harden = NR }
		END {
			if (harden > 0) {
				ok = (harden > 0 && repo > 0 && tooling > 0 && harden < repo && repo < tooling)
				if (cah > 0) {
					ok = ok && tooling < cah
				}
				if (resolve > 0) {
					ok = ok && tooling < resolve
				}
				exit !ok
			}
			# Legacy: no direct harden step (cah embeds harden).
			if (cah > 0) {
				exit !(repo > 0 && tooling > 0 && repo < tooling && tooling < cah)
			}
			exit 1
		}
	' "$workflow"
}

# Assert exit code
# Usage: assert_exit_code 0
assert_exit_code() {
	local expected="$1"
	if [[ "$status" -ne "$expected" ]]; then
		echo "# Expected exit code $expected, got $status" >&2
		echo "# Output: $output" >&2
		return 1
	fi
}
