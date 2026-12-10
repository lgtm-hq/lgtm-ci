# SPDX-License-Identifier: MIT
"""The security audit comment and the suppression check agree on expiry (#1803).

Both entry points run as CI runs them (``python3 -I``) over one suppression
file at one injected instant, and every ID the comment lists must be expired
there exactly when ``classify-suppressions.py --expired`` says so.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CLASSIFIER = PROJECT_ROOT / "scripts/ci/security/classify-suppressions.py"
FORMATTER = PROJECT_ROOT / "scripts/ci/security/format-security-comment.py"
FIXTURE = PROJECT_ROOT / "tests/fixtures/security/expiry-agreement.toml"
CHECK_NOW = "2026-06-15T12:00:00Z"
#: lintro's probe classifies only the plain-date entries.
PROBE = [
    {"id": "GHSA-date-past", "ignore_until": "2026-06-15", "status": "expired"},
    {"id": "GHSA-date-future", "ignore_until": "2099-12-31", "status": "active"},
]
#: A comment row: the ID cell, then the Expires cell.
ROW = re.compile(
    r"^\| (:warning: )?`(?P<id>[^`]+)` \| (?P<expires>[^|]*) \|",
    re.MULTILINE,
)


def _run(workspace: Path, zone: str, *argv: str) -> subprocess.CompletedProcess[str]:
    """Run one entry point in ``workspace`` at ``CHECK_NOW`` in ``zone``.

    Args:
        workspace: Directory holding ``.osv-scanner.toml``.
        zone: The ``TZ`` both entry points read dates without an offset in.
        *argv: The script and its arguments.

    Returns:
        The completed process.
    """
    env = {**os.environ, "CHECK_NOW": CHECK_NOW, "TZ": zone}
    return subprocess.run(  # noqa: S603  # fixed argv, no shell
        [sys.executable, "-I", *argv],
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _comment_expired(comment: str) -> dict[str, bool]:
    """Return whether the comment shows each listed ID as expired.

    Args:
        comment: The formatter's markdown.

    Returns:
        Each listed ID mapped to whether every row for it reads expired.
    """
    verdicts: dict[str, bool] = {}
    for row in ROW.finditer(comment):
        expired = row["expires"].startswith("**EXPIRED**")
        verdicts[row["id"]] = verdicts.get(row["id"], expired) and expired
    return verdicts


@pytest.mark.parametrize("zone", ["UTC", "Etc/GMT+5"], ids=["utc", "utc-minus-5"])
def test_comment_and_suppression_check_agree_on_expiry(
    tmp_path: Path,
    zone: str,
) -> None:
    """Offset, naive and plain timeboxes, effectiveUntil and a duplicate ID agree."""
    shutil.copyfile(FIXTURE, tmp_path / ".osv-scanner.toml")
    report = {
        "results": [
            {
                "tool": "osv_scanner",
                "issues_count": 0,
                "success": True,
                "metadata": {"suppressions": PROBE},
            },
        ],
    }
    (tmp_path / "osv.json").write_text(json.dumps(report), encoding="utf-8")

    check = json.loads(_run(tmp_path, zone, str(CLASSIFIER), "--expired").stdout)
    comment = _run(tmp_path, zone, str(FORMATTER), "osv.json").stdout

    shown = _comment_expired(comment)
    listed = set(re.findall(r'^id = "([^"]+)"', FIXTURE.read_text(), re.MULTILINE))
    assert_that(set(shown)).is_equal_to(listed)
    assert_that(sorted(i for i, expired in shown.items() if expired)).is_equal_to(
        sorted(check["expired"]),
    )
    # The naive date-time is the case the zone decides; both sides moved with it.
    assert_that("GHSA-naive" in check["expired"]).is_equal_to(zone == "UTC")
    assert_that(check["expired"]).contains(
        "GHSA-offset-past",
        "GHSA-date-past",
        "GHSA-effective-past",
        "GHSA-duplicate",
    )
