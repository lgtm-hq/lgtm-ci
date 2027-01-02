# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Read and validate the egress presets in ``scripts/ci/egress/presets.yml`` (#2278).

Loads, validates, and resolves ``presets.yml`` into render-ordered presets,
results-storage hosts, hook-approved endpoints, and shared host groups.
Accepts an explicit path, ``EGRESS_PRESETS_FILE``, or the canonical file.
Needs PyYAML; stdlib readers use the generated ``presets.json`` instead.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PRESETS_FILE = Path(__file__).resolve().parents[1] / "egress" / "presets.yml"
ENV_FILE = "EGRESS_PRESETS_FILE"
TOP_KEYS = ("hook-approved", "results-storage", "groups", "presets")
STORAGE_KEYS = ("host", "shards", "presets")
PRESET_KEYS = ("extends", "extends-without", "hosts")
SHARD_PLACEHOLDER = "{n}"
# Exact ASCII host:port token (no wildcards, whitespace, or trailing newlines).
HOST_RE = re.compile(
    r"([a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?)*):([1-9][0-9]{0,4})"
)
SHARD_RE = re.compile(r"([0-9]+)-([0-9]+)")
NAME_RE = re.compile(r"[a-z][a-z0-9-]*")


class PresetError(ValueError):
    """Raised when the presets file is unreadable or breaks a rule."""


class _UniqueKeyLoader(yaml.SafeLoader):  # pylint: disable=too-many-ancestors
    """A safe loader that refuses a mapping key given twice."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        """Build a mapping, failing on a duplicate key instead of keeping the last."""
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                mark = key_node.start_mark
                raise PresetError(
                    f"line {mark.line + 1}: key '{key}' is given more than once",
                )
            seen.add(key)
        mapping: dict[Any, Any] = super().construct_mapping(node, deep=deep)
        return mapping


@dataclass(frozen=True)
class Presets:
    """Every preset of one file, resolved and validated.

    Attributes:
        own: Each preset's own hosts, keyed by name in render order.
        storage_hosts: GitHub's results storage hosts, in shard order.
        storage_presets: The presets whose allow-list includes the storage.
        hook_approved: The hosts a release hook job may add.
        groups: The shared host groups, keyed by name.
    """

    own: dict[str, tuple[str, ...]]
    storage_hosts: tuple[str, ...]
    storage_presets: tuple[str, ...]
    hook_approved: tuple[str, ...]
    groups: dict[str, tuple[str, ...]]

    def names(self) -> list[str]:
        """Return every preset name in render order."""
        return list(self.own)

    def own_hosts(self, name: str) -> list[str]:
        """Return the hosts one preset lists itself.

        Raises:
            PresetError: When no preset has that name.
        """
        if name not in self.own:
            raise PresetError(f"unknown egress preset: {name}")
        return list(self.own[name])

    def uses_results_storage(self, name: str) -> bool:
        """Return whether one preset's allow-list includes the results storage."""
        return name in self.storage_presets

    def hosts(self, name: str) -> list[str]:
        """Return one preset's effective allow-list.

        Raises:
            PresetError: When no preset has that name.
        """
        own = self.own_hosts(name)
        if self.uses_results_storage(name):
            own.extend(self.storage_hosts)
        return own

    def group(self, name: str) -> list[str]:
        """Return the hosts of one shared group.

        Raises:
            PresetError: When no group has that name.
        """
        if name not in self.groups:
            raise PresetError(f"unknown host group: {name}")
        return list(self.groups[name])

    def snapshot(self) -> dict[str, Any]:
        """Return the data ``presets.json`` carries, in a stable order."""
        return {
            "presets": {name: self.hosts(name) for name in self.own},
            "results-storage": list(self.storage_hosts),
            "results-storage-presets": list(self.storage_presets),
            "hook-approved": list(self.hook_approved),
            "groups": {name: list(items) for name, items in self.groups.items()},
        }


def _mapping(value: Any, where: str, keys: Iterable[str]) -> dict[str, Any]:
    """Return a mapping after refusing any key outside ``keys``."""
    if not isinstance(value, dict):
        raise PresetError(f"{where}: must be a mapping")
    allowed = tuple(keys)
    for key in value:
        if key not in allowed:
            raise PresetError(f"{where}: unknown key '{key}'")
    return value


