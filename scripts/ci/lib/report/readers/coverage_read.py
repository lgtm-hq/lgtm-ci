# SPDX-License-Identifier: MIT
"""Readers of coverage: from a tool's own file to the record's coverage (#2123).

The format is told from the content of a file, never from its name:

- text that starts with ``TN:`` or ``SF:`` is an LCOV tracefile, with ``mode:``
  Go's cover profile;
- JSON with ``meta`` and ``totals`` is coverage.py's, with figures under
  ``total`` Istanbul's summary, with a ``statementMap`` per file its full report,
  and with nothing but ``coverage`` a percentage that a script wrote;
- XML with the root ``<coverage>`` is Cobertura, with ``<report>`` JaCoCo.

Anything else is unreadable and gives no number. So does a file that is not of
the format the caller named: a name is a promise, and a broken one is said.

Several files are the shards of one run. They are joined unit by unit
(``coverage_join``), never by adding their totals. A worker writes every path
of its files from its workspace before they are read (``coverage_relocate``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from decimal import Decimal
from typing import Any

from ..declare import CoverageState, MetricName, Unmeasured, Word, bounded
from ..measured import Coverage, Metric, NotMeasured
from . import (
    coverage_cobertura,
    coverage_go,
    coverage_istanbul,
    coverage_jacoco,
    coverage_lcov,
    coverage_py,
)
from .coverage_join import coverage
from .coverage_units import Held, digits
from .values import MAX_JSON_BYTES, Unreadable, load, need, objects

FORMATS = "LCOV, Go's cover profile, coverage.py, Istanbul, Cobertura and JaCoCo"
_NAME = re.compile(rb"[A-Za-z_][A-Za-z0-9_.:-]*")


class Format(Word):
    """The formats that can be read."""

    LCOV = "lcov"
    GO = "go-cover"
    COVERAGE_PY = "coverage.py"
    ISTANBUL = "istanbul"
    COBERTURA = "cobertura"
    JACOCO = "jacoco"
    NUMBER = "json"


def _json(raw: bytes) -> tuple[Format, Callable[[], Held]]:
    """Tell which JSON report a file is."""
    data = load(raw)
    if "meta" in data and "totals" in data:
        return Format.COVERAGE_PY, lambda: coverage_py.held(data)
    if coverage_istanbul.is_summary(data):
        return Format.ISTANBUL, lambda: coverage_istanbul.summary(data)
    if coverage_istanbul.is_final(data):
        return Format.ISTANBUL, lambda: coverage_istanbul.final(data)
    if list(data) == ["coverage"]:
        return Format.NUMBER, lambda: _number(data["coverage"])
    if str(data.get("type", "")).startswith("llvm.coverage"):
        raise Unreadable("llvm-cov's JSON is not read yet", "Export LCOV instead.")
    raise Unreadable(f"JSON that is no coverage report: the formats are {FORMATS}")


def _number(value: Any) -> Held:
    """Return the one percentage of ``{"coverage": 85.5}``; any script can write it."""
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise Unreadable("coverage is not a number")
    held = Held()
    held.said[MetricName.LINES] = Metric(percent=digits(value, "coverage"))
    return held


#: What may stand before the root element, by how it starts and how it ends.
_SKIPPED = {b"<?": b"?>", b"<!--": b"-->", b"<!": b">"}


def _root(head: bytes) -> str:
    """Return the name of the root element, after declarations and comments."""
    at = head.find(b"<")
    while at >= 0:
        ends = _SKIPPED.items()
        end = next((end for start, end in ends if head.startswith(start, at)), b"")
        if not end:
            name = _NAME.match(head, at + 1)
            return name.group().decode("ascii") if name else ""
        at = head.find(end, at)
        at = head.find(b"<", at) if at >= 0 else at
    return ""


def recognise(raw: bytes) -> tuple[Format, Callable[[], Held]]:
    """Tell the format of a file from its content.

    Args:
        raw: The content of the file.

    Returns:
        The format, and the reader that reads this file.
    """
    if len(raw) > MAX_JSON_BYTES:
        raise Unreadable(f"larger than {MAX_JSON_BYTES} bytes")
    head = raw[:4096].removeprefix(b"\xef\xbb\xbf").lstrip()
    if not head:
        raise Unreadable("the file is empty")
    if head.startswith((b"TN:", b"SF:")):
        return Format.LCOV, lambda: coverage_lcov.read(raw)
    if head.startswith(b"mode:"):
        return Format.GO, lambda: coverage_go.read(raw)
    if head.startswith(b"{"):
        return _json(raw)
    if head.startswith(b"<"):
        name = _root(raw[:65536])
        if name == "coverage":
            return Format.COBERTURA, lambda: coverage_cobertura.read(raw)
        if name == "report":
            return Format.JACOCO, lambda: coverage_jacoco.read(raw)
        raise Unreadable(f"XML with the root <{name[:40]}> is no coverage report")
    raise Unreadable(f"no coverage report: the formats are {FORMATS}")


def read(files: Sequence[tuple[str, bytes]], form: Format | None = None) -> Coverage:
    """Read the coverage files of one run.

    Args:
        files: Name and content of each: one file, or one per shard.
        form: The format the caller named, when it named one.

    Returns:
        The coverage part of a record. Without a file the state is ``missing``.
        A file that cannot be trusted makes it ``unreadable``, and the reason
        names the file; there is no figure then.
    """
    if not files:
        reason = f"There is no {form or 'coverage'} file"
        return Coverage(state=CoverageState.MISSING, reason=reason)
    parts, found = [], form
    for name, raw in files:
        try:
            if form is Format.ISTANBUL and raw.strip() == b"{}":
                parts.append(Held())  # Istanbul's full report of no file at all
                continue
            kind, reader = recognise(raw)
            if found not in (None, kind):
                raise Unreadable(f"this is a {kind} file, not {found}")
            found = kind
            parts.append(reader().settle())
        except Unreadable as error:
            return _unreadable(name, error)
    try:
        return coverage(parts, str(found))
    except Unreadable as error:
        several = f"{len(files)} files" if len(files) > 1 else files[0][0]
        return _unreadable(several, error)


def source_files(files: Sequence[tuple[str, bytes]]) -> int:
    """Return how many source files the coverage files of one run have lines of."""
    held = [recognise(raw)[1]() for _, raw in files]
    return len({key[0] for one in held for key in one.units.get(MetricName.LINES, ())})


def not_measured(raw: bytes) -> tuple[NotMeasured, ...]:
    """Read the list ``bats_coverage.py`` leaves beside kcov's report."""
    return tuple(
        NotMeasured(file=need(one, "file", str), why=Unmeasured(need(one, "why", str)))
        for one in objects(load(raw), "not_measured")
    )


def _unreadable(name: str, error: Exception) -> Coverage:
    """Return coverage that says which file cannot be read, and why."""
    why = ". ".join(filter(None, (str(error), getattr(error, "cause", ""))))
    reason = bounded(f"{name}: {why}")[0]
    return Coverage(state=CoverageState.UNREADABLE, reason=reason)
