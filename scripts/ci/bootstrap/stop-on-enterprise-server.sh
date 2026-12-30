#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Stop a workflow or action that cannot run on GitHub Enterprise Server (#2102)
#
# The first step of a composite action, and of each job of a workflow that waits
# for no other or that a stop starts, whose catalog/catalog.yml entry says
# `enterprise-server: "no"`.
# scripts/ci/catalog/server_stop.py writes those steps. An action calls this
# file; a workflow job has no checkout yet and carries a generated copy of the
# lines between the markers. Keep them self-contained: no network, no token.
#
# Environment variables:
#   SERVER_LACKS      - What to print, written by server_stop.py from the catalogue
#   GITHUB_SERVER_URL - Set by the runner
# Output:
#   stopped           - true after a stop, else not set
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin stop-on-enterprise-server
# github.com and Enterprise Cloud (*.ghe.com) pass. So does an empty address,
# which says nothing: the runner of a server always sets its own. Only the host
# counts, in any case; a job that waits reads `stopped` instead of asking again.
host="${GITHUB_SERVER_URL:-}"
host="${host#*://}"
host="${host%%[/?#]*}"
shopt -s nocasematch
case "${host%:443}" in
  "" | github.com | ?*.ghe.com) ;;
  *)
    text="${SERVER_LACKS:-This does not run on GitHub Enterprise Server.}"
    text="${text//%/%25}"
    text="${text//$'\r'/%0D}"
    echo "::error title=Not available on GitHub Enterprise Server::${text//$'\n'/%0A}"
    [[ -z "${GITHUB_OUTPUT:-}" ]] || echo "stopped=true" >> "$GITHUB_OUTPUT"
    exit 1
    ;;
esac
# lgtm-ci-inline:end stop-on-enterprise-server
