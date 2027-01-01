# SPDX-License-Identifier: MIT
"""GitHub access for the tool-pin release scripts (#1946), through gh."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

GITHUB = str(Path(__file__).resolve().parents[1] / "lib/github")
if GITHUB not in sys.path:
    sys.path.insert(0, GITHUB)
# pylint: disable-next=wrong-import-position
from gh_launcher import RUN_GH, launcher  # noqa: E402


def gh_api(path: str) -> Any:
    """GET a GitHub API path with gh and return the parsed JSON."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [launcher(), "api", "-X", "GET", path],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def gh(argv: list[str]) -> None:
    """Run one gh write command; ``argv`` starts with ``RUN_GH``."""
    if argv[:1] != [RUN_GH]:
        raise ValueError(f"not a gh command: {argv[:1]}")
    launcher()
    subprocess.run(argv, check=True, timeout=60)  # noqa: S603


TRAILER = "Release-Base"


def describe_commits(api: Any, repo: str, base: str, head: str) -> str:
    """Name the commits in ``base..head`` as ``<short> '<title>'``, comma-separated."""
    commits = api(f"repos/{repo}/compare/{base}...{head}").get("commits", [])
    return ", ".join(
        f"{c['sha'][:8]} {str(c['commit']['message']).splitlines()[0]!r}"
        for c in commits
    )
