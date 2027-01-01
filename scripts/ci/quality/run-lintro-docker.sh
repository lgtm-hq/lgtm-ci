#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run lintro chk/fmt via full ghcr.io/lgtm-hq/py-lintro image (lintro-tools stack).
#
# Required environment variables:
#   STEP           check | format
#   LINTRO_IMAGE   Pinned reference (e.g. ghcr.io/lgtm-hq/py-lintro@sha256:...)
#
# Optional environment variables:
#   LINTRO_DEFAULT_IMAGE  Pinned input default for exact source comparison
#   TOOLS          Comma-separated list passed to lintro --tools (empty = all)
#   TOOL_OPTIONS   Comma-separated lintro --tool-options (check only; empty = none)
#   FAIL_ON_ERROR  true|false (default: true) — only for STEP=check
#   WORKSPACE      Absolute path to mount at /code (default: current directory)
#   OUTPUT_LOG     Log path for STEP=check tee (default: chk-output.txt)
#   MAP_HOST_USER  true|false — map host UID/GID via docker --user (default: true
#                  when GITHUB_ACTIONS=true, otherwise unset/false)
#   SEMGREP_ENABLE_VERSION_CHECK
#                  1|0 (default: 1) — forwarded into the container. Semgrep's
#                  update check turns `semgrep --version` into a network round
#                  trip that can hang past lintro's version-check timeout; 0
#                  disables the check and skips that request entirely
#                  (lgtm-hq/py-lintro#2521).
#   MYPY_CACHE_HOST_DIR
#                  Absolute host directory that holds mypy's incremental cache
#                  (STEP=check only; empty = none). Created if missing, mounted
#                  at /lintro-cache/mypy and exported as MYPY_CACHE_DIR, which
#                  overrides any configured cache_dir. Without it every
#                  container run type-checks the whole tree cold (#1955).
#
# GITHUB_ACTIONS=true is forwarded into the container when set, so lintro
# auto-emits .lintro/artifacts/{sarif,json}/ alongside the console output.

set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
	cat <<'EOF'
run-lintro-docker.sh — run lintro inside the full py-lintro container.

Requires: STEP=check|format, LINTRO_IMAGE=ghcr.io/lgtm-hq/py-lintro@sha256:...

Optional: TOOLS, TOOL_OPTIONS, FAIL_ON_ERROR, WORKSPACE, OUTPUT_LOG, MAP_HOST_USER,
          SEMGREP_ENABLE_VERSION_CHECK, MYPY_CACHE_HOST_DIR

MAP_HOST_USER defaults to true on GitHub Actions so the workspace mount is writable.
Local runs omit --user so the py-lintro entrypoint can gosu to the mount owner.

Matches https://github.com/lgtm-hq/py-lintro documented docker invocation.
EOF
	exit 0
fi

: "${STEP:?STEP is required (check or format)}"
: "${LINTRO_IMAGE:?LINTRO_IMAGE is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
LIB_DIR="$SCRIPT_DIR/../lib"

if [[ -f "$LIB_DIR/log.sh" ]]; then
	# shellcheck source=../lib/log.sh
	source "$LIB_DIR/log.sh"
else
	log_info() { echo "[INFO] $*"; }
	log_error() { echo "[ERROR] $*" >&2; }
	log_success() { echo "[SUCCESS] $*"; }
fi

