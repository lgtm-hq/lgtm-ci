#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Install and build lgtm-ci's own documentation site (apps/site)
#          with bun, then verify what it publishes for agents. The site
#          workflows' own jobs call it (.github/workflows/site-quality.yml
#          Lighthouse job, .github/workflows/deploy-pages.yml build job);
#          reusable-site-quality.yml runs the same package scripts through
#          its build and test commands.
#
# Env:
#   SITE_DIR  site directory, relative to the working directory or absolute
#             (default: apps/site)
#
# The install is frozen to apps/site/bun.lock; a lockfile that does not match
# package.json fails rather than resolving new versions.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/log.sh
source "$SCRIPT_DIR/../lib/log.sh"

: "${SITE_DIR:=apps/site}"

if [[ ! -f "$SITE_DIR/package.json" ]]; then
	log_error "No site at ${SITE_DIR}: package.json is missing"
	exit 1
fi
if ! command -v bun >/dev/null 2>&1; then
	log_error "bun is not on PATH; set it up (oven-sh/setup-bun) before this step"
	exit 1
fi

cd "$SITE_DIR"
log_info "Installing site dependencies (frozen lockfile)"
bun install --frozen-lockfile
log_info "Building the site"
bun run build
log_info "Verifying agent artifacts"
bun run verify
log_success "Site built in ${SITE_DIR}/dist"