def _host(value: Any, where: str) -> str:
    """Return one host after checking it is an exact ``host:port`` token."""
    if not isinstance(value, str):
        raise PresetError(f"{where}: '{value}' is not one host:port entry")
    match = HOST_RE.fullmatch(value)
    if match is None or not 1 <= int(match.group(2)) <= 65535:
        raise PresetError(f"{where}: '{value}' is not one host:port entry")
    return value


def _unique(items: list[str], where: str) -> tuple[str, ...]:
    """Return the hosts as a tuple after refusing an empty list or a repeat."""
    if not items:
        raise PresetError(f"{where}: lists no host")
    seen: set[str] = set()
    for item in items:
        if item in seen:
            raise PresetError(f"{where}: lists host '{item}' more than once")
        seen.add(item)
    return tuple(items)


def _host_list(value: Any, where: str) -> tuple[str, ...]:
    """Return a plain, non-empty, duplicate-free list of hosts."""
    if not isinstance(value, list):
        raise PresetError(f"{where}: must be a list of hosts")
    return _unique([_host(item, where) for item in value], where)


def _name(value: Any, where: str) -> str:
    """Return a preset or group name after checking its form."""
    if not isinstance(value, str) or not NAME_RE.fullmatch(value):
        raise PresetError(f"{where}: '{value}' is not a valid name")
    return value


def _groups(value: Any) -> dict[str, tuple[str, ...]]:
    """Return the shared host groups."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise PresetError("groups: must be a mapping")
    return {
        _name(name, "groups"): _host_list(items, f"group '{name}'")
        for name, items in value.items()
    }


def _storage_hosts(storage: dict[str, Any]) -> tuple[str, ...]:
    """Expand the storage host template over its inclusive shard ranges."""
    template = storage.get("host")
    if not isinstance(template, str) or SHARD_PLACEHOLDER not in template:
        raise PresetError("results-storage: host must contain '{n}'")
    shards = storage.get("shards")
    if not isinstance(shards, list) or not shards:
        raise PresetError("results-storage: shards must be a non-empty list")
    expanded = []
    for shard in shards:
        match = SHARD_RE.fullmatch(shard) if isinstance(shard, str) else None
        if match is None or int(match.group(1)) > int(match.group(2)):
            raise PresetError(f"results-storage: '{shard}' is not a range 'low-high'")
        for number in range(int(match.group(1)), int(match.group(2)) + 1):
            expanded.append(template.replace(SHARD_PLACEHOLDER, str(number)))
    return _unique(
        [_host(host, "results-storage") for host in expanded],
        "results-storage",
    )


class _Resolver:  # pylint: disable=too-few-public-methods
    """Resolve each preset's own hosts through ``extends`` and groups."""

    def __init__(
        self,
        raw: dict[str, dict[str, Any]],
        groups: dict[str, tuple[str, ...]],
    ) -> None:
        self._raw = raw
        self._groups = groups
        self._done: dict[str, tuple[str, ...]] = {}
        self._active: list[str] = []

    def own(self, name: str) -> tuple[str, ...]:
        """Return one preset's own hosts, resolving its base first."""
        if name in self._done:
            return self._done[name]
        if name in self._active:
            cycle = " -> ".join([*self._active[self._active.index(name) :], name])
            raise PresetError(f"preset '{name}': extends cycle {cycle}")
        self._active.append(name)
        spec = self._raw[name]
        where = f"preset '{name}'"
        items = self._inherited(name, spec) + self._listed(where, spec.get("hosts"))
        self._active.pop()
        self._done[name] = _unique(items, where)
        return self._done[name]

    def _inherited(self, name: str, spec: dict[str, Any]) -> list[str]:
        """Return the base preset's hosts, less the ``extends-without`` ones."""
        where = f"preset '{name}'"
        has_without = "extends-without" in spec
        without = spec.get("extends-without")
        if "extends" not in spec:
            if has_without:
                raise PresetError(f"{where}: extends-without needs extends")
            return []
        base = spec["extends"]
        if not isinstance(base, str) or base not in self._raw:
            raise PresetError(f"{where}: unknown extends '{base}'")
        inherited = list(self.own(base))
        if not has_without:
            return inherited
        if not isinstance(without, str) or not without:
            raise PresetError(f"{where}: extends-without must be non-empty text")
        return [host for host in inherited if without not in host]

    def _listed(self, where: str, value: Any) -> list[str]:
        """Return the preset's own entries with each group spliced in place."""
        if value is None:
            return []
        if not isinstance(value, list):
            raise PresetError(f"{where}: hosts must be a list")
        items: list[str] = []
        for entry in value:
            if isinstance(entry, dict):
                ref = _mapping(entry, f"{where} group entry", ("group",))
                label = ref.get("group")
                if not isinstance(label, str) or label not in self._groups:
                    raise PresetError(f"{where}: unknown group '{label}'")
                items.extend(self._groups[label])
            else:
                items.append(_host(entry, where))
        return items


