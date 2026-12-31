#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Keep the folder with all coverage artifacts of a run whole and its own (#2123).

Usage: python3 -I coverage_download.py empty|check

``empty`` runs before the download. The job has no checkout that would clean the
workspace, and a self-hosted runner keeps the files of its last job.

``check`` runs after it. ``actions/download-artifact`` with ``merge-multiple: true``
lays every artifact into one folder. Two files of one name leave one of them there,
without a word. So the workflow downloads the artifacts a second time, each into a
folder of its own, and every file of that download must be in the flat one, unchanged.

Environment:
    FLAT_DIR: the folder with all artifacts together, in the workspace.
    SEPARATE_DIR: for ``check``, the folder with one folder for each. A single artifact
        is in it without one, because the action makes none then.
"""

from __future__ import annotations

import filecmp
import os
import shutil
import sys
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
escape: Any = import_module("workflow_command").escape_command_data
MOST_NAMED = 10


def empty(flat: Path) -> int:
    """Remove the folder; only one below the workspace, and never through a link."""
    here = Path.cwd().resolve()
    if flat.is_symlink() or here not in flat.resolve().parents:
        print("::error::FLAT_DIR must be a folder below the workspace, and no link")
        return 2
    shutil.rmtree(flat, ignore_errors=True)
    if flat.exists():
        print(f"::error::{escape(flat.name)} holds files of an earlier job")
        return 1
    return 0


def replaced(flat: Path, separate: Path) -> list[str]:
    """Return the files that are not in the flat folder as they were uploaded.

    A single artifact lies in ``separate`` without a folder of its own. Which of the
    two layouts it is holds for the whole download: a copy of one file somewhere else
    must not stand in for the one that was replaced.
    """
    names = [
        path.relative_to(separate)
        for path in sorted(separate.rglob("*"))
        if not path.is_dir()
    ]

    def missed(depth: int) -> list[str]:
        """Return what is not there when ``depth`` folders are taken off."""
        return [
            name.as_posix()
            for name in names
            if not (place := flat.joinpath(*name.parts[depth:])).is_file()
            or not filecmp.cmp(separate / name, place, shallow=False)
        ]

    several = missed(1)
    return several if several and missed(0) else []


def check(flat: Path, separate: Path) -> int:
    """Compare the two downloads."""
    lost = replaced(flat, separate)
    for name in lost[:MOST_NAMED]:
        why = (
            f"{name} was replaced by a file of the same name from another artifact; "
            "give the files different names, or upload them into different folders"
        )
        print(f"::error title=coverage file lost::{escape(why)}")
    if len(lost) > MOST_NAMED:
        print(f"{len(lost)} files were replaced")
    return 1 if lost else 0


def main(arguments: list[str], env: Mapping[str, str]) -> int:
    """Run one of the two commands."""
    needed = {"empty": ["FLAT_DIR"], "check": ["FLAT_DIR", "SEPARATE_DIR"]}
    names = needed.get(arguments[0]) if len(arguments) == 1 else None
    if names is None or not all(env.get(name) for name in names):
        print("::error::name one command, empty or check, and set its folders")
        return 2
    folders = [Path(env[name]) for name in names]
    return empty(*folders) if len(folders) == 1 else check(*folders)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
