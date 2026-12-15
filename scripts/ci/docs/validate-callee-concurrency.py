#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reject a workflow-level concurrency group in a reusable workflow (#1352).

A called workflow evaluates its ``concurrency:`` with the caller's ``github``
context, and the caller cannot override it. A workflow-level group keyed on
``github.ref`` therefore cancels or evicts the caller's own runs on every
push, which is what #1289 removed from the callers. Supersession is the
caller's job (``docs/workflows/testing.md#caller-concurrency``).

Every ``.github/workflows/reusable-*.yml`` must declare no workflow-level
``concurrency`` unless its file name matches the allowlist below: the Pages
deploy and publishing reusables, whose group is a deliberate mutex on one
shared Pages site. Job-level groups (``jobs.<id>.concurrency``) are not
checked: they serialize a shared resource such as a release tag, a package
or a cleanup write, and only that one job waits.

The check composes each file with PyYAML's safe loader and looks only at the
keys of the root mapping, so an indented root, a flow mapping
(``{on: ..., concurrency: x}``), a quoted key and a ``<<:`` merge all count,
while a mention in a comment, a scalar or a nested mapping does not. A file
that does not parse, or whose root is not a single mapping, is an error:
GitHub would reject it, and the check cannot vouch for it. CI runs the
script by its shebang on the hosted runner's ``python3``, which ships PyYAML,
the same way as ``scripts/ci/quality/validate_inline_shell.py``.

Usage:
    validate-callee-concurrency.py [--repo-root DIR] [PATH ...]
"""

# pylint: disable=invalid-name  # CLI script; the path is the contract

from __future__ import annotations

import argparse
import fnmatch
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = Path(".github/workflows")
REUSABLE_GLOBS = ("reusable-*.yml", "reusable-*.yaml")
# File names that may keep a workflow-level group (#1352).
ALLOWLIST = ("reusable-deploy-*", "reusable-*-publish*")
KEY = "concurrency"
MERGE_TAG = "tag:yaml.org,2002:merge"


class WorkflowYamlError(ValueError):
    """A workflow file that does not compose to one root mapping.

    Args:
        line: 1-based line of the problem (1 when unknown).
        problem: Human-readable description.
    """

    def __init__(self, line: int, problem: str) -> None:
        super().__init__(problem)
        self.line = line
        self.problem = problem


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


def root_mapping(
    text: str,
) -> yaml.MappingNode:
    """Compose ``text`` and return its root mapping node.

    Args:
        text: Workflow file content.

    Returns:
        The root mapping node.

    Raises:
        WorkflowYamlError: When the text does not parse, holds more than one
            document, or its root is empty or not a mapping.
    """
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        line = mark.line + 1 if mark is not None else 1
        raise WorkflowYamlError(
            line=line,
            problem=f"invalid YAML: {error.problem or error.context}",
        ) from error
    except yaml.YAMLError as error:
        raise WorkflowYamlError(line=1, problem=f"invalid YAML: {error}") from error
    if not isinstance(root, yaml.MappingNode):
        line = root.start_mark.line + 1 if root is not None else 1
        raise WorkflowYamlError(line=line, problem="the root is not a mapping")
    return root


def key_lines(
    mapping: yaml.MappingNode,
    seen: set[int],
) -> list[int]:
    """List the lines of ``concurrency`` keys in one mapping and its merges.

    Args:
        mapping: Mapping node to inspect.
        seen: Ids of mappings already visited, so an aliased cycle ends.

    Returns:
        1-based line numbers; a key that arrives through ``<<:`` reports the
        line of the ``<<`` key.
    """
    if id(mapping) in seen:
        return []
    seen.add(id(mapping))
    lines: list[int] = []
    for key, value in mapping.value:
        if not isinstance(key, yaml.ScalarNode):
            continue
        if key.tag == MERGE_TAG:
            sources = value.value if isinstance(value, yaml.SequenceNode) else [value]
            if any(
                isinstance(source, yaml.MappingNode) and key_lines(source, seen)
                for source in sources
            ):
                lines.append(key.start_mark.line + 1)
        elif key.value == KEY:
            lines.append(key.start_mark.line + 1)
    return lines


def workflow_level_lines(
    text: str,
) -> list[int]:
    """Find the lines that declare a workflow-level ``concurrency`` key.

    Args:
        text: Workflow file content.

    Returns:
        Sorted 1-based line numbers of root-mapping ``concurrency`` keys;
        empty when the workflow has none.
    """
    return sorted(set(key_lines(root_mapping(text=text), seen=set())))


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
        ``(errors, allowed)``: one message per offending line or unparsable
        file, and the allowlisted files that do declare a workflow-level group.
    """
    errors: list[str] = []
    allowed: list[str] = []
    for path in paths:
        if not any(fnmatch.fnmatchcase(path.name, glob) for glob in REUSABLE_GLOBS):
            # Callers own their group; only reusables are judged.
            continue
        try:
            shown = path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            shown = path.as_posix()
        try:
            lines = workflow_level_lines(text=path.read_text(encoding="utf-8"))
        except WorkflowYamlError as error:
            errors.append(f"{shown}:{error.line}: {error.problem}; cannot check it")
            continue
        if not lines:
            continue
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
        Process exit code: 0 when every reusable parses and none outside the
        allowlist declares a workflow-level group, 1 otherwise.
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
        print(
            f"ERROR: {len(errors)} callee concurrency problem(s)",
            file=sys.stderr,
        )
        return 1
    kept = ", ".join(allowed) if allowed else "none"
    print(
        f"OK: {len(paths)} reusable workflow(s) checked; "
        f"allowlisted workflow-level groups: {kept}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(argv=sys.argv[1:]))
