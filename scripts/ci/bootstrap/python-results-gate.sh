#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail the required Python results check of reusable-test-python.yml
#          unless input validation and result collection succeeded (#1982)
#
# Source of truth for the inline "Fail if validation or collection did not
# succeed" step, the only step of the reusable's aggregate-gate job, which
# carries the required check name `Aggregate Python Results`. That job has
# permissions: {} and no action, checkout or secret. It waits for
# validate-inputs and the credentialed aggregate job (`Collect Python
# Results`), which runs only after validation succeeded, so a rejected input
# reaches no credential and still fails this check instead of skipping it:
# rulesets count a skipped required check as passing. It carries a generated
# copy because nothing is on disk there:
# scripts/ci/bootstrap/sync_inline_blocks.py copies the lines between the
# markers below into the workflow and fails CI on drift. Keep the body
# self-contained (bash builtins only).
#
# Exactly one ::error:: line on failure: the validation result when it is
# not success, otherwise the collection result. The external canary's
# prepare-gate excuse (scripts/ci/canary/prepare-gate.sh) matches the
# collection message for result `failure` verbatim.
#
# Environment variables (each from the step's env:, never interpolated):
#   VALIDATE_RESULT - needs.validate-inputs.result
#   COLLECT_RESULT  - needs.aggregate.result
#
# After editing, run: uv run python scripts/ci/bootstrap/sync_inline_blocks.py

set -euo pipefail

# lgtm-ci-inline:begin python-results-gate
if [[ "${VALIDATE_RESULT-}" != success ]]; then
  echo "::error::Python input validation concluded '${VALIDATE_RESULT-}'; failing the check."
  exit 1
fi
if [[ "${COLLECT_RESULT-}" != success ]]; then
  echo "::error::Python result collection concluded '${COLLECT_RESULT-}'; failing the check."
  exit 1
fi
echo "Python input validation and result collection succeeded."
# lgtm-ci-inline:end python-results-gate
