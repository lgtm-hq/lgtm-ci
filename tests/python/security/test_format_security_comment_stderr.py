# SPDX-License-Identifier: MIT
"""An absent or unwritable stderr never changes the comment or the exit (#1803).

``format-security-comment.py`` writes diagnostics (the classifier's warnings,
the notice that expiry could not be decided) to stderr on a best-effort
basis: with stderr closed (``sys.stderr`` is ``None``) or refusing writes it
still renders the full comment and exits 0, as it does with stderr open.

Fixtures ``formatter`` and ``workspace`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from security_comment_support import write_result

SECURITY = Path(__file__).resolve().parents[3] / "scripts/ci/security"
SCRIPT = SECURITY / "format-security-comment.py"
#: Runs argv with file descriptor 2 closed before the interpreter starts.
CLOSE_STDERR = 'exec "$@" 2>&-'
SCAN = {"issues_count": 0, "success": True}
CLEAN = "No security vulnerabilities found in dependencies."
UNDECIDED = "_Expiry not decided: the suppression check's rules could not be applied"
DECIDED = "_Staleness unknown: lintro's probe classifies only entries"
ROW = "| `GHSA-undated` | ? |"
#: ``CHECK_NOW`` per path: the classifier rejects the first, reads the second.
CHECK_NOWS = {
    "undecided": "yesterday",
    "decided": "2026-06-15T12:00:00Z",
}


class _Refusing:
    """A stderr that fails the way a broken pipe or a closed file does."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def write(self, _text: str) -> int:
        """Refuse the write."""
        raise self._error

    def flush(self) -> None:
        """Refuse the flush."""
        raise self._error


def _report(workspace: Path) -> Path:
    """Write a clean scan and one undated suppression into the workspace.

    Args:
        workspace: The working directory.

    Returns:
        The report path.
    """
    (workspace / ".osv-scanner.toml").write_text(
        '[[IgnoredVulns]]\nid = "GHSA-undated"\nreason = "no fix"\n',
        encoding="utf-8",
    )
    json_path: Path = write_result(workspace, SCAN)
    return json_path


@pytest.mark.parametrize("path", list(CHECK_NOWS))
def test_closed_stderr_still_prints_the_comment(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
) -> None:
    """With file descriptor 2 closed the formatter exits 0 with the comment."""
    json_path = _report(workspace)
    monkeypatch.setenv("CHECK_NOW", CHECK_NOWS[path])

    run = subprocess.run(
        ["sh", "-c", CLOSE_STDERR, "sh", sys.executable, "-I", SCRIPT, json_path],
        cwd=workspace,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert_that(run.returncode).is_equal_to(0)
    assert_that(run.stdout).contains(CLEAN, ROW)
    assert_that(run.stdout).contains(UNDECIDED if path == "undecided" else DECIDED)


@pytest.mark.parametrize("path", list(CHECK_NOWS))
@pytest.mark.parametrize(
    "stderr",
    [None, _Refusing(OSError("broken pipe")), _Refusing(ValueError("closed"))],
    ids=["absent", "oserror", "valueerror"],
)
def test_unwritable_stderr_does_not_change_the_comment(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    stderr: object,
    path: str,
) -> None:
    """An absent stderr, or one that raises on write, only drops the diagnostic."""
    json_path = _report(workspace)
    monkeypatch.setenv("CHECK_NOW", CHECK_NOWS[path])
    monkeypatch.setattr(formatter.sys, "stderr", stderr)

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_not_none()
    assert_that(str(output)).contains(CLEAN, ROW)
    assert_that(str(output)).contains(UNDECIDED if path == "undecided" else DECIDED)
