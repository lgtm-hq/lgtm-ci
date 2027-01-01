#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Count what the pin check found, say it in the log and on the page, and decide.

Usage: python3 -I report_action_pins.py FINDINGS FILES VERSIONS OTHERS

``validate-action-pinning.sh`` writes FINDINGS: for each place the five fields of
``report.pins.Finding``, each ended by a NUL byte, for a file name can hold anything
else. FILES is the number of workflow files it read, VERSIONS how many versions it had
to compare, and OTHERS how many other findings it made. From the environment come:

    INPUT_ENFORCE, INPUT_VERIFY_TAGS   "true" or "false"; the check has tested them
    GITHUB_OUTPUT                      gets ``offenders`` and ``warnings``
    GITHUB_STEP_SUMMARY                the page of the run; without it the result
                                       stays the same, and the log says so

It exits 1 when the check is red (#2240), and 2 when FINDINGS is not what the numbers
say: a place that got lost must not look like one that is right. Standard library only.
"""

from __future__ import annotations

import os
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

pins: Any = import_module("report.pins")
place: Any = import_module("report.place")
FIELDS = 5


def main(findings: str, files: str, versions: str, others: str) -> int:
    """Report what was found and return the exit code."""
    env = os.environ
    *words, last = Path(findings).read_bytes().decode("utf-8", "replace").split("\0")
    rows = [words[at : at + FIELDS] for at in range(0, len(words), FIELDS)]
    apart = sum(kind in (pins.Kind.LOCAL, pins.Kind.AUDIT) for kind, *_ in rows)
    counted = (len(rows) - apart, apart)
    if last or len(words) % FIELDS or counted != (int(versions), int(others)):
        print("The list of what was found is not complete.", file=sys.stderr)
        return 2
    scan = pins.Scan(
        tuple(pins.Finding(pins.Kind(kind), *row) for kind, *row in rows),
        int(files),
        enforce=env["INPUT_ENFORCE"] == "true",
        verify=env["INPUT_VERIFY_TAGS"] == "true",
    )
    if output := env.get("GITHUB_OUTPUT"):
        with Path(output).open("a", encoding="utf-8") as file:
            file.write(f"offenders={scan.offenders}\nwarnings={scan.warnings}\n")
    said = pins.message(scan)
    try:
        place.send(said, env.get(place.SUMMARY, ""), red=scan.red)
    except OSError:
        print("The page of this run could not be written. The result stays the same.")
        place.send(said, red=scan.red)
    for line in pins.lines(scan):
        print(place.log_line(line))
    return int(scan.red)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