: "${TOOLS:=}"
: "${LGTM_CI_TOOL_OPTIONS=${TOOL_OPTIONS:-}}"
: "${FAIL_ON_ERROR:=true}"
: "${LGTM_CI_WORKSPACE=${WORKSPACE:-}}"
: "${LGTM_CI_OUTPUT_LOG=${OUTPUT_LOG:-chk-output.txt}}"
: "${LGTM_CI_MAP_HOST_USER=${MAP_HOST_USER:-}}"
: "${MYPY_CACHE_HOST_DIR:=}"
if [[ -z "${LGTM_CI_MAP_HOST_USER}" ]] && [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
	LGTM_CI_MAP_HOST_USER=true
fi

# shellcheck source=../lib/lintro-summary.sh
source "$LIB_DIR/lintro-summary.sh"
lintro_pull_image "$LINTRO_IMAGE" "${LINTRO_DEFAULT_IMAGE:-}"

# MAP_HOST_USER=true (default on GitHub Actions) maps the host UID/GID so bun install
# and tool caches can write to the mounted checkout. Local runs omit --user so the
# py-lintro entrypoint can start as root, adjust PATH, then gosu to the mount owner.
declare -a docker_args=(
	docker run --rm
	-e HOME=/tmp
	-e LINTRO_AUTO_INSTALL_DEPS=1
	-e SEMGREP_ENABLE_VERSION_CHECK="${SEMGREP_ENABLE_VERSION_CHECK:-1}"
	-v "${LGTM_CI_WORKSPACE:-$(pwd)}:/code"
	-w /code
)
# lintro auto-emits its side-channel artifacts (SARIF for Code Scanning, and
# the JSON report the timeout classifier reads) only when it detects
# GITHUB_ACTIONS=true. That variable belongs to the runner, not the container,
# so without this passthrough .lintro/artifacts/json/results.json is never
# written and the classifier silently degrades to its fail-closed verdict.
# The alternative side channel — execution.artifacts in .lintro-config.yaml —
# lives in the caller's repository, which a reusable workflow must not rewrite.
if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
	docker_args+=(-e GITHUB_ACTIONS=true)
fi
if [[ "${LGTM_CI_MAP_HOST_USER}" == "true" ]]; then
	docker_args+=(--user "$(id -u):$(id -g)")
fi
# A fresh container on a fresh checkout throws mypy's .mypy_cache away, so a
# full-repo check runs cold every time and its wall time tracks runner speed
# (97-182s on hosted runners vs about 1s warm; #1955). The caller persists this
# directory between runs (actions/cache); it is created here, before docker
# run, so it belongs to the runner user rather than root and the --user-mapped
# container can write to it. Code running in the container can change the
# cache, so only a trusted default-branch push should persist it.
MYPY_CACHE_CONTAINER_DIR=/lintro-cache/mypy
if [[ "$STEP" == "check" ]] && [[ -n "${MYPY_CACHE_HOST_DIR}" ]]; then
	if [[ "${MYPY_CACHE_HOST_DIR}" != /* ]]; then
		log_error "MYPY_CACHE_HOST_DIR must be an absolute path"
		exit 2
	fi
	mkdir -p -- "${MYPY_CACHE_HOST_DIR}"
	docker_args+=(
		-v "${MYPY_CACHE_HOST_DIR}:${MYPY_CACHE_CONTAINER_DIR}"
		-e MYPY_CACHE_DIR="${MYPY_CACHE_CONTAINER_DIR}"
	)
fi
docker_args+=("${LINTRO_IMAGE}")

declare -a lintro_args=()

case "$STEP" in
check)
	lintro_args+=(chk)
	if [[ -n "$TOOLS" ]]; then
		lintro_args+=(--tools "${TOOLS}")
	fi
	if [[ -n "$LGTM_CI_TOOL_OPTIONS" ]]; then
		lintro_args+=(--tool-options "${LGTM_CI_TOOL_OPTIONS}")
	fi
	lintro_args+=(. --output-format grid)
	log_info "Running lintro check in container..."
	set +e
	set -o pipefail
	"${docker_args[@]}" "${lintro_args[@]}" 2>&1 | tee "${LGTM_CI_OUTPUT_LOG}"
	DOCKER_EC="${PIPESTATUS[0]}"
	TEE_EC="${PIPESTATUS[1]:-0}"
	if [[ "${TEE_EC}" -ne 0 ]]; then
		log_error "tee failed (exit ${TEE_EC}) while writing ${LGTM_CI_OUTPUT_LOG}"
	fi
	if [[ "${DOCKER_EC}" -ne 0 ]]; then
		EXIT_CODE="${DOCKER_EC}"
	elif [[ "${TEE_EC}" -ne 0 ]]; then
		EXIT_CODE="${TEE_EC}"
	else
		EXIT_CODE=0
	fi
	set +o pipefail
	set -e
	;;
format)
	lintro_args+=(fmt)
	if [[ -n "$TOOLS" ]]; then
		lintro_args+=(--tools "${TOOLS}")
	fi
	lintro_args+=(.)
	log_info "Running lintro format in container..."
	set +e
	"${docker_args[@]}" "${lintro_args[@]}"
	EXIT_CODE=$?
	set -e
	;;
*)
	log_error "STEP must be check or format, got: ${STEP}"
	exit 2
	;;
esac

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
	{
		printf '%s\n' "exit-code=${EXIT_CODE}"
		if [[ "${EXIT_CODE}" -eq 0 ]]; then
			echo "status=passed"
		else
			echo "status=failed"
		fi
	} >>"${GITHUB_OUTPUT}"
fi

if [[ "${EXIT_CODE}" -eq 0 ]]; then
	log_success "Lintro ${STEP} completed successfully"
else
	log_error "Lintro ${STEP} failed with exit code ${EXIT_CODE}"
	if [[ "${STEP}" == "check" ]] && [[ "${FAIL_ON_ERROR}" == "true" ]]; then
		exit "${EXIT_CODE}"
	fi
	if [[ "${STEP}" == "format" ]]; then
		exit "${EXIT_CODE}"
	fi
fi
