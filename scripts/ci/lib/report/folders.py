# SPDX-License-Identifier: MIT
"""No record and no report holds a folder of the runner (#2123).

A path in the workspace is written from the workspace. A file outside it is named by
its last part alone. In any other text, such as a message, the folders the runner
says it has are taken away and the rest stays as the tool wrote it: ``…`` stands for
a temporary folder or the tool cache and ``~`` for the home folder. The workspace may
be reached through a link, so each folder counts in the form that is given and in the
one it resolves to.

A test names in ``hidden`` which of its texts were changed.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable
from functools import cached_property
from pathlib import Path
from typing import Any

from .codec import build, plain
from .given import Given
from .model import Record

HIDDEN = {
    "RUNNER_TEMP": "…",
    "TMPDIR": "…",
    "RUNNER_TOOL_CACHE": "…",
    "RUNNER_WORKSPACE": "…",
    "HOME": "~",
}
# A test's own words. Its file and suite are places, which are always relative.
TEXTS = ("id", "message", "name", "variant", "reason")
_OUTSIDE = re.compile(r"/|[A-Za-z]:/|\.\.(/|$)|…|~/")
_ABSOLUTE = re.compile(r"[/\\]|[A-Za-z]:[/\\]")
_CLIMBS = re.compile(r"(?:\.\.[/\\])+(?:[^\s:/\\]+[/\\])*")


class Folders:
    """The folders of this runner, as the workflow and the runner name them."""

    def __init__(self, given: Given) -> None:
        self.given = given

    @cached_property
    def _signs(self) -> dict[str, str]:
        """Return every form of each folder, with what stands for it."""
        found: dict[str, str] = {}
        given = self.given
        own = [
            given.text("TESTS_ROOT"),
            given.text("GITHUB_WORKSPACE"),
            str(given.root),
        ]
        places = [(path, "") for path in own]
        places += [(given.text(name), sign) for name, sign in HIDDEN.items()]
        places.append(("/tmp", "…"))  # nosec B108 - a name to take away, not a file
        for path, sign in places:
            for form in _forms(path):
                found.setdefault(form, sign)
        return found

    @cached_property
    def _pattern(self) -> re.Pattern[str]:
        """Return what finds a folder where a path can begin."""
        longest = sorted(self._signs, key=len, reverse=True)
        names = "|".join(map(re.escape, longest))
        start = r"(?:(?<=://)|(?<![\w./~\\-]))(?:file://)?"
        return re.compile(rf"{start}({names})(?:([/\\])|(?![\w.-]))")

    def root_in(self, contents: Iterable[bytes]) -> str:
        """Return the form of the workspace that files name, for their reader."""
        own = [form for form, sign in self._signs.items() if not sign]
        files = tuple(contents)
        for form in own:
            if any(form.encode() in raw for raw in files):
                return form
        return self.given.text("TESTS_ROOT") or str(self.given.root)

    def workspaces(self) -> list[str]:
        """Return the workspace in every form a file of this runner may name it.

        A coverage file names its source files by paths. Which of them lie in
        the workspace, and where, is said in one place: ``coverage_paths``.
        """
        return [form for form, sign in self._signs.items() if not sign]

    def text(self, value: str) -> str:
        """Return a text without the folders of the runner."""

        def instead(match: re.Match[str]) -> str:
            """Return what stands for one folder."""
            sign, slash = self._signs[match[1]], match[2] or ""
            return f"{sign}{slash}" if sign else ("" if slash else ".")

        return self._pattern.sub(instead, value) or ("." if value else "")

    def path(self, value: str) -> str:
        """Return a file's path from the workspace, or its last part."""
        path = self.text(value).removeprefix("file://").replace("\\", "/")
        path = posixpath.normpath(path)
        return posixpath.basename(path) or "." if _OUTSIDE.match(path) else path

    def clean(self, record: Record) -> Record:
        """Return the record without any folder of the runner."""
        return build(self._walk(plain(record)))

    def _walk(self, value: Any, key: str = "") -> Any:
        """Return a part of the record's JSON with every text cleaned."""
        if isinstance(value, dict):
            found = {name: self._walk(one, name) for name, one in value.items()}
            for name in ("id", "suite"):
                if isinstance(value.get(name), str):
                    same = value[name] == value.get("file")  # a file that did not load
                    kept = _CLIMBS.sub("", found[name], count=1)
                    climbs = _CLIMBS.match(found[name])
                    found[name] = (
                        found["file"] if same else kept if climbs else found[name]
                    )
            changed = [name for name in TEXTS if found.get(name) != value.get(name)]
            if changed and isinstance(value.get("id"), str):
                found["hidden"] = changed
            return found
        if isinstance(value, list):
            return [self._walk(one, key) for one in value]
        if not isinstance(value, str) or key.endswith("url"):
            return value
        return self.path(value) if key in ("file", "path") else self.text(value)


def _forms(path: str) -> set[str]:
    """Return a folder as given and resolved, with both kinds of slashes.

    Of a relative one, such as ``HOME: app``, only the path it leads to counts. The name
    alone can be a word of a test or of a call.
    """
    if len(path.rstrip("/\\")) < 2:
        return set()  # the root of the file system is no folder of its own
    try:
        both = {path, str(Path(path).resolve())}
    except (OSError, RuntimeError):
        both = {path}
    names = {form.rstrip("/\\") for form in both if _ABSOLUTE.match(form)}
    return names | {name.replace("\\", "/") for name in names}
