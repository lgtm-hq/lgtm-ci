#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Take a name off a step's ``--inputs`` list when the step does not set it (#2207).

Usage: python3 -I own_inputs.py <WORKFLOW >WORKFLOW

``sync-readonly-variants.sh`` leaves lines of a workflow out, and a variable among them
may stand in the list behind ``--inputs`` of ``results_report.py`` too. The report would
stop at a name that is not set, or take it from the job. Only such a list is touched,
and only when it is wrong. It has to stand as in all our steps: ``env`` above ``run``,
and the list on lines of its own. Anything else stops with an error.
"""

from __future__ import annotations

import re
import sys
import textwrap

WIDTH = 98
#: A start of the report in a folded ``run``, with the list on the next lines.
START = re.compile(
    r'^( +)(python3 \S.*results_report\.py"? \w+)\n\1--inputs "([^"]*)"$', re.MULTILINE
)
SAME_LINE = re.compile(r"^(?! *#).*results_report\.py.*--inputs.*$", re.MULTILINE)


class Layout(ValueError):
    """A step is written in a way that this script does not know."""


def own_inputs(text: str) -> str:
    """Return a workflow in which each list has only names that its step sets.

    Raises:
        Layout: A step has its list or its ``env`` at another place.
    """
    if other := SAME_LINE.search(text):
        raise Layout(f"--inputs needs a line of its own: {other[0].strip()}")
    return START.sub(lambda match: _kept(match, text), text)


def _kept(match: re.Match[str], text: str) -> str:
    """Return one start with its list, in lines of the usual length when it changed."""
    pad, names = match[1], match[3].split()
    step = text.rfind(f"\n{pad[:-4]}- ", 0, match.start())
    after = text[match.end() :]
    below = re.split(
        rf"^ {{0,{len(pad) - 4}}}\S", after, maxsplit=1, flags=re.MULTILINE
    )
    if step < 0 or re.search(rf"^{pad[:-2]}env:", below[0], re.MULTILINE):
        raise Layout(f"env has to stand above run: {match[2].strip()}")
    own = re.findall(rf"^{pad}([A-Z]\w*):", text[step : match.start()], re.MULTILINE)
    left = [name for name in names if name in own]
    if left == names:
        return match[0]
    listed = textwrap.fill(
        f'--inputs "{" ".join(left)}"',
        WIDTH,
        initial_indent=pad,
        subsequent_indent=pad,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return f"{pad}{match[2]}\n{listed}"


if __name__ == "__main__":
    try:
        sys.stdout.write(own_inputs(sys.stdin.read()))
    except Layout as error:
        sys.exit(f"own_inputs.py: {error}")
