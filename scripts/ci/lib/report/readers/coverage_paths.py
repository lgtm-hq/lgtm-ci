# SPDX-License-Identifier: MIT
"""Which source file a coverage report means: the one place that says so (#2123).

A report names a source file by a path, some below a source folder of their own.
Two reports mean the same file exactly when both paths lead to the same place
below the workspace, so every path becomes that place here, and nowhere else:

- the text is kept as it is written: ``src`` and ``src `` are two folders;
- a path starts at a root (``/``), at a drive (``C:\\``) or at a share of a
  network (``\\\\host\\share``), or it starts nowhere and is then a path below the
  workspace. The workspace itself is a folder like any below it;
- a path that starts somewhere else than in the workspace has no place. It is
  never printed: a reason names no folder of a runner.

The worker that wrote a report knows its workspace, so it places the paths
before the report leaves it (``relocated`` in ``coverage_relocate.py``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

#: What gives a path its place, or None.
Placed = Callable[[str], "str | None"]
#: A share of a network: two separators, a host and a share.
_SHARE = re.compile(r"[\\/]{2}([^\\/]+)[\\/]+([^\\/]+)")
_DRIVE = re.compile(r"([A-Za-z]):(?=[\\/]|$)")


@dataclass(frozen=True)
class _Path:
    """A path in parts: where it starts, and the folders down to its end."""

    #: Empty for a path that starts nowhere, else the root, drive or share.
    start: str
    parts: tuple[str, ...]


def _parts(rest: str, windows: bool) -> list[str]:
    """Return the names of a path; only Windows knows two separators."""
    return re.split(r"[\\/]", rest) if windows else rest.split("/")


def _parsed(text: str, windows: bool = False) -> _Path | None:
    """Return a path in parts, or None when it climbs above where it starts.

    Args:
        text: The path as a report writes it.
        windows: Whether a path that starts nowhere is one of Windows, where a
            backslash separates folders too.
    """
    share, drive = _SHARE.match(text), _DRIVE.match(text)
    if share:
        start = f"//{share.group(1).casefold()}/{share.group(2).casefold()}"
        names = _parts(text[share.end() :], True)
    elif drive:
        start, names = f"{drive.group(1).upper()}:", _parts(text[2:], True)
    elif text.startswith("/"):
        start, names = "/", _parts(text, False)
    else:
        start, names = "", _parts(text, windows)
    kept: list[str] = []
    for name in names:
        if name == "..":
            if not kept:
                return None
            kept.pop()
        elif name not in ("", "."):
            kept.append(name)
    return _Path(start, tuple(kept))


def anchored(path: str) -> bool:
    """Tell whether a path starts at a root, a drive or a share."""
    found = _parsed(path)
    return found is not None and bool(found.start)


def shown(path: str) -> str:
    """Return how a reason names a source file: never by a folder of a runner.

    A path that starts at a root, a drive or a share is named by its last part.
    """
    found = _parsed(path)
    if found is None or not found.start:
        return path[:80]
    return (found.parts[-1] if found.parts else "a source file")[:80]


def below(folder: str, name: str) -> str:
    """Return the path of a file that a report names below one of its folders.

    A name that starts at a root, a drive or a share is below no folder.
    """
    named = _parsed(name)
    if not folder or named is None or named.start:
        return name
    windows = (_parsed(folder) or _Path("", ())).start not in ("", "/")
    if folder.endswith(("/", "\\") if windows else "/"):
        return folder + name
    return folder + ("\\" if windows else "/") + name


def place(path: str, workspaces: Sequence[str]) -> str | None:
    """Return where a path leads below the workspace, or None when it leads out.

    Args:
        path: The path of a source file, as a report writes it.
        workspaces: The workspace in every form its runner names it. Without
            one, only a path that starts nowhere has a place.

    Returns:
        The place with ``/`` between folders, ``.`` for the workspace itself.
    """
    roots = [root for root in map(_parsed, workspaces) if root is not None]
    windows = any(root.start not in ("", "/") for root in roots)
    found = _parsed(path, windows)
    if found is None:
        return None
    if not found.start:
        return "/".join(found.parts) or "."
    for root in roots:
        depth = len(root.parts)
        if root.start == found.start and found.parts[:depth] == root.parts:
            return "/".join(found.parts[depth:]) or "."
    return None
