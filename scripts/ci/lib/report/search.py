# SPDX-License-Identifier: MIT
"""Find the coverage report of a tool that chooses its own folder (#2123).

Vitest writes where the project's configuration says. The configuration stays as it is,
so after the run the report is looked for below the folder the tests ran in.
"""

from __future__ import annotations

import os
from contextlib import suppress
from pathlib import Path

from . import evidence, fresh
from .given import Given

#: Vitest's own folder, and those that hold no report of this project.
USUAL = "coverage"
FOREIGN = ("node_modules", ".git")
MOST_NAMED = 5
ADVICE = "To choose one, add --coverage.reportsDirectory=coverage to extra-args"


def find(given: Given) -> evidence.Found:
    """Return the report called ``COVERAGE_NAME`` below the folder ``COVERAGE_BELOW``.

    Args:
        given: The environment.

    Returns:
        The only one this run wrote. Of several the one in ``coverage/`` counts; when
        none is there, nobody can tell which belongs to the tests, and no report can
        be read.
    """
    since, unknown = evidence.began(given)
    if unknown:
        return evidence.Found(lost=(unknown,))
    folder, name = given.root / given.text("COVERAGE_BELOW"), given.text(
        "COVERAGE_NAME"
    )
    new: list[Path] = []
    old: list[Path] = []
    for path, written in _below(folder, name):
        why = fresh.too_old(given, path, written, since)
        (old if why else new).append(path)
        if why:
            print(f"{given.shown(path)} {why}")
    usual = folder / USUAL / name
    if len(new) > 1 and usual not in new:
        names = ", ".join(map(given.shown, new[:MOST_NAMED]))
        return evidence.Found(
            broken=f"This run wrote {len(new)} files called {name}: {names}. {ADVICE}"
        )
    if new:
        chosen = usual if usual in new else new[0]
        return evidence.find(
            Given({**given.env, "COVERAGE_FILES": str(chosen)}), "COVERAGE_FILES", since
        )
    stale = [f"{given.shown(path)} is older than this run" for path in old[:1]]
    lost = f"this run wrote no {name} below {given.shown(folder)}. {ADVICE}"
    return evidence.Found(lost=(*stale, lost))


def _below(folder: Path, name: str) -> list[tuple[Path, int]]:
    """Return the regular files with a name and their times; no linked folder counts."""
    found = []
    for place, folders, files in os.walk(folder):
        folders[:] = sorted(one for one in folders if one not in FOREIGN)
        path = Path(place, name)
        # A file that is gone again, or that nobody may look at, is no report.
        with suppress(OSError):
            if name in files and path.is_file():
                found.append((path, path.stat().st_mtime_ns))
    return found
