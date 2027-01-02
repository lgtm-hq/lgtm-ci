#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Render the egress presets in ``presets.yml`` (#2278).

Usage:
    presets.py names                        # every preset name, in render order
    presets.py hosts NAME                   # one preset's effective hosts
    presets.py [--presets a,b] [--without-results-storage] [--with-hook-approved]
    presets.py --json [--presets a,b]       # effective map, compact JSON
    presets.py --write-json                 # refresh presets.json
    presets.py --check-json                 # exit 1 when presets.json is stale

The default mode prints the env block a workflow embeds between its
``lgtm-ci-egress-presets`` markers; ``sync_workflow_presets.py`` splices it
into each workflow:

    LGTM_CI_EGRESS_PRESETS: >-                  {"<preset>":"<own hosts>",...}
    LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS: >-  ["<preset>",...]
    LGTM_CI_EGRESS_RESULTS_STORAGE: >-          <storage host> ...
    LGTM_CI_EGRESS_HOOK_APPROVED: >-            <host> ...  (--with-hook-approved)

The two storage keys appear only when a selected preset uses the storage and
``--without-results-storage`` is not given. Each value is a YAML ``>-`` folded
scalar, indented two spaces and wrapped between hosts so no line (indent
aside) passes ``EGRESS_RENDER_WRAP_WIDTH`` (default 100). ``--json`` prints
each selected preset's effective list and ignores the storage and hook flags.

``presets.json`` sits beside the YAML file and holds each preset's effective
hosts, the storage hosts and presets, the hook hosts and the groups, for
readers that have only the standard library. Its layout belongs to the
formatter: ``--write-json`` rewrites it only when its data changed, and
``--check-json`` compares data, not bytes.

``EGRESS_PRESETS_FILE`` points at another YAML file (a test seam). Exit status:
0 on success, 1 on an invalid file, unknown preset or stale snapshot, 2 on a
usage error.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = str(Path(__file__).resolve().parents[1] / "lib")
if LIB not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, LIB)

egress_presets: Any = import_module("egress_presets")

PROG = "presets.py"
MAP_KEY = "LGTM_CI_EGRESS_PRESETS"
STORAGE_PRESETS_KEY = "LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS"
STORAGE_KEY = "LGTM_CI_EGRESS_RESULTS_STORAGE"
HOOK_APPROVED_KEY = "LGTM_CI_EGRESS_HOOK_APPROVED"
WIDTH_ENV = "EGRESS_RENDER_WRAP_WIDTH"
DEFAULT_WIDTH = 100
USAGE = (
    f"usage: {PROG} [names | hosts NAME | --write-json | --check-json |"
    " [--json] [--presets NAME[,NAME...]] [--without-results-storage]"
    " [--with-hook-approved]]"
)


class UsageError(Exception):
    """Raised on arguments the CLI does not accept."""


@dataclass
class Options:
    """The parsed render flags.

    Attributes:
        json: Print the effective map as compact JSON.
        selected: The ``--presets`` value, or ``None`` for every preset.
        with_storage: Render the two results storage keys when used.
        with_hook_approved: Render the hook-approved key last.
    """

    json: bool = False
    selected: str | None = None
    with_storage: bool = True
    with_hook_approved: bool = False


def parse_render(args: Sequence[str]) -> Options:
    """Parse the render flags.

    Raises:
        UsageError: On an unknown flag or a missing or empty ``--presets`` value.
    """
    options = Options()
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--json":
            options.json = True
        elif arg == "--presets":
            if index + 1 >= len(args) or not args[index + 1]:
                raise UsageError(arg)
            options.selected = args[index + 1]
            index += 1
        elif arg == "--without-results-storage":
            options.with_storage = False
        elif arg == "--with-hook-approved":
            options.with_hook_approved = True
        else:
            raise UsageError(arg)
        index += 1
    return options


def split_names(selected: str) -> list[str]:
    """Split a ``--presets`` value as bash ``IFS=, read -a`` does.

    A comma ends a field, so one trailing comma adds no empty name while any
    other empty field (``,a`` or ``a,,``) stays and is refused as unknown.
    """
    fields = selected.split(",")
    if len(fields) > 1 and fields[-1] == "":
        fields.pop()
    return fields


def select(names: list[str], selected: str | None) -> list[str]:
    """Return the selected names in render order.

    Raises:
        egress_presets.PresetError: When a requested name is not a preset.
    """
    if selected is None:
        return names
    known = set(names)
    requested = split_names(selected)
    for name in requested:
        if name not in known:
            raise egress_presets.PresetError(f"unknown preset '{name}'")
    wanted = set(requested)
    return [name for name in names if name in wanted]


def wrap_width() -> int:
    """Return the wrap width from ``EGRESS_RENDER_WRAP_WIDTH``.

    Raises:
        egress_presets.PresetError: When the value is not a positive integer.
    """
    raw = os.environ.get(WIDTH_ENV, "")
    if not raw:
        return DEFAULT_WIDTH
    if not raw.isdigit() or int(raw) < 1:
        raise egress_presets.PresetError(
            f"{WIDTH_ENV}='{raw}' is not a positive integer"
        )
    return int(raw)


