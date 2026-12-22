#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate the package-manager inputs of reusable-test-python.yml (#1982)
#
# Source of truth for the inline "Validate package-manager inputs" step, the
# only step of the reusable's validate-inputs job. That job has
# permissions: {} and no action, checkout or secret, and prepare waits for
# it, so a rejected input stops the run before any job reads a credential,
# harden-runner's github.token agent download included. It carries a
# generated copy because nothing is on disk there:
# scripts/ci/bootstrap/sync_inline_blocks.py copies the lines between the
# markers below into the workflow and fails CI on drift. Keep the body
# self-contained (bash builtins only).
#
# The rules match setup-python.sh's validate step (scripts/ci/lib/python/
# pm.sh), with one difference: the input defaults to uv, so an empty value
# here is an explicit empty, which a missing caller expression produces.
# It exits 2, never choosing uv in its place. Each of these exits 2:
#   - package-manager other than uv, pipenv or poetry (empty, auto, any
#     case or whitespace variant);
#   - any non-empty extras with pipenv or poetry, separators and blanks
#     included;
#   - cache-mode other than read-write, restore-only or off, and
#     restore-only or off with uv.
# On success it writes the output package-manager.
#
# Environment variables (each from the step's env:, never interpolated):
#   PYTHON_PACKAGE_MANAGER - inputs.package-manager
#   EXTRAS                 - inputs.extras
#   CACHE_MODE             - inputs.cache-mode
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin validate-python-pm-inputs
# refuse TITLE MESSAGE...: the message words joined by spaces.
refuse() {
  printf '::error title=%s::%s\n' "$1" "${*:2}" >&2
  exit 2
}
manager="${PYTHON_PACKAGE_MANAGER-}"
mode="${CACHE_MODE-}"
unsupported="Unsupported package manager"
case "$manager" in
  uv | pipenv | poetry) ;;
  "") refuse "$unsupported" "package-manager is empty; omit it for uv or name uv, pipenv or poetry" ;;
  auto)
    refuse "$unsupported" "package-manager: auto is not supported;" \
      "name the manager that owns the lockfile (uv, pipenv, poetry)"
    ;;
  *)
    refuse "$unsupported" \
      "Unsupported Python package manager: $(printf '%q' "$manager") (expected uv, pipenv, poetry)"
    ;;
esac
if [[ "$manager" != uv && -n "${EXTRAS-}" ]]; then
  refuse "Extras not supported" "install-extras is uv-only;" \
    "with package-manager: ${manager} put the packages in the lockfile instead"
fi
case "$mode" in
  read-write) ;;
  restore-only | off)
    [[ "$manager" != uv ]] ||
      refuse "Invalid cache-mode" "cache-mode ${mode} needs package-manager pipenv or poetry;" \
        "omit cache-mode for uv"
    ;;
  *)
    refuse "Invalid cache-mode" \
      "cache-mode must be read-write, restore-only or off, got $(printf '%q' "$mode")"
    ;;
esac
printf 'package-manager=%s\n' "$manager" >> "$GITHUB_OUTPUT"
# lgtm-ci-inline:end validate-python-pm-inputs
