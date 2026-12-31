# SPDX-License-Identifier: MIT
"""A worker writes every path of its coverage files from its workspace (#2123).

Whoever joins the files of several workers does not know where each had its
workspace, nor whether a backslash separates folders there. So the worker that
wrote a file, and knows, writes each path in it anew (``coverage_paths``): the
file names of Cobertura, the ``SF`` lines of LCOV, the file names of Istanbul's
and coverage.py's JSON. Nothing else in the file changes.

A Cobertura report names a file below a source folder. Folder and name are one
path, and are placed together: the name becomes that path, and the folder the
workspace itself. A report with several folders does not say below which one a
name is, so it stays as it is and joins no other.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Sequence

from . import coverage_paths

_SOURCE = re.compile(r"(<source>)(.*?)(</source>)", re.DOTALL)
_FILENAME = re.compile(r"""(\bfilename=)(["'])(.*?)\2""", re.DOTALL)
_RECORD = re.compile(r"^SF:(.*?)(\r?)$", re.MULTILINE)
_CLASS = re.compile(r"<class[\s>]")


def relocated(raw: bytes, workspaces: Sequence[str]) -> bytes:
    """Return a coverage file with its paths as a worker writes them.

    Args:
        raw: The content of the file, as the tool wrote it.
        workspaces: The workspace in every form the runner names it.

    Returns:
        The file with its paths changed, and nothing else.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw  # no report: the reader says so

    def placed(path: str) -> str:
        """Return what this worker writes instead of a path."""
        return coverage_paths.written(path, workspaces)

    start = text.lstrip()[:1]
    if start == "{":
        return _json(text, placed).encode("utf-8")
    if start == "<":
        folders = [html.unescape(found[1]) for found in _SOURCE.findall(text)]
        named_all = len(_FILENAME.findall(text)) == len(_CLASS.findall(text))
        if len(folders) > 1 or not named_all:
            return raw  # a name without its folder would be another file

        def named(found: re.Match[str]) -> str:
            """Return a file name as the path that its folder and it make."""
            path = coverage_paths.below("".join(folders), html.unescape(found[3]))
            return found[1] + found[2] + html.escape(placed(path)) + found[2]

        text = _SOURCE.sub(lambda found: f"{found[1]}.{found[3]}", text)
        return _FILENAME.sub(named, text).encode("utf-8")
    text = _RECORD.sub(lambda found: f"SF:{placed(found[1])}{found[2]}", text)
    return text.encode("utf-8")


def _json(text: str, placed: Callable[[str], str]) -> str:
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
        for plain in (True, False) if place != name else ():
            old, new = (json.dumps(one, ensure_ascii=plain) for one in (name, place))
            text = text.replace(old, new)
    return text
