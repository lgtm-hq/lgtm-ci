# SPDX-License-Identifier: MIT
"""Run one Bash script under ``scripts/ci`` in a temporary directory (#1424).

Each run gets its own runner files, home and stub commands, so tests that use
this helper can run in parallel. A test module declares the script it runs as
``BASH_UNDER_TEST``; ``validate_bash_register.py`` reads that declaration.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER_FILES = [f"GITHUB_{n}" for n in ("OUTPUT", "ENV", "PATH", "STEP_SUMMARY")]


class BashScript:
    """A script with scratch directories and runner files to run it with.

    Args:
        script: The script's repository-relative path.
        tmp_path: An empty directory of the test's own.

    Attributes:
        cwd: The directory the script runs in, empty at first.
    """

    def __init__(self, script: str, tmp_path: Path) -> None:
        self._script = ROOT / script
        self._runner = tmp_path / "runner"
        self._bin = tmp_path / "bin"
        self.cwd = tmp_path / "work"
        for directory in (self._runner, self._bin, self.cwd):
            directory.mkdir()
        for name in RUNNER_FILES:
            (self._runner / name).touch()

    def stub(self, command: str, body: str) -> None:
        """Put a command on ``PATH`` that runs the given shell lines."""
        path = self._bin / command
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run(self, **env: str) -> subprocess.CompletedProcess[str]:
        """Run the script with only these variables and a fixed set of its own."""
        files = {name: str(self._runner / name) for name in RUNNER_FILES}
        path = f"{self._bin}{os.pathsep}{os.environ['PATH']}"
        return subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["bash", str(self._script)],  # noqa: S607 - bash from PATH, as in CI
            cwd=self.cwd,
            env={"PATH": path, "HOME": str(self.cwd), "LC_ALL": "C", **files, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def lines(self, name: str) -> list[str]:
        """Return the lines the script wrote to a runner file."""
        return (self._runner / name).read_text(encoding="utf-8").splitlines()
