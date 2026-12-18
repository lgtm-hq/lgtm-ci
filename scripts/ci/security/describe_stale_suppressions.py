#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Describe the suppressions a cleanup PR removes, for its title and body.

check-vuln-suppressions.sh calls this after the classification. It never
decides what is removed: it reads the exact remove list and writes text.

For each removed (stale) ID, and each expired ID left in place, one table
row gives the advisory with a link, the affected package and ecosystem, the
versions this repository locks, a reason category with its evidence, and
the entry's original ``reason`` (#1940). The categories ``withdrawn``,
``fixed`` and ``not-returned`` come from ``scripts/ci/lib/osv_advisory.py``;
``expired`` marks an entry whose timebox (``effectiveUntil``, else
``ignoreUntil``) has passed, which is left in place.

Usage:
    describe_stale_suppressions.py <out-dir>

Writes ``<out-dir>/title.txt`` (one line) and ``<out-dir>/table.md``.

Environment:
    CONFIG_PATH          Suppression TOML (default: .osv-scanner.toml)
    REMOVE_IDS_FILE      JSON array of the IDs being removed (required)
    CLASSIFICATION_FILE  The classification JSON; its ``expired`` IDs and
                         ``expired_until`` dates are listed (optional; an
                         unreadable file lists none)
    INVENTORY_FILE       ``osv-scanner scan --all-packages --format json``
                         output, for the locked versions (optional; missing
                         or unreadable means "unknown")
    OSV_RECORDS_FILE     JSON object of ID to OSV record. When set, nothing
                         is fetched (tests); otherwise each record is read
                         from https://api.osv.dev/v1/vulns/<id>

Every value from the repository or OSV is shown as escaped Markdown text:
no table, code span or HTML breaks, no mention, and nothing a runner reads
as a command. Lists stop after ``LIST_LIMIT`` rows.

Exit codes:
    0 - Files written (lookups that fail only make a cell "unknown")
    1 - Usage error or an unreadable remove list, with one ERROR line
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
from pathlib import Path
from typing import Any, NamedTuple, NoReturn

# python3 -I leaves scripts/ci/lib off sys.path.
_LIB = str(Path(__file__).resolve().parent.parent / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

import osv_advisory as advisory  # noqa: E402  # pylint: disable=wrong-import-position
import suppression_rules as rules  # noqa: E402  # pylint: disable=wrong-import-position

LIST_LIMIT = 50
TITLE_IDS = 3
CELL_LIMIT = 300
ID_LIMIT = 200
# One pass (str.translate), so an entity is never escaped again.
_ESCAPES = str.maketrans({char: f"&#{ord(char)};" for char in "&\\|`<>@[]:#*_"})
_HEADER = "| Advisory | Package | Locked here | Category | Evidence | Original reason |"

# Importable from here for tests and callers.
categorise = advisory.categorise
read_inventory = advisory.read_inventory


class Row(NamedTuple):
    """One table row, every cell already escaped Markdown."""

    advisory: str
    package: str
    locked: str
    category: str
    evidence: str
    reason: str


class Lookups(NamedTuple):
    """What the rows are built from, besides the IDs."""

    records: dict[str, dict[str, Any]]
    inventory: advisory.Inventory | None
    reasons: dict[str, rules.SuppressionEntry]
    until: dict[str, str]


def _fail(message: str) -> NoReturn:
    """Print one ERROR line and exit 1."""
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def cell(text: str, limit: int = CELL_LIMIT) -> str:
    """Return ``text`` as one line of inert Markdown, cut to ``limit`` chars."""
    flat = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if len(flat) > limit:
        flat = flat[: limit - 3] + "..."
    return flat.translate(_ESCAPES)


def id_text(vuln_id: str) -> str:
    """Return ``vuln_id`` printable (``rules.shown``) and at most 200 long."""
    safe: str = rules.shown(vuln_id)
    if len(safe) <= ID_LIMIT:
        return safe
    return f"{safe[:ID_LIMIT]}... ({len(safe) - ID_LIMIT} more characters)"


def advisory_link(vuln_id: str) -> str:
    """Return the ID as a code span, linked to GitHub or OSV when plain."""
    shown = f"`{id_text(vuln_id)}`"
    if not advisory.PLAIN_ID.fullmatch(vuln_id) or len(vuln_id) > ID_LIMIT:
        return shown
    quoted = urllib.parse.quote(vuln_id, safe="")
    if vuln_id.startswith("GHSA-"):
        return f"[{shown}](https://github.com/advisories/{quoted})"
    return f"[{shown}](https://osv.dev/vulnerability/{quoted})"


def _reasons() -> dict[str, rules.SuppressionEntry]:
    """Return the first understood entry for each ID in the suppression file."""
    path = Path(os.environ.get("CONFIG_PATH", ".osv-scanner.toml"))
    try:
        entries = rules.read_suppressions(path).entries
    except rules.SuppressionFileError:
        return {}
    by_id: dict[str, rules.SuppressionEntry] = {}
    for entry in entries:
        by_id.setdefault(entry.id, entry)
    return by_id


def _id_list(path: str) -> list[str]:
    """Read the remove list: a JSON array of strings, or fail."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        _fail(f"cannot read {rules.shown(path)}: {type(exc).__name__}")
    if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
        _fail(f"{rules.shown(path)} does not hold an array of IDs")
    return list(dict.fromkeys(value))


def _classification(path: str | None) -> dict[str, Any]:
    """Return the classification JSON object, or nothing when unreadable."""
    try:
        data = json.loads(Path(path or "").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _expired(data: dict[str, Any]) -> list[str]:
    """Return the classification's expired IDs, or none when malformed."""
    value = data.get("expired")
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(i for i in value if isinstance(i, str)))


