# SPDX-License-Identifier: MIT
"""Find the coverage report of a tool that chooses its own folder (#2123).

Vitest writes where the project's configuration says. The configuration stays as it is,
so after the run the report is looked for below the folder the tests ran in.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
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
    """Return the coverage files of this run.

    With ``COVERAGE_NAME`` it is the one report of that name in ``COVERAGE_FROM``, the
    folder the tests ran in. The one in ``coverage/`` is looked at first, by itself: the
    folder can be a link. Then every other folder is searched, without following links.

    Args:
        given: The environment.

    Returns:
        The report this run wrote. When it wrote several and none in ``coverage/``,
        nobody can tell which belongs to the tests, and no report can be read.
    """
    since, unknown = evidence.began(given)
    name = given.text("COVERAGE_NAME")
    if not name:
        return evidence.find(given, "COVERAGE_FILES", since, unknown)
    if unknown:
        return evidence.Found(lost=(unknown,))
    folder = given.root / given.text("COVERAGE_FROM")
    usual = folder / USUAL / name
    new, old = _sorted(given, since, [usual])
    if not new:
        new, late = _sorted(given, since, _below(folder, name))
        old = list(dict.fromkeys([*old, *late]))
    if len(new) > 1:
        names = ", ".join(map(given.shown, new[:MOST_NAMED]))
        return evidence.Found(
            broken=f"This run wrote {len(new)} files called {name}: {names}. {ADVICE}"
        )
    if new:
        return evidence.find(
            Given({**given.env, "COVERAGE_FILES": str(new[0])}), "COVERAGE_FILES", since
        )
    stale = [f"{given.shown(path)} is older than this run" for path in old[:1]]
    lost = f"this run wrote no {name} below {given.shown(folder)}. {ADVICE}"
    return evidence.Found(lost=(*stale, lost))


def output(given: Given, found: evidence.Found) -> str | None:
    """Return the output ``coverage-file``: the file that the record was made of.

    It is relative to ``COVERAGE_FROM``; without that there is no such output.
    ``COVERAGE_PAGE`` names the report the caller asked for when the figures come from
    another file beside it. Without a file of this run the output is empty, whatever an
    earlier run left.

    Args:
        given: The environment.
        found: The files of the record. They are not looked for again: another process
            may have written one since.
    """
    base = given.text("COVERAGE_FROM")
    if not base:
        return None
    if not found.paths:
        return ""
    path = found.paths[0]
    if page := given.text("COVERAGE_PAGE"):
        path = path.with_name(page)
        if not _sorted(given, evidence.began(given)[0], [path])[0]:
            return ""
    return Path(os.path.relpath(path, given.root / base)).as_posix()


def _sorted(
    given: Given, since: int, paths: Iterable[Path]
) -> tuple[list[Path], list[Path]]:
    """Return the regular files of this run, and those from before it."""
    new: list[Path] = []
    old: list[Path] = []
    for path in paths:
        # A file that is gone again, or that nobody may look at, is no report.
        with suppress(OSError):
            if path.is_file():
                late = fresh.too_old(given, path, path.stat().st_mtime_ns, since)
                (old if late else new).append(path)
    return new, old


def _below(folder: Path, name: str) -> Iterator[Path]:
    """Return every place of a file with a name, not following a link to a folder."""
    for place, folders, files in os.walk(folder):
        folders[:] = sorted(one for one in folders if one not in FOREIGN)
        if name in files:
            yield Path(place, name)
