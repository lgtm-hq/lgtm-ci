#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refuse a site on which one report would replace another or a page (#2203).

Usage: python3 -I bundle_places.py folders            the manifest comes on stdin
       python3 -I bundle_places.py files REPORT SITE FOLDER

``folders`` reads the whole manifest before anything is downloaded and stops when two
entries have the same ``dest``. ``files`` compares a downloaded report with the folder
of the site it goes into. Both exit 1 and say which ones. Standard library only.
"""

from __future__ import annotations

import json
import posixpath
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = str(Path(__file__).resolve().parents[1] / "lib")
if LIB not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, LIB)

messages: Any = import_module("report.message")
place: Any = import_module("report.place")
TITLE = "🌐 Site"
SHOWN = 3


def twice(manifest: object) -> list[str]:
    """Return a sentence for each invalid or duplicated folder in a manifest."""
    entries = manifest.get("bundles") if isinstance(manifest, dict) else None
    wanted: dict[str, list[str]] = {}
    bad: list[str] = []
    for index, entry in enumerate(entries if isinstance(entries, list) else []):
        if not isinstance(entry, dict):
            continue
        folder = entry.get("dest")
        name = str(entry.get("id") or f"bundle-{index}")
        if "dest" not in entry or folder == "":
            continue
        if not isinstance(folder, str) or "\n" in folder or "\r" in folder:
            bad.append(f"{name} has a non-string or multiline dest")
            continue
        wanted.setdefault(posixpath.normpath(folder), []).append(name)
    dupes = [
        f"{' and '.join(names)} both go into {folder}"
        for folder, names in wanted.items()
        if len(names) > 1
    ]
    return [*bad, *dupes]


def replaced(report: Path, target: Path, site: Path | None = None) -> list[str]:
    """Return paths in a report that conflict with files or folders in the site."""
    if site is not None:
        current = site
        for part in target.relative_to(site).parts:
            current = current / part
            if current.exists() and not current.is_dir():
                return [current.relative_to(site).as_posix()]
    elif target.exists() and not target.is_dir():
        return [target.name]
    hits: set[str] = set()
    for path in report.rglob("*"):
        rel = path.relative_to(report)
        dest = target / rel
        if dest.exists() and (path.is_file() or (path.is_dir() and not dest.is_dir())):
            hits.add(rel.as_posix())
        else:
            for ancestor in rel.parents:
                if ancestor == Path():
                    continue
                node = target / ancestor
                if node.exists() and not node.is_dir():
                    hits.add(ancestor.as_posix())
    return sorted(hits)


def _stop(result: str, step: str) -> int:
    """Say what is wrong as an error line."""
    steps = (messages.Step(step),)
    wrong = messages.Message(TITLE, messages.Box.FAILED, result, steps=steps)
    print(place.error_line(wrong))
    return 1


def main(arguments: list[str]) -> int:
    """Run one of the two checks."""
    if arguments == ["folders"]:
        found = twice(json.load(sys.stdin))
        say = "Two reports would be in one folder"
        step = "Give each report a dest of its own in the bundle manifest."
    elif len(arguments) == 4 and arguments[0] == "files":
        site = Path(arguments[2])
        found = replaced(Path(arguments[1]), site / arguments[3], site)
        say = f"The report for {arguments[3]} would replace files of the site"
        step = "Give the report a dest that the site does not use."
    else:
        print("usage: bundle_places.py folders|files ...", file=sys.stderr)
        return 2
    if not found:
        return 0
    more = f" and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return _stop(f"{say}: {', '.join(found[:SHOWN])}{more}", step)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
