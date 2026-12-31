# SPDX-License-Identifier: MIT
"""Which source file a coverage report means: the one place that says so (#2123).

A report names a source file by a path, some below a source folder of their own.
Two reports mean the same file exactly when both paths lead to the same place
below the workspace. Where that is, is decided once, on the worker that wrote
the report: it knows its workspace and whether a backslash separates folders
there. ``written`` gives what the worker writes instead of each path:

- a path into the workspace becomes the path from the workspace, with ``/``
  between folders;
- every other path stays one that visibly leads elsewhere: it starts at a root
  (``/``), at a drive (``C:\\``) or at a share of a network
  (``\\\\host\\share``), or it climbs out with ``..``.

Whoever joins the reports later only reads that (``place``) and compares with
no folder of its own. The text of a name is kept: ``src`` and ``src `` are two
folders. A path that leads elsewhere is never printed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

#: A share of a network: two separators, a host and a share.
_SHARE = re.compile(r"[\\/]{2}([^\\/]+)[\\/]+([^\\/]+)")
_DRIVE = re.compile(r"([A-Za-z]):(?=[\\/]|$)")
_EITHER = re.compile(r"[\\/]")


def _parsed(text: str, windows: bool = False) -> tuple[str, tuple[str, ...]]:
    """Return where a path starts, and its names with ``..`` taken away.

    Args:
        text: The path as a report writes it.
        windows: Whether a path that starts nowhere is one of Windows, where a
            backslash separates folders too.

    Returns:
        The root, drive or share, or an empty text for a path that starts
        nowhere, and the names from there on. Only what climbs out of a path
        that starts nowhere is left of ``..``, in front.
    """
    share, drive = _SHARE.match(text), _DRIVE.match(text)
    if share:
        start = f"//{share.group(1).casefold()}/{share.group(2).casefold()}"
        rest, windows = text[share.end() :], True
    elif drive:
        start, rest, windows = f"{drive.group(1).upper()}:", text[2:], True
    else:
        start, rest = ("/" if text.startswith("/") else ""), text
    kept: list[str] = []
    for name in _EITHER.split(rest) if windows else rest.split("/"):
        if name == ".." and kept and kept[-1] != "..":
            kept.pop()
        elif name == ".." and not start or name not in ("", ".", ".."):
            kept.append(name)
    return start, tuple(kept)


def shown(path: str) -> str:
    """Return how a reason names a source file: never by a folder of a runner.

    A path that leads elsewhere than into the workspace is named by its last part.
    """
    if place(path) is not None:
        return path[:80]
    names = [name for name in _parsed(path, True)[1] if name != ".."]
    return (names[-1] if names else "a source file")[:80]


def below(folder: str, name: str) -> str:
    """Return the path of a file that a report names below one of its folders.

    A name that starts at a root, a drive or a share is below no folder. Any
    other is read from the folder, ``..`` included: ``../util.js`` below
    ``a/tests`` is ``a/util.js``.
    """
    if not folder or _parsed(name)[0]:
        return name
    windows = _parsed(folder)[0] not in ("", "/")
    if folder.endswith(("/", "\\") if windows else "/"):
        return folder + name
    return folder + ("\\" if windows else "/") + name


def place(path: str) -> str | None:
    """Return where a path that a worker wrote leads below the workspace.

    Returns:
        The place with ``/`` between folders, ``.`` for the workspace itself,
        or None for a path that leads elsewhere.
    """
    start, names = _parsed(path)
    if start or names[:1] == ("..",):
        return None
    return "/".join(names) or "."


def written(path: str, workspaces: Sequence[str]) -> str:
    """Return what a worker writes instead of a path of one of its reports.

    Args:
        path: The path as the tool wrote it.
        workspaces: The workspace in every form its runner names it.

    Returns:
        The path from the workspace where it starts in it. A path that starts
        nowhere keeps its names, with ``/`` between them: what it is read from,
        a source folder or the workspace, stands beside it. A path that starts
        elsewhere stays as it is.
    """
    roots = [_parsed(root) for root in workspaces]
    windows = any(start not in ("", "/") for start, _ in roots)
    start, names = _parsed(path, windows)
    if not start:
        return "/".join(_EITHER.split(path)) if windows else path
    for root, folders in roots:
        if root == start and names[: len(folders)] == folders:
            return "/".join(names[len(folders) :]) or "."
    return path
