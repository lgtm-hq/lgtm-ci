# SPDX-License-Identifier: MIT
"""A coverage file leaves its worker with every path written from the workspace (#2123).

The files of shards are joined by another job, which does not know where each
worker had its workspace. So the worker that wrote a file, and knows, writes
each path in it as its place below the workspace (``coverage_paths``): the
source folders and absolute file names of Cobertura, the ``SF`` lines of LCOV,
the file names of Istanbul's and coverage.py's JSON. Nothing else in the file
changes, and a path that leads out of the workspace stays as the tool wrote it.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Sequence

from . import coverage_paths

_SOURCE = re.compile(r"(<source>)(.*?)(</source>)", re.DOTALL)
_FILENAME = re.compile(r"""(\bfilename=)(["'])(.*?)\2""", re.DOTALL)
_RECORD = re.compile(r"^SF:(.*?)(\r?)$", re.MULTILINE)


def relocated(raw: bytes, workspaces: Sequence[str]) -> bytes:
    """Return a coverage file whose paths in the workspace are written from it.

    Args:
        raw: The content of the file, as the tool wrote it.
        workspaces: The workspace in every form the runner names it.

    Returns:
        The file with those paths changed, and nothing else.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw  # no report: the reader says so

    def placed(path: str) -> str | None:
        """Return the place of a path that starts in the workspace."""
        inside = coverage_paths.anchored(path) and workspaces
        return coverage_paths.place(path, workspaces) if inside else None

    start = text.lstrip()[:1]
    if start == "{":
        return _json(text, placed).encode("utf-8")
    if start == "<":
        text = _SOURCE.sub(
            lambda found: found[1] + _xml(found[2], placed) + found[3], text
        )
        text = _FILENAME.sub(
            lambda found: found[1] + found[2] + _xml(found[3], placed) + found[2], text
        )
        return text.encode("utf-8")
    text = _RECORD.sub(
        lambda found: f"SF:{placed(found[1]) or found[1]}{found[2]}", text
    )
    return text.encode("utf-8")


def _xml(written: str, placed: coverage_paths.Placed) -> str:
    """Return the text of an XML element or attribute with its path placed."""
    place = placed(html.unescape(written))
    return written if place is None else html.escape(place, quote=True)


def _json(text: str, placed: coverage_paths.Placed) -> str:
    """Return a JSON report with the names of its files placed.

    A name is changed as the text it is written with, so that every number
    keeps the digits its tool gave it.
    """
    try:
        data = json.loads(text)
    except ValueError:
        return text
    files = data.get("files") if isinstance(data, dict) else None
    names = files if isinstance(files, dict) else data if isinstance(data, dict) else {}
    for name in names:
        place = placed(name)
        for plain in (True, False) if place is not None else ():
            old, new = (json.dumps(one, ensure_ascii=plain) for one in (name, place))
            text = text.replace(old, new)
    return text
