# SPDX-License-Identifier: MIT
"""Which inputs each command of the report has, and which of them a step names (#2207).

GitHub hands the variables of the caller's job down to our steps, and one of them can be
called ``TOOL`` or ``STRICT`` too. A step that names its inputs with ``--inputs`` gets
those alone: docs/contract/results-v2-commands.md.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from .given import RUNNER, Given, Misuse


def _names(text: str) -> frozenset[str]:
    """Return the words of a text."""
    return frozenset(text.split())


_COVERAGE = _names("""
    COVERAGE COVERAGE_AFTER_SUCCESS COVERAGE_FILES COVERAGE_FORMAT COVERAGE_FROM
    COVERAGE_NAME COVERAGE_NOT_MEASURED COVERAGE_ON_EMPTY COVERAGE_PERCENT
    COVERAGE_THRESHOLD COVERAGE_THRESHOLD_BRANCHES COVERAGE_THRESHOLD_FUNCTIONS
    COVERAGE_THRESHOLD_LINES COVERAGE_THRESHOLD_STATEMENTS COVERAGE_TOOL FILES_FROM
    ONLY_MEASURED
    """)
_TESTS = _names("""
    EXIT_CODE FLAKY_TESTS INTERRUPTED JOB_STATUS JUNIT_FILE STARTED_AT STEPS STRICT
    TESTS_FILES TESTS_FORMAT TESTS_ROOT
    """)
_NUMBERS = _names("""
    TESTS_FAILED TESTS_PASSED TESTS_SKIPPED TESTS_TOTAL TESTS_XFAILED TESTS_XPASSED
    """)
_JOBS = _names("""
    ACTION_KEY ACTION_VALUE MATRIX_JSON MATRIX_KEY MATRIX_VALUE REPORT_CALL RESULT_NAME
    SHARDS SHARD_INDEX SHARD_TOTAL
    """)
_ABOUT = _names("""
    ARTIFACTS INSTALLER INSTALLER_VERSION JOB_CHECK_RUN_ID RESULTS_RUNNER
    RESULTS_SOURCE_VERSION RUNTIME RUNTIME_VERSION TOOL TOOL_VERSION
    """)
_SHOWN = _names("""
    COMMENT_EXTRAS COMMENT_FIELDS COMMENT_FOOTER COMMENT_TITLE MAX_FAILED_TESTS PAGE
    PAGE_PROOF REPORT_URL RESULTS_V2_OUTPUT
    """)
_FOUND = _names("EXPECTED_COUNT RESULTS_DIR RESULTS_LIST")
_CALLS = _names("JOB_RESULT SHARD_KEY STOPPED_JOB")
_JUNIT = _names("JUNIT_ARTIFACT JUNIT_DIR JUNIT_PATH JUNIT_SENTINEL")
_RECORD = _COVERAGE | _TESTS | _JOBS | _ABOUT
#: What each command can read. ``Given`` refuses any other name.
KNOWN = {
    "start": _names("RESULT_NAME"),
    "write": _RECORD | _SHOWN | _FOUND | _names("COVERAGE_PAGE DETAILS EACH_FILE"),
    "again": _names("BEFORE RESULT_NAME"),
    "report": _RECORD | _NUMBERS | _SHOWN | _FOUND | _CALLS | _JUNIT,
    "coverage": _RECORD | _NUMBERS | _names("FAIL_ON_ERROR"),
    "gate": _names("JOB_STATUS PASSED RESULT"),
    "require": _RECORD | _FOUND | _CALLS,
    "page": _RECORD | _NUMBERS | _FOUND | _CALLS | _JUNIT | _names("OUTPUT_DIR TITLE"),
}


def read(
    command: str,
    env: Mapping[str, str],
    listed: str | None = None,
    more: Collection[str] = (),
) -> Given:
    """Return the inputs of a command.

    Args:
        command: What the step runs.
        env: The environment of the step.
        listed: The names behind ``--inputs``. None of the others counts then. Without
            a list every variable does, also one of the job.
        more: What the command reads beside ``KNOWN``.

    Raises:
        Misuse: The list has a name that is no input, or that is not set.
    """
    known = KNOWN[command] | set(more)
    if listed is None:
        return Given(env, known)
    names = listed.split()
    for name in names:
        if name not in known:
            raise Misuse(f"{command} has no input called {name[:40]!r}")
        if name not in env:
            raise Misuse(f"{name} is in --inputs, and the step does not set it")
    for name in sorted(known - {*names} & set(env)):
        print(f"{name} is set, but not in --inputs, so it is not used")
    return Given({name: env[name] for name in (*names, *RUNNER) if name in env}, known)
