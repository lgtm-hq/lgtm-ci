# SPDX-License-Identifier: MIT
"""Single values of a result file: JSON, times, places and first lines (#2123).

Result files come from the tested project and are untrusted. A value of the
wrong kind makes the file ``Unreadable``; a time or a place that is not there,
or cannot be true, is missing and never replaced by a guess.
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from importlib import import_module
from pathlib import Path
from typing import Any, NoReturn

from ..declare import MAX_COUNT, SHORT, Clock, first_line
from ..model import Timing

TESTING = str(Path(__file__).resolve().parents[2] / "testing")
if TESTING not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.append(TESTING)

#: The XML and text safety of today's readers, shared and not written again.
xml: Any = import_module("junit_cases")
Unreadable: Any = xml.Unreadable

#: Go and Jest files can be large: they hold all output, or the coverage.
MAX_JSON_BYTES = 256 * 1024 * 1024
MAX_SHIFT = timedelta(hours=14)  # the farthest zone from UTC
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")
_TIME = re.compile(
    r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(?:Z|([+-])(\d\d):?(\d\d))"
)
_INSTALLED = re.compile(
    r"(^|/)(node_modules|site-packages|\.venv|vendor|lib/python3\.\d+)/"
)
_KINDS = {
    str: "text",
    int: "a whole number",
    list: "a list",
    dict: "an object",
    bool: "true or false",
    Decimal: "a number",
}


def load(raw: bytes) -> dict[str, Any]:
    """Read a JSON object strictly; decimals keep the digits of the file."""
    if len(raw) > MAX_JSON_BYTES:
        raise Unreadable(f"larger than {MAX_JSON_BYTES} bytes")
    try:
        value = json.loads(
            xml.decode_strict(raw),
            object_pairs_hook=_unique,
            parse_float=Decimal,
            parse_constant=_no_constant,
        )
    except (ValueError, RecursionError, InvalidOperation) as error:
        raise Unreadable(f"not readable JSON: {error}") from None
    if not isinstance(value, dict):
        raise Unreadable("not a JSON object")
    return value


def may(item: dict[str, Any], key: str, kind: type) -> Any:
    """Return a value of the given kind, or None when it is absent or null."""
    value = item.get(key)
    if value is None:
        return None
    if kind is Decimal and isinstance(value, int) and not isinstance(value, bool):
        value = Decimal(value)
    if isinstance(value, Decimal) and not -40 <= value.adjusted() <= 40:
        raise Unreadable(f"{key} is out of range")
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise Unreadable(f"{key} is not {_KINDS[kind]}")
    return value


def count(item: dict[str, Any], key: str) -> int | None:
    """Return one of a file's own totals, which is never below 0."""
    value: int | None = may(item, key, int)
    if value is not None and value < 0:
        raise Unreadable(f"{key} is below 0")
    return value


def need(item: dict[str, Any], key: str, kind: type) -> Any:
    """Return a value that every file of the format has."""
    value = may(item, key, kind)
    if value is None:
        raise Unreadable(f"{key} is missing")
    return value


def objects(item: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Return a list of objects; an absent list is empty."""
    values = may(item, key, list) or []
    if not all(isinstance(value, dict) for value in values):
        raise Unreadable(f"{key} holds something that is not an object")
    return values


def agree(name: str, declared: int | None, held: int) -> None:
    """Refuse a file whose own total differs from what it holds."""
    if declared is not None and declared != held:
        raise Unreadable(f"{name}={declared} but the report holds {held}")


def plain(text: str) -> str:
    """Return a text without terminal colours, which are no part of its words."""
    return _COLOUR.sub("", text)


def first_words(text: str) -> str:
    """Return the first line of a message that is not blank, without colours."""
    return first_line(plain(text))


def suite_words(text: str) -> str:
    """Return the first line of what Jest says about a file, without its title."""
    lines = [line.strip() for line in plain(text).splitlines()]
    return next((line for line in lines if line and line[0] != "●"), "")


def inside(path: str, root: str | None) -> str:
    """Return a path below the root relative to it; any other stays as written."""
    path = path.replace("\\", "/") if re.match(r"[A-Za-z]:\\", path) else path
    base = (root or "").replace("\\", "/").rstrip("/")
    if base and path.startswith(f"{base}/"):
        path = path[len(base) + 1 :]
    return posixpath.normpath(path) if path else ""


def within(path: str, *roots: str | None) -> str:
    """Return a path relative to the first of several folders it is in.

    A tool that ran in a container names other folders than the job's own, so the
    root its file names comes after the workspace.
    """
    for root in roots:
        short = inside(path, root)
        if short != inside(path, None):
            return short
    return inside(path, None)


def installed(path: str) -> bool:
    """Tell whether a path belongs to an installed package, not to the project."""
    return _INSTALLED.search(path) is not None


def number(text: str) -> Decimal | None:
    """Return a plain decimal number of a file, or None."""
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,40})?([eE][-+]?[0-9]{1,2})?", text):
        return None
    return Decimal(text)


def utc(text: str | None) -> str | None:
    """Return an ISO time in UTC with at most six decimals.

    A time without a zone, or one from before computers, is not known.
    """
    match = _TIME.fullmatch(text or "")
    if match is None:
        return None
    base, decimals, sign, hours, minutes = match.groups()
    try:
        when = datetime.fromisoformat(base)
        if sign:
            shift = timedelta(hours=int(hours), minutes=int(minutes))
            if shift > MAX_SHIFT or int(minutes) > 59:
                return None
            when = when - shift if sign == "+" else when + shift
    except (ValueError, OverflowError):
        return None
    if when.year <= 1970:
        return None
    return f"{when:%Y-%m-%dT%H:%M:%S}{f'.{decimals[:6]}' if decimals else ''}Z"


def epoch(milliseconds: Decimal | None) -> str | None:
    """Return a time given in milliseconds since 1970."""
    if milliseconds is None or not 0 < milliseconds < 10**14:
        return None
    start = datetime(1970, 1, 1, tzinfo=timezone.utc)
    when = start + timedelta(microseconds=int(milliseconds * 1000))
    return f"{when:%Y-%m-%dT%H:%M:%S}.{when.microsecond:06d}Z"


def timing(
    *,
    seconds: Decimal | None = None,
    reported: str | None = None,
    started: str | None = None,
    finished: str | None = None,
    measures: Clock | None = None,
) -> Timing | None:
    """Return what a file says about time, or None when it says nothing.

    ``reported`` is the duration as the tool wrote it. A duration of exactly 0 is
    what tools write when they measured nothing.
    """
    known = seconds is not None and 0 < seconds * 1000 <= MAX_COUNT
    found = Timing(
        started=started,
        finished=finished,
        duration_ms=round((seconds or 0) * 1000) if known else None,
        measures=measures if known else None,
        reported=(reported or "")[:SHORT] or None if known else None,
    )
    return found if found != Timing() else None


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object and refuse a repeated key."""
    found = dict(pairs)
    if len(found) < len(pairs):
        raise ValueError("an object repeats a key")
    return found


def _no_constant(name: str) -> NoReturn:
    """Refuse NaN and Infinity, which JSON does not have."""
    raise ValueError(f"{name} is not JSON")
