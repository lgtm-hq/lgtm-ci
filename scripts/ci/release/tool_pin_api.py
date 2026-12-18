# SPDX-License-Identifier: MIT
"""GitHub access for the tool-pin release scripts (#1946), through gh."""

from __future__ import annotations

import json
import subprocess
from typing import Any


def gh_api(path: str) -> Any:
    """GET a GitHub API path with gh and return the parsed JSON."""
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["gh", "api", "-X", "GET", path],  # noqa: S607 - gh on PATH
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def gh(args: list[str]) -> None:
    """Run one gh write command."""
    subprocess.run(["gh", *args], check=True, timeout=60)  # noqa: S603,S607