def _expired_until(data: dict[str, Any]) -> dict[str, str]:
    """Return the classification's ``expired_until`` map, or nothing."""
    until = data.get("expired_until")
    if not isinstance(until, dict):
        return {}
    return {k: v for k, v in until.items() if isinstance(v, str)}


def _row(vuln_id: str, found: advisory.Finding, lookups: Lookups) -> Row:
    """Return one escaped row."""
    entry = lookups.reasons.get(vuln_id)
    reason = cell(entry.reason) if entry and entry.reason else "(none given)"
    return Row(
        advisory_link(vuln_id),
        cell(found.package),
        cell(found.locked),
        found.category,
        cell(found.evidence),
        reason,
    )


def build_rows(
    stale: list[str],
    expired: list[str],
    lookups: Lookups,
) -> tuple[list[Row], list[Row]]:
    """Return the rows for removed and for expired suppressions."""
    removed = []
    for vuln_id in stale[:LIST_LIMIT]:
        found = categorise(lookups.records.get(vuln_id), lookups.inventory)
        removed.append(_row(vuln_id, found, lookups))
    kept = []
    for vuln_id in expired[: max(0, LIST_LIMIT - len(removed))]:
        found = categorise(lookups.records.get(vuln_id), lookups.inventory)
        ended = lookups.until.get(vuln_id, "unknown")
        why = f"timebox ended {ended}; left in place, renew or remediate"
        found = found._replace(category="expired", evidence=why)
        kept.append(_row(vuln_id, found, lookups))
    return removed, kept


def title(stale: list[str]) -> str:
    """Return the PR title: count and the first few IDs."""
    count = len(stale)
    noun = "suppression" if count == 1 else "suppressions"
    shown = ", ".join(id_text(i)[:60] for i in stale[:TITLE_IDS])
    if count > TITLE_IDS:
        shown += f" and {count - TITLE_IDS} more"
    text = f"chore(security): remove {count} stale vulnerability {noun} ({shown})"
    return text if len(text) <= 200 else text[:197] + "..."


def table(rows: list[Row]) -> str:
    """Return ``rows`` as a Markdown table."""
    lines = [_HEADER, "| --- | --- | --- | --- | --- | --- |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def render(
    removed: list[Row],
    kept: list[Row],
    total: int,
    expired_total: int = 0,
) -> str:
    """Return the Markdown section for the PR body and the job summary."""
    parts = ["### Removed suppressions\n\n", table(removed)]
    if total > len(removed):
        more = total - len(removed)
        parts.append(f"\n... and {more} more; the job log lists every one.\n")
    expired_total = max(expired_total, len(kept))
    if expired_total:
        parts += [
            "\n### Expired suppressions left in place\n\n",
            "Expiry means the timebox lapsed, not that the vulnerability is gone. ",
            "These entries fail the check until each is renewed or remediated.\n\n",
        ]
        if kept:
            parts.append(table(kept))
        if expired_total > len(kept):
            more = expired_total - len(kept)
            parts.append(
                f"\n{more} more expired suppression(s) are listed in the job summary.\n"
            )
    return "".join(parts)


def main() -> None:
    """Entry point."""
    remove_ids = os.environ.get("REMOVE_IDS_FILE")
    if len(sys.argv) != 2 or not remove_ids:
        _fail("usage: REMOVE_IDS_FILE=<ids.json> describe_stale_suppressions.py <dir>")
    out_dir = Path(sys.argv[1])
    stale = _id_list(remove_ids)
    classification = _classification(os.environ.get("CLASSIFICATION_FILE"))
    expired = _expired(classification)
    shown_ids = stale[:LIST_LIMIT] + expired[: max(0, LIST_LIMIT - len(stale))]
    lookups = Lookups(
        advisory.load_records(shown_ids),
        read_inventory(os.environ.get("INVENTORY_FILE")),
        _reasons(),
        _expired_until(classification),
    )
    removed, kept = build_rows(stale, expired, lookups)
    (out_dir / "title.txt").write_text(title(stale) + "\n", encoding="utf-8")
    table_md = render(removed, kept, len(stale), len(expired))
    (out_dir / "table.md").write_text(table_md, encoding="utf-8")


if __name__ == "__main__":
    main()
