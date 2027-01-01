#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Say what the repository of this run has at a commit, without the API (#2231).

Usage: python3 -I own_files.py FOLDER state REF PATH    prints ``present`` or ``absent``
       python3 -I own_files.py FOLDER show REF PATH     prints the file

REF is a full commit, or the name of a branch and never that of a tag. Its files are
fetched once into FOLDER with git, which is no request to the API: the canary asks for
more than fifty of them, and every job of the repository shares one hourly limit.
GH_TOKEN is the token for that repository. Exits 1 when git gets no answer, so that
never reads as ``absent``. Standard library only.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = str(Path(__file__).resolve().parents[1] / "lib")
if LIB not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, LIB)

closed_git: Any = import_module("closed_git")
github_host: Any = import_module("github_host")


COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def git(folder: Path, *words: str) -> bytes:
    """Run git in the folder, with nothing of the job or the machine.

    Raises:
        subprocess.CalledProcessError: When git fails; it has said why.
    """
    command = ["git", "-C", str(folder), *words]
    env = closed_git.environment(github_host.url())
    return subprocess.run(command, env=env, check=True, stdout=subprocess.PIPE).stdout


def fetch(folder: Path, ref: str) -> str:
    """Return the local name of a commit, and fetch its files when they are missing."""
    here = f"refs/canary/{ref}"
    done = folder / f"fetched-{ref.replace('/', '-')}"
    if done.exists():
        return here
    if not (folder / "HEAD").exists():
        git(folder, "init", "-q", "--bare")
    address = f"{github_host.url()}/{os.environ['GITHUB_REPOSITORY']}"
    source = ref if COMMIT.fullmatch(ref) else f"refs/heads/{ref}"
    words = ("fetch", "-q", "--depth=1", "--no-tags", address, f"+{source}:{here}")
    try:
        git(folder, *words)
    except subprocess.CalledProcessError:
        time.sleep(float(os.environ.get("CANARY_WRITE_RETRY_SECONDS") or 5))
        git(folder, *words)
    done.touch()
    return here


def main(argv: list[str]) -> int:
    """Answer one question."""
    folder, question, ref, path = Path(argv[0]), *argv[1:]
    try:
        here = fetch(folder, ref)
        if question == "show":
            sys.stdout.buffer.write(git(folder, "show", f"{here}:{path}"))
            return 0
        # A folder is named like a file, and a path that is not there not at all.
        found = git(folder, "ls-tree", "--name-only", here, "--", path)
    except (subprocess.CalledProcessError, OSError, ValueError) as error:
        print(f"git gave no answer: {type(error).__name__}", file=sys.stderr)
        return 1
    print("present" if found.strip() else "absent")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
