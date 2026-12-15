#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Format lintro osv_scanner JSON output as a security PR comment.

Reads lintro JSON output (from --output-format json) and extracts the
osv_scanner result to produce a markdown PR comment body with a
vulnerability table and suppression status table.

Suppression status comes from the per-tool ``metadata.suppressions`` list that
lintro's osv-scanner plugin attaches after its probe scan (``id``,
``ignore_until``, ``reason``, ``status``). lintro omits the ``metadata`` key
entirely when the probe did not run, which is the normal case for a repository
without probe-eligible ``.osv-scanner.toml`` entries (every entry needs a
string ``id`` and a date ``ignoreUntil``). When the key is missing but the TOML
declares probe-eligible entries, the probe was skipped, disabled, or timed out,
and this script fails instead of presenting static TOML entries as status.

Entries the probe does not classify (no ``ignoreUntil``, or a date-time) are
listed with their expiry decided by the suppression check's own rules: the
module ``scripts/ci/lib/suppression_rules.py``, which
``classify-suppressions.py`` also uses, is called in-process on the same file
at one instant (``CHECK_NOW`` when set, else the clock read once). An expired
entry is shown as expired; any other is shown with "staleness unknown", since
only the probe can tell active from stale, and one the rules do not
understand is labelled so. When expiry cannot be decided (the module cannot
be loaded, the file cannot be read or is malformed, ``CHECK_NOW`` is not one
instant, or the rules raise anything), each entry is listed with its
``effectiveUntil`` when that is a date, else its ``ignoreUntil``, in ISO form,
under a one-line notice naming a fixed cause (alone, without rows, when the
file is malformed TOML); the detail goes to stderr, and nothing else in the
comment or the exit status changes. A plain-date ``ignoreUntil`` is the
form both checks classify fully; for those, the probe's status is shown and
can differ from the suppression check at the boundary.

