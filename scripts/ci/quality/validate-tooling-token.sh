#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail when a reusable workflow mishandles the optional tooling token (#1451).
#
# Usage: bash scripts/ci/quality/validate-tooling-token.sh
#
# Thin entry point: the rules live in validate_tooling_token.py next to this
# file. WORKFLOWS_DIR and ACTIONS_DIR override the defaults.
#
# Environment:
#   PYTHON (optional) interpreter with PyYAML; default python3, or this
#          checkout's .venv when python3 lacks PyYAML;
#          3.11 or newer (lib/python.sh; exit 69 without one)
#   LGTM_CI_TOOLING_PIN_SCOPE (optional) `global` (default, also when unset or
#          empty) or `tooling`, the narrowed pin rule for a repository that
#          keeps its own workflows beside generated copies (#1829). Refused
#          (exit 2) when the tooling checks its own repository (REPO_ROOT is
#          this checkout), so the tooling's own check is always global.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKOUT_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
if [[ -z "${REPO_ROOT:-}" ]]; then
	REPO_ROOT="${CHECKOUT_ROOT}"
fi

if [[ "${LGTM_CI_TOOLING_PIN_SCOPE:-}" == "tooling" ]]; then
	checked="$(cd "${REPO_ROOT}" && pwd -P)"
	tooling="$(cd "${CHECKOUT_ROOT}" && pwd -P)"
	if [[ "${checked}" == "${tooling}" ]]; then
		echo "ERROR: LGTM_CI_TOOLING_PIN_SCOPE=tooling is refused when the tooling checks its own repository; its own pins are always held by the global rule" >&2
		exit 2
	fi
fi

if [[ -z "${PYTHON:-}" ]]; then
	PYTHON=python3
	if ! "${PYTHON}" -c 'import yaml' 2>/dev/null && [[ -x "${CHECKOUT_ROOT}/.venv/bin/python" ]]; then
		PYTHON="${CHECKOUT_ROOT}/.venv/bin/python"
	fi
fi

args=(
	--workflows-dir "${WORKFLOWS_DIR:-${REPO_ROOT}/.github/workflows}"
	--actions-dir "${ACTIONS_DIR:-${REPO_ROOT}/.github/actions}"
)

# shellcheck source=../lib/python.sh
source "${SCRIPT_DIR}/../lib/python.sh"
run_python "${SCRIPT_DIR}/validate_tooling_token.py" "${args[@]}"
