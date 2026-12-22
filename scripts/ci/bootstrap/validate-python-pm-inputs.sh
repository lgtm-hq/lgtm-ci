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
#   - any non-empty extras with pipenv, separators and blanks included
#     (pipenv sync has no extras flag);
#   - an extra that is not an extra name (letters, digits, ".", "_" and
#     "-", starting and ending with a letter or digit, so never a flag)
#     with uv or poetry, and with poetry an empty element too. uv's value
#     is split as its deps step always split it (first line, spaces
#     removed, blank elements skipped); py_pm_extras in pm.sh is the same
#     rule for the install;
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
# extra_ok NAME: true for a PEP 508 extra name, in ASCII whatever the locale.
extra_ok() {
  local LC_ALL=C
  [[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$ ]]
}
extras="${EXTRAS-}"
names=()
if [[ -n "$extras" && "$manager" == pipenv ]]; then
  refuse "Extras not supported" "package-manager: pipenv takes no extras:" \
    "pipenv sync has no extras flag. Declare the extra on the dependency's entry in the Pipfile" \
    '(requests = {version = "*", extras = ["socks"]}), run pipenv lock, and leave extras empty'
elif [[ -n "$extras" && "$manager" == uv ]]; then
  IFS=',' read -ra items <<< "$extras"
  for item in ${items[@]+"${items[@]}"}; do
    item="${item// /}"
    [[ -z "$item" ]] || names+=("$item")
  done
elif [[ -n "$extras" ]]; then
  rest="${extras},"
  while [[ -n "$rest" ]]; do
    item="${rest%%,*}"
    rest="${rest#*,}"
    item="${item#"${item%%[! ]*}"}"
    names+=("${item%"${item##*[! ]}"}")
  done
fi
for item in ${names[@]+"${names[@]}"}; do
  [[ -n "$item" ]] ||
    refuse "Invalid extras" "extras has an empty element (a leading, trailing or doubled comma," \
      "or only blanks); with package-manager: ${manager} name each extra once, separated by commas"
  if ! extra_ok "$item"; then
    shown="$(printf '%q' "$item")"
    refuse "Invalid extras" "${shown//%/%25} is not an extra name: use letters, digits," \
      '".", "_" and "-", starting and ending with a letter or digit'
  fi
done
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
