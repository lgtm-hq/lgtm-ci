# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Read host lists from ``scripts/ci/egress/presets.json``.

Shared by the scheduled checks that compare a preset host list with what
GitHub publishes (``check-results-hosts-drift.py`` #1498,
``check-attestation-store-host.py`` #1644) and by the DNS check of every
allow-listed host (``check-egress-dns.py`` #1548). The lists come from the
snapshot ``scripts/ci/egress/presets.py --write-json`` renders from
``presets.yml`` (#2278), never from a second copy here. Standard library only,
so the checks keep running as ``python3 -I``.

The snapshot holds each preset's effective hosts under ``presets``, GitHub's
results storage hosts under ``results-storage``, and the shared host groups
under ``groups``. Every list read here must be a non-empty list of strings;
anything else is an error, never an empty list.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

PRESETS = Path(__file__).resolve().parents[3] / "scripts/ci/egress/presets.json"
SOURCE = "scripts/ci/egress/presets.yml"
REFRESH = "uv run python scripts/ci/egress/presets.py --write-json"
ATTESTATION_STORE_GROUP = "attestation-store"

# The shell functions the checks named before #2278, for callers that still
# ask by function name; each maps to one list of the snapshot.
FUNCTION_LISTS = {
    "egress_github_results_storage_endpoints": ("results-storage",),
    "egress_github_attestation_store_endpoints": ("groups", ATTESTATION_STORE_GROUP),
}


class PresetReadError(Exception):
    """Raised when the snapshot cannot be read or a list is not there."""


def read_snapshot(presets: Path = PRESETS) -> dict[str, Any]:
    """Return the parsed snapshot.

    Args:
        presets: Path to ``scripts/ci/egress/presets.json``.

    Returns:
        The snapshot's top-level object.

    Raises:
        PresetReadError: When the file cannot be read, is not JSON, or is not
            an object.
    """
    try:
        document = json.loads(presets.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise PresetReadError(f"could not read {presets}: {error}") from error
    except ValueError as error:
        raise PresetReadError(f"{presets} is not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise PresetReadError(f"{presets} is not a JSON object")
    return document


def _host_list(
    snapshot: dict[str, Any],
    keys: tuple[str, ...],
    where: str,
) -> list[str]:
    """Return one nested list of the snapshot after checking its shape.

    Args:
        snapshot: The parsed snapshot.
        keys: The path to the list, e.g. ``("groups", "attestation-store")``.
        where: The list's name for errors, e.g. ``results-storage``.

    Returns:
        The list's entries, in file order.

    Raises:
        PresetReadError: When the path is missing or is not a non-empty list
            of non-empty strings.
    """
    value: Any = snapshot
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise PresetReadError(f"{PRESETS.name} has no {where}")
        value = value[key]
    if not isinstance(value, list) or not value:
        raise PresetReadError(f"{where} in {PRESETS.name} is not a non-empty list")
    for entry in value:
        if not isinstance(entry, str) or not entry:
            raise PresetReadError(f"{where} in {PRESETS.name} lists {entry!r}")
    return list(value)


def preset_names(presets: Path = PRESETS) -> list[str]:
    """Return every preset name in render order.

    Raises:
        PresetReadError: When the snapshot has no non-empty ``presets`` object.
    """
    names = read_snapshot(presets).get("presets")
    if not isinstance(names, dict) or not names:
        raise PresetReadError(f"{PRESETS.name} has no presets")
    for name in names:
        if not isinstance(name, str) or not name:
            raise PresetReadError(f"{PRESETS.name} names a preset {name!r}")
    return list(names)


def preset_hosts(name: str, presets: Path = PRESETS) -> list[str]:
    """Return one preset's effective allow-list, results storage included.

    Raises:
        PresetReadError: When no preset has that name or its list is malformed.
    """
    return _host_list(read_snapshot(presets), ("presets", name), f"preset {name}")


def results_storage_hosts(presets: Path = PRESETS) -> list[str]:
    """Return GitHub's results storage hosts, in shard order.

    Raises:
        PresetReadError: When the snapshot has no such non-empty list.
    """
    return _host_list(read_snapshot(presets), ("results-storage",), "results-storage")


def group_hosts(name: str, presets: Path = PRESETS) -> list[str]:
    """Return the hosts of one shared group, e.g. ``attestation-store``.

    Raises:
        PresetReadError: When no group has that name or its list is malformed.
    """
    return _host_list(read_snapshot(presets), ("groups", name), f"group {name}")


def preset_function_lines(
    function: str,
    presets: Path = PRESETS,
    caller: str = "egress-preset-reader",
) -> list[str]:
    """Return the list a ``presets.sh`` function printed before #2278.

    Kept so a caller that still asks by shell function name reads the same
    hosts from the snapshot.

    Args:
        function: The shell function's name, e.g.
            ``egress_github_results_storage_endpoints``.
        presets: Path to ``scripts/ci/egress/presets.json``.
        caller: The calling check, named in the error for an unknown function.

    Returns:
        The hosts the function printed, one per entry.

    Raises:
        PresetReadError: When the function is unknown or its list cannot be read.
    """
    keys = FUNCTION_LISTS.get(function)
    if keys is None:
        raise PresetReadError(f"{caller}: no snapshot list for {function}")
    return _host_list(read_snapshot(presets), keys, keys[-1])
