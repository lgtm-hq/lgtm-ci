#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that comment posters and their wrappers pass the caller's comment inputs on.

Usage: validate_comment_input_forwarding.py <repository-root>

The inputs are ``comment-fields`` (#1677), set for the poster as
``COMMENT_FIELDS``, and ``comment-legacy-marker`` (#1777), set as
``LEGACY_MARKER``. For each of them, it exits non-zero and prints each
violation when:

- the ``post-pr-comment`` action does not declare the input or does not pass
  it to its post step as its variable;
- a reusable workflow (``.github/workflows/reusable-*.yml``) or a composite
  action (``.github/actions/*/action.yml``):
  - has a step that uses an action declaring the input (the
    ``post-pr-comment`` action among them, local or pinned
    ``owner/repo/...@ref``) without ``<input>: ${{ inputs.<input> }}``;
  - has a step that runs ``post-pr-comment.sh`` for posting (``STEP: post``,
    or no ``STEP`` at all, since post is the script's default) without
    ``<VARIABLE>: ${{ inputs.<input> }}``;
  - has a job that calls a workflow declaring the input without forwarding
    it;
  - does any of these without declaring the input.

Files are read line by line, as the sibling
``validate_comment_history_facades.py`` reads them: a job is a two-space key
under ``jobs``, a step is any ``- key:`` list item, and a trailing ``#``
comment is allowed on the lines checked.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

POSTER = "post-pr-comment"
ACTION = f".github/actions/{POSTER}/action.yml"
_TAIL = r"\s*(?:#.*)?$"
_UNIT_START = re.compile(r"^(?:  [A-Za-z0-9_-]+:\s*(?:#.*)?$|\s*- [A-Za-z_-]+:)")
_USES_ACTION = re.compile(
    rf"^\s*(?:- )?uses: \S*?\.github/actions/([A-Za-z0-9._-]+)(?:@\S+)?{_TAIL}",
    re.M,
)
_CALLS = re.compile(
    rf"^\s*(?:- )?uses: \S*?\.github/workflows/([A-Za-z0-9._-]+\.yml)(?:@\S+)?{_TAIL}",
    re.M,
)
_SCRIPT = re.compile(rf"{POSTER}\.sh")
_STEP = re.compile(r"^\s+STEP: [\"']?([A-Za-z-]+)[\"']?" + _TAIL, re.M)


@dataclass(frozen=True)
class Forwarded:
    """One caller input every poster and wrapper must take and pass on.

    Attributes:
        name: The input's name.
        variable: The environment variable the poster script reads it from.
    """

    name: str
    variable: str

    def declares(self, kind: str) -> re.Pattern[str]:
        """Return the pattern of the input's declaration in a workflow or action."""
        indent = "      " if kind == "workflow" else "  "
        return re.compile(rf"^{indent}{self.name}:{_TAIL}", re.M)

    @property
    def _value(self) -> str:
        """Return the pattern of ``${{ inputs.<input> }}``."""
        return rf"\$\{{\{{ inputs\.{self.name} \}}\}}"

    @property
    def with_forward(self) -> re.Pattern[str]:
        """Return the pattern of ``<input>: ${{ inputs.<input> }}``."""
        return re.compile(rf"^\s+{self.name}: {self._value}{_TAIL}", re.M)

    @property
    def env_forward(self) -> re.Pattern[str]:
        """Return the pattern of ``<VARIABLE>: ${{ inputs.<input> }}``."""
        return re.compile(rf"^\s+{self.variable}: {self._value}{_TAIL}", re.M)


INPUTS = (
    Forwarded("comment-fields", "COMMENT_FIELDS"),
    Forwarded("comment-legacy-marker", "LEGACY_MARKER"),
)


def _units(text: str) -> list[tuple[int, str]]:
    """Split a file into jobs and steps: (first line, text without comment lines)."""
    units: list[tuple[int, list[str]]] = [(1, [])]
    for number, line in enumerate(text.splitlines(), start=1):
        if _UNIT_START.match(line):
            units.append((number, []))
        if not line.lstrip().startswith("#"):
            units[-1][1].append(line)
    return [(start, "\n".join(lines)) for start, lines in units]


def _runs_post(unit: str) -> bool:
    """Tell whether a step runs ``post-pr-comment.sh`` for posting."""
    if not _SCRIPT.search(unit) or _USES_ACTION.search(unit):
        return False
    step = _STEP.search(unit)
    return step is None or step.group(1) == "post"


def _action_problems(root: Path, spec: Forwarded) -> list[str]:
    """Check the post-pr-comment action itself."""
    path = root / ACTION
    if not path.is_file():
        return [f"{ACTION}: not found"]
    text = path.read_text(encoding="utf-8")
    problems = []
    if not spec.declares("action").search(text):
        problems.append(f"{ACTION}: does not declare {spec.name}")
    if not spec.env_forward.search(text):
        problems.append(
            f"{ACTION}: does not pass {spec.name} to its post step as {spec.variable}",
        )
    return problems


def _unit_problems(
    where: str,
    unit: str,
    spec: Forwarded,
    declarers: dict[str, set[str]],
) -> tuple[list[str], bool]:
    """Check one job or step; also tell whether it posts or forwards."""
    problems: list[str] = []
    needs_input = False
    action = _USES_ACTION.search(unit)
    called = _CALLS.search(unit)
    if action and action.group(1) in declarers["action"]:
        needs_input = True
        if not spec.with_forward.search(unit):
            name = action.group(1)
            what = f"{POSTER} step" if name == POSTER else f"step using {name}"
            problems.append(f"{where}: {what} does not pass {spec.name}")
    elif _runs_post(unit):
        needs_input = True
        if not spec.env_forward.search(unit):
            missing = f"post step does not set {spec.variable}"
            problems.append(f"{where}: {POSTER}.sh {missing}")
    if called and called.group(1) in declarers["workflow"]:
        needs_input = True
        if not spec.with_forward.search(unit):
            callee = called.group(1)
            problems.append(f"{where}: call to {callee} does not forward {spec.name}")
    return problems, needs_input


def _file_problems(
    target: tuple[Path, str, str],
    spec: Forwarded,
    declarers: dict[str, set[str]],
) -> tuple[list[str], bool]:
    """Check one workflow or composite action; also tell whether it posts."""
    path, name, kind = target
    text = path.read_text(encoding="utf-8")
    problems: list[str] = []
    needs_input = False
    for start, unit in _units(text):
        found, posts = _unit_problems(f"{name}:{start}", unit, spec, declarers)
        problems.extend(found)
        needs_input = needs_input or posts
    if needs_input and not spec.declares(kind).search(text):
        problems.insert(0, f"{name}: does not declare {spec.name}")
    return problems, needs_input


def _targets(root: Path) -> list[tuple[Path, str, str]]:
    """The reusable workflows and composite actions to check: (path, name, kind)."""
    github = root / ".github"
    found = [
        (path, path.name, "workflow")
        for path in sorted((github / "workflows").glob("reusable-*.yml"))
    ]
    for path in sorted((github / "actions").glob("*/action.yml")):
        if path.parent.name != POSTER:
            found.append((path, f"actions/{path.parent.name}/action.yml", "action"))
    return found


def violations(root: Path, spec: Forwarded) -> tuple[list[str], int]:
    """Return the violations for one input and how many files post or forward.

    Args:
        root: Repository root holding ``.github``.
        spec: The input to check.

    Returns:
        tuple[list[str], int]: One line per violation, and the number of
        files that post a comment or forward to a workflow that does.
    """
    targets = _targets(root)
    declarers: dict[str, set[str]] = {"workflow": set(), "action": set()}
    if (root / ACTION).is_file():
        declarers["action"].add(POSTER)
    for path, _, kind in targets:
        if spec.declares(kind).search(path.read_text(encoding="utf-8")):
            key = path.name if kind == "workflow" else path.parent.name
            declarers[kind].add(key)
    found = _action_problems(root, spec)
    posting = 0
    for target in targets:
        more, needs_input = _file_problems(target, spec, declarers)
        found.extend(more)
        posting += needs_input
    return found, posting


def main(root: Path) -> int:
    """Report posters and wrappers that do not take and pass every comment input.

    Args:
        root: Repository root holding ``.github``.

    Returns:
        int: 0 when every one conforms, else 1.
    """
    found: list[str] = []
    posting = 0
    for spec in INPUTS:
        more, count = violations(root, spec)
        found.extend(more)
        posting = max(posting, count)
    if not posting:
        found.append("no reusable workflow posts a comment through post-pr-comment")
    sys.stdout.write("".join(f"{problem}\n" for problem in found))
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