Compatibility shim: py-lintro < 0.95.0 emitted the same payload under
``ai_metadata`` (dual-emitted with ``metadata`` from 0.94.x; removed in 0.95.0
by lgtm-hq/py-lintro#1831 / #1863). The legacy key is still read, with a
deprecation warning on stderr. Remove the shim once no supported caller pins a
``lintro-image`` older than 0.95.0; ``LEGACY_PROBE_METADATA_KEY`` is the only
place that needs to go (lgtm-hq/lgtm-ci#825).

Every value the report supplies (messages, file paths, suppression IDs,
dates, reasons, scanner output) goes through the shared sanitiser
``scripts/ci/lib/comment_sanitize.py`` (#1676, docs/comment-sanitize.md).

Usage:
    python3 scripts/ci/security/format-security-comment.py osv-results.json

Exit codes:
    0 - Success (markdown printed to stdout)
    1 - Invalid arguments, missing file, or suppression status unavailable
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import importlib
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import date, datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

try:
    import tomllib
except ImportError:  # stdlib on Python >= 3.11; fallback omits TOML suppressions
    tomllib = None  # type: ignore[assignment]

_LIB_DIR = str(Path(__file__).resolve().parent.parent / "lib")
if _LIB_DIR not in sys.path:  # python3 -I leaves scripts/ci/lib off sys.path
    sys.path.insert(0, _LIB_DIR)

import comment_sanitize  # noqa: E402  # pylint: disable=wrong-import-position

#: The suppression check's rules, ``scripts/ci/lib/suppression_rules.py``.
_RULES = "suppression_rules"
#: The suppression file, as lintro's probe and the suppression check read it.
_SUPPRESSION_FILE = Path(".osv-scanner.toml")
#: Heads the table of entries lintro's probe does not classify.
_STALENESS_UNKNOWN = (
    "_Staleness unknown: lintro's probe classifies only entries with a "
    "plain-date `ignoreUntil`, so these were not checked against the scan. "
    "Expiry is decided with the suppression check's rules._"
)
#: Heads that table instead when the suppression check could not decide;
#: ``{cause}`` is one of the fixed ``_CAUSE_*`` texts, never tool output.
_EXPIRY_UNDECIDED = (
    "_Expiry not decided: the suppression check's rules could not be applied "
    "to these entries ({cause}), so each shows its `effectiveUntil` if that "
    "is a date, else its `ignoreUntil`, in ISO form (`?` if neither is)._"
)
#: Why expiry could not be decided, as the notice names it.
_CAUSE_UNLOADABLE = "its rules could not be loaded"
_CAUSE_FILE = "the suppression file could not be read or is malformed"
_CAUSE_CHECK_NOW = "`CHECK_NOW` is not one instant"
_CAUSE_FAILED = "its rules failed"
#: The notice when the formatter could not read the file either, so it has
#: no entries to list.
_FILE_UNDECIDED = (
    "_Expiry not decided: the suppression check's rules could not be applied "
    f"({_CAUSE_FILE}), so no entry of `.osv-scanner.toml` is listed here._"
)
#: Status of an entry the suppression check does not understand.
_NOT_UNDERSTOOD = ":warning: Not understood by the suppression check"

#: Largest count the report may give.
_MAX_COUNT = 10**9
#: Shown in place of a clean result when ``issues_count`` is unreadable.
_NOT_A_NUMBER = "value is not a number; see the job log."
_UNREADABLE_COUNT = f"⚠️ The report's `issues_count` {_NOT_A_NUMBER}"
#: Shown when the report lists more issues than its ``issues_count`` says.
_MISMATCHED_COUNT = "⚠️ The report's `issues_count` is below the issues it lists."
#: Shown in place of a clean result when ``issues`` is present but not a list.
_UNLISTED_ISSUES = "⚠️ The report's `issues` value is not a list; see the job log."


def _count(value: object) -> int | None:
    """Return a report count, or ``None`` when it is not one.

    Args:
        value: The ``issues_count`` the report gave.

    Returns:
        ``value`` when it is a whole number (an integral float included) from
        0 to 10**9 - 1, else ``None``.
    """
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    whole = isinstance(value, int) and not isinstance(value, bool)
    count = value if whole and isinstance(value, int) else -1
    return count if 0 <= count < _MAX_COUNT else None


def _issue_count(osv_result: dict[str, Any]) -> tuple[int, str]:
    """Return the vulnerability count and how far ``issues_count`` holds.

    lintro always writes ``issues_count``, so a missing or malformed one is
    unreadable (#1676). An ``issues`` list longer than the count wins over it.
    Either way the count falls back to the list's length, a warning goes to
    stderr, and the caller says so in the comment and never reports the
    result as clean.

    Args:
        osv_result: The ``osv_scanner`` result object.

    Returns:
        ``(count, state)``; state is ``ok``, ``unreadable``, ``mismatched``
        or ``unlisted`` (``issues`` present but not a list).
    """
    count = _count(osv_result.get("issues_count"))
    issues = osv_result.get("issues")
    if "issues" in osv_result and not isinstance(issues, list):
        # A present ``issues`` that is not a list is unreadable (#1692), null
        # included: lintro writes the key only for a non-empty list and leaves
        # it out of a clean result (``lintro/utils/json_output.py``, ``if
        # merged_issues:``, from 0.94.0 through 0.180.14).
        print("Warning: issues is not a list", file=sys.stderr)
        return count or 0, "unlisted"
    listed = len(issues) if isinstance(issues, list) else 0
    if count is not None and listed <= count:
        return count, "ok"
    state = "unreadable" if count is None else "mismatched"
    problem = "not a whole number" if count is None else "below the issues listed"
    print(f"Warning: issues_count is {problem}", file=sys.stderr)
    return max(count or 0, listed), state


#: Per-tool key lintro >= 0.94 attaches probe classifications under.
PROBE_METADATA_KEY = "metadata"
#: Pre-0.95.0 alias of ``PROBE_METADATA_KEY``; see the module docstring.
LEGACY_PROBE_METADATA_KEY = "ai_metadata"
#: List key inside the probe metadata object.
SUPPRESSIONS_KEY = "suppressions"
#: ``status`` values lintro's ``SuppressionStatus`` serializes to.
PROBE_STATUSES = frozenset({"active", "stale", "expired"})


class _TomlEntry(NamedTuple):
    """A suppression entry and its 1-based position in ``IgnoredVulns``."""

    number: int
    entry: dict[str, object]


class _Undecided(NamedTuple):
    """Why the suppression check could not decide expiry."""

    #: One of the fixed ``_CAUSE_*`` texts, safe to show in the comment.
    cause: str
    #: The detail for stderr.
    detail: str


class _Expiry(NamedTuple):
    """What the suppression check decided about the suppression file."""

    #: Each expired ID mapped to its timebox.
    expired: dict[str, str]
    #: Positions of the entries it does not understand.
    not_understood: frozenset[int]


def _read_suppressions_from_toml() -> list[_TomlEntry] | None:
    """Read suppression entries from .osv-scanner.toml.

    Returns:
        Entries with a non-empty string ``id`` (as lintro's
        ``parse_suppressions`` accepts them) whose ``ignoreUntil`` is either
        absent or a date, each with its position among all ``IgnoredVulns``
        items as the suppression check numbers them. Returns an empty list
        when the file is missing or ``tomllib`` is unavailable, and ``None``
        when the file cannot be read or is malformed (bytes that are not
        UTF-8, TOML nested too deeply, and an ``IgnoredVulns`` that is not an
        array of tables, such as a scalar, a table or an array holding any
        item that is not a table, included).
    """
    if tomllib is None:
        return []

    toml_path = _SUPPRESSION_FILE
    if not toml_path.exists():
        return []
    try:
        with toml_path.open("rb") as f:
            data = tomllib.load(f)
    except (OSError, ValueError, RecursionError) as e:
        # ValueError covers TOMLDecodeError and UnicodeDecodeError.
        print(f"Warning: failed to parse {toml_path}: {_describe(e)}", file=sys.stderr)
        return None

    # The shape the suppression check's rules accept: an array of tables.
    # Anything else (a scalar, a table, an array with any item that is not a
    # table) is a malformed file, rejected whole before any entry is read.
    table = data.get("IgnoredVulns", [])
    if not isinstance(table, list) or not all(isinstance(i, dict) for i in table):
        # Fixed text: the value itself comes from the file under audit.
        print(
            f"Warning: failed to parse {toml_path}: IgnoredVulns must be an "
            "array of tables",
            file=sys.stderr,
        )
        return None

    def _valid_ignore_until(entry: dict[str, object]) -> bool:
        """Tell whether ``ignoreUntil`` is absent or a date."""
        ignore_until = entry.get("ignoreUntil")
        return ignore_until is None or isinstance(ignore_until, date)

    return [
        _TomlEntry(number, entry)
        for number, entry in enumerate(table, start=1)
        if isinstance(entry.get("id"), str)
        and entry["id"]
        and _valid_ignore_until(entry)
    ]


def _is_probe_eligible(entry: dict[str, object]) -> bool:
    """Return whether lintro's probe classifies a TOML entry.

    Mirrors lintro's ``parse_suppressions``: an entry takes part in the probe
    only when its ``ignoreUntil`` is a plain date. Entries without one, or
    with a TOML datetime (a ``date`` subclass lintro rejects), never produce
    probe metadata.

    Args:
        entry: An entry returned by :func:`_read_suppressions_from_toml`.

    Returns:
        ``True`` when ``ignoreUntil`` is a date and not a datetime.
    """
    ignore_until = entry.get("ignoreUntil")
    return isinstance(ignore_until, date) and not isinstance(ignore_until, datetime)


def _probe_entry_error(entries: list[Any]) -> str | None:
    """Validate classified suppression entries against lintro's shape.

    lintro emits ``{"id": str, "ignore_until": str, "reason": str,
    "status": "active" | "stale" | "expired"}`` per entry; anything else is
    not probe output and must not be rendered as status.

    Args:
        entries: The ``suppressions`` list from the probe metadata.

    Returns:
        A diagnostic describing the first malformed entry, or ``None`` when
        every entry is well-formed.
    """
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            return f"entry {index} is not an object: {entry!r}"
        sid = entry.get("id")
        if not isinstance(sid, str) or not sid.strip():
            return f"entry {index} has no string 'id': {entry!r}"
        status = entry.get("status")
        if status not in PROBE_STATUSES:
            return (
                f"entry {index} ({sid}) has status {status!r}; expected one of "
                f"{sorted(PROBE_STATUSES)}"
            )
    return None


def _load_lintro_results(json_path: str) -> list[Any] | None:
    """Read a lintro JSON report and return its ``results`` array.

    Args:
        json_path: Path to the lintro JSON output file.

    Returns:
        The ``results`` array, or ``None`` when the report is missing,
        unreadable, or malformed. A diagnostic is printed to stderr for
        every ``None`` case.
    """
    path = Path(json_path)
    if not path.exists():
        print(
            "No osv-results.json found — osv-scanner may not have run.",
            file=sys.stderr,
        )
        return None

    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        print(f"Failed to read {path}: {e}", file=sys.stderr)
        return None

    try:
        data = json.loads(content)
    except json.JSONDecodeError as e:
        print(f"Failed to parse JSON from {path}: {e}", file=sys.stderr)
        return None

    if not isinstance(data, dict):
        print(
            "Invalid JSON structure: top-level value is not an object",
            file=sys.stderr,
        )
        return None

    results = data.get("results", [])
    if not isinstance(results, list):
        print("Invalid JSON structure: 'results' is not a list", file=sys.stderr)
        return None
    return results


def _osv_scanner_result(results: list[Any]) -> dict[str, Any] | None:
    """Return the osv_scanner entry from a lintro ``results`` array.

    Args:
        results: The ``results`` array from a lintro report.

    Returns:
        The first result whose ``tool`` is ``osv_scanner``, or ``None``
        when there is none.
    """
    for result in results:
        if isinstance(result, dict) and result.get("tool") == "osv_scanner":
            return result
    return None


def _suppressions_under(
    osv_result: dict[str, Any],
    key: str,
) -> list[dict[str, Any]] | None:
    """Return ``<key>.suppressions`` from a result when it is a list.

    Args:
        osv_result: The ``osv_scanner`` result object.
        key: Top-level result key holding the probe metadata object.

    Returns:
        The suppression list, or ``None`` when the key is absent, not an
        object, or its ``suppressions`` value is not a list.
    """
    meta = osv_result.get(key)
    if not isinstance(meta, dict):
        return None
    suppressions = meta.get(SUPPRESSIONS_KEY)
    return suppressions if isinstance(suppressions, list) else None


def _probe_suppressions(osv_result: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Extract classified suppressions from a result's probe metadata.

    Reads ``metadata.suppressions`` first. Falls back to the legacy
    ``ai_metadata.suppressions`` key (py-lintro < 0.95.0) with a deprecation
    warning on stderr; see the module docstring for the removal note.

    Args:
        osv_result: The ``osv_scanner`` result object.

    Returns:
        The suppression entry list when either key carries one, else
        ``None`` (the probe produced no classifications).
    """
    suppressions = _suppressions_under(osv_result=osv_result, key=PROBE_METADATA_KEY)
    if suppressions is not None:
        return suppressions
    legacy = _suppressions_under(osv_result=osv_result, key=LEGACY_PROBE_METADATA_KEY)
    if legacy is not None:
        print(
            f"Warning: read suppression status from the legacy "
            f"'{LEGACY_PROBE_METADATA_KEY}' key; py-lintro >= 0.95.0 emits "
            f"'{PROBE_METADATA_KEY}' instead. Bump lintro-image — this "
            "compatibility shim will be removed (lgtm-hq/lgtm-ci#825).",
            file=sys.stderr,
        )
    return legacy


def _add_issue_table(
    sections: list[str],
    osv_result: dict[str, Any],
    issues_count: int,
) -> None:
    """Append the vulnerability table and recommended actions.

    Args:
        sections: Section list to append to.
        osv_result: The ``osv_scanner`` result object.
        issues_count: Number of reported vulnerabilities.
    """
    issues_list = osv_result.get("issues")
    issues_list = issues_list if isinstance(issues_list, list) else []
    sections.append("### 🚨 Vulnerability Report:")
    sections.append("| Vulnerability | File |")
    sections.append("|---------------|------|")
    if issues_list:
        for issue in issues_list:
            if not isinstance(issue, dict):
                continue
            msg = comment_sanitize.cell(str(issue.get("message") or "?"))
            file = comment_sanitize.cell_code(str(issue.get("file") or "?"))
            sections.append(f"| {msg} | {file} |")
    else:
        count = _count(issues_count) or 0
        sections.append(
            f"| {count} vulnerabilities found (details unavailable) | — |",
        )
    sections.append("")
    sections.append("### 🔧 Recommended Actions:")
    sections.append("1. Review the vulnerabilities above")
    sections.append("2. Update affected packages if fixes are available")
    sections.append("3. Suppress in .osv-scanner.toml when no fix exists")


def _add_vulnerability_sections(
    sections: list[str],
    osv_result: dict[str, Any],
) -> None:
    """Append the findings, scanner-error, or clean section for a result.

    Args:
        sections: Section list to append to.
        osv_result: The ``osv_scanner`` result object.
    """
    issues_count, state = _issue_count(osv_result)
    readable = state == "ok"
    if not readable:
        notice = _UNLISTED_ISSUES if state == "unlisted" else _MISMATCHED_COUNT
        sections.append(_UNREADABLE_COUNT if state == "unreadable" else notice)
        sections.append("")
    if issues_count > 0:
        _add_issue_table(sections, osv_result, issues_count)
    elif osv_result.get("success") is False:
        output_text = osv_result.get("output", "")
        sections.append("### ⚠️ Scanner Error:")
        sections.append("osv-scanner failed. Review the CI logs for details.")
        if output_text:
            preview = output_text[:500]
            sections.append("")
            sections.append(comment_sanitize.fence(preview))
    elif readable:
        sections.append("No security vulnerabilities found in dependencies.")


def _add_probe_suppression_table(
    sections: list[str],
    probe_suppressions: list[dict[str, Any]],
) -> None:
    """Append the classified suppression table from probe metadata.

    Args:
        sections: Section list to append to.
        probe_suppressions: Classified suppression entries, already checked
            by :func:`_probe_entry_error`.
    """
    if not probe_suppressions:
        sections.append("No suppressions configured.")
        return
    sections.append("| ID | Expires | Status | Reason |")
    sections.append("|----|---------|--------|--------|")
    for suppression in probe_suppressions:
        sid = comment_sanitize.cell_code(str(suppression["id"]))
        expires = comment_sanitize.cell(str(suppression.get("ignore_until", "?")))
        # Checked against PROBE_STATUSES by _probe_entry_error: never inserted.
        status = str(suppression["status"])
        reason = comment_sanitize.cell(str(suppression.get("reason", "")))
        if status == "expired":
            icon = ":warning:"
            state = f"**EXPIRED** {expires}"
            row = f"| {icon} {sid} | {state} | {icon} Expired | {reason} |"
        elif status == "stale":
            note = ":warning: **Stale — safe to remove**"
            row = f"| {sid} | {expires} | {note} | {reason} |"
        else:
            row = f"| {sid} | {expires} | Active | {reason} |"
        sections.append(row)


def _check_now() -> str:
    """Return the one instant expiry is decided at, in ``CHECK_NOW`` form.

    Returns:
        ``CHECK_NOW`` when set, even to an empty string (the rules validate
        it), else the clock read once as ``YYYY-MM-DDTHH:MM:SSZ``.
    """
    given = os.environ.get("CHECK_NOW")
    if given is not None:
        return given
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _diagnose(text: str) -> None:
    """Write a diagnostic to stderr when stderr can take it, else drop it.

    A closed or absent stderr (``sys.stderr`` is ``None``) or one that
    refuses the write must not change the comment or the exit status.

    Args:
        text: What to write, newline included where wanted.
    """
    if sys.stderr is None:
        return
    try:
        sys.stderr.write(text)
        sys.stderr.flush()
    except (OSError, ValueError):
        # ValueError covers a closed stream and text it cannot encode.
        pass


def _describe(error: BaseException) -> str:
    """Describe an exception for stderr without letting the description fail.

    Args:
        error: The exception.

    Returns:
        Its type name and text; its type name alone when the text cannot be
        made (an integer too long to convert, a ``__str__`` that raises);
        a fixed text when not even that can.
    """
    with suppress(Exception):
        return f"{type(error).__name__}: {error}"
    with suppress(Exception):
        return str(type(error).__name__)
    return "an exception that cannot be described"


class _RulesUnusable(Exception):
    """Any ordinary failure of the optional rules, under its fixed cause.

    Built from the fixed cause alone: the failure's own text, which can
    itself fail to render, only ever reaches :func:`_describe`.
    """

    def __init__(self, cause: str, error: Exception) -> None:
        super().__init__(cause)
        self.undecided = _Undecided(cause, _describe(error))


@contextmanager
def _boundary(cause: str) -> Iterator[None]:
    """Turn any ordinary exception in the block into :class:`_RulesUnusable`.

    The rules are optional: whatever they raise, the comment must keep what
    it renders without them. ``BaseException`` (an exit or an interrupt)
    still propagates.

    Args:
        cause: The fixed ``_CAUSE_*`` text for a failure in the block.

    Yields:
        Nothing; the block runs inside the boundary.

    Raises:
        _RulesUnusable: The block raised an ordinary exception.
    """
    try:
        yield
    except _RulesUnusable:
        raise
    except Exception as exc:
        raise _RulesUnusable(cause, exc) from exc


def _apply_rules(rules: ModuleType) -> _Expiry:
    """Apply the rules to the suppression file at :func:`_check_now`.

    Args:
        rules: The ``suppression_rules`` module.

    Returns:
        What the rules decided, with their warnings passed on to stderr.

    Raises:
        _RulesUnusable: The rules could not decide; a bad ``CHECK_NOW`` or
            suppression file has its own cause.
    """
    try:
        now = rules.parse_check_now(_check_now())
        classified = rules.expiry_only(_SUPPRESSION_FILE, now)
    except rules.CheckNowError as exc:
        raise _RulesUnusable(_CAUSE_CHECK_NOW, exc) from exc
    except (rules.SuppressionFileError, OSError) as exc:
        raise _RulesUnusable(_CAUSE_FILE, exc) from exc
    warnings = list(classified.warnings)
    expired = dict(classified.classification.expired_until)
    not_understood = frozenset(classified.not_understood_entries)
    # Rendering below the boundary touches only these, so check them here:
    # a value of another type is the rules failing, not the comment.
    plain = all(isinstance(text, str) for text in warnings)
    plain &= all(isinstance(k, str) and isinstance(v, str) for k, v in expired.items())
    plain &= all(isinstance(number, int) for number in not_understood)
    if not plain:
        raise TypeError("the rules returned a value of an unexpected type")
    _diagnose("".join(f"WARNING: {text}\n" for text in warnings))
    return _Expiry(expired=expired, not_understood=not_understood)


def _rules_decision() -> _Expiry | _Undecided:
    """Load the rules and apply them, or say why that could not be done.

    Returns:
        What the rules decided, or why they could not: loading, calling and
        reading their result all run inside :func:`_boundary`.
    """
    try:
        with _boundary(_CAUSE_UNLOADABLE):
            rules = importlib.import_module(_RULES)
        with _boundary(_CAUSE_FAILED):
            return _apply_rules(rules)
    except _RulesUnusable as unusable:
        return unusable.undecided


def _decide_expiry() -> _Expiry | _Undecided:
    """Decide expiry of ``.osv-scanner.toml`` with the suppression check's rules.

    ``suppression_rules`` reads ``effectiveUntil``, duplicate IDs, entries it
    does not understand and dates or date-times without an offset exactly as
    the suppression check does.

    Returns:
        What it decided, or why it could not (the detail also on stderr as
        one JSON-quoted ASCII line, so nothing it carries can start a log
        line of its own).
    """
    decided = _rules_decision()
    if isinstance(decided, _Undecided):
        detail = f"{_RULES}: {decided.detail}"
        _diagnose(
            "Warning: cannot decide expiry of suppressions lintro's probe does "
            f"not classify ({json.dumps(detail)}); listing each with the "
            "timebox the file gives it.\n",
        )
    return decided


def _timebox(entry: dict[str, object]) -> str:
    """Return the timebox shown for an entry the rules did not expire.

    Args:
        entry: An entry from :func:`_read_suppressions_from_toml`.

    Returns:
        ``effectiveUntil`` when it is a date, else ``ignoreUntil`` when it is
        one (ISO form), else ``?``.
    """
    for key in ("effectiveUntil", "ignoreUntil"):
        value = entry.get(key)
        if isinstance(value, date):
            return value.isoformat()
    return "?"


def _fallback_row(item: _TomlEntry, expiry: _Expiry | None) -> str:
    """Return the table row of one entry lintro's probe does not classify.

    Args:
        item: The entry and its position.
        expiry: What the suppression check decided, or ``None`` when it
            could not decide.

    Returns:
        The row: expired, not understood, or with staleness (or, without a
        decision, expiry) unknown.
    """
    vuln_id = str(item.entry.get("id", "?"))
    sid = comment_sanitize.cell_code(vuln_id)
    reason = comment_sanitize.cell(str(item.entry.get("reason", "")))
    expires = comment_sanitize.cell(_timebox(item.entry))
    if expiry is None:
        return f"| {sid} | {expires} | Expiry unknown | {reason} |"
    if item.number in expiry.not_understood:
        return f"| {sid} | {expires} | {_NOT_UNDERSTOOD} | {reason} |"
    if vuln_id in expiry.expired:
        icon = ":warning:"
        state = f"**EXPIRED** {comment_sanitize.cell(expiry.expired[vuln_id])}"
        return f"| {icon} {sid} | {state} | {icon} Expired | {reason} |"
    return f"| {sid} | {expires} | Staleness unknown | {reason} |"


def _shared_id_notes(
    unclassified: list[_TomlEntry],
    probe_ids: set[str],
    expiry: _Expiry | None,
) -> list[str]:
    """Explain each ID listed both in the probe table and in the fallback table.

    lintro's status covers only the plain-date copy, while the suppression
    check reads every copy of an ID together under its strictest reading.

    Args:
        unclassified: The entries lintro's probe does not classify.
        probe_ids: IDs in the probe table.
        expiry: What the suppression check decided, or ``None``.

    Returns:
        One list item per shared ID, in first-listed order, so GitHub
        renders each on its own line.
    """
    notes: list[str] = []
    shared = dict.fromkeys(str(i.entry.get("id")) for i in unclassified)
    for vuln_id in (i for i in shared if i in probe_ids):
        sid = comment_sanitize.cell_code(vuln_id)
        note = f"_{sid} is listed more than once; the status above covers"
        note += " only its plain-date copy."
        if expiry is not None and vuln_id in expiry.expired:
            until = comment_sanitize.cell(expiry.expired[vuln_id])
            note += (
                " The suppression check reads all copies together and treats "
                f"it as expired (timebox {until})."
            )
        notes.append(f"- {note}_")
    return notes


def _add_toml_suppression_table(
    sections: list[str],
    unclassified: list[_TomlEntry],
    probe_ids: set[str],
) -> None:
    """Append the table of entries lintro's probe does not classify.

    An entry the suppression check expired is shown as expired, one it does
    not understand says so, and any other says only that its staleness is
    unknown, never active or stale. When the check cannot decide, each
    entry is listed with its timebox under a notice naming a fixed cause,
    and the detail goes to stderr; the formatter does not fail over it.

    Args:
        sections: Section list to append to.
        unclassified: Entries from :func:`_read_suppressions_from_toml`
            that lintro's probe does not classify.
        probe_ids: IDs in the probe table.
    """
    decided = _decide_expiry()
    expiry = decided if isinstance(decided, _Expiry) else None
    if isinstance(decided, _Undecided):
        # comment-safe: cause is always one of the fixed _CAUSE_* constants
        sections.append(_EXPIRY_UNDECIDED.format(cause=decided.cause))
    else:
        sections.append(_STALENESS_UNKNOWN)
    sections.append("")
    sections.append("| ID | Expires | Status | Reason |")
    sections.append("|----|---------|--------|--------|")
    sections.extend(_fallback_row(item, expiry) for item in unclassified)
    notes = _shared_id_notes(unclassified, probe_ids, expiry)
    if notes:
        sections.append("")
        sections.extend(notes)


def _report_probe_metadata_missing(eligible: list[dict[str, object]]) -> None:
    """Print the diagnostic for a probe that should have run but left no data.

    Args:
        eligible: Probe-eligible TOML entries the result failed to classify.
    """
    ids = ", ".join(str(entry.get("id")) for entry in eligible)
    print(
        "Suppression status unavailable: the osv_scanner result carries "
        f"neither '{PROBE_METADATA_KEY}.{SUPPRESSIONS_KEY}' nor the legacy "
        f"'{LEGACY_PROBE_METADATA_KEY}.{SUPPRESSIONS_KEY}', but "
        f".osv-scanner.toml declares {len(eligible)} probe-eligible "
        f"suppression(s): {ids}. lintro's probe scan was skipped, disabled "
        "(check_suppressions=false), failed, or timed out; refusing to report "
        "static TOML entries as suppression status. Next steps: check the "
        "lintro log for '[osv-scanner] Probe scan', confirm check_suppressions "
        "is not disabled, and confirm lintro-image is py-lintro >= 0.94.",
        file=sys.stderr,
    )


def _scan_failed(osv_result: dict[str, Any]) -> bool:
    """Return whether the main osv-scanner scan itself failed.

    Mirrors the scanner-error branch of :func:`_add_vulnerability_sections`:
    lintro returns ``success=False`` without probe metadata on a timeout,
    version-check failure, or network failure, so the missing key is a
    consequence of the scan failure and not a separate defect.

    Args:
        osv_result: The ``osv_scanner`` result object.

    Returns:
        ``True`` when the scan failed without reporting any issue.
    """
    failed = osv_result.get("success") is False
    return failed and _issue_count(osv_result)[0] == 0


def _add_suppression_sections(
    sections: list[str],
    osv_result: dict[str, Any],
    probe_suppressions: list[dict[str, Any]] | None,
) -> bool:
    """Append the suppressed-vulnerabilities section.

    Args:
        sections: Section list to append to.
        osv_result: The ``osv_scanner`` result object.
        probe_suppressions: Classified suppressions from the probe metadata,
            or ``None`` when the result carried none.

    Returns:
        ``False`` when the probe metadata is malformed, or missing although
        the TOML declares probe-eligible entries and the scan itself
        succeeded (diagnostic printed to stderr), else ``True``. Expiry the
        suppression check cannot decide never makes it ``False``.
    """
    sections.append("### 🔇 Suppressed Vulnerabilities:")
    read = _read_suppressions_from_toml()
    toml_suppressions = read or []
    eligible = [i.entry for i in toml_suppressions if _is_probe_eligible(i.entry)]
    unclassified = [i for i in toml_suppressions if not _is_probe_eligible(i.entry)]

    if probe_suppressions is None:
        if eligible and _scan_failed(osv_result):
            # The scanner-error section above carries the diagnostic; keep
            # it in the comment rather than failing the formatter too.
            sections.append(
                "_Suppression status unavailable: the scan failed, so "
                "lintro's probe did not run._",
            )
            return True
        if eligible:
            _report_probe_metadata_missing(eligible)
            return False
    else:
        error = _probe_entry_error(probe_suppressions)
        if error is not None:
            print(
                "Suppression status unavailable: malformed probe metadata "
                f"'{PROBE_METADATA_KEY}.{SUPPRESSIONS_KEY}' — {error}",
                file=sys.stderr,
            )
            return False
        # An empty probe list says "No suppressions configured." only when
        # the file was read: unread, the notice below says so instead (#1820).
        if probe_suppressions or (not unclassified and read is not None):
            _add_probe_suppression_table(sections, probe_suppressions)
        if probe_suppressions and unclassified:
            sections.append("")

    # lintro's probe never sees undated entries, so list them alongside
    # whatever the probe classified rather than dropping them.
    if unclassified:
        probe_ids = {str(entry["id"]) for entry in probe_suppressions or []}
        _add_toml_suppression_table(sections, unclassified, probe_ids)
    elif probe_suppressions is None and read is not None:
        sections.append("No suppressions configured.")
    if read is None:
        if probe_suppressions:
            sections.append("")
        sections.append(_FILE_UNDECIDED)
    return True


def format_comment(json_path: str) -> str | None:
    """Format osv-scanner JSON results as markdown.

    Args:
        json_path: Path to the lintro JSON output file.

    Returns:
        The markdown comment body, or ``None`` when the report is unusable
        or suppression status is unavailable (diagnostic on stderr).
    """
    results = _load_lintro_results(json_path)
    if results is None:
        return None
    osv_result = _osv_scanner_result(results)
    if osv_result is None:
        print("osv-scanner did not produce results.", file=sys.stderr)
        return None

    sections: list[str] = []
    sections.append("### 🔍 Checks Performed:")
    sections.append(
        "- **osv-scanner**: Scanned all lockfiles against the OSV database",
    )
    sections.append("")

    _add_vulnerability_sections(sections, osv_result)
    sections.append("")
    if not _add_suppression_sections(
        sections=sections,
        osv_result=osv_result,
        probe_suppressions=_probe_suppressions(osv_result),
    ):
        return None
    return "\n".join(sections)


def main() -> None:
    """Entry point."""
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <json_file>", file=sys.stderr)
        sys.exit(1)

    output = format_comment(sys.argv[1])
    if output is not None:
        print(output)
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
