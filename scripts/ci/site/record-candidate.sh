#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Record the commit the docs site build checked out as the step
#          output `sha` (.github/workflows/deploy-pages.yml, #1918). The gate
#          job judges exactly this commit, and it is the one the site's
#          provenance stamps name.
#
# Env:
#   GITHUB_OUTPUT  step output file (required)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"

: "${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"

sha="$(git rev-parse HEAD)"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
	log_error "the checkout has no full commit SHA"
	exit 1
fi
printf 'sha=%s\n' "$sha" >>"$GITHUB_OUTPUT"
log_info "Candidate commit: ${sha}"
