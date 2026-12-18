# SPDX-License-Identifier: MIT
"""Why a vulnerability suppression is stale: OSV records and locked versions.

Used by ``scripts/ci/security/describe_stale_suppressions.py`` to fill the
cleanup PR's table (#1940). Display only: nothing here decides what is
removed, and every failure gives "unknown" instead of an error. Standard
library only; the describer loads it under ``python3 -I`` through a
``sys.path`` fallback.

Categories (see :func:`categorise`):
    withdrawn     the OSV record has ``withdrawn`` set
    fixed         every locked version of an affected package is at or
                  above a fixed version of the range it falls in
    not-returned  osv-scanner no longer reports it: the package is in no
                  scanned lockfile, a locked version is below every affected
                  range or newer than the last affected one, OSV no longer
                  lists it, or the record could not be read

Versions are compared with their ecosystem's rules (``osv_versions.py``:
SemVer for npm, crates.io, Go and others, PEP 440 for PyPI). In any other
ecosystem, or for a version those rules cannot read, no claim about the
range is made. The range that covers a version is the one with the highest
start at or below it, and only that range's fix is named. Only SEMVER and
ECOSYSTEM ranges count: a GIT range's events are commit hashes, never shown
as versions.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, NamedTuple

try:
    import osv_versions
except ImportError:  # python3 -I leaves this lib/ directory off sys.path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import osv_versions

OSV_API = "https://api.osv.dev/v1/vulns/"
RECORD_LIMIT = 4_000_000
FETCH_BUDGET = 90
PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

Inventory = dict[tuple[str, str], set[str]]


class Span(NamedTuple):
    """One affected range: where it starts, its fix, its last affected one."""

    introduced: str
    fixed: str | None
    last_affected: str | None


class Package(NamedTuple):
    """An affected package from an OSV record, with its version ranges."""

    ecosystem: str
    name: str
    spans: tuple[Span, ...]


class Finding(NamedTuple):
    """The package, locked, category and evidence of one ID, as plain text."""

    package: str
    locked: str
    category: str
    evidence: str


def norm(ecosystem: str, name: str) -> tuple[str, str]:
    """Return a lookup key that matches how each ecosystem compares names."""
    eco = ecosystem.split(":", 1)[0].casefold()
    key = name.casefold()
    if eco == "pypi":
        key = re.sub(r"[-_.]+", "-", key)
    elif eco == "crates.io":
        key = key.replace("_", "-")
    return eco, key


def read_inventory(path: str | None) -> Inventory | None:
    """Return locked versions by package from ``--all-packages`` output.

    Returns:
        The versions per normalised (ecosystem, name), or None when the file
        is missing, lists no package, or is not the shape osv-scanner prints.
    """
    if not path:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        locked: Inventory = {}
        for result in data["results"]:
            for item in result["packages"]:
                pkg = item["package"]
                key = norm(str(pkg["ecosystem"]), str(pkg["name"]))
                locked.setdefault(key, set()).add(str(pkg.get("version", "")))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return locked or None  # a scan that listed nothing tells nothing


def fetch(vuln_id: str) -> object:
    """Read one OSV record from the API; any failure gives None."""
    url = OSV_API + urllib.parse.quote(vuln_id, safe="")
    if not url.startswith("https://"):  # the base is fixed; keep it provable
        return None
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "lgtm-ci-vuln-suppression-check"},
    )
    try:
        # nosemgrep: dynamic-urllib-use-detected - fixed https base, quoted ID
        with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310
            body: bytes = response.read(RECORD_LIMIT + 1)[:RECORD_LIMIT]
        return json.loads(body)
    except (OSError, ValueError, RecursionError):
        return None


def load_records(ids: list[str]) -> dict[str, dict[str, Any]]:
    """Return the OSV record of each plain ID that could be read.

    ``OSV_RECORDS_FILE``, when set, is a JSON object of ID to record and
    nothing is fetched (tests). Fetches stop after ``FETCH_BUDGET`` seconds
    in all; the IDs left show "unknown".
    """
    offline = os.environ.get("OSV_RECORDS_FILE")
    if offline is not None:
        try:
            given = json.loads(Path(offline).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            given = {}
        source = given if isinstance(given, dict) else {}
        records = {i: source.get(i) for i in ids}
    else:
        deadline = time.monotonic() + FETCH_BUDGET
        records = {
            i: fetch(i) if time.monotonic() < deadline else None
            for i in ids
            if PLAIN_ID.fullmatch(i)
        }
    return {i: r for i, r in records.items() if isinstance(r, dict)}


def _spans(item: dict[str, Any]) -> tuple[Span, ...]:
    """Return the SEMVER and ECOSYSTEM ranges of one ``affected`` item."""
    spans: list[Span] = []
    ranges = item.get("ranges")
    for span in ranges if isinstance(ranges, list) else []:
        if not isinstance(span, dict) or span.get("type") == "GIT":
            continue
        events = span.get("events")
        start, fixed, last = "0", None, None
        for event in events if isinstance(events, list) else []:
            if not isinstance(event, dict):
                continue
            if isinstance(event.get("introduced"), str):
                if fixed is not None or last is not None:
                    spans.append(Span(start, fixed, last))
                    fixed, last = None, None
                start = event["introduced"]
            if isinstance(event.get("fixed"), str):
                fixed = event["fixed"]
            if isinstance(event.get("last_affected"), str):
                last = event["last_affected"]
        spans.append(Span(start, fixed, last))
    return tuple(spans)


def affected(record: dict[str, Any]) -> list[Package]:
    """Return the record's affected packages with their version ranges."""
    packages: list[Package] = []
    items = record.get("affected")
    for item in items if isinstance(items, list) else []:
        pkg = item.get("package") if isinstance(item, dict) else None
        if isinstance(pkg, dict):
            eco, name = str(pkg.get("ecosystem", "")), str(pkg.get("name", ""))
            packages.append(Package(eco, name, _spans(item)))
    return packages


