# SPDX-License-Identifier: MIT
"""What a workflow hands to the two report commands, read strictly (#2123).

Every value comes from the environment, so no text of a caller reaches a shell.
A value that makes no sense is the workflow's mistake: ``Misuse`` says which one
and what to write instead. What a test tool wrote is never a reason for it.
"""

from __future__ import annotations

import glob
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import product
from os.path import join
from pathlib import Path
from typing import Any, TypeVar

from .declare import MAX_MEMBERS, SHORT, Group, Word, bounded
from .model import Leg
from .place import SUMMARY

Kind = TypeVar("Kind", bound=Word)
NUMBER = re.compile(r"0*([0-9]{1,3}(?:\.[0-9]{1,30})?)")
NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}")
# What GitHub refuses in the name of an artifact, and blanks that somebody trims.
UNNAMED = re.compile(r'[":<>|*?\\/\x00-\x1f]|^ |  | $')

#: What the runner and the system say. GitHub lets nobody change its own ones.
RUNNER = (
    "GITHUB_EVENT_NAME",
    "GITHUB_EVENT_PATH",
    "GITHUB_OUTPUT",
    "GITHUB_REPOSITORY",
    "GITHUB_RUN_ATTEMPT",
    "GITHUB_RUN_ID",
    "GITHUB_SERVER_URL",
    "GITHUB_SHA",
    SUMMARY,
    "GITHUB_WORKSPACE",
    "RUNNER_TEMP",
    "RUNNER_TOOL_CACHE",
    "RUNNER_WORKSPACE",
    # A job can set these two. They only hide folders in texts: ``folders.py``.
    "HOME",
    "TMPDIR",
)


class Misuse(ValueError):
    """The command was called wrongly; the message says how to do it right."""


@dataclass(frozen=True)
class Given:
    """The environment of a command, and the names it can read from it."""

    env: Mapping[str, str]
    known: frozenset[str] | None = None

    def raw(self, name: str) -> str:
        """Return a value as it is; empty when it is not set.

        Raises:
            LookupError: The name is in no list of ``inputs.py``, so that a step that
                names its inputs could not give it.
        """
        if self.known is not None and name not in self.known and name not in RUNNER:
            raise LookupError(name)
        return self.env.get(name, "")

    def text(self, name: str) -> str:
        """Return a value without blanks around it; empty when it is not set."""
        return self.raw(name).strip()

    def but(self, **env: str) -> Given:
        """Return the same with other values for some names."""
        return replace(self, env={**self.env, **env})

    def need(self, name: str, about: str) -> str:
        """Return a value the command cannot do without."""
        value = self.text(name)
        if not value:
            raise Misuse(f"{name} is missing: {about}")
        return value

    def name(self, name: str) -> str | None:
        """Return a short name or version, or None."""
        value = " ".join(self.text(name).split())
        return bounded(value, SHORT)[0] or None  # a tool may give a long version

    def pick(self, name: str, kind: type[Kind]) -> Kind | None:
        """Return a word of a closed list, or None when it is not set."""
        value = self.text(name)
        if not value:
            return None
        if value not in list(kind):
            raise Misuse(f"{name} must be one of {', '.join(kind)}, not {value[:40]!r}")
        return kind(value)

    def flag(self, name: str) -> bool:
        """Return a choice of true or false; not set is false."""
        value = self.text(name)
        if value not in ("", "true", "false"):
            raise Misuse(f"{name} must be true or false, not {value[:40]!r}")
        return value == "true"

    def whole(self, name: str, most: int, least: int = 0) -> int | None:
        """Return a whole number, or None when it is not set."""
        value = self.text(name)
        if not value:
            return None
        if not re.fullmatch("[0-9]{1,18}", value) or not least <= int(value) <= most:
            raise Misuse(f"{name} must be a whole number from {least} to {most}")
        return int(value)

    def percent(self, name: str) -> str | None:
        """Return a percentage in plain digits, or None when it is not set."""
        value = self.text(name)
        match = NUMBER.fullmatch(value)
        if value and (match is None or Decimal(match[1]) > 100):
            raise Misuse(f"{name} must be a number from 0 to 100, not {value[:40]!r}")
        return match[1] if match else None

    def lines(self, name: str) -> list[str]:
        """Return the lines of a value that are not blank."""
        return [line.strip() for line in self.text(name).splitlines() if line.strip()]

    def columns(self, name: str, form: str) -> list[list[str]]:
        """Return lines of three values with ``|`` between them."""
        rows = [[part.strip() for part in line.split("|")] for line in self.lines(name)]
        if any(len(row) != 3 for row in rows):
            raise Misuse(f"{name}: each line must be {form}")
        return rows

    @property
    def root(self) -> Path:
        """Return the job's workspace."""
        return Path(self.text("GITHUB_WORKSPACE") or ".").resolve()

    def options(self, name: str) -> list[list[str]]:
        """Return the names each line of a value has, the best first.

        A line is a path or glob from the workspace. ``||`` stands between names of
        which the first with a file of this run counts. A relative name starts in
        the folder ``FILES_FROM``; an absolute one stays as it is.
        """
        folder = self.text("FILES_FROM")
        return [
            [join(folder, option.strip()) for option in line.split("||")]
            for line in self.lines(name)
        ]

    def regular(self, name: str) -> list[Path]:
        """Return the regular files that one path or glob names.

        A folder or a pipe is never opened: it would be no report, or never end.
        """
        if (self.root / name).exists():
            names = [name]
        else:
            names = sorted(glob.glob(name, root_dir=self.root, recursive=True))
        return [self.root / item for item in names if (self.root / item).is_file()]

    def why_none(self, name: str) -> str:
        """Say why a path or glob names no regular file."""
        path = self.root / name
        why = "is not a regular file" if path.exists() else "does not exist"
        if any(sign in name for sign in "*?["):
            why = "matches no file"
        return f"{self.shown(path)} {why}"

    def shown(self, path: Path) -> str:
        """Return a path from the workspace; of any other only the last part.

        The workspace may be reached through a link: both forms are taken off.
        """
        whole = Path(os.path.normpath(self.root / path))
        given = Path(os.path.normpath(self.text("GITHUB_WORKSPACE") or self.root))
        for root in (self.root, given):
            if whole.is_relative_to(root):
                return whole.relative_to(root).as_posix()
        return whole.name

    def artifact(self) -> str:
        """Return ``RESULT_NAME``, the name of the artifact of this job's result."""
        name = self.raw("RESULT_NAME")
        if UNNAMED.search(name) or len(name) > SHORT:
            raise Misuse(
                f"the result of this job cannot be called {name[:80]!r}: at most "
                f'{SHORT} characters, none of " : < > | * ? \\ / and no line break in '
                "it, no blank at an end and no two in a row. Change the input or the "
                "value of the matrix that names it"
            )
        return name

    def call(self) -> str:
        """Return the name of this call of a workflow."""
        name = self.need("REPORT_CALL", "the name of this call")
        if not NAME.fullmatch(name):
            raise Misuse("REPORT_CALL may hold letters, digits, '.', '_' and '-'")
        return name

    def matrix(self, key: str) -> tuple[dict[tuple[str, ...], str], str]:
        """Return the name of each job by its values, and the keys that tell them apart.

        Of several keys, with commas between them, only those with more than one value
        are part of a name: "chromium / shard 2".
        """
        keys = [part.strip() for part in key.split(",")]
        rows = _rows(self.need("MATRIX_JSON", "the matrix"), keys)
        telling = [
            place for place in range(len(keys)) if len({row[place] for row in rows}) > 1
        ] or [0]
        names = {
            row: " / ".join(_part(keys, row, at) for at in telling) for row in rows
        }
        return names, ", ".join(keys[place] for place in telling)

    def jobs(self) -> Leg:
        """Return the jobs this call has, as the place of its first one."""
        call, shards = self.call(), self.whole("SHARD_TOTAL", MAX_MEMBERS, least=1)
        key = self.name("MATRIX_KEY")
        group = Group.SHARDS if shards or self.flag("SHARDS") else Group.MATRIX
        if shards and key:
            raise Misuse("set SHARD_TOTAL or MATRIX_KEY, not both")
        if shards:
            members = tuple(str(number) for number in range(1, shards + 1))
        elif key:
            names, key = self.matrix(key)
            members = tuple(names.values())
        elif group is Group.SHARDS:
            raise Misuse("SHARDS: true needs MATRIX_KEY and MATRIX_JSON")
        else:
            return Leg(leg_id=call, group_name=call)
        return Leg(
            leg_id=members[0], key=key, group=group, group_name=call, members=members
        )


