#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Run the discord notification action with inputs from the environment.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../lib/python.sh
source "$SCRIPT_DIR/../lib/python.sh"
run_python -I "$SCRIPT_DIR/../notify/cli.py" --platform discord
