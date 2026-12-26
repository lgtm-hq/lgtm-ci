#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run check-release-channels.py on Python 3.11 or newer (#1937)
#
# The inputs are environment variables, documented in
# release_channel_config.py; GITHUB_TOKEN authenticates the GitHub API reads.
#
# Exit status: 0 agree or excused, 1 a channel is wrong, 2 no verdict. Any other
# status (69 for an unsupported Python) becomes 2, never a wrong channel.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/python.sh
source "$SCRIPT_DIR/../lib/python.sh"

status=0
run_python -I "$SCRIPT_DIR/check-release-channels.py" || status=$?
case "$status" in
0 | 1) exit "$status" ;;
*) exit 2 ;;
esac
