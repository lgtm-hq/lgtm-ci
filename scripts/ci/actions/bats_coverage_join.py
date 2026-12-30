# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Join the results of kcov processes that ran beside each other (#1431).

``bats_coverage.py`` gives every process its own folders; these functions turn
what they left there into the one ``cov.xml`` and the one ``report.tap`` that a
single process would have written.
"""

from __future__ import annotations

import html
import importlib
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
find_cobertura = importlib.import_module("shard-completion").find_cobertura
merger = importlib.import_module("merge-cobertura")

_RESULT = re.compile(rb"((?:not )?ok )(\d+)(.*)", re.DOTALL)
_PLAN = re.compile(rb"1\.\.(\d+)\s*")
_SOURCE = re.compile(r"<source>([^<>]*)</source>")


def hits_by_place(report: Path) -> dict[str, dict[int, int]]:
    """Return a report's line hits by full path.

    kcov names files relative to the folder that holds all it saw, so two
    processes can write the same file with different names.
    """
    found = _SOURCE.search(report.read_text(encoding="utf-8"))
    source = html.unescape(found.group(1)) if found else "."
    return {
        os.path.normpath(os.path.join(source, name)): hits
        for name, hits in merger.merge_line_hits([report]).items()
    }


def merge_reports(folders: list[Path], target: Path) -> bool:
    """Join the processes' coverage reports into ``target``.

    Args:
        folders: The kcov output directory of each process.
        target: The ``cov.xml`` to write. It is left out when no process wrote
            a report, as after one kcov that wrote none.

    Returns:
        False when some reports are missing or unreadable, so that a part of
        the coverage would be lost without a word.
    """
    target.unlink(missing_ok=True)
    found = [report for folder in folders if (report := find_cobertura(folder))]
    if not found:
        return True
    if missing := len(folders) - len(found):
        print(f"coverage not merged: {missing} of {len(folders)} reports are missing")
        return False
    merged: dict[str, dict[int, int]] = {}
    try:
        for report in found:
            for place, hits in hits_by_place(report).items():
                lines = merged.setdefault(place, {})
                for number, count in hits.items():
                    lines[number] = max(lines.get(number, 0), count)
        folder = os.path.commonpath(
            [os.path.dirname(place) for place in merged] or ["."]
        )
    except ValueError as error:
        print(f"coverage not merged: {error}")
        return False
    merger.write_cobertura(
        merged={os.path.relpath(k, folder): v for k, v in merged.items()},
        output_path=target,
        source=os.path.join(folder, ""),
    )
    return True


def join_taps(taps: list[bytes]) -> bytes | None:
    """Join bats' report files into one with a single plan.

    Args:
        taps: The report of each process, in the order of the file list.

    Returns:
        The joined report, or None when one has no plan: the tests after it
        would get the wrong numbers.
    """
    offset = 0
    body: list[bytes] = []
    for tap in taps:
        plan = None
        for line in tap.splitlines(keepends=True):
            if plan is None and (match := _PLAN.fullmatch(line)):
                plan = int(match.group(1))
            elif match := _RESULT.fullmatch(line):
                number = int(match.group(2)) + offset
                body.append(b"%s%d%s" % (match.group(1), number, match.group(3)))
            else:
                body.append(line)
        if plan is None:
            return None
        if body and not body[-1].endswith(b"\n"):
            body.append(b"\n")
        offset += plan
    return b"1..%d\n" % offset + b"".join(body)


def save_tap_report(reports: list[Path], target: Path) -> None:
    """Write the joined ``report.tap``, or none when a process wrote none.

    Args:
        reports: The directory each process's bats wrote its report into.
        target: The directory of the joined report.
    """
    try:
        taps = [(report / "report.tap").read_bytes() for report in reports]
    except OSError:
        return
    if joined := join_taps(taps):
        (target / "report.tap").write_bytes(joined)
