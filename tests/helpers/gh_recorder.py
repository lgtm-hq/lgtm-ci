# SPDX-License-Identifier: MIT
"""A stand-in for ``gh`` that writes down each call and sends nothing (#2183).

It follows the rules of the real one (``gh help environment``): which variable has the
token depends on the host, ``--hostname`` goes before ``GH_HOST``, and a server in a
repository before both, except for ``gh api``, which reads no repository.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

GH = """#!PYTHON
import json, os, sys
words, env = sys.argv[1:], os.environ
host, repo = env.get("GH_HOST", "github.com"), env.get("GH_REPO", "")
for word, after in zip(words, [*words[1:], ""]):
    if word == "--hostname":
        host = after
    if word in ("--repo", "-R"):
        repo = after
if words[:1] != ["api"] and repo.count("/") > 1:
    host = repo.split("/")[-3]
cloud = host == "github.com" or host.endswith(".ghe.com")
names = ("GH_TOKEN", "GITHUB_TOKEN") if cloud else (
    "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
token = next((env[name] for name in names if env.get(name)), "")
with open(env["ASKED"], "a") as asked:
    asked.write(json.dumps([host, token, words, dict(env)]) + "\\n")
for part, answer in json.loads(env.get("ANSWERS", "{}")).items():
    if part in " ".join(words):
        print(json.dumps(answer))
        sys.exit()
print(env.get("ANSWER", "{}"))
sys.exit(int(env.get("GH_EXIT", "0")))
"""


class Call(NamedTuple):
    """One start of ``gh``."""

    host: str
    token: str
    words: list[str]
    env: dict[str, str]


class Recorder:
    """Run commands in a folder where ``gh`` is the stand-in."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        (folder / "bin").mkdir()
        self.program("gh", GH.replace("PYTHON", sys.executable, 1))
        self.done: subprocess.CompletedProcess[str] | None = None

    def program(self, name: str, text: str) -> None:
        """Put another stand-in before the programs of the machine."""
        path = self.folder / "bin" / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    @property
    def base(self) -> dict[str, str]:
        """Return the variables every command gets."""
        return {
            "PATH": f"{self.folder / 'bin'}:{os.environ['PATH']}",
            "HOME": str(self.folder),
            "ASKED": str(self.folder / "asked"),
            "GITHUB_OUTPUT": str(self.folder / "output"),
        }

    def run(self, *command: str, **env: str) -> list[Call]:
        """Run a command with these variables alone; return the calls of ``gh``."""
        (self.folder / "asked").write_text("", encoding="utf-8")
        self.done = subprocess.run(
            command,
            env=self.base | env,
            cwd=self.folder,
            check=False,
            timeout=60,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        return self.calls()

    def calls(self) -> list[Call]:
        """Return the calls since the last start."""
        rows = (self.folder / "asked").read_text("utf-8").splitlines()
        return [Call(*json.loads(row)) for row in rows]

    @property
    def said(self) -> str:
        """Return what the last command printed."""
        return self.done.stdout + self.done.stderr if self.done else ""

    @property
    def code(self) -> int | None:
        """Return the exit code of the last command."""
        return self.done.returncode if self.done else None
