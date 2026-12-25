#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The pins a job that takes the tooling App token is held to (#1829).

Used by ``tooling_app_ambient.py``, ``tooling_app_credential.py`` and
``validate_tooling_token.py``. Three actions are held: those that may run
before the tooling App mint (``PRE_MINT_ACTIONS`` there). Each has one
accepted commit, read from the file of the tooling that already pins it, and
from nowhere else:

- ``actions/create-github-app-token``: the mint source,
  ``scripts/ci/bootstrap/tooling-app-mint.yml``;
- ``actions/checkout``: ``.github/actions/checkout-and-harden/action.yml``;
- ``step-security/harden-runner``: ``HARDEN_SHA`` in
  ``scripts/ci/actions/validate-harden-runner-action-ref.sh``.

Those files ship with the tooling and Renovate moves each of them in the same
grouped pull request as the workflow copies, so a bump needs no edit here.
The files are read under the tooling checkout the validator runs from, never
under the directory it checks: a workflow, however many jobs it has, cannot
set the pin it is held to. In the two YAML files every ``uses:`` of the
action is parsed as YAML and its whole value must be exactly
``<action>@<40 hex>``; in the shell file the one ``HARDEN_SHA`` assignment
must be exactly ``HARDEN_SHA='<40 hex>'``, optionally followed by a comment.
Every such value must name the same commit. Anything else is an error naming
that file; there is no fallback.

In a job that takes the tooling App token every use of the three actions is
held to these pins. Every other use that differs is listed by
``differences``, read from the parsed steps as the checks read them, for a
notice that never fails: a commit SHA carries no order, so the notice says
"different", never older or newer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from tooling_token_yaml import SCALAR, SEQUENCE, Node, descend, fields, load, walk

HARDEN_NAME = "step-security/harden-runner"
CHECKOUT_NAME = "actions/checkout"
MINT_NAME = "actions/create-github-app-token"
COMMIT = r"[0-9a-f]{40}"
# Every line that assigns HARDEN_SHA, in any form bash accepts at its start.
HARDEN_ASSIGNMENT = re.compile(
    r"^[ \t]*(?:(?:export|readonly|local|declare(?:[ \t]+-\w+)*)[ \t]+)?HARDEN_SHA=",
    re.M,
)
# The one form accepted: a single-quoted commit, then at most a comment.
HARDEN_LITERAL = re.compile(rf"HARDEN_SHA='({COMMIT})'(?:[ \t]+#[^\n]*)?")


def escape_data(value: str) -> str:
    """Escape a value for the data part of a workflow command.

    ``%``, carriage return and newline, as the runner reads them, so a
    value taken from a workflow (a job key, a ref) cannot end the command
    and start another on a new line.

    Args:
        value: Any text.

    Returns:
        str: The text with ``%``, CR and LF as ``%25``, ``%0D`` and ``%0A``.
    """
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


@dataclass(frozen=True)
class Source:
    """Where the tooling pins one action.

    Attributes:
        path: The file, relative to the tooling checkout.
        assignment: True for the ``HARDEN_SHA`` assignment; False for a YAML
            file whose ``uses:`` values name the action.
    """

    path: str
    assignment: bool


SOURCES = {
    HARDEN_NAME: Source(
        path="scripts/ci/actions/validate-harden-runner-action-ref.sh",
        assignment=True,
    ),
    CHECKOUT_NAME: Source(
        path=".github/actions/checkout-and-harden/action.yml",
        assignment=False,
    ),
    MINT_NAME: Source(
        path="scripts/ci/bootstrap/tooling-app-mint.yml",
        assignment=False,
    ),
}


@dataclass(frozen=True)
class Problem:
    """A pin source that does not yield one commit.

    Attributes:
        path: The source file, relative to the tooling checkout.
        line: 1-based line of the first value found, or 1.
        message: What was found and what is expected.
    """

    path: str
    line: int
    message: str


@dataclass(frozen=True)
class Difference:
    """A use of a listed action that is not held and is not the tooling's pin.

    Attributes:
        file: The workflow file name.
        job: The job id.
        action: The action.
        found: The ref the job uses.
        accepted: The commit the tooling pins.
    """

    file: str
    job: str
    action: str
    found: str
    accepted: str

    def notice(self) -> str:
        """Return the workflow command for the annotation."""
        return (
            f"::notice title=pin different from the tooling::{self.text()}; this "
            "job does not take the tooling App token, so it is not held to that pin"
        )

    def text(self) -> str:
        """Return the difference in words, both refs included, escaped."""
        file, job, found = (escape_data(v) for v in (self.file, self.job, self.found))
        return (
            f"{file} job `{job}` uses {self.action}@{found}, "
            f"different from the tooling's {self.action}@{self.accepted} "
            f"({SOURCES[self.action].path})"
        )


def shell_values(text: str) -> list[tuple[int, str, str]]:
    """Return each ``HARDEN_SHA`` assignment with its line and commit.

    Args:
        text: The shell file.

    Returns:
        list[tuple[int, str, str]]: The line number, the whole line, and the
        commit when the line is exactly the accepted literal form, else "".
    """
    found = []
    for match in HARDEN_ASSIGNMENT.finditer(text):
        start = match.start()
        end = text.find("\n", start)
        line = text[start : end if end >= 0 else len(text)]
        literal = HARDEN_LITERAL.fullmatch(line)
        number = text.count("\n", 0, start) + 1
        found.append((number, line.strip(), literal.group(1) if literal else ""))
    return found


