# SPDX-License-Identifier: MIT
"""Which call of a workflow a record is from, also after a re-run (#2123).

GitHub gives a job another id whenever it runs again, so an id alone cannot say that
one call replaces another. A record therefore knows two things more:

- in which attempt its call began: the id is ``<run attempt>-<check run id>`` of one
  job that each call has once;
- ``call_key``, a digest of the inputs that say which tests these are. It is the same
  in every attempt, whatever runner or network rule the call gets then.
"""

from __future__ import annotations

import json
import re
from hashlib import sha256

from .given import Given, Misuse


def _names(text: str) -> frozenset[str]:
    """Return the names in a text."""
    return frozenset(text.split())


#: Inputs that say which tests a call runs. They are part of ``call_key``.
WHICH = _names("""
    artifact-prefix bats-version browsers comment-marker comment-title
    coverage coverage-artifact-name coverage-files coverage-include-path
    coverage-shards extra-args extras features grep job-name junit markers
    node-version node-versions package-manager project python-test-command
    python-version python-versions report report-artifact-name results-artifact-name
    rust-toolchain rust-toolchains shard shards site-working-directory tag-prefix
    test-command test-filter test-job-name test-path test-report-path test-script
    test-suites test-tool vitest-json-path working-directory workspace
    """)
#: Inputs that say where or how a call runs, how it is judged and what it leaves. They
#: can change between two attempts, so they never tell two calls apart.
HOW = _names("""
    allowed-endpoints allowed-endpoints-mode base-url bats-commit browser-install-mode
    build-artifact-path build-command build-env bun-version cache-dependency-path
    cache-mode check-command check-external comment-fields comment-history
    comment-history-limit concurrency-scope coverage-format coverage-on-empty
    coverage-summary-file coverage-threshold coverage-threshold-branches
    coverage-threshold-functions coverage-threshold-lines
    coverage-threshold-statements draft-pr-skip egress-policy egress-preset
    enable-lychee exit-code flaky-tests format generate-badge git-deps-host
    git-deps-username install-python-dependencies job-summary junit-reasons
    link-report-artifact-name lychee-exclude-patterns lychee-file-extensions
    lychee-paths lychee-root-dir lychee-timeout matrix-key matrix-value output-format
    pages-coverage-artifact-name pages-coverage-source-subpath
    pages-coverage-upload-on pages-target-dir parallel pipeline-skip post-test-command
    pre-test-command publish-allowed-endpoints publish-egress-preset publish-pages
    publish-results publish-test-summary reporter reporters runner-image setup-script
    shard-strategy site-artifact-name site-artifact-path system-deps
    test-allowed-endpoints test-egress-preset test-report-format threshold
    threshold-branches threshold-functions threshold-lines threshold-statements
    timeout-minutes tooling-ref tooling-ref-allow-divergence upload-build-artifact
    upload-coverage upload-pages-coverage-html upload-report upload-report-when
    upload-site-artifact web-server
    """)
_BEGAN = re.compile(r".*#([0-9]{1,9})-[0-9]*")


def key(given: Given) -> str | None:
    """Return what tells this call from others, the same in every attempt.

    ``GITHUB_JOB`` is the caller's own job where an action writes the record. An
    input in neither list counts too: two calls are then rather two than one.
    """
    text, job = given.text("REPORT_INPUTS"), given.text("GITHUB_JOB")
    if not text and not job:
        return None
    try:
        inputs = dict(json.loads(text or "{}"))
    except (ValueError, TypeError, RecursionError) as error:
        raise Misuse("REPORT_INPUTS must be the workflow's toJSON(inputs)") from error
    leg = given.text("ACTION_VALUE")
    own = {
        # A path can hold the job of the caller's matrix; that is no other call.
        name: value.replace(leg, "*") if leg and isinstance(value, str) else value
        for name, value in inputs.items()
        if name not in HOW and value not in ("", None)
    }
    return sha256(json.dumps([job, own], sort_keys=True).encode()).hexdigest()[:16]


def began(call: str | None) -> int:
    """Return the attempt in which a call began, or 0 when its id does not say it."""
    match = _BEGAN.fullmatch(call or "")
    return int(match[1]) if match else 0
