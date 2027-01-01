#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Write the login of a pull request's author as a step output
#
# Required environment variables:
#   GH_TOKEN      - Token gh reads the pull request with
#   PR_NUMBER     - The pull request number
#   GITHUB_OUTPUT - Step output file; receives author=<login>

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${PR_NUMBER:?PR_NUMBER is required}"
"$(dirname "${BASH_SOURCE[0]}")/../lib/github/check-input" pull-request PR_NUMBER "$PR_NUMBER"
: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

author="$("$(dirname "${BASH_SOURCE[0]}")/../lib/github/run-gh" pr view "${PR_NUMBER}" --json author --jq '.author.login')"
set_github_output author "${author}"
