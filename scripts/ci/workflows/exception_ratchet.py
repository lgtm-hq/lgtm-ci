# SPDX-License-Identifier: MIT
"""Read and ratchet the exception lists of the workflow guardrails (#2277).

Shared by ``validate_nested_egress_forwarding.py`` and
``validate_egress_input_coverage.py``. Each list names, one per line, a known
violation as a fixed number of key fields followed by a reason. A list may only
shrink: an entry that no longer matches a violation is stale and fails, and in
a ``pull_request`` or ``merge_group`` run an entry that the base revision
(``HEAD^1``) does not list fails too, so a new violation cannot be waved through
by listing it in the same pull request.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "quality"))
# pylint: disable-next=wrong-import-position,import-error
from standard_ratchet import base_file, ci_base_ref, has_commit, read  # noqa: E402

__all__ = [
    "Guardrail",
    "Key",
    "add_arguments",
    "base_entries",
    "compare",
    "expression_code",
    "growth",
    "main",
    "parse",
    "reads_input",
    "run",
]

Key = tuple[str, ...]
WORKFLOWS = Path(".github/workflows")


def expression_code(text: str) -> list[str]:
    """Return each ``${{ ... }}`` expression with single-quoted literals stripped.

    Args:
        text: A workflow string value.

    Returns:
        Code fragments from every closed ``${{ ... }}`` block, with single-quoted
        string literals replaced by spaces so literal text never matches an
        identifier.
    """
    fragments: list[str] = []
    pos = 0
    length = len(text)
    while (start := text.find("${{", pos)) != -1:
        idx = start + 3
        chars: list[str] = []
        in_quote = False
        closed = False
        while idx < length:
            ch = text[idx]
            if in_quote:
                if ch == "'":
                    if idx + 1 < length and text[idx + 1] == "'":
                        idx += 2
                        continue
                    in_quote = False
                idx += 1
                continue
            if ch == "'":
                in_quote = True
                chars.append(" ")
                idx += 1
                continue
            if text[idx : idx + 2] == "}}":
                fragments.append("".join(chars))
                pos = idx + 2
                closed = True
                break
            chars.append(ch)
            idx += 1
        if not closed:
            break
    return fragments


def reads_input(value: Any, name: str) -> bool:
    """Return whether ``value`` has a ``${{ ... }}`` reading ``inputs.<name>``.

    Args:
        value: A parsed workflow value.
        name: The input name to look for.

    Returns:
        True when a closed Actions expression references ``inputs.<name>``
        outside single-quoted string literals and not as a prefix of a longer
        name.
    """
    if not isinstance(value, str) or "${{" not in value:
        return False
    pattern = re.compile(rf"(?<![\w.-])inputs\.{re.escape(name)}(?![\w-])")
    return any(pattern.search(code) for code in expression_code(value))


def parse(text: str, fields: int) -> tuple[dict[Key, str], list[str]]:
    """Parse an exception list.

    Args:
        text: The list's text.
        fields: How many key fields precede the reason on each line.

    Returns:
        The entries (key to reason) and one message per malformed or
        repeated line.
    """
    entries: dict[Key, str] = {}
    problems: list[str] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        words = stripped.split(maxsplit=fields)
        if len(words) <= fields:
            problems.append(f"line {number}: expected {fields} fields and a reason")
            continue
        key = tuple(words[:fields])
        if key in entries:
            problems.append(f"line {number}: {' '.join(key)} is listed twice")
        entries[key] = words[fields]
    return entries, problems


def compare(
    found: Mapping[Key, str],
    allowed: Mapping[Key, str],
) -> tuple[list[str], list[str]]:
    """Split violations into unlisted ones and entries into stale ones.

    Args:
        found: Each violation's key with its message.
        allowed: The listed entries.

    Returns:
        The messages of unlisted violations and the keys of stale entries,
        both sorted.
    """
    unlisted = [found[key] for key in sorted(found) if key not in allowed]
    stale = [" ".join(key) for key in sorted(allowed) if key not in found]
    return unlisted, stale


def add_arguments(parser: argparse.ArgumentParser, repo: Path, listed: str) -> None:
    """Add the options every guardrail with an exception list takes.

    Args:
        parser: The guardrail's parser.
        repo: The default repository root.
        listed: The list's repository path.
    """
    parser.add_argument("--repo-root", type=Path, default=repo)
    parser.add_argument(
        "--exceptions",
        type=Path,
        help=f"the exception list (default: <repo-root>/{listed})",
    )
    parser.add_argument(
        "--base-ref",
        help="compare the list with this revision's copy (CI: HEAD^1)",
    )


def base_entries(
    args: argparse.Namespace,
    paths: tuple[str, str],
    fields: int,
) -> tuple[dict[Key, str] | None, str]:
    """Read the list of the base revision the arguments or the CI event name.

    Args:
        args: Parsed arguments with ``repo_root`` and ``base_ref``.
        paths: The list's and the guardrail script's repository paths.
        fields: How many key fields each line has.

    Returns:
        The base entries (None when there is no base to compare with) and a
        message naming the base.

    Raises:
        ValueError: When the base revision is not in the checkout.
    """
    ref = args.base_ref
    if ref is None:
        ref, skipped = ci_base_ref()
        if ref is None:
            return None, skipped or "no --base-ref given"
    if not has_commit(args.repo_root, ref):
        raise ValueError(f"base revision {ref} is not available; fetch it")
    names = ("the exception list", "no exception list")
    text, name = base_file(args.repo_root, ref, paths, names)
    if text is None:
        return None, name
    return parse(text, fields)[0], name


def growth(
    allowed: Mapping[Key, str],
    base: Mapping[Key, str],
    base_name: str,
    name: str,
) -> list[str]:
    """Return one message per entry the base revision does not list.

    Args:
        allowed: The listed entries.
        base: The base revision's entries.
        base_name: What the base is, for the message.
        name: The list's repository path.

    Returns:
        The messages, sorted by entry.
    """
    hint = f"not in {base_name}; the list may only shrink"
    new = [" ".join(key) for key in sorted(allowed) if key not in base]
    return [f"{name}: new entry `{key}` is {hint}" for key in new]


def run(
    args: argparse.Namespace,
    paths: tuple[str, str],
    fields: int,
    found: Mapping[Key, str],
) -> int:
    """Hold the violations to the list, the list to the base, and report.

    Args:
        args: Parsed arguments from ``add_arguments``.
        paths: The list's and the guardrail script's repository paths.
        fields: How many key fields each line has.
        found: Each violation's key with its message.

    Returns:
        0 when every violation is listed, no entry is stale and the list did
        not grow against the base; 1 otherwise.
    """
    name = paths[0]
    listed = args.exceptions or args.repo_root / name
    try:
        text = read(listed, "exception list") if listed.exists() else ""
        allowed, problems = parse(text, fields)
        base, base_name = base_entries(args, paths, fields)
    except ValueError as error:
        print(f"ERROR: {error}")
        return 1
    problems = [f"{name} {problem}" for problem in problems]
    unlisted, stale = compare(found, allowed)
    problems += unlisted
    problems += [f"{name}: stale entry `{key}`; delete it" for key in stale]
    if base is None:
        print(f"Ratchet against the base skipped: {base_name}")
    else:
        problems += growth(allowed, base, base_name, name)
    for problem in problems:
        print(problem)
    if problems:
        print(f"ERROR: {len(problems)} problem(s)")
        return 1
    print(f"OK: {len(found)} known exception(s) in {name}, none stale")
    return 0


@dataclass(frozen=True)
class Guardrail:
    """What a guardrail with an exception list checks.

    Attributes:
        doc: The guardrail module's docstring; its first line describes the CLI.
        paths: The list's and the guardrail script's repository paths.
        fields: How many key fields each list line has.
        scan: Returns each violation's key and message for a workflows directory;
            raises ``OSError``, ``ValueError`` or a YAML error on a file it
            cannot read.
    """

    doc: str | None
    paths: tuple[str, str]
    fields: int
    scan: Callable[[Path], Mapping[Key, str]]


def main(guardrail: Guardrail, repo: Path, argv: Sequence[str] | None) -> int:
    """Parse the command line, scan the workflows and hold them to the list.

    Args:
        guardrail: What to check.
        repo: The default repository root.
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        The exit code of ``run``, or 1 when a workflow cannot be read.
    """
    parser = argparse.ArgumentParser(
        description=(guardrail.doc or "").splitlines()[0],
    )
    add_arguments(parser, repo, guardrail.paths[0])
    args = parser.parse_args(argv)
    try:
        found = guardrail.scan(args.repo_root / WORKFLOWS)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR: {error}")
        return 1
    return run(args, guardrail.paths, guardrail.fields, found)
