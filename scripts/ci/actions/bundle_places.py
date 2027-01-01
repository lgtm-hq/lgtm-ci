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
    """Return a sentence for each folder that two reports of a manifest want."""
    entries = manifest.get("bundles") if isinstance(manifest, dict) else None
    wanted: dict[str, list[str]] = {}
    for index, entry in enumerate(entries if isinstance(entries, list) else []):
        folder = entry.get("dest") if isinstance(entry, dict) else None
        if isinstance(folder, str) and folder:
            name = str(entry.get("id") or f"bundle-{index}")
            wanted.setdefault(posixpath.normpath(folder), []).append(name)
    return [
        f"{' and '.join(names)} both go into {folder}"
        for folder, names in wanted.items()
        if len(names) > 1
    ]


def replaced(report: Path, target: Path) -> list[str]:
    """Return the files of a report that are in the folder of the site already."""
    files = (path.relative_to(report) for path in report.rglob("*") if path.is_file())
    return sorted(path.as_posix() for path in files if (target / path).exists())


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
        found = replaced(Path(arguments[1]), Path(arguments[2]) / arguments[3])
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
