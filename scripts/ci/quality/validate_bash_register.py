#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail on Bash under ``scripts/ci`` that is neither tested nor listed (#1424).

Usage: validate_bash_register.py [--repo-root DIR] [--register FILE]

Every Bash file under ``scripts/ci``, ``scripts/ci/lib`` included, is tested or
listed in ``script-test-coverage-allowlist.txt`` (the register) with a reason.
``bash_files.py`` says what a Bash file is; the rule is in
``docs/source-standard.md``.

A file counts as tested when

- it is named ``*.sh`` and a ``*.bats`` file under ``tests/`` names it, with as
  many folders as it takes to tell it from every other file
  (``cargo/version.sh``); or
- a ``test_*.py`` file under ``tests/python`` has exactly this line:
  ``BASH_UNDER_TEST = "scripts/ci/<path>"``.

``untested-script``
    A file that is not tested and not listed.
``register-format``
    A register line that is not ``<path under scripts/ci> # <reason>``.
``register-duplicate``
    A second entry for one file.
``register-stale``
    An entry whose file is gone or is tested by now.
``register-logic``
    A listed file that is more than glue: over ``LIMIT`` lines, or a line that
    mentions jq, awk or Python, quoted text included. Only comment lines without
    ``$(`` and these plain forms are allowed:
    ``python3 [-I] <file>.py``, ``awk -f <file>.awk`` and
    ``command -v <tool> >/dev/null``.

Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Collection, Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE.parent / "lib", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# pylint: disable=wrong-import-position
from bash_files import is_bash  # noqa: E402
from standard_offence import Offence  # noqa: E402
from standard_ratchet import read  # noqa: E402

SOURCE = "scripts/ci"
TESTS = "tests"
REGISTER = "scripts/ci/quality/script-test-coverage-allowlist.txt"
LIMIT = 50

_ENTRY = re.compile(r"(?P<path>[^\s#]+) # (?P<reason>\S.*)")
# "foo.sh.bak" does not name foo.sh; "foo.sh." at the end of a sentence does.
_URL = re.compile(r"""[a-zA-Z][\w+.-]*://[^\s'"<>]+""")
_NAMED = re.compile(r"[\w./-]+\.sh(?![\w/~-]|\.\S|:\d)")
_DECLARED = re.compile(rf'BASH_UNDER_TEST = "({SOURCE}/[^"]+)"')
_TOOL = re.compile(r"jq|awk|python", re.IGNORECASE)
# The output of "command -v" must be dropped: "$(command -v jq)" runs jq. No
# option may follow the awk file: it could add a program.
_PLAIN = re.compile(
    r"""(?<![^\s(])(?:
        python3\ (?:-I\ )?["']?[\w./${}-]+\.py["']?(?=[\s;|&)]|$)
        | awk\ -f\ ["']?[\w./${}-]+\.awk["']?(?=[\s;|&)]|$)(?!\s+-)
        | command\ -v\ \w+\s*&?>\s*/dev/null
    )""",
    re.VERBOSE,
)


def script_files(repo: Path) -> dict[str, Path]:
    """Return every Bash file under ``scripts/ci``.

    Args:
        repo: The repository root.

    Returns:
        The files by their path relative to ``scripts/ci``, sorted.
    """
    root = repo / SOURCE
    paths = sorted(path for path in root.rglob("*") if path.is_file())
    files = {path.relative_to(root).as_posix(): path for path in paths}
    return {
        name: path for name, path in files.items() if is_bash(name, path.read_bytes())
    }


def bats_names(tests: Path) -> set[str]:
    """Return every ``.sh`` path the BATS files name, and each shorter ending.

    Args:
        tests: The tests root.

    Returns:
        For ``lib/cargo/version.sh``: that, ``cargo/version.sh``, ``version.sh``.
    """
    names: set[str] = set()
    for path in tests.rglob("*.bats"):
        names |= names_in(path.read_text(encoding="utf-8", errors="replace"))
    return names


def names_in(text: str) -> set[str]:
    """Return every ``.sh`` path a text names, and each shorter ending."""
    # Neither a download URL nor an egress entry such as bun.sh:443 is a test.
    paths = _NAMED.findall(_URL.sub(" ", text))
    return {end for named in set(paths) for end in endings(named)}


def declared_scripts(tests: Path) -> set[str]:
    """Return the Bash files the pytest modules declare.

    Args:
        tests: The tests root.

    Returns:
        The repository-relative paths in ``BASH_UNDER_TEST`` lines.
    """
    declared: set[str] = set()
    for path in (tests / "python").rglob("test_*.py"):
        declared |= declared_in(path.read_text(encoding="utf-8", errors="replace"))
    return declared


def declared_in(text: str) -> set[str]:
    """Return the paths in the ``BASH_UNDER_TEST`` lines of a pytest module."""
    matches = map(_DECLARED.fullmatch, text.splitlines())
    return {match[1] for match in matches if match}


def endings(path: str) -> list[str]:
    """Return a path and each shorter ending of it, shortest first."""
    parts = path.split("/")
    return ["/".join(parts[start:]) for start in range(len(parts) - 1, -1, -1)]


def short_names(paths: Collection[str]) -> dict[str, str]:
    """Return for each path the shortest ending that no other path has."""
    shared = Counter(ending for path in paths for ending in endings(path))
    return {
        path: next((end for end in endings(path) if shared[end] == 1), path)
        for path in paths
    }


def tested_scripts(scripts: Sequence[str], tests: Path) -> set[str]:
    """Return the files that a test names or declares.

    Args:
        scripts: Paths relative to ``scripts/ci``.
        tests: The tests root.

    Returns:
        The tested ones among ``scripts``.
    """
    named, declared = bats_names(tests), declared_scripts(tests)
    short = short_names([f"{SOURCE}/{script}" for script in scripts])
    return {
        path.removeprefix(f"{SOURCE}/")
        for path, name in short.items()
        if name in named or path in declared
    }


def parse_register(text: str, name: str) -> tuple[dict[str, int], list[Offence]]:
    """Read the register: ``path # reason`` per line, ``#`` comment lines.

    Args:
        text: The register's content.
        name: The register's path, for the messages.

    Returns:
        The line number per listed file, and one offence per bad line. A line
        without a reason still lists its file, so it is reported once.
    """
    listed: dict[str, int] = {}
    offences = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        entry = _ENTRY.fullmatch(line)
        path = entry["path"] if entry else line.split("#")[0].strip()
        if entry is None:
            what = f"expected '<path under {SOURCE}> # <reason>': {line!r}"
            offences.append(Offence(name, number, "register-format", what))
        if path in listed:
            what = f"{path} is already listed on line {listed[path]}"
            offences.append(Offence(name, number, "register-duplicate", what))
        listed.setdefault(path, number)
    return listed, offences


def logic(text: str) -> list[tuple[int, str]]:
    """Return what makes a Bash file more than glue.

    Args:
        text: The file's content.

    Returns:
        A line number and a few words per finding.
    """
    lines = text.splitlines()
    found = []
    if len(lines) > LIMIT:
        found.append((LIMIT + 1, f"has {len(lines)} lines, over the limit of {LIMIT}"))
    for number, line in enumerate(lines, start=1):
        # In a heredoc, "# $(...)" is text that runs a command, not a comment.
        if line.lstrip().startswith("#") and "$(" not in line:
            continue
        tool = _TOOL.search(_PLAIN.sub("", line))
        if tool:
            found.append((number, f"mentions {tool[0]}"))
    return found


def entry_offences(
    listed: dict[str, int],
    scripts: dict[str, Path],
    tested: set[str],
    name: str,
) -> list[Offence]:
    """Return the entries that are stale or list more than glue.

    Args:
        listed: The line number per listed file.
        scripts: Every Bash file by its path relative to ``scripts/ci``.
        tested: The tested ones among them.
        name: The register's path, for the messages.

    Returns:
        One offence per stale entry and per finding in a listed file.
    """
    offences = []
    for script, number in listed.items():
        if script not in scripts or script in tested:
            why = "has a test" if script in scripts else "does not exist"
            what = f"{script} {why}; remove the entry"
            offences.append(Offence(name, number, "register-stale", what))
            continue
        for line, finding in logic(read(scripts[script], "script")):
            what = f"listed as glue but {finding}; test it and remove the entry"
            offence = Offence(f"{SOURCE}/{script}", line, "register-logic", what)
            offences.append(offence)
    return offences


def check(repo: Path, register: Path) -> tuple[list[Offence], str]:
    """Compare the Bash files, the tests and the register.

    Args:
        repo: The repository root.
        register: The register file.

    Returns:
        The offences, and the counts for the success message.

    Raises:
        ValueError: When a directory is missing or a file does not read.
    """
    for directory in (SOURCE, TESTS):
        if not (repo / directory).is_dir():
            raise ValueError(f"no such directory: {repo / directory}")
    scripts = script_files(repo)
    tested = tested_scripts(list(scripts), repo / TESTS)
    inside = register.is_relative_to(repo)
    name = str(register.relative_to(repo) if inside else register)
    listed, offences = parse_register(read(register, "register"), name)
    for script in scripts.keys() - tested - listed.keys():
        what = (
            f'add a pytest module with BASH_UNDER_TEST = "{SOURCE}/{script}", or, '
            f"for glue only, list it with a reason in {name}"
        )
        offences.append(Offence(f"{SOURCE}/{script}", 1, "untested-script", what))
    offences += entry_offences(
        listed=listed,
        scripts=scripts,
        tested=tested,
        name=name,
    )
    offences.sort(key=lambda item: (item.file, item.line, item.rule, item.what))
    return offences, f"{len(tested)} of {len(scripts)} tested, {len(listed)} listed"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        0 when every Bash file is tested or listed as glue, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=HERE.parents[2])
    parser.add_argument("--register", type=Path, help=f"default: {REGISTER}")
    args = parser.parse_args(argv)
    try:
        offences, counts = check(
            repo=args.repo_root,
            register=args.register or args.repo_root / REGISTER,
        )
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if offences:
        print("Bash that breaks the language rule (docs/source-standard.md):")
        print("\n".join(offence.render() for offence in offences))
        return 1
    print(f"OK: every Bash file is tested or listed ({counts})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
