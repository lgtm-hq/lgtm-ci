#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Expose only the triggering commit's regular .trivyignore to trivy-action.

# lgtm-ci-inline:begin resolve-trivyignore
set -euo pipefail
if [[ ! ${IGNORE_DIR:?} =~ ^\.lgtm-ci-trivy\.[a-zA-Z0-9]{8}$ ||
  -L $IGNORE_DIR || -L $IGNORE_DIR/caller || ! -d $IGNORE_DIR/caller ]]; then
  echo '::error::Invalid Trivy policy checkout' >&2
  exit 1
fi
file="$IGNORE_DIR/caller/.trivyignore"
entry=$(git -C "$IGNORE_DIR/caller" ls-tree HEAD -- .trivyignore)
if [[ -z $entry && ! -L $file && ! -e $file ]]; then
  # Do not let Trivy auto-discover a different source-ref's policy.
  if [[ ! -L .trivyignore && ! -e .trivyignore ]]; then
    exit 0
  fi
  file=$(mktemp "$IGNORE_DIR/empty.XXXXXXXX")
elif [[ ! $entry =~ ^100(644|755)[[:space:]] || -L $file || ! -f $file ]]; then
  echo '::error::The caller .trivyignore must be a regular file' >&2
  exit 1
fi
# The pinned action prints this file and writes its combined list in the workspace.
if LC_ALL=C grep -aEq '(^|[[:cntrl:]])[[:space:]]*::|##\[' "$file"; then
  echo '::error::Workflow commands are not allowed in .trivyignore' >&2
  exit 1
elif [[ $? != 1 ]]; then
  echo '::error::Cannot read .trivyignore' >&2
  exit 1
fi
if [[ -L trivyignores || -e trivyignores ]]; then
  echo '::error::The Trivy output path trivyignores is already occupied' >&2
  exit 1
fi
printf 'path=%s\n' "$file" >> "${GITHUB_OUTPUT:?}"
# lgtm-ci-inline:end resolve-trivyignore
