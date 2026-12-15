#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Reserve a fresh checkout beside the tooling, even in a caller build tree.

# lgtm-ci-inline:begin prepare-trivyignore
set -euo pipefail
# Without sparse checkout support actions/checkout falls back to a full archive.
version=$(git version)
if [[ ! $version =~ ^git[[:space:]]version[[:space:]]([0-9]+)\.([0-9]+) ]] ||
  ((BASH_REMATCH[1] < 2 || (BASH_REMATCH[1] == 2 && BASH_REMATCH[2] < 28))); then
  echo '::error::Sparse Trivy policy checkout requires Git 2.28 or newer' >&2
  exit 1
fi
directory=$(mktemp -d .lgtm-ci-trivy.XXXXXXXX)
printf 'directory=%s\n' "$directory" >> "${GITHUB_OUTPUT:?}"
# lgtm-ci-inline:end prepare-trivyignore
