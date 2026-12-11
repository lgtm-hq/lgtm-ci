#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The pins a job that mints the tooling App token is held to (#1829).

Used by ``tooling_app_ambient.py`` and ``validate_tooling_token.py``. Three
actions may run before the tooling App mint (``PRE_MINT_ACTIONS`` there).
Each has one accepted commit, read from the file of the tooling that already
pins it, and from nowhere else:

- ``actions/create-github-app-token``: the mint source,
  ``scripts/ci/bootstrap/tooling-app-mint.yml``;
- ``actions/checkout``: ``.github/actions/checkout-and-harden/action.yml``;
- ``step-security/harden-runner``: ``HARDEN_SHA`` in
  ``scripts/ci/actions/validate-harden-runner-action-ref.sh``.

Those files ship with the tooling and Renovate moves each of them in the same
grouped pull request as the workflow copies, so a bump needs no edit here.
The files are read under the tooling checkout the validator runs from, never
under the directory it checks: a workflow, however many jobs it has, cannot
set the pin it is held to. A source that does not yield exactly one full
40-character commit is an error naming that file; there is no fallback.

A workflow with no minting job is not held to these pins. ``differences``
lists each pin of the three actions in such a workflow that is not the
accepted one, for a notice that never fails: a commit SHA carries no order,
so the notice says "different", never older or newer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

HARDEN_NAME = "step-security/harden-runner"
CHECKOUT_NAME = "actions/checkout"
MINT_NAME = "actions/create-github-app-token"
COMMIT = re.compile(r"[0-9a-f]{40}")
# Every `uses:` of an action at a full commit, as the notice counts them.
PINNED_USES = re.compile(r"""uses:\s*['"]?([\w.-]+/[\w./-]+)@([0-9a-f]{40})""")


def _ref_of(action: str) -> re.Pattern[str]:
    """Return a pattern for every reference to ``action@<ref>`` in a file."""
    return re.compile(rf"(?<![\w./-]){re.escape(action)}@([^\s'\"#]*)", re.I)


@dataclass(frozen=True)
class Source:
    """Where the tooling pins one action.

    Attributes:
        path: The file, relative to the tooling checkout.
        pattern: Group 1 is the pin; every match must be the same full commit.
        what: How the pin is written there, for the message.
    """

    path: str
    pattern: re.Pattern[str]
    what: str


SOURCES = {
    HARDEN_NAME: Source(
        path="scripts/ci/actions/validate-harden-runner-action-ref.sh",
        pattern=re.compile(r"^HARDEN_SHA=['\"]?([^'\"\s#]*)", re.M),
        what="the HARDEN_SHA assignment",
    ),
    CHECKOUT_NAME: Source(
        path=".github/actions/checkout-and-harden/action.yml",
        pattern=_ref_of(CHECKOUT_NAME),
        what=f"`{CHECKOUT_NAME}@<commit>`",
    ),
    MINT_NAME: Source(
        path="scripts/ci/bootstrap/tooling-app-mint.yml",
        pattern=_ref_of(MINT_NAME),
        what=f"`{MINT_NAME}@<commit>`",
    ),
}


@dataclass(frozen=True)
class Problem:
    """A pin source that does not yield one commit.

    Attributes:
        path: The source file, relative to the tooling checkout.
        line: 1-based line of the first pin found, or 1.
        message: What was found and what is expected.
    """

    path: str
    line: int
    message: str


@dataclass(frozen=True)
class Difference:
    """A pin in a workflow with no minting job that is not the accepted one.

    Attributes:
        file: The workflow file name.
        action: The action.
        found: The commit the workflow uses.
        accepted: The commit the tooling pins.
    """

    file: str
    action: str
    found: str
    accepted: str

    def notice(self) -> str:
        """Return the workflow command for the annotation."""
        return (
            f"::notice title=pin different from the tooling::{self.text()}; this "
            "workflow mints no tooling App token, so it is not held to that pin"
        )

    def text(self) -> str:
        """Return the difference in words, both commits included."""
        return (
            f"{self.file} pins {self.action}@{self.found}, different from the "
            f"tooling's {self.action}@{self.accepted} "
            f"({SOURCES[self.action].path})"
        )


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
    text = path.read_text(encoding="utf-8", errors="replace")
    matches = list(source.pattern.finditer(text))
    line = text.count("\n", 0, matches[0].start()) + 1 if matches else 1
    refs = sorted({match.group(1) for match in matches})
    if len(refs) == 1 and COMMIT.fullmatch(refs[0]):
        return refs[0], None
    found = ", ".join(f"`{ref}`" for ref in refs) or "nothing"
    return "", Problem(
        source.path,
        line,
        f"the accepted pin of {action} before the tooling App mint is read from "
        f"{source.what} in {source.path}, which must name exactly one full "
        f"40-character commit; found {found}",
    )


def accepted_pins(root: Path) -> tuple[dict[str, str], list[Problem]]:
    """Read the accepted commit of every action that may run before the mint.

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


def differences(name: str, text: str, pins: dict[str, str]) -> list[Difference]:
    """List the pins of a workflow with no minting job that differ.

    Args:
        name: The workflow file name, as printed.
        text: The workflow's text.
        pins: The accepted commit per action (``accepted_pins``).

    Returns:
        list[Difference]: One per action and commit that is not the accepted
        one, sorted.
    """
    found = {
        (action, commit)
        for action, commit in PINNED_USES.findall(text)
        if action in pins and commit != pins[action]
    }
    return [
        Difference(file=name, action=action, found=commit, accepted=pins[action])
        for action, commit in sorted(found)
    ]
