# SPDX-License-Identifier: MIT
"""What a suppression file means and when its entries lapse.

The suppression check's rules for ``.osv-scanner.toml`` (described in
``scripts/ci/security/classify-suppressions.py``, its command-line adapter),
shared with ``format-security-comment.py`` so the two cannot disagree.
Standard library only; both load it under ``python3 -I`` through a
``sys.path`` fallback. Nothing here prints or exits: a bad file raises
:class:`SuppressionFileError`, a bad ``CHECK_NOW`` :class:`CheckNowError`,
and warnings come back as data for the caller to print.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import replace
from datetime import date, datetime, timezone
from datetime import time as clock
from pathlib import Path
from typing import Any

try:
    import suppression_types as _types
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import suppression_types as _types

# The result types and errors (suppression_types.py), for callers of this module.
CheckNowError = _types.CheckNowError
Classification = _types.Classification
Classified = _types.Classified
SuppressionEntry = _types.SuppressionEntry
SuppressionFileError = _types.SuppressionFileError
SuppressionRulesError = _types.SuppressionRulesError
Suppressions = _types.Suppressions

_PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:+-]*")
_TABLE = "IgnoredVulns"
_UNUSABLE_ID = "its id has surrounding whitespace or a character that is not printable"
_TEXT_KEYS = ("id", "reason")
_TIME_KEYS = ("ignoreUntil", "effectiveUntil")
_INSTANT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


def shown(text: str) -> str:
    """Return ``text`` in a form that is safe to print.

    A plain ID (letters, digits, ``.``, ``_``, ``:``, ``+``, ``-``, without
    ``::``) is printed as is. Anything else is JSON-quoted with backticks,
    pipes, percent signs, number signs and colons escaped too, so it is one
    ASCII line that cannot break a log line, a Markdown code span or table,
    or act as a runner command (``::cmd::`` or ``##[cmd]``).
    """
    if _PLAIN_ID.fullmatch(text) and "::" not in text:
        return text
    quoted = json.dumps(text)
    for char in "`|%#:":
        quoted = quoted.replace(char, f"\\u{ord(char):04x}")
    return quoted


def kind(value: object) -> str:
    """Name the JSON type of ``value`` for an error message."""
    if value == "":
        return "an empty string"
    return "null" if value is None else type(value).__name__


def same_name(name: str, key: str) -> bool:
    """Return whether osv-scanner's TOML decoder may read ``key`` as ``name``.

    BurntSushi/toml matches field names with ``strings.EqualFold`` (Unicode
    simple case folding), so ``ID``, ``ignoreuntil`` or ``IgnoredVulnſ`` (long
    s) count. ``str.casefold`` folds every pair EqualFold does; it also folds a
    few more (``ß`` and ``ss``, ligatures), which only changes how a key that
    is not understood anyway is described.
    """
    return name.casefold() == key.casefold()


def _load_config(toml_path: Path) -> dict[str, Any]:
    """Parse the suppression file, or raise :class:`SuppressionFileError`."""
    try:
        with toml_path.open("rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError) as exc:  # TOMLDecodeError is a ValueError
        message = f"cannot read suppression file {toml_path}: {exc}"
        raise SuppressionFileError(message) from exc
    except RecursionError as exc:
        message = f"cannot read suppression file {toml_path}: nested too deeply"
        raise SuppressionFileError(message) from exc


def _unusable_id_variants(vuln_id: str) -> set[str] | None:
    """Return the IDs to hold back for an unusable ID, or None if it is usable.

    An ID with surrounding whitespace or a character that is not printable (a
    control, format or separator character other than the ASCII space) cannot
    be matched safely. It is held back together with the IDs it would have
    with that whitespace and those characters taken out.
    """
    if vuln_id == vuln_id.strip() and vuln_id.isprintable():
        return None
    printable = "".join(char for char in vuln_id if char.isprintable())
    return {vuln_id, vuln_id.strip(), printable.strip()}


def _held_ids(item: dict[str, Any]) -> set[str]:
    """Return every ID an entry might carry for osv-scanner, and its twins."""
    held: set[str] = set()
    for key, value in item.items():
        if key.casefold() == "id" and isinstance(value, str):
            held |= _unusable_id_variants(value) or {value}
    return held


def _time_problem(key: str, value: object) -> str | None:
    """Describe why a timebox value is not understood, or return None."""
    if not isinstance(value, date):
        return f"{key} is {kind(value)}, not a date or date-time"
    if value.year == 1:
        return f"{key} is in year 1, which osv-scanner reads as unset"
    return None


def _key_problem(key: str, value: object) -> str | None:
    """Describe why one key of an entry is not understood, or return None."""
    known = _TEXT_KEYS + _TIME_KEYS
    if key not in known:
        twin = next((name for name in known if same_name(name, key)), None)
        if twin is not None:
            return f"key '{shown(key)}' differs from '{twin}' only by case"
        return f"unknown key '{shown(key)}'"
    if key in _TIME_KEYS:
        return _time_problem(key, value)
    if isinstance(value, str):
        return None
    return f"{key} is {kind(value)}, not a string"


def _entry_problems(item: dict[str, Any]) -> list[str]:
    """List why an entry is not understood; empty when it is understood."""
    problems = [
        problem
        for problem in (_key_problem(key, value) for key, value in item.items())
        if problem is not None
    ]
    vuln_id = item.get("id")
    if vuln_id is None or vuln_id == "":
        problems.append("it has no id")
    elif isinstance(vuln_id, str) and _unusable_id_variants(vuln_id) is not None:
        problems.append(_UNUSABLE_ID)
    return problems


def _describe(number: int, item: dict[str, Any], problems: list[str]) -> str:
    """Describe a not-understood entry by number, id and problems."""
    vuln_id = item.get("id")
    name = f", id '{shown(vuln_id)}'" if isinstance(vuln_id, str) else ""
    return f"entry {number}{name}: {'; '.join(problems)}"


def _case_twin_tables(data: dict[str, Any]) -> list[str]:
    """Return the top-level keys that differ from the table name only in case."""
    return [key for key in data if same_name(key, _TABLE) and key != _TABLE]


def read_suppressions(toml_path: Path) -> _types.Suppressions:
    """Read [[IgnoredVulns]] entries from .osv-scanner.toml.

    Returns:
        The understood entries; the IDs that must never be reported as stale
        because an entry that might carry them is not understood; one
        description per entry (or file problem) not understood; and the
        positions of the entries not understood. A missing file holds none.

    Raises:
        SuppressionFileError: The file cannot be read or parsed, or
            ``IgnoredVulns`` is not an array of tables.
    """
    if not toml_path.is_file():
        return Suppressions([], set(), [])

    data = _load_config(toml_path)
    table = data.get(_TABLE, [])
    if not isinstance(table, list) or not all(isinstance(i, dict) for i in table):
        message = f"suppression file {toml_path}: {_TABLE} must be an array of tables"
        raise SuppressionFileError(message)

    entries: list[_types.SuppressionEntry] = []
    held: set[str] = set()
    not_understood: list[str] = []
    numbers: set[int] = set()
    for number, item in enumerate(table, start=1):
        problems = _entry_problems(item)
        if problems:
            not_understood.append(_describe(number, item, problems))
            numbers.add(number)
            held |= _held_ids(item)
            continue
        entries.append(
            SuppressionEntry(
                id=item["id"],
                ignore_until=item.get("ignoreUntil"),
                reason=item.get("reason", ""),
                effective_until=item.get("effectiveUntil"),
            ),
        )

    for key in _case_twin_tables(data):
        not_understood.append(
            f"top-level key '{shown(key)}' differs from '{_TABLE}' only by case; "
            "no entry is reported stale",
        )
        held |= {entry.id for entry in entries}
        other = data[key]
        for item in other if isinstance(other, list) else []:
            held |= _held_ids(item) if isinstance(item, dict) else set()

    return Suppressions(entries, held, not_understood, frozenset(numbers))


def read_warnings(suppressions: _types.Suppressions) -> list[str]:
    """Return one warning per entry (or file problem) left alone."""
    prefix = "left alone, not understood"
    return [f"{prefix}: {text}" for text in suppressions.not_understood]


def parse_check_now(text: str) -> datetime:
    """Return ``text``, ``CHECK_NOW``, as the one instant every decision uses.

    The caller reads the clock once and passes it to every pass as
    ``YYYY-MM-DDTHH:MM:SSZ`` (UTC), so two passes cannot disagree. The result
    carries the runner's UTC offset at that instant, derived here and only
    here, which is how osv-scanner reads local dates and date-times.

    Raises:
        CheckNowError: ``text`` is not one instant in that form.
    """
    try:
        if not _INSTANT.fullmatch(text):
            raise ValueError(text)
        instant = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        message = (
            f"CHECK_NOW must be one instant as YYYY-MM-DDTHH:MM:SSZ, not "
            f"{shown(text)}: every pass decides expiry at that instant"
        )
        raise CheckNowError(message) from exc
    return instant.replace(tzinfo=timezone.utc).astimezone()


def _lapse(value: date, now: datetime) -> datetime:
    """Return the instant a timebox ends, at the earliest reading.

    A date-time with an offset is exact. A date (midnight at its start) or a
    date-time without an offset is read three ways and the earliest instant
    is used, so an entry can only count as expired sooner, never later: in
    the runner's offset at ``now`` (how osv-scanner reads it), and in the
    runner's time zone with ``fold=0`` and ``fold=1``. That covers a time the
    zone repeats (a fall-back hour: both readings) and one it skips (a
    spring-forward hour: the offsets before and after the change). A zone
    reading at the very edge of the date range cannot be computed and is
    left out; the first reading always stands.
    """
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value
    wall = value if isinstance(value, datetime) else datetime.combine(value, clock())
    readings = [wall.replace(tzinfo=now.tzinfo)]
    for fold in (0, 1):
        try:
            readings.append(wall.replace(fold=fold).astimezone())
        except (ValueError, OverflowError):
            continue
    return min(readings)


def _strictest(
    entries: list[_types.SuppressionEntry],
    now: datetime,
    warnings: list[str],
) -> tuple[dict[str, None], dict[str, tuple[datetime, str]]]:
    """Return each ID once, in its first position, and the IDs that lapsed.

    An ID listed more than once is reported once, in its first position,
    under the strictest reading: expired if any copy is expired (with the
    earliest lapse), so a duplicate can never hide an expired suppression or
    get it removed as stale. Otherwise every copy shares the same probe
    result, so active or stale is the same for all of them. Each repeat adds
    a warning to ``warnings``.
    """
    order: dict[str, None] = {}
    lapsed: dict[str, tuple[datetime, str]] = {}
    for entry in entries:
        if entry.id in order:
            warnings.append(
                f"'{shown(entry.id)}' is listed more than once; "
                "reporting it once under its strictest reading",
            )
        else:
            order[entry.id] = None
        until = entry.effective_until or entry.ignore_until
        if until is not None and now >= _lapse(until, now):
            candidate = (_lapse(until, now), until.isoformat())
            lapsed[entry.id] = min(lapsed.get(entry.id, candidate), candidate)
    return order, lapsed


def classify(
    entries: list[_types.SuppressionEntry],
    probe_ids: set[str],
    now: datetime | None = None,
    *,
    unclassified: frozenset[str] | set[str] = frozenset(),
    not_understood: list[str] | None = None,
) -> _types.Classified:
    """Classify suppressions as active, stale, or expired.

    Args:
        entries: Understood [[IgnoredVulns]] entries.
        probe_ids: Vulnerability IDs and aliases still present in the
            unsuppressed scan.
        now: Reference instant for expiry checks, with a UTC offset
            (defaults to now in the machine's current offset).
        unclassified: IDs held back while reading (see
            :func:`read_suppressions`). Such an ID is never reported as stale
            (a warning says why), so the cleanup cannot remove a block nobody
            classified.
        not_understood: Descriptions of the entries left alone.

    Returns:
        A Classification splitting IDs into active, stale, and expired, with an
        expired_until map from each expired ID to its ISO timebox, and the
        warnings to print, in order.
    """
    if now is None:
        now = datetime.now().astimezone()

    warnings: list[str] = []
    order, lapsed = _strictest(entries, now, warnings)

    active: list[str] = []
    stale: list[str] = []
    expired: list[str] = []
    expired_until: dict[str, str] = {}
    for vuln_id in order:
        if vuln_id in lapsed:
            expired.append(vuln_id)
            expired_until[vuln_id] = lapsed[vuln_id][1]
        elif vuln_id in probe_ids:
            active.append(vuln_id)
        elif vuln_id in unclassified:
            warnings.append(
                f"not reporting '{shown(vuln_id)}' as stale: an entry "
                "that might carry this id is not understood",
            )
        else:
            stale.append(vuln_id)
    return Classified(
        Classification(
            active=active,
            stale=stale,
            expired=expired,
            expired_until=expired_until,
            not_understood=list(not_understood or []),
            held_back=sorted(unclassified),
        ),
        warnings,
    )


def expiry_only(toml_path: Path, now: datetime) -> _types.Classified:
    """Classify the file alone: expired and not-understood entries.

    Expiry depends only on the file and the clock, so this needs no probe.
    Nothing is reported active or stale, and ``scan_checked`` is false. The
    warnings are the file's (:func:`read_warnings`), then the classification's.

    Raises:
        SuppressionFileError: As :func:`read_suppressions`.
    """
    suppressions = read_suppressions(toml_path)
    present = {entry.id for entry in suppressions.entries}
    classified = classify(
        suppressions.entries,
        present,
        now,
        unclassified=suppressions.held_back,
        not_understood=suppressions.not_understood,
    )
    return Classified(
        replace(classified.classification, active=[]),
        read_warnings(suppressions) + classified.warnings,
        suppressions.not_understood_entries,
    )
