#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Put the canary's fixture workflows in the order to send them: longest first (#2080).

Usage: dispatch_order.py PLAN BRANCH [FIRST ...] < names > ordered names

The canary ends with its last workflow, so a long one must not start late.
``durations.json`` holds the seconds each workflow took from its dispatch to
its last job, the median of ten canaries. A workflow without a record
goes first: it may be a long one. The order changes nothing else, and every
name that comes in goes out. The FIRST names, the manual release workflows, stay
in front in the order given.

PLAN receives the branch and the names, for reports after the run. A missing or
malformed record fails: the canary then stops before it sends anything.

Standard library only.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

DURATIONS = Path(__file__).resolve().with_name("durations.json")


def read_durations(path: Path = DURATIONS) -> dict[str, int]:
    """Return the recorded seconds by workflow file name."""
    seconds = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(seconds, dict) or not all(
        # True is an int to Python, but not a duration.
        isinstance(value, int) and not isinstance(value, bool) and value > 0
        for value in seconds.values()
    ):
        raise ValueError(f"{path.name} must map workflow names to whole seconds")
    return seconds


def longest_first(names: Iterable[str], seconds: Mapping[str, int]) -> list[str]:
    """Return ``names`` by falling duration; one without a record comes first."""
    return sorted(names, key=lambda name: (-seconds.get(name, math.inf), name))


def main(argv: list[str], names: Iterable[str]) -> int:
    """Write the plan and print the names in order."""
    try:
        plan, branch, *first = argv
        # Only the line end goes: a blank is part of a file name.
        rest = [name for line in names if (name := line.rstrip("\r\n"))]
        ordered = [*first, *longest_first(rest, read_durations())]
        Path(plan).write_text(
            json.dumps({"branch": branch, "workflows": ordered}),
            encoding="utf-8",
        )
    except (OSError, ValueError) as err:
        print(f"dispatch_order: {err}", file=sys.stderr)
        return 1
    print("\n".join(ordered))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin))
