#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Project commands of the examples/playwright-pipenv.yml starter (#1800)
#
# An example, not lgtm-ci tooling: nothing in lgtm-ci runs it. Copy it into
# YOUR repository at scripts/examples/playwright-pipenv.sh (or anywhere, and
# change the two run: lines of the starter to match), then edit the commands
# below to your project's. The starter's workflow calls it from your own
# checkout, so your copy is the one that runs.
#
# Required environment variables:
#   STEP - install | test
#     install - install pipenv (pipx ships on the GitHub-hosted Ubuntu
#               images) and the project with its dev packages, Playwright
#               among them, from Pipfile.lock
#     test    - run the project's end-to-end tests

set -euo pipefail

: "${STEP:?STEP is required}"

case "$STEP" in
install)
	pipx install pipenv
	pipenv sync -d
	;;
test)
	pipenv run pytest tests/e2e
	;;
*)
	echo "::error::unknown STEP (install or test)" >&2
	exit 2
	;;
esac