def _part(keys: list[str], row: tuple[str, ...], place: int) -> str:
    """Return one part of a job's name; the number of a shard says that it is one."""
    shard = keys[place] == "shard" and len(keys) > 1
    return f"shard {row[place]}" if shard else row[place]


def _rows(text: str, keys: list[str]) -> list[tuple[str, ...]]:
    """Return the values of the keys in every job of a matrix.

    The matrix is what ``fromJson`` gets in the workflow: ``include`` with one entry
    for each job, each key with its values, or only the list of values of one key.
    """
    try:
        matrix: Any = json.loads(text, parse_float=str, parse_int=str)
    except (ValueError, RecursionError) as error:
        raise Misuse("MATRIX_JSON is not JSON") from error
    shown = ", ".join(map(repr, keys))
    wrong = Misuse(f"MATRIX_JSON must give each job a text or number for {shown}")
    rows: list[tuple[Any, ...]]
    if isinstance(matrix, dict) and isinstance(matrix.get("include"), list):
        entries = [item if isinstance(item, dict) else {} for item in matrix["include"]]
        rows = [tuple(item.get(key) for key in keys) for item in entries]
    else:
        lists: list[Any] = [matrix] if isinstance(matrix, list) else []
        if isinstance(matrix, dict):
            lists = [matrix.get(key) for key in keys]
        if len(lists) != len(keys) or not all(isinstance(one, list) for one in lists):
            raise wrong
        rows = list(product(*lists))
    values = [value for row in rows for value in row]
    if not all(isinstance(one, str) and 0 < len(one) <= SHORT for one in values):
        raise wrong
    if not 0 < len(rows) <= MAX_MEMBERS:
        raise wrong
    if len(set(rows)) < len(rows):
        raise Misuse(
            f"two jobs have the same {shown}; choose a key that tells them apart"
        )
    return rows
