# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Choose the number of kcov processes of a coverage job and their files (#1431)."""

from __future__ import annotations

import contextlib
import importlib
import json
import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
allocate = importlib.import_module("bats_sharding").allocate
collector = importlib.import_module("bats-durations")

_TEST = re.compile(r"^\s*@test\s", re.MULTILINE)


def process_count(requested: int, files: int) -> int:
    """Return how many processes to start for ``files`` test files.

    Args:
        requested: The caller's number; 0 follows the usable cores.
        files: Number of test files.

    Returns:
        At least 1, at most one per file.
    """
    if not requested:
        if hasattr(os, "sched_getaffinity"):
            requested = len(os.sched_getaffinity(0))
        else:
            requested = os.cpu_count() or 1
    return max(1, min(requested, files))


def has_suite_setup(files: list[str]) -> bool:
    """Whether bats would run a ``setup_suite.bash`` for these files.

    It runs once and serves every file, also those in other folders. Several bats
    would each miss it or repeat it, so such a suite stays in one process.
    """
    folders = {Path(file).parent for file in files}
    return any((folder / "setup_suite.bash").is_file() for folder in folders)


def file_costs(files: list[str], durations: str) -> dict[str, int]:
    """Return what each file is expected to cost, in one unit for all of them.

    Args:
        files: Test files as bats gets them.
        durations: The record of seconds per file, relative to the checkout.

    Returns:
        Recorded milliseconds of the files that have them, or the number of
        tests of every file when no usable record exists.
    """
    recorded = {}
    root = Path(os.environ.get("GITHUB_WORKSPACE") or ".").resolve()
    with contextlib.suppress(
        OSError, ValueError, LookupError, TypeError, AttributeError
    ):
        record = json.loads((root / durations).read_text(encoding="utf-8"))["durations"]
        prefix = Path.cwd().resolve().relative_to(root).as_posix()
        for file in files:
            seconds = record.get(collector.repo_path(path=file, prefix=prefix))
            if isinstance(seconds, int | float) and 0 <= seconds < math.inf:
                recorded[file] = round(seconds * 1000)
    if any(recorded.values()):
        return recorded
    return {
        file: 1 + len(_TEST.findall(Path(file).read_text("utf-8", errors="replace")))
        for file in files
    }


def split(files: list[str], count: int, durations: str) -> list[list[str]]:
    """Spread the files over ``count`` processes, the longest first.

    Args:
        files: Test files as bats gets them.
        count: Number of processes.
        durations: See ``file_costs``.

    Returns:
        One non-empty list per process, each in the order of ``files``.
    """
    if count == 1:
        return [files]
    costs = file_costs(files=files, durations=durations)
    owners = allocate(files=files, recorded=costs, total=count)
    parts: list[list[str]] = [[] for _ in range(count)]
    for file, owner in zip(files, owners, strict=True):
        parts[owner].append(file)
    return [part for part in parts if part]
