#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Expose steps.pages-upload.outcome as a job output for downstream jobs.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
set_github_output outcome "${PAGES_UPLOAD_OUTCOME:-}"