def _covering(
    ecosystem: str,
    version: str,
    spans: tuple[Span, ...],
) -> tuple[Span | None, bool]:
    """Return the range that covers ``version``, and whether it was decidable.

    The covering range is the one with the highest ``introduced`` at or below
    ``version``; None when every range starts above it.
    """
    best: Span | None = None
    for span in spans:
        inside = osv_versions.at_least(ecosystem, version, span.introduced)
        if inside is None:
            return None, False
        if not inside:
            continue
        if best is None or osv_versions.at_least(
            ecosystem, span.introduced, best.introduced
        ):
            best = span
    return best, True


def explain(
    ecosystem: str,
    name: str,
    version: str,
    spans: tuple[Span, ...],
) -> tuple[bool, str]:
    """Return whether ``version`` is fixed, and why it is no longer affected."""
    shown = f"{name} {version}"
    generic = f"OSV no longer lists {shown} as affected"
    span, decidable = _covering(ecosystem, version, spans)
    if not decidable or not spans:
        return False, generic
    if span is None:
        starts = sorted(
            (s.introduced for s in spans),
            key=lambda v: osv_versions.version_key(ecosystem, v)
            or osv_versions.version_key(ecosystem, "0.0.0"),
        )
        return False, f"the affected range (from {starts[0]}) no longer covers {shown}"
    if span.fixed is not None and osv_versions.at_least(ecosystem, version, span.fixed):
        return True, f"{shown} is at or above the fix {span.fixed}"
    last = span.last_affected
    if (
        last is not None
        and version != last
        and osv_versions.at_least(ecosystem, version, last)
    ):
        return False, f"{shown} is newer than the last affected {last}"
    return False, generic


def versions_text(versions: set[str]) -> str:
    """Return sorted versions joined for a cell."""
    return ", ".join(sorted(v for v in versions if v)) or "unknown"


def _locked_for(
    packages: list[Package],
    inventory: Inventory | None,
) -> list[tuple[Package, set[str]]]:
    """Return each affected package locked here, with all its ranges merged."""
    found = []
    seen: set[tuple[str, str]] = set()
    for pkg in packages:
        key = norm(pkg.ecosystem, pkg.name)
        versions = (inventory or {}).get(key)
        if versions and key not in seen:
            seen.add(key)
            spans = tuple(
                s for p in packages if norm(p.ecosystem, p.name) == key for s in p.spans
            )
            found.append((pkg._replace(spans=spans), versions))
    return found


def categorise(record: dict[str, Any] | None, inventory: Inventory | None) -> Finding:
    """Return why an ID osv-scanner no longer reports is stale."""
    if record is None:
        why = "osv-scanner no longer reports it here; the OSV record could not be read"
        return Finding("unknown", "unknown", "not-returned", why)
    packages = affected(record)
    names = ", ".join(f"{p.name} ({p.ecosystem})" for p in packages[:3]) or "unknown"
    locked = _locked_for(packages, inventory)
    locked_text = "; ".join(f"{p.name} {versions_text(v)}" for p, v in locked)
    if inventory is None:
        locked_text = "unknown"
    withdrawn = record.get("withdrawn")
    if isinstance(withdrawn, str) and withdrawn:
        why = f"OSV marks it withdrawn on {withdrawn[:10]}"
        return Finding(names, locked_text or "not locked", "withdrawn", why)
    if locked:
        results = [
            explain(pkg.ecosystem, pkg.name, v, pkg.spans)
            for pkg, versions in locked[:3]
            for v in sorted(x for x in versions if x)
        ]
        fixed = bool(results) and all(done for done, _ in results)
        why = "; ".join(text for _, text in results)
        category = "fixed" if fixed else "not-returned"
        return Finding(names, locked_text, category, why or "unknown")
    if inventory is None or not packages:
        why = "osv-scanner no longer reports it here"
        return Finding(names, locked_text or "unknown", "not-returned", why)
    gone = ", ".join(p.name for p in packages[:3])
    why = f"{gone} is in no scanned lockfile"
    return Finding(names, "not locked", "not-returned", why)
