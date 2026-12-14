#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Project commands of the examples/pytest-pipenv.yml starter (#1834)
#
# An example, not lgtm-ci tooling: nothing in lgtm-ci runs it. Copy it into
# YOUR repository at scripts/examples/pytest-pipenv.sh (or anywhere, and
# change the run: lines of the starter to match), then edit the commands
# below to your project's. The starter's workflow calls it from your own
# checkout, so your copy is the one that runs.
#
# Required environment variables:
#   STEP - install | services | test
#     install  - install pipenv (pipx ships on the GitHub-hosted Ubuntu
#                images) and the project with its dev packages, pytest and
#                pytest-json-report among them, from Pipfile.lock
#     services - start the services the tests need, from the project's
#                compose file, and wait until they are healthy
#     test     - run pytest with a JSON report (reports/pytest.json, what the
#                pytest-results step reads) and a JUnit report (the marker
#                reasons of expected failures); records pytest's exit code as
#                the step output exit-code, then exits with it

set -euo pipefail

: "${STEP:?STEP is required}"

case "$STEP" in
install)
	pipx install pipenv
	pipenv sync -d
	;;
services)
	docker compose up --detach --wait
	;;
test)
	mkdir -p reports
	status=0
	pipenv run pytest --json-report --json-report-file=reports/pytest.json \
		--junitxml=reports/junit.xml || status=$?
	printf 'exit-code=%s\n' "$status" >>"${GITHUB_OUTPUT:?GITHUB_OUTPUT is required}"
	exit "$status"
	;;
*)
	echo "::error::unknown STEP (install, services or test)" >&2
	exit 2
	;;
esac
