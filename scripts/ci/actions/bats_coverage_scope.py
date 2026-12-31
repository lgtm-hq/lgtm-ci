#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Say which files a coverage run measures, and which it cannot (#2178).

kcov takes a file for a shell script when its name ends in ``.sh`` or when the
letters ``sh`` stand anywhere in its first 80 bytes. So a README counts, and a
``.bash`` file without a first line is missed. This module decides instead, with
the rule in ``bash_files.py``, and gives kcov the exact list.

Run as a script, before the tests, it prints the scope as JSON. ``bats_coverage.py``
reads that for kcov's arguments, and names what was not measured afterwards.

Environment variables:
    COVERAGE_INCLUDE_PATHS  comma-separated files and folders below the working
                            directory (default: scripts/ci/lib)
    COVERAGE_ON_EMPTY       ``not-applicable``: no script to measure is no error
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

# pylint: disable=wrong-import-position
from bash_files import Shell, shell_of  # noqa: E402
from workflow_command import escape_command_data  # noqa: E402

DEFAULT = "scripts/ci/lib"
#: Test helpers, temporary files and BATS itself, by any part of their path in the
#: checkout. They are left out on purpose, so nobody is told about them.
SKIPPED = ("/tests/", "/tmp/", "/bats-")  # nosec B108 - parts of a path, no file
#: Linux takes no longer argument, its closing byte included (MAX_ARG_STRLEN).
LONGEST = 131_072
#: As many files as a record can name (MAX_FILES in report/declare.py).
MOST_NAMED = 12_800
#: How far kcov looks for the letters, and how far a file's comments may reach.
KCOV_LOOKS, HEAD = 80, 65_536
#: What was not measured, beside the coverage report.
RESULT = "not-measured.json"
UNSEEN, OTHER_SHELL, SH = "unseen", "other-shell", "sh-not-followed"
_CODE = re.compile(rb"^[ \t]*[^\s#]", re.MULTILINE)


class Stop(Exception):
    """The run cannot be measured; the message says what to change."""


@dataclass
class Scope:
    """What a run measures. Every path is absolute and holds no link."""

    #: The folders in which kcov looks for scripts that no test runs.
    places: list[str] = field(default_factory=list)
    #: The scripts kcov gets, each with ``bash`` or ``sh``.
    scripts: dict[str, str] = field(default_factory=dict)
    #: Shell files that kcov cannot follow.
    others: list[str] = field(default_factory=list)


def say(kind: str, message: str) -> None:
    """Write a GitHub annotation, beside the JSON on standard output."""
    print(f"::{kind}::{escape_command_data(message)}", file=sys.stderr)


def places(value: str, root: Path) -> list[Path]:
    """Return the files and folders a caller names; a missing one only warns."""
    listed = (name.strip().removeprefix("./") for name in value.split(","))
    names = [name.removesuffix("/") for name in listed]
    found = []
    for name in filter(None, names):
        if name.startswith("/") or ".." in name.split("/"):
            raise Stop(
                "coverage-include-path entries must be repo-relative paths without "
                f"'..' segments, got: {name}"
            )
        if (root / name).exists() and not _is_link(root, name):
            found.append(root / name)
        elif (root / name).exists():
            say(
                "warning",
                "coverage-include-path entry is a link or lies behind one, skipped: "
                f"{name}. Name the file or folder itself",
            )
        else:
            say(
                "warning",
                "coverage-include-path entry not found in the checkout, skipped: "
                f"{name}",
            )
    if not found:
        raise Stop(
            "None of the coverage-include-path entries exist in the checkout "
            f"({' '.join(filter(None, names)) or 'none'}); set the "
            "coverage-include-path input to your library path (COVERAGE_INCLUDE_PATHS)"
        )
    return found


def _is_link(root: Path, name: str) -> bool:
    """Tell whether a name leads elsewhere, as a link does that a walk leaves out."""
    direct = os.path.join(os.path.realpath(root), os.path.normpath(name))
    return os.path.realpath(root / name) != os.path.normpath(direct)


def files(place: str) -> Iterator[str]:
    """Return the regular files of a folder, or a file itself, as kcov walks them."""
    if os.path.isfile(place):
        yield place
    for folder, _, names in os.walk(place):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                yield path