def entry(prefix: str, hosts: Sequence[str], suffix: str, width: int) -> list[str]:
    """Return one folded entry, two spaces deep, wrapped only between hosts."""
    lines = []
    line = prefix
    for host in hosts:
        if line != prefix and len(line) + 1 + len(host) > width:
            lines.append(f"  {line}")
            line = host
        elif line == prefix:
            line += host
        else:
            line += f" {host}"
    lines.append(f"  {line}{suffix}")
    return lines


def render_json(presets: Any, names: list[str]) -> str:
    """Return each preset's effective list as one compact JSON line."""
    body = ",".join(f'"{name}":"{" ".join(presets.hosts(name))}"' for name in names)
    return "{" + body + "}\n"


def render_block(presets: Any, names: list[str], options: Options) -> str:
    """Return the env block for the selected presets."""
    width = wrap_width()
    lines = [f"{MAP_KEY}: >-"]
    last = len(names) - 1
    for index, name in enumerate(names):
        prefix = ("{" if index == 0 else "") + f'"{name}":"'
        suffix = '"}' if index == last else '",'
        lines += entry(prefix, presets.own_hosts(name), suffix, width)
    users = [
        name
        for name in names
        if options.with_storage and presets.uses_results_storage(name)
    ]
    if users:
        listed = ",".join(f'"{name}"' for name in users)
        lines += [f"{STORAGE_PRESETS_KEY}: >-", f"  [{listed}]"]
        lines += [f"{STORAGE_KEY}: >-", *entry("", presets.storage_hosts, "", width)]
    if options.with_hook_approved:
        lines += [
            f"{HOOK_APPROVED_KEY}: >-",
            *entry("", presets.hook_approved, "", width),
        ]
    return "\n".join(lines) + "\n"


def snapshot_path(source: Path) -> Path:
    """Return the ``presets.json`` beside a presets YAML file."""
    return source.with_suffix(".json")


def read_snapshot(path: Path) -> Any:
    """Return the parsed snapshot, or ``None`` when it is missing or unreadable."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def snapshot_is_current(presets: Any, target: Path) -> bool:
    """Return whether ``target`` holds the presets' data in their order."""
    wanted = presets.snapshot()
    existing = read_snapshot(target)
    return (
        isinstance(existing, dict)
        and existing == wanted
        and list(existing) == list(wanted)
        and isinstance(existing.get("presets"), dict)
        and list(existing["presets"]) == list(wanted["presets"])
    )


def atomic_write(path: Path, data: bytes) -> None:
    """Atomically replace ``path`` without following a destination symlink."""
    mode = (
        stat.S_IMODE(path.lstat().st_mode)
        if path.exists() and not path.is_symlink()
        else 0o644
    )
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def write_snapshot(presets: Any, target: Path) -> None:
    """Write the presets' snapshot to ``target`` and say so on stdout."""
    text = json.dumps(presets.snapshot(), indent=2) + "\n"
    atomic_write(target, text.encode("utf-8"))
    print(f"updated {target.name}")


def sync_json(presets: Any, source: Path, check: bool) -> int:
    """Write or check ``presets.json``; return the exit status."""
    target = snapshot_path(source)
    if snapshot_is_current(presets, target):
        return 0
    if check:
        print(f"{PROG}: {target.name} differs from {source.name}", file=sys.stderr)
        print(
            f"run: uv run python scripts/ci/egress/{PROG} --write-json", file=sys.stderr
        )
        return 1
    write_snapshot(presets, target)
    return 0


def run(args: Sequence[str]) -> int:
    """Dispatch one command line; return the exit status.

    Raises:
        UsageError: On arguments the CLI does not accept.
        egress_presets.PresetError: On an invalid file or an unknown preset.
    """
    source = egress_presets.resolve_path()
    presets = egress_presets.load(source)
    command = args[0] if args else ""
    if command == "names":
        if len(args) != 1:
            raise UsageError(command)
        sys.stdout.write("".join(f"{name}\n" for name in presets.names()))
        return 0
    if command == "hosts":
        if len(args) != 2:
            raise UsageError(command)
        sys.stdout.write("".join(f"{host}\n" for host in presets.hosts(args[1])))
        return 0
    if command in ("--write-json", "--check-json"):
        if len(args) != 1:
            raise UsageError(command)
        return sync_json(presets, source, check=command == "--check-json")
    options = parse_render(args)
    names = select(presets.names(), options.selected)
    if options.json:
        sys.stdout.write(render_json(presets, names))
    else:
        sys.stdout.write(render_block(presets, names, options))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and map its errors to exit statuses."""
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except UsageError:
        print(USAGE, file=sys.stderr)
        return 2
    except egress_presets.PresetError as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