def parse(document: Any) -> Presets:
    """Validate one parsed presets document and resolve every preset.

    Args:
        document: The YAML document, as ``yaml.safe_load`` returns it.

    Returns:
        The resolved presets.

    Raises:
        PresetError: When the document breaks any rule in the module docstring.
    """
    top = _mapping(document, "presets file", TOP_KEYS)
    raw = top.get("presets")
    if not isinstance(raw, dict) or not raw:
        raise PresetError("presets: must be a non-empty mapping")
    for name, spec in raw.items():
        _mapping(spec, f"preset '{_name(name, 'presets')}'", PRESET_KEYS)
    groups = _groups(top.get("groups"))
    resolver = _Resolver(raw, groups)
    own = {name: resolver.own(name) for name in raw}

    storage = _mapping(top.get("results-storage"), "results-storage", STORAGE_KEYS)
    users = storage.get("presets", [])
    if not isinstance(users, list):
        raise PresetError("results-storage: presets must be a list")
    for user in users:
        if user not in own:
            raise PresetError(f"results-storage: unknown preset '{user}'")
    if len(set(users)) != len(users):
        raise PresetError("results-storage: presets lists a name more than once")

    storage_hosts = _storage_hosts(storage)
    for user in users:
        _unique([*own[user], *storage_hosts], f"preset '{user}' with results-storage")
    return Presets(
        own=own,
        storage_hosts=storage_hosts,
        storage_presets=tuple(users),
        hook_approved=_host_list(top.get("hook-approved"), "hook-approved"),
        groups=groups,
    )


def resolve_path(path: Path | str | None = None) -> Path:
    """Return ``path``, else ``EGRESS_PRESETS_FILE``, else the canonical file."""
    if path is not None:
        return Path(path)
    override = os.environ.get(ENV_FILE, "")
    return Path(override) if override else PRESETS_FILE


def load(path: Path | str | None = None) -> Presets:
    """Read, validate and resolve a presets file.

    Args:
        path: The YAML file; defaults to ``resolve_path()``.

    Returns:
        The resolved presets.

    Raises:
        PresetError: When the file does not read, does not parse or breaks a rule.
    """
    source = resolve_path(path)
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise PresetError(f"{source}: cannot read: {error}") from error
    try:
        document = yaml.load(text, Loader=_UniqueKeyLoader)  # nosec B506
    except yaml.YAMLError as error:
        raise PresetError(f"{source}: not valid YAML: {error}") from error
    except PresetError as error:
        raise PresetError(f"{source}: {error}") from error
    try:
        return parse(document)
    except PresetError as error:
        raise PresetError(f"{source}: {error}") from error


def names(path: Path | str | None = None) -> list[str]:
    """Return every preset name in render order."""
    return load(path).names()


def own_hosts(name: str, path: Path | str | None = None) -> list[str]:
    """Return the hosts one preset lists itself, without the results storage."""
    return load(path).own_hosts(name)


def hosts(name: str, path: Path | str | None = None) -> list[str]:
    """Return one preset's effective allow-list."""
    return load(path).hosts(name)


def results_storage_hosts(path: Path | str | None = None) -> list[str]:
    """Return GitHub's results storage hosts in shard order."""
    return list(load(path).storage_hosts)


def results_storage_preset_names(path: Path | str | None = None) -> list[str]:
    """Return the presets whose allow-list includes the results storage."""
    return list(load(path).storage_presets)


def hook_approved_hosts(path: Path | str | None = None) -> list[str]:
    """Return the hosts a caller may add to the release hook job."""
    return list(load(path).hook_approved)


def group(name: str, path: Path | str | None = None) -> list[str]:
    """Return the hosts of one shared group."""
    return load(path).group(name)
