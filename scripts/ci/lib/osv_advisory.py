# SPDX-License-Identifier: MIT
"""Why a vulnerability suppression is stale: OSV records and locked versions.

Used by ``scripts/ci/security/describe_stale_suppressions.py`` to fill the
cleanup PR's table (#1940). Display only: nothing here decides what is
removed, and every failure gives "unknown" instead of an error. Standard
library only; the describer loads it under ``python3 -I`` through a
``sys.path`` fallback.

Categories (see :func:`categorise`):
    withdrawn     the OSV record has ``withdrawn`` set
    fixed         an affected package is locked here and OSV lists a fixed
                  version, so osv-scanner no longer matches the locked one
    not-returned  osv-scanner no longer reports it: the package is in no
                  scanned lockfile, OSV no longer lists the locked version,
                  or the record could not be read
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

OSV_API = "https://api.osv.dev/v1/vulns/"
RECORD_LIMIT = 4_000_000
FETCH_BUDGET = 90
PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

Inventory = dict[tuple[str, str], set[str]]


class Package(NamedTuple):
    """An affected package from an OSV record."""

    ecosystem: str
    name: str
    fixed: tuple[str, ...]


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


def _fixed_versions(item: dict[str, Any]) -> tuple[str, ...]:
    """Return the ``fixed`` events of one ``affected`` item."""
    fixed: list[str] = []
    ranges = item.get("ranges")
    for span in ranges if isinstance(ranges, list) else []:
        events = span.get("events") if isinstance(span, dict) else None
        for event in events if isinstance(events, list) else []:
            if isinstance(event, dict) and isinstance(event.get("fixed"), str):
                fixed.append(event["fixed"])
    return tuple(fixed)


def affected(record: dict[str, Any]) -> list[Package]:
    """Return the record's affected packages with their fixed versions."""
    packages: list[Package] = []
    items = record.get("affected")
    for item in items if isinstance(items, list) else []:
        pkg = item.get("package") if isinstance(item, dict) else None
        if isinstance(pkg, dict):
            eco, name = str(pkg.get("ecosystem", "")), str(pkg.get("name", ""))
            packages.append(Package(eco, name, _fixed_versions(item)))
    return packages


def versions_text(versions: set[str]) -> str:
    """Return sorted versions joined for a cell."""
    return ", ".join(sorted(v for v in versions if v)) or "unknown"


def _locked_for(
    packages: list[Package],
    inventory: Inventory | None,
) -> list[tuple[Package, set[str]]]:
    """Return each affected package locked here, with its versions."""
    found = []
    seen: set[tuple[str, str]] = set()
    for pkg in packages:
        key = norm(pkg.ecosystem, pkg.name)
        versions = (inventory or {}).get(key)
        if versions and key not in seen:
            seen.add(key)
            fixed = {
                f for p in packages if norm(p.ecosystem, p.name) == key for f in p.fixed
            }
            found.append((pkg._replace(fixed=tuple(sorted(fixed))), versions))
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
        pkg, versions = next(((p, v) for p, v in locked if p.fixed), locked[0])
        if pkg.fixed:
            why = f"{pkg.name} is locked at {versions_text(versions)}; "
            why += f"OSV lists a fix in {', '.join(pkg.fixed)}"
            return Finding(names, locked_text, "fixed", why)
        why = f"OSV no longer lists {pkg.name} {versions_text(versions)} as affected"
        return Finding(names, locked_text, "not-returned", why)
    if inventory is None or not packages:
        why = "osv-scanner no longer reports it here"
        return Finding(names, locked_text or "unknown", "not-returned", why)
    gone = ", ".join(p.name for p in packages[:3])
    why = f"{gone} is in no scanned lockfile"
    return Finding(names, "not locked", "not-returned", why)