def yaml_values(path: Path, action: str) -> tuple[list[tuple[int, str, str]], str]:
    """Return each parsed ``uses:`` of ``action`` with its line and commit.

    Args:
        path: The YAML file.
        action: The action name, compared in any letter case.

    Returns:
        tuple[list[tuple[int, str, str]], str]: The line number, the whole
        value, and the commit when the value is exactly ``action@<commit>``,
        else ""; and why the file cannot be parsed, or "".
    """
    root, problems = load(path)
    if problems or root is None:
        why = problems[0][1] if problems else "the file is empty"
        return [], f"cannot be parsed ({why})"
    exact = re.compile(rf"{re.escape(action)}@({COMMIT})", re.I)
    found = []
    for node, key in walk(root):
        if key != "uses" or node.kind != SCALAR:
            continue
        if node.text.partition("@")[0].strip().lower() != action:
            continue
        literal = exact.fullmatch(node.text)
        found.append((node.line, node.text, literal.group(1) if literal else ""))
    return found, ""


def read_source(root: Path, action: str) -> tuple[str, Problem | None]:
    """Read the one commit the tooling pins ``action`` at.

    Args:
        root: The tooling checkout.
        action: A key of ``SOURCES``.

    Returns:
        tuple[str, Problem | None]: The commit, or an empty string and why
        none could be read.
    """
    source = SOURCES[action]
    path = root / source.path
    if not path.is_file():
        return "", Problem(source.path, 1, f"{source.path} is missing")
    if source.assignment:
        text = path.read_text(encoding="utf-8", errors="replace")
        values, broken = shell_values(text), ""
        expected = "exactly one line `HARDEN_SHA='<40 hex>'`, optionally with a comment"
    else:
        values, broken = yaml_values(path, action)
        expected = f"`uses:` values that are exactly `{action}@<40 hex>`, one commit"
    commits = {commit for _, _, commit in values}
    single = len(values) == 1 if source.assignment else bool(values)
    if not broken and single and len(commits) == 1 and "" not in commits:
        return commits.pop(), None
    shown = broken or ", ".join(f"`{text}`" for _, text, _ in values) or "nothing"
    return "", Problem(
        source.path,
        values[0][0] if values else 1,
        f"the accepted pin of {action} is read from {source.path}, which must hold "
        f"{expected}; found {shown}",
    )


def accepted_pins(root: Path) -> tuple[dict[str, str], list[Problem]]:
    """Read the accepted commit of every held action.

    Args:
        root: The tooling checkout.

    Returns:
        tuple[dict[str, str], list[Problem]]: The commit per action, without
        an action whose source cannot be read, and one problem per such
        source.
    """
    pins: dict[str, str] = {}
    problems: list[Problem] = []
    for action in SOURCES:
        pin, problem = read_source(root, action)
        if problem is None:
            pins[action] = pin
        else:
            problems.append(problem)
    return pins, problems


def action_repository(uses: str) -> str:
    """Return the repository a ``uses:`` runs from, as the runner reads it.

    The runner splits the part before ``@`` on slashes and backslashes, drops
    empty segments and takes the first two as the repository; the rest is a
    path in it. GitHub ignores the letter case of a repository name.

    Args:
        uses: The ``uses:`` value.

    Returns:
        str: ``owner/name`` in lower case (``./name`` for a local action).
    """
    segments = re.split(r"[/\\]", uses.partition("@")[0].lower())
    return "/".join([part.strip() for part in segments if part.strip()][:2])


def listed_uses(step: Node) -> tuple[str, str]:
    """Return the held action a step uses and its ref, or two empty strings.

    Args:
        step: A step mapping.

    Returns:
        tuple[str, str]: The action name in lower case and the ref after
        ``@``, or ``("", "")`` when the step uses none of ``SOURCES``.
    """
    uses = descend(step, "uses")
    if uses is None or uses.kind != SCALAR:
        return "", ""
    name, _, ref = uses.text.strip().partition("@")
    action = name.strip().lower()
    return (action, ref.strip()) if action in SOURCES else ("", "")


def differences(
    name: str,
    root: Node | None,
    held: set[int],
    pins: dict[str, str],
) -> list[Difference]:
    """List every use of a held action, outside held jobs, that differs.

    Args:
        name: The workflow file name, as printed.
        root: The parsed workflow.
        held: Identities of the jobs held to the pins (checked, not listed).
        pins: The accepted commit per action (``accepted_pins``).

    Returns:
        list[Difference]: One per job, action and ref that is not the
        accepted commit, sorted.
    """
    found: set[Difference] = set()
    for key, job in fields(descend(root, "jobs")).values():
        steps = descend(job, "steps")
        if id(job) in held or steps is None or steps.kind != SEQUENCE:
            continue
        for step in steps.items:
            action, ref = listed_uses(step)
            if action in pins and ref != pins[action]:
                found.add(Difference(name, key.text, action, ref, pins[action]))
    return sorted(found, key=lambda item: (item.job, item.action, item.found))
