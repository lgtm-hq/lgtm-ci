#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Validate the version-update-hook inputs of the version-PR reusable (#1753)
#
# Source of truth for the inline "Validate version update hook inputs" step
# of reusable-release-version-pr.yml. It runs twice: in `prepare`, right
# after the harden-runner checks and before the App token is minted or any
# caller-dependent step runs, and in `version-update-hook`, before its
# checkout. Both steps run only when a hook input differs from its default.
#
# The step runs before any checkout, so it cannot call this file: it carries
# a generated copy. scripts/ci/bootstrap/sync_inline_blocks.py copies the
# lines between the markers below into the workflow and fails CI on drift.
# Keep the body self-contained (bash builtins only).
#
# What it refuses (each a red step with a ::error title):
#   - any hook input when no version-update-script is configured;
#   - hook-allowed-endpoints: anything but exact entries of the approved list
#     (APPROVED_HOOK_ENDPOINTS, rendered from egress_hook_approved_endpoints in
#     scripts/ci/lib/egress/presets.sh), separated by spaces, tabs or newlines.
#     Wildcards, IP literals, ports other than 443, schemes, paths, userinfo,
#     non-canonical spellings, duplicates, control characters, more entries
#     than the list holds and input over 512 bytes are named in the error;
#   - hook-allowed-endpoints on a runner where block mode is not enforced
#     (anything but GitHub-hosted Linux), and without hook-allowed-paths.
#     When the caller opted out of blocking (EGRESS_POLICY audit, from
#     LGTM_CI_EGRESS_POLICY, #1790, owner decision of 2026-12-11) the host
#     list is not enforced on any runner: the runner is not refused and a
#     warning says so. The host checks, hook-allowed-paths and the diff caps
#     still apply;
#   - hook-allowed-paths entries that are not exact repository-relative file
#     paths: one per line, characters A-Z a-z 0-9 . _ - + @ = , ~ and /, no
#     empty, `.` or `..` segment, no leading or trailing slash, nothing under
#     .github, .git or .lgtm-ci-tooling, no .gitattributes or .gitmodules, no
#     duplicates, at most 500 entries;
#   - a hook-allowed-endpoints or hook-allowed-paths that is supplied (not
#     empty) but holds no entry, for example only whitespace or blank lines;
#   - hook-max-diff-bytes outside 1..16777216 and hook-max-diff-files outside
#     1..500, or either not a plain decimal integer. Empty means the default
#     (4194304 bytes, 50 files), applied only when a cap is enforced;
#   - hook-bun-version or hook-node-version that is not an exact X.Y.Z, both
#     Bun inputs at once, and a hook-bun-version-file that is not a relative
#     path to a file setup-bun reads (package.json, .bun-version,
#     .tool-versions, .bumrc). The file itself is checked after checkout by
#     scripts/ci/release/check-hook-version-file.sh.
#
# Environment variables (each from the step's env:, never interpolated):
#   VERSION_UPDATE_SCRIPT   - inputs.version-update-script
#   APPROVED_HOOK_ENDPOINTS - env.LGTM_CI_EGRESS_HOOK_APPROVED
#   HOOK_ALLOWED_ENDPOINTS  - inputs.hook-allowed-endpoints
#   HOOK_ALLOWED_PATHS      - inputs.hook-allowed-paths
#   HOOK_MAX_DIFF_BYTES     - inputs.hook-max-diff-bytes
#   HOOK_MAX_DIFF_FILES     - inputs.hook-max-diff-files
#   HOOK_BUN_VERSION        - inputs.hook-bun-version
#   HOOK_BUN_VERSION_FILE   - inputs.hook-bun-version-file
#   HOOK_NODE_VERSION       - inputs.hook-node-version
#   EGRESS_POLICY           - the job's effective egress policy (block or audit)
#   RUNNER_ENVIRONMENT, RUNNER_OS - set by the runner
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin validate-hook-inputs
# Byte semantics for ${#x} and the character classes below.
LC_ALL=C
refuse() {
  printf '::error title=%s::%s\n' "$1" "$2"
  exit 1
}
hosts="${HOOK_ALLOWED_ENDPOINTS:-}"
paths="${HOOK_ALLOWED_PATHS:-}"
bun="${HOOK_BUN_VERSION:-}"
bun_file="${HOOK_BUN_VERSION_FILE:-}"
node="${HOOK_NODE_VERSION:-}"
max_bytes="${HOOK_MAX_DIFF_BYTES:-}"
max_files="${HOOK_MAX_DIFF_FILES:-}"
version_re='^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})$'
path_re='^[A-Za-z0-9._+@=,~-]+(/[A-Za-z0-9._+@=,~-]+)*$'
host_re='^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+:443$'
control_re=$'[^ -~\t\n]'
# A path check shared by the path list and the Bun version file. Prints the
# reason and returns 1 when the path is refused.
path_problem() {
  local path="$1" lower
  lower="${path,,}"
  if [[ ! "$path" =~ $path_re ]]; then
    printf '%s' "not an exact relative file path (A-Z a-z 0-9 . _ - + @ = , ~ /)"
  elif [[ "/$path/" == */./* || "/$path/" == */../* ]]; then
    printf '%s' "has a . or .. segment"
  elif [[ "$lower" == .github/* || "$lower" == .git/* || "$lower" == .lgtm-ci-tooling/* ]]; then
    printf '%s' "is under .github, .git or .lgtm-ci-tooling"
  elif [[ "${lower##*/}" == .gitattributes || "${lower##*/}" == .gitmodules ]]; then
    printf '%s' "is git configuration (.gitattributes, .gitmodules)"
  else
    return 0
  fi
  return 1
}

set_inputs=()
[[ -z "$hosts" ]] || set_inputs+=(hook-allowed-endpoints)
[[ -z "$paths" ]] || set_inputs+=(hook-allowed-paths)
[[ -z "$bun" ]] || set_inputs+=(hook-bun-version)
[[ -z "$bun_file" ]] || set_inputs+=(hook-bun-version-file)
[[ -z "$node" ]] || set_inputs+=(hook-node-version)
if [[ -z "${VERSION_UPDATE_SCRIPT:-}" && "${#set_inputs[@]}" -gt 0 ]]; then
  refuse "hook inputs without a hook" \
    "${set_inputs[*]} only apply to the version-update-hook job; set version-update-script or remove them"
fi

if [[ -n "$max_bytes" ]] && { [[ ! "$max_bytes" =~ ^[1-9][0-9]{0,7}$ ]] || ((max_bytes > 16777216)); }; then
  refuse "hook-max-diff-bytes refused" \
    "'${max_bytes}' is not an integer from 1 to 16777216 (16 MiB)"
fi
if [[ -n "$max_files" ]] && { [[ ! "$max_files" =~ ^[1-9][0-9]{0,2}$ ]] || ((max_files > 500)); }; then
  refuse "hook-max-diff-files refused" "'${max_files}' is not an integer from 1 to 500"
fi

if [[ -n "$bun" && -n "$bun_file" ]]; then
  refuse "hook-bun-version refused" "set hook-bun-version or hook-bun-version-file, not both"
fi
[[ -z "$bun" || "$bun" =~ $version_re ]] ||
  refuse "hook-bun-version refused" "'${bun}' is not an exact version X.Y.Z"
[[ -z "$node" || "$node" =~ $version_re ]] ||
  refuse "hook-node-version refused" "'${node}' is not an exact version X.Y.Z"
if [[ -n "$bun_file" ]]; then
  reason="$(path_problem "$bun_file")" ||
    refuse "hook-bun-version-file refused" "'${bun_file}' ${reason}"
  case "${bun_file##*/}" in
    package.json | .bun-version | .tool-versions | .bumrc) ;;
    *)
      refuse "hook-bun-version-file refused" \
        "'${bun_file}' is not package.json, .bun-version, .tool-versions or .bumrc"
      ;;
  esac
