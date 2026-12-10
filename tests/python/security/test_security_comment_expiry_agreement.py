# SPDX-License-Identifier: MIT
"""The audit comment's fallback rows agree with the suppression check (#1803).

Both entry points run as CI runs them (``python3 -I``) over one suppression
file at one injected instant. Every entry lintro's probe does not classify
(no ``ignoreUntil``, or a date-time) is listed in the comment's fallback
table, and is shown expired there exactly when
``classify-suppressions.py --expired`` says so.

Entries with a plain-date ``ignoreUntil`` are out of scope: lintro's probe
classifies them itself and the comment shows the probe's status, which can
differ from the suppression check at the boundary. At this fixture's instant
lintro 0.184.2 reported ``active`` for a plain date expiring that day, which
the suppression check treats as expired from midnight; the probe stand-in
below says the same. An ID listed both ways is covered by a note under the
fallback table.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import date, datetime
from pathlib import Path

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CLASSIFIER = PROJECT_ROOT / "scripts/ci/security/classify-suppressions.py"
FORMATTER = PROJECT_ROOT / "scripts/ci/security/format-security-comment.py"
FIXTURE = PROJECT_ROOT / "tests/fixtures/security/expiry-agreement.toml"
CHECK_NOW = "2026-06-15T12:00:00Z"
#: lintro's probe classifies only the plain-date entries (statuses as lintro
#: 0.184.2 reported them at CHECK_NOW).
PROBE = [
    {"id": "GHSA-date-past", "ignore_until": "2026-06-15", "status": "active"},
    {"id": "GHSA-date-future", "ignore_until": "2099-12-31", "status": "active"},
    {"id": "GHSA-mixed", "ignore_until": "2099-12-31", "status": "active"},
]
#: Heads the comment's fallback table.
FALLBACK = "_Staleness unknown: lintro's probe classifies only entries"
#: A comment row: the ID cell, then the Expires cell.
ROW = re.compile(
    r"^\| (:warning: )?`(?P<id>[^`]+)` \| (?P<expires>[^|]*) \|",
    re.MULTILINE,
)


def _run(workspace: Path, zone: str, *argv: str) -> subprocess.CompletedProcess[str]:
    """Run one entry point in ``workspace`` at ``CHECK_NOW`` in ``zone``.

    ``CONFIG_PATH`` is set so an inherited value cannot point the classifier
    at another file.

    Args:
        workspace: Directory holding ``.osv-scanner.toml``.
        zone: The ``TZ`` both entry points read dates without an offset in.
        *argv: The script and its arguments.

    Returns:
        The completed process.
    """
    env = {
        **os.environ,
        "CHECK_NOW": CHECK_NOW,
        "TZ": zone,
        "CONFIG_PATH": ".osv-scanner.toml",
    }
    return subprocess.run(  # noqa: S603  # fixed argv, no shell
        [sys.executable, "-I", *argv],
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def _fallback_ids() -> set[str]:
    """Return the fixture IDs with an entry lintro's probe does not classify.

    Returns:
        IDs with no ``ignoreUntil``, or a date-time one, on some entry.
    """
    data = tomllib.loads(FIXTURE.read_text(encoding="utf-8"))
    ids: set[str] = set()
    for entry in data["IgnoredVulns"]:
        until = entry.get("ignoreUntil")
        if not isinstance(until, date) or isinstance(until, datetime):
            ids.add(entry["id"])
    return ids


def _fallback_expired(comment: str) -> dict[str, bool]:
    """Return whether the comment's fallback table shows each ID as expired.

    Args:
        comment: The formatter's markdown.

    Returns:
        Each ID in the fallback table mapped to whether every row for it
        reads expired.
    """
    table = comment.split(FALLBACK, 1)[1]
    verdicts: dict[str, bool] = {}
    for row in ROW.finditer(table):
        expired = row["expires"].startswith("**EXPIRED**")
        verdicts[row["id"]] = verdicts.get(row["id"], expired) and expired
    return verdicts


@pytest.mark.parametrize("zone", ["UTC", "Etc/GMT+5"], ids=["utc", "utc-minus-5"])
def test_fallback_rows_and_suppression_check_agree_on_expiry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    zone: str,
) -> None:
    """Offset, naive and no timeboxes, effectiveUntil and duplicates agree."""
    monkeypatch.setenv("CONFIG_PATH", "/nonexistent/elsewhere.toml")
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

    fallback = _fallback_ids()
    shown = _fallback_expired(comment)
    assert_that(set(shown)).is_equal_to(fallback)
    assert_that(sorted(i for i, expired in shown.items() if expired)).is_equal_to(
        sorted(set(check["expired"]) & fallback),
    )
    # The naive date-time is the case the zone decides; both sides moved with it.
    assert_that("GHSA-naive" in check["expired"]).is_equal_to(zone == "UTC")
    assert_that(check["expired"]).contains(
        "GHSA-offset-past",
        "GHSA-effective-past",
        "GHSA-duplicate",
        "GHSA-mixed",
    )
    # The mixed ID: the probe row keeps the probe's status, and a note says
    # which copy it covers and that the suppression check expired the ID.
    assert_that(comment).contains(
        "| `GHSA-mixed` | 2099-12-31 | Active |",
        "_`GHSA-mixed` is listed more than once; the status above covers only "
        "its plain-date copy. The suppression check reads all copies together "
        "and treats it as expired",
    )