def scope_of(found: list[Path]) -> Scope:
    """Sort the files of these places into scripts and other shell files."""
    real = [os.path.realpath(place) for place in found]
    # kcov only walks folders: of a file it needs the one it lies in.
    folders = (one if os.path.isdir(one) else os.path.dirname(one) for one in real)
    scope = Scope(places=list(dict.fromkeys(folders)))
    for path in sorted({path for place in real for path in files(place)}):
        if any(part in f"/{shown(path)}" for part in SKIPPED):
            continue
        try:
            with open(path, "rb") as stream:
                shell = shell_of(path, stream.read(HEAD))
        except OSError as error:
            raise Stop(f"{shown(path)} cannot be read: {error.strerror}") from error
        if shell in (Shell.BASH, Shell.SH):
            scope.scripts[path] = shell.value
        elif shell is Shell.OTHER:
            scope.others.append(path)
    return scope


def check(scope: Scope, on_empty: str) -> None:
    """Stop when kcov could not get exactly these scripts."""
    for path in (*scope.places, *scope.scripts):
        if "," in path:
            raise Stop(
                f"{shown(path)} has a comma in its name, and kcov splits its list at "
                "commas. Rename it, or name only other paths in coverage-include-path"
            )
    size = max(map(len, map(os.fsencode, kcov_args(scope)))) + 1
    if size > LONGEST:
        raise Stop(
            f"The list of {len(scope.scripts)} Bash scripts is {size} bytes long, "
            f"and the system takes {LONGEST} for one argument. Name fewer folders in "
            "coverage-include-path"
        )
    if len(scope.others) > MOST_NAMED:
        raise Stop(
            f"{len(scope.others)} files are for another shell than Bash, and a report "
            f"names {MOST_NAMED}. Name fewer folders in coverage-include-path"
        )
    if not scope.scripts and on_empty != "not-applicable":
        others = f" ({len(scope.others)} for another shell)" if scope.others else ""
        raise Stop(
            "There is no Bash script to measure in "
            f"{' '.join(map(shown, scope.places))}{others}. Set coverage-include-path "
            "to the folder of your scripts, or coverage-on-empty to not-applicable"
        )


def kcov_args(scope: Scope) -> list[str]:
    """Return the arguments with which kcov measures these scripts alone.

    kcov only walks folders, so those stay where it looks for scripts that no test
    ran. The list decides which of the files it finds or follows are reported.
    """
    # Without a list kcov would report every file; this one is never a script.
    listed = ",".join(scope.scripts) or os.devnull
    return [
        f"--bash-parse-files-in-dir={','.join(scope.places)}",
        f"--include-path={listed}",
    ]


def shown(path: str) -> str:
    """Return a path from the checkout, as a report names it."""
    root = os.path.realpath(os.environ.get("GITHUB_WORKSPACE") or ".")
    return os.path.relpath(path, root)


def missed_by_kcov(path: str) -> bool:
    """Tell whether a script has code, and kcov sees it only when a test runs it."""
    raw = Path(path).read_bytes()
    seen = path.endswith(".sh") or b"sh" in raw[:KCOV_LOOKS]
    return not seen and bool(_CODE.search(raw))


def not_measured(
    scope: Scope, hits: Mapping[str, Mapping[int, int]]
) -> list[dict[str, str]]:
    """Return what the report has no true figure for, each file with the reason.

    Args:
        scope: What the run was asked to measure.
        hits: The hits of each line, by the real path of the file.

    Returns:
        The files in the order of their paths. A script for ``sh`` is among them when
        none of its lines ran: kcov follows it only in Bash, and nobody can tell
        whether another shell ran it.
    """
    found = dict.fromkeys(scope.others, OTHER_SHELL)
    for path, shell in scope.scripts.items():
        lines = hits.get(path)
        if lines is None and missed_by_kcov(path):
            found[path] = UNSEEN
        elif lines and shell == Shell.SH.value and not any(lines.values()):
            found[path] = SH
    return [{"file": shown(path), "why": found[path]} for path in sorted(found)]


def load(path: Path) -> Scope:
    """Read what ``main`` printed."""
    return Scope(**json.loads(path.read_text("utf-8")))


def main() -> int:
    """Print the scope of this run, or say why there is none."""
    value = os.environ.get("COVERAGE_INCLUDE_PATHS") or DEFAULT
    try:
        scope = scope_of(places(value, Path.cwd()))
        check(scope, os.environ.get("COVERAGE_ON_EMPTY", ""))
    except Stop as error:
        say("error", str(error))
        return 1
    print(json.dumps(asdict(scope)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
