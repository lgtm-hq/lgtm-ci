#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail on Bash under ``scripts/ci`` that is neither tested nor listed (#1424).

Usage: validate_bash_register.py [--repo-root DIR] [--register FILE]

Every ``*.sh`` file under ``scripts/ci``, ``scripts/ci/lib`` included, is
tested or listed in ``script-test-coverage-allowlist.txt`` (the register) with
a reason. The rule is in ``docs/source-standard.md``.

A file counts as tested when

- a ``*.bats`` file under ``tests/`` names it. A name that several files share
  counts only with its folder (``cargo/version.sh``); or
- a ``test_*.py`` file under ``tests/python`` declares it at module level:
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
    calls ``jq`` or embeds an awk or Python program. Comment lines are skipped.
    Quoted text is not, so a message that names ``jq`` counts as well.

Standard library only.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# pylint: disable=wrong-import-position
from standard_offence import Offence  # noqa: E402
from standard_ratchet import read  # noqa: E402

SOURCE = "scripts/ci"
TESTS = "tests"
REGISTER = "scripts/ci/quality/script-test-coverage-allowlist.txt"
DECLARATION = "BASH_UNDER_TEST"
LIMIT = 50

_ENTRY = re.compile(r"(?P<path>[^\s#]+) # (?P<reason>\S.*)")
_NAMED = re.compile(r"[\w./-]+\.sh(?![\w-])")
_JQ = re.compile(r"(?<![\w.])jq(?![\w.-])")
_AWK = re.compile(r"(?<![\w.-])[gmn]?awk(?![\w.-])(?P<rest>[^|;&]*)")
_AWK_FILE = re.compile(r"\s(?:-f|--file)\b")
_PYTHON = re.compile(
    r"(?P<pipe>\|\s*)?(?<![\w.])(?<!\w-)(?:python[\d.]*|\$\{?PYTHON\w*)\}?[\"']?"
    r"(?P<rest>(?:\s[^|;&)]*)?)(?=[|;&)]|$)",
)
# In a group of short options the first c or m takes the rest of the command.
_PYTHON_CODE = re.compile(r"-[^\W\dcmXW]*c.*|-|<<.*")
_PYTHON_MODULE = re.compile(r"-[^\W\dcmXW]*m.*")
_OUTPUT = re.compile(r"\d*>>?\s*[^\s<]*")


def script_files(repo: Path) -> dict[str, Path]:
    """Return every Bash file under ``scripts/ci``.

    Args:
        repo: The repository root.

    Returns:
        The files by their path relative to ``scripts/ci``, sorted.
    """
    root = repo / SOURCE
    paths = sorted(path for path in root.rglob("*.sh") if path.is_file())
    return {path.relative_to(root).as_posix(): path for path in paths}


def bats_names(tests: Path) -> set[str]:
    """Return every ``.sh`` path the BATS files name, and each shorter ending.

    Args:
        tests: The tests root.

    Returns:
        For ``lib/cargo/version.sh``: that, ``cargo/version.sh``, ``version.sh``.
    """
    names: set[str] = set()
    for path in tests.rglob("*.bats"):
        text = path.read_text(encoding="utf-8", errors="replace")
        for named in set(_NAMED.findall(text)):
            parts = named.split("/")
            names.update("/".join(parts[start:]) for start in range(len(parts)))
    return names


def declared_scripts(tests: Path) -> set[str]:
    """Return the Bash files the pytest modules declare.

    Args:
        tests: The tests root.

    Returns:
        The repository-relative paths in module-level ``BASH_UNDER_TEST``.

    Raises:
        ValueError: When a module with the declaration does not parse.
    """
    declared: set[str] = set()
    for path in (tests / "python").rglob("test_*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if DECLARATION not in text:
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            raise ValueError(f"cannot parse {path}: {error}") from error
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and [ast.unparse(target) for target in node.targets] == [DECLARATION]
                and isinstance(node.value, ast.Constant)
            ):
                declared.add(str(node.value.value))
    return declared


def tested_scripts(scripts: Sequence[str], tests: Path) -> set[str]:
    """Return the files that a test names or declares.

    Args:
        scripts: Paths relative to ``scripts/ci``.
        tests: The tests root.

    Returns:
        The tested ones among ``scripts``.
    """
    named, declared = bats_names(tests), declared_scripts(tests)
    shared = Counter(script.rsplit("/", 1)[-1] for script in scripts)
    tested = set()
    for script in scripts:
        # The path from "ci" down, so a file at the top has a folder too.
        parts = f"ci/{script}".split("/")
        name = parts[-1] if shared[parts[-1]] == 1 else "/".join(parts[-2:])
        if name in named or f"{SOURCE}/{script}" in declared:
            tested.add(script)
    return tested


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


def _runs_python_code(match: re.Match[str]) -> bool:
    """Return whether a Python call takes its program from the command line."""
    words = iter(_OUTPUT.sub("", match["rest"]).split())
    for word in words:
        if _PYTHON_CODE.fullmatch(word):
            return True
        if word in ("-X", "-W"):
            next(words, None)
        elif not word.startswith("-") or _PYTHON_MODULE.fullmatch(word):
            return False
    return match["pipe"] is not None  # echo "..." | python3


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
    start, command = 1, ""
    for number, line in enumerate(lines, start=1):
        if line.lstrip().startswith("#"):
            continue
        if not command:
            start = number
        if line.endswith("\\"):
            command += f"{line[:-1]} "
            continue
        command += line
        if _JQ.search(command):
            found.append((start, "calls jq"))
        if any(not _AWK_FILE.search(call["rest"]) for call in _AWK.finditer(command)):
            found.append((start, "embeds an awk program"))
        if any(_runs_python_code(call) for call in _PYTHON.finditer(command)):
            found.append((start, "embeds a Python program"))
        command = ""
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
            f'add a pytest module with {DECLARATION} = "{SOURCE}/{script}", or, for '
            f"glue only, list it with a reason in {REGISTER}"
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
