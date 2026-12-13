#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Steps of the Playwright Python self-test workflow (#1800)
#
# .github/workflows/playwright-python-self-test.yml installs the playwright
# PyPI package into a virtual environment, runs the install-playwright-browsers
# action with a Python launcher, then calls this script to check the result.
#
# Required environment variables:
#   STEP - venv | assert | launch
#     venv   - create .venv in the working directory and install
#              tests/fixtures/playwright-python/requirements.txt (hash-pinned)
#     assert - fail unless DEPS_FELL_BACK is 0: the system packages went
#              through the shared apt helper, not a Playwright fallback
#     launch - launch the installed Chromium once
#               (tests/fixtures/playwright-python/launch_chromium.py)
#
# Optional environment variables:
#   DEPS_FELL_BACK - the action's deps-fell-back output (assert)

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

: "${STEP:?STEP is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
FIXTURE_DIR="$REPO_ROOT/tests/fixtures/playwright-python"
# shellcheck source=../lib/actions.sh
source "$SCRIPT_DIR/../lib/actions.sh"

case "$STEP" in
venv)
	python3 -m venv .venv
	# verified-by: pip --require-hashes checks every wheel against the hashes in the committed requirements.txt
	.venv/bin/python -m pip install --disable-pip-version-check --no-input \
		--require-hashes --only-binary=:all: -r "$FIXTURE_DIR/requirements.txt"
	.venv/bin/python -m playwright --version
	;;

assert)
	if [[ "${DEPS_FELL_BACK:-}" != "0" ]]; then
		github_annotation "::error title=Playwright system packages::expected PLAYWRIGHT_DEPS_FELL_BACK=0 (system packages through the shared apt helper), got '${DEPS_FELL_BACK:-}'" >&2
		exit 1
	fi
	log_success "Playwright system packages went through the shared apt helper (PLAYWRIGHT_DEPS_FELL_BACK=0)"
	;;

launch)
	.venv/bin/python "$FIXTURE_DIR/launch_chromium.py"
	;;

*)
	die_unknown_step "$STEP"
	;;
esac
