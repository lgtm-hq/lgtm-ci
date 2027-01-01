#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that every comment publisher and its facades keep earlier runs by default.

Usage: validate_comment_history_facades.py <workflows-dir>
Exits non-zero and prints each violation when a reusable-*.yml that calls a
reusable-publish-*.yml declaring `comment-history` does not itself declare and
forward `comment-history` and `comment-history-limit` (#1365), when a publisher
does not hand both to the comment script or action, or when one of the
workflows declares another default than `true` and `3` (#2241).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Each input with its default and its name at the action and at the script.
INPUTS = {
    "comment-history": ("true", "history", "HISTORY"),
    "comment-history-limit": ("3", "history-limit", "HISTORY_LIMIT"),
}


def wrong_default(text: str, name: str) -> str | None:
    """Return what a workflow declares as the default of an input, if it is wrong.

    Args:
        text: The workflow's text.
        name: The input's name.

    Returns:
        str | None: The wrong default ("none" without one), or None when the
            default is right or the input is not declared.
    """
    block = re.search(rf"^      {name}:\s*\n((?:        .*\n|\n)*)", text + "\n", re.M)
    if not block:
        return None
    default = re.search(r"^        default: (.*?)\s*$", block[1], re.M)
    shown = default[1] if default else "none"
    return None if shown == INPUTS[name][0] else shown


def not_handed_on(text: str) -> list[str]:
    """Return which inputs a step that posts does not hand on.

    The action reads them from ``with:`` in small letters and the script from ``env:``
    in capitals. Under the other name a choice of the caller would be lost.

    Args:
        text: The text of a workflow that declares the inputs.

    Returns:
        list[str]: One line for each input of each step. A workflow that only calls
            another one has no such step.
    """
    problems = []
    for step in re.split(r"^      - ", text, flags=re.M)[1:]:
        step = f"        {step}"  # its first key stands where the others do
        if re.search(r"^ *uses: \S*actions/post-pr-comment(@|\s)", step, re.M):
            kind, place = "with", 1
        elif "post-pr-comment.sh" in step and re.search(r"^ *STEP: post\b", step, re.M):
            kind, place = "env", 2
        else:
            continue
        block = re.search(
            rf"^        {kind}:\s*\n((?:          .*\n|\s*\n)*)", step, re.M
        )
        for name, names in INPUTS.items():
            hands = rf"^          {names[place]}: \$\{{\{{ inputs\.{name} \}}\}}\s*$"
            if not block or not re.search(hands, block[1], re.M):
                problems.append(f"does not hand on {name} as {names[place]}")
    return problems


def main(workflows: Path) -> int:
    """Report each publisher and facade that does not keep earlier runs by default.

    Args:
        workflows: Directory holding the reusable workflow files.

    Returns:
        int: 0 when all declare both inputs with their defaults and hand them
            on, else 1.
    """
    declared = re.compile(r"^      comment-history:", re.M)
    publishers = [
        p.name
        for p in sorted(workflows.glob("reusable-publish-*.yml"))
        if declared.search(p.read_text())
    ]
    if not publishers:
        print("no publisher declares comment-history")
        return 1

    problems: list[str] = []
    for facade in sorted(workflows.glob("reusable-*.yml")):
        text = facade.read_text()
        for name, (default, *_) in INPUTS.items():
            if (shown := wrong_default(text, name)) is not None:
                problems.append(
                    f"{facade.name}: {name} defaults to {shown}, not {default}",
                )
        if declared.search(text):
            problems += [f"{facade.name}: {one}" for one in not_handed_on(text)]
        if not any(f"uses: ./.github/workflows/{p}" in text for p in publishers):
            continue
        for name in INPUTS:
            if not re.search(rf"^      {name}:\s*$", text, re.M):
                problems.append(f"{facade.name}: does not declare {name}")
            forward = rf"^      {name}: \$\{{\{{ inputs\.{name} \}}\}}\s*$"
            if not re.search(forward, text, re.M):
                problems.append(f"{facade.name}: does not forward {name}")
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
