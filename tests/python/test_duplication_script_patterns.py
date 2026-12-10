# SPDX-License-Identifier: MIT
"""Script-path patterns of the duplication scanner (#1804).

``SCRIPT_CALL`` once carried a redundant ``\\.?`` in front of a character class
that already matches ``.``, so a segment such as ``.a/`` matched two ways and a
failed search tried every combination. ``SCRIPT_PROGRAM`` and
``UNRESOLVED_PATH`` embed the same pattern. The timing tests run the search in
a subprocess with a timeout, so the old pattern fails them instead of hanging
the suite.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
from assertpy import assert_that
from duplication_scan_support import ROOT, syntax

MAINTENANCE = ROOT / "scripts" / "ci" / "maintenance"
SEARCH = (
    "import sys; sys.path.insert(0, sys.argv[1]); import duplication_sources; "
    "getattr(duplication_sources, sys.argv[2]).search(sys.argv[3]); print('done')"
)
# Cost doubles per segment: the old patterns need 9 s or more here, the fixed
# ones under 1 ms.
SEGMENTS = 26
TIME_BOUND_SECONDS = 4


@pytest.mark.parametrize(
    "name",
    ["SCRIPT_CALL", "SCRIPT_PROGRAM", "UNRESOLVED_PATH"],
)
def test_dot_segment_path_without_scripts_directory_fails_fast(name: str) -> None:
    """A long run of ``.a/`` segments finishes inside the time bound."""
    text = "bash " + ".a/" * SEGMENTS + "x"
    result = subprocess.run(
        [sys.executable, "-I", "-c", SEARCH, str(MAINTENANCE), name, text],
        capture_output=True,
        text=True,
        timeout=TIME_BOUND_SECONDS,
        check=True,
    )
    assert_that(result.stdout.strip()).is_equal_to("done")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("scripts/a.sh", "scripts/a.sh", id="bare"),
        pytest.param("./scripts/ci/a.sh", "./scripts/ci/a.sh", id="relative"),
        pytest.param("/opt/x/scripts/a.sh", "/opt/x/scripts/a.sh", id="absolute"),
        pytest.param(
            "${{ github.action_path }}/scripts/a.sh",
            "}}/scripts/a.sh",
            id="expression",
        ),
        pytest.param("${ROOT}/scripts/a.sh", "${ROOT}/scripts/a.sh", id="braced"),
        pytest.param("$VAR/scripts/a.sh", "$VAR/scripts/a.sh", id="variable"),
        pytest.param("../../scripts/ci/a.sh", "../../scripts/ci/a.sh", id="parent"),
        pytest.param(".hidden/scripts/a.sh", ".hidden/scripts/a.sh", id="hidden"),
        pytest.param(".github/scripts/a.sh", ".github/scripts/a.sh", id="github"),
        pytest.param("x/./scripts/a.sh", "x/./scripts/a.sh", id="dot-segment"),
        pytest.param("run .a/.b/scripts/a.sh now", ".a/.b/scripts/a.sh", id="nested"),
    ],
)
def test_script_call_matches_path_forms(text: str, expected: str) -> None:
    """Relative, absolute, expression, variable and dotted paths match as before."""
    match = syntax.SCRIPT_CALL.search(text)
    assert_that(match).is_not_none()
    assert_that(match.group()).is_equal_to(expected)


@pytest.mark.parametrize(
    "path",
    [
        "./scripts/ci/a.sh",
        ".hidden/scripts/a.sh",
        "$VAR/scripts/a.sh",
        "x/./scripts/a.sh",
    ],
)
def test_embedding_patterns_match_path_forms(path: str) -> None:
    """``SCRIPT_PROGRAM`` and ``UNRESOLVED_PATH`` keep matching the same paths."""
    program = syntax.SCRIPT_PROGRAM.search(f"bash {path}")
    assert_that(program).is_not_none()
    assert_that(program.group("path")).is_equal_to(path)
    unresolved = syntax.UNRESOLVED_PATH.search(f"--file {path}")
    assert_that(unresolved).is_not_none()
    assert_that(unresolved.group()).is_equal_to(path)
