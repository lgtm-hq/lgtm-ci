#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reject a workflow-level concurrency group in a reusable workflow (#1352).

A called workflow evaluates its ``concurrency:`` with the caller's ``github``
context, and the caller cannot override it. A workflow-level group keyed on
``github.ref`` therefore cancels or evicts the caller's own runs on every
push, which is what #1289 removed from the callers. Supersession is the
caller's job (``docs/workflows/testing.md#caller-concurrency``).

Every ``.github/workflows/reusable-*.yml`` must declare no top-level
``concurrency:`` unless its file name matches the allowlist below: the Pages
deploy and publishing reusables, whose group is a deliberate mutex on one
shared Pages site. Job-level groups (``jobs.<id>.concurrency``) are not
checked: they serialize a shared resource such as a release tag, a package
or a cleanup write, and only that one job waits.

The check reads the files as text so it runs with the standard library
alone: in block-style YAML a top-level key starts in column 0, and nothing
else does (block scalars, sequences and nested keys are indented).

Usage:
    validate-callee-concurrency.py [--repo-root DIR] [PATH ...]
"""

# pylint: disable=invalid-name  # CLI script; the path is the contract

from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = Path(".github/workflows")
REUSABLE_GLOBS = ("reusable-*.yml", "reusable-*.yaml")
# File names that may keep a workflow-level group (#1352).
ALLOWLIST = ("reusable-deploy-*", "reusable-*-publish*")
TOP_LEVEL_CONCURRENCY = re.compile(
    r"""^(?:concurrency|"concurrency"|'concurrency')\s*:"""
)


def is_allowlisted(
    name: str,
) -> bool:
    """Tell whether a reusable may declare a workflow-level group.

    Args:
        name: Workflow file name, such as ``reusable-deploy-pages.yml``.

    Returns:
        True when the name matches an :data:`ALLOWLIST` pattern.
    """
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in ALLOWLIST)


def workflow_level_lines(
    text: str,
) -> list[int]:
    """Find the lines that open a workflow-level ``concurrency:`` key.

    Args:
        text: Workflow file content.

    Returns:
        1-based line numbers; empty when the workflow has no such key.
    """
    return [
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if TOP_LEVEL_CONCURRENCY.match(line)
    ]


def reusable_files(
    repo_root: Path,
) -> list[Path]:
    """List the repository's reusable workflow files.

    Args:
        repo_root: Repository root.

    Returns:
        Sorted ``reusable-*.yml`` and ``reusable-*.yaml`` paths.
    """
    directory = repo_root / WORKFLOWS
    found = {
        path
        for glob in REUSABLE_GLOBS
        for path in directory.glob(glob)
        if path.is_file()
    }
    return sorted(found)


def check(
    paths: list[Path],
    repo_root: Path,
) -> tuple[list[str], list[str]]:
    """Check each reusable for a workflow-level group outside the allowlist.

    Args:
        paths: Workflow files to check; names other than ``reusable-*`` are
            skipped.
        repo_root: Root that messages are reported relative to.

    Returns:
        ``(errors, allowed)``: one message per offending line, and the
        allowlisted files that do declare a workflow-level group.
    """
    errors: list[str] = []
    allowed: list[str] = []
    for path in paths:
        if not any(fnmatch.fnmatchcase(path.name, glob) for glob in REUSABLE_GLOBS):
            # Callers own their group; only reusables are judged.
            continue
        lines = workflow_level_lines(text=path.read_text(encoding="utf-8"))
        if not lines:
            continue
        try:
            shown = path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            shown = path.as_posix()
        if is_allowlisted(name=path.name):
            allowed.append(shown)
            continue
        errors.extend(
            f"{shown}:{number}: workflow-level `concurrency:` in a reusable; "
            "supersession is the caller's job (docs/workflows/testing.md"
            "#caller-concurrency). Delete it, or move a deliberate mutex onto "
            "the job that needs it."
            for number in lines
        )
    return errors, allowed


def main(
    argv: list[str],
) -> int:
    """Run the check over the given files or every reusable workflow.

    Args:
        argv: Argument vector without the program name.

    Returns:
        Process exit code: 0 when no reusable outside the allowlist declares
        a workflow-level group, 1 otherwise.
    """
    parser = argparse.ArgumentParser(
        description="Reject workflow-level concurrency groups in reusable workflows.",
    )
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument(
        "paths", nargs="*", type=Path, help="files to check (default: all)"
    )
    args = parser.parse_args(argv)
    repo_root: Path = args.repo_root.resolve()
    paths = [path.resolve() for path in args.paths] or reusable_files(
        repo_root=repo_root
    )
    errors, allowed = check(paths=paths, repo_root=repo_root)
    for message in errors:
        print(f"ERROR: {message}", file=sys.stderr)
    if errors:
        print(f"ERROR: {len(errors)} callee concurrency group(s)", file=sys.stderr)
        return 1
    kept = ", ".join(allowed) if allowed else "none"
    print(
        f"OK: {len(paths)} reusable workflow(s) checked; "
        f"allowlisted workflow-level groups: {kept}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(argv=sys.argv[1:]))