fi

if [[ -n "$paths" ]]; then
  ((${#paths} <= 65536)) ||
    refuse "hook-allowed-paths refused" "the list is longer than 65536 bytes"
  [[ ! "$paths" =~ $control_re ]] ||
    refuse "hook-allowed-paths refused" "the list holds a control character"
  declare -A seen_paths=()
  count=0
  while IFS= read -r line; do
    [[ -n "$line" ]] || continue
    count=$((count + 1))
    ((count <= 500)) || refuse "hook-allowed-paths refused" "more than 500 paths"
    reason="$(path_problem "$line")" ||
      refuse "hook-allowed-paths refused" "'${line}' ${reason}"
    [[ -z "${seen_paths[$line]:-}" ]] ||
      refuse "hook-allowed-paths refused" "'${line}' is a duplicate"
    seen_paths[$line]=1
  done <<< "$paths"
  ((count > 0)) ||
    refuse "hook-allowed-paths refused" "the list is supplied but has no entries"
fi

if [[ -n "$hosts" ]]; then
  approved="${APPROVED_HOOK_ENDPOINTS:-}"
  read -r -a approved_list <<< "$approved" || true
  [[ "${#approved_list[@]}" -gt 0 ]] ||
    refuse "approved hook hosts unreadable" "the workflow carries no approved hook host list"
  for entry in "${approved_list[@]}"; do
    [[ "$entry" =~ $host_re ]] ||
      refuse "approved hook hosts unreadable" "'${entry}' in the approved list is malformed"
  done
  ((${#hosts} <= 512)) ||
    refuse "hook-allowed-endpoints refused" "the input is longer than 512 bytes"
  [[ ! "$hosts" =~ $control_re ]] ||
    refuse "hook-allowed-endpoints refused" \
      "the input holds a control character; separate entries with spaces or newlines"
  declare -A seen_hosts=()
  count=0
  read -r -d '' -a requested <<< "$hosts" || true
  [[ "${#requested[@]}" -gt 0 ]] ||
    refuse "hook-allowed-endpoints refused" "the input is supplied but has no entries"
  for entry in "${requested[@]}"; do
    count=$((count + 1))
    host="${entry%:*}"
    if [[ "$entry" == *://* ]]; then
      reason="has a scheme"
    elif [[ "$entry" == *@* ]]; then
      reason="has userinfo"
    elif [[ "$entry" == */* ]]; then
      reason="has a path"
    elif [[ "$entry" == *\** ]]; then
      reason="is a wildcard"
    elif [[ "$entry" == \[* || "$host" =~ ^[0-9.]+$ ]]; then
      reason="is an IP literal"
    elif [[ "$entry" != *:443 ]]; then
      reason="is not host:443 (only port 443 is accepted)"
    elif [[ ! "$entry" =~ $host_re ]]; then
      reason="is not canonical (lowercase host name, no trailing dot, then :443)"
    elif [[ -n "${seen_hosts[$entry]:-}" ]]; then
      reason="is a duplicate"
    elif [[ " ${approved_list[*]} " != *" ${entry} "* ]]; then
      reason="is not on the approved list (${approved_list[*]}); adding a host is an owner decision"
    elif ((count > ${#approved_list[@]})); then
      # Defence in depth: unreachable while membership and duplicates are
      # checked above, kept so a future list edit cannot lift the bound.
      reason="is one entry more than the approved list holds"
    else
      seen_hosts[$entry]=1
      continue
    fi
    refuse "hook-allowed-endpoints refused" "${entry} ${reason}"
  done
  runner="${RUNNER_ENVIRONMENT:-}/${RUNNER_OS:-}"
  if [[ "${EGRESS_POLICY:-}" == audit ]]; then
    echo "::warning title=hook-allowed-endpoints not enforced::egress is not blocked" \
      "(LGTM_CI_EGRESS_POLICY is audit), so the hook can reach any host"
  elif [[ "$runner" != github-hosted/Linux ]]; then
    line="harden-runner block mode is enforced only on GitHub-hosted Linux runners;"
    line+=" this runner is '${runner}'. Remove hook-allowed-endpoints or use a"
    line+=" GitHub-hosted Linux runner"
    refuse "hook-allowed-endpoints needs enforced egress" "$line"
  fi
  [[ -n "$paths" ]] ||
    refuse "hook-allowed-paths required" \
      "hook-allowed-endpoints needs hook-allowed-paths: the exact files the hook may change"
fi
echo "version update hook inputs accepted"
# lgtm-ci-inline:end validate-hook-inputs
