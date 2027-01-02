#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Write the egress presets each workflow accepts into that workflow (#2278).

Usage:
    sync_workflow_presets.py                  # rewrite in place
    sync_workflow_presets.py --check          # exit 1 on drift
    sync_workflow_presets.py --accepted FILE  # FILE's declared presets
    sync_workflow_presets.py --derived FILE   # presets FILE selects

Each marker workflow carries its preset map between
``# lgtm-ci-egress-presets:begin`` and ``:end``, after a
``# lgtm-ci-egress-accepts: a,b`` declaration (#1623). The declaration must
equal the presets derived from selectors and input defaults, and each preset
input's description must contain ``Accepted presets: a, b.``. Both modes also
keep ``presets.json`` in step with ``presets.yml`` unless redirected to a
scratch workflow tree without ``EGRESS_PRESETS_FILE``. Exit status: 0 in sync,
1 on drift or error, 2 on usage error.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
for _path in (str(HERE), str(HERE.parent / "lib")):
    if _path not in sys.path:  # python3 -I leaves both off
        sys.path.insert(0, _path)

egress_presets: Any = import_module("egress_presets")
render: Any = import_module("presets")

PROG = "sync_workflow_presets.py"
SOURCE = "scripts/ci/egress/presets.yml"
RERUN = f"run: uv run python scripts/ci/egress/{PROG}"
BEGIN_MARK = "# lgtm-ci-egress-presets:begin"
END_MARK = "# lgtm-ci-egress-presets:end"
DECLARE_MARK = "# lgtm-ci-egress-accepts:"
HOOK_READ = "env.LGTM_CI_EGRESS_HOOK_APPROVED"
SELECTOR_RE = re.compile(r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[[^]]*\]")
INPUT_RE = re.compile(r"inputs\.([a-z][a-z-]*)")
QUOTED_RE = re.compile(r"'([a-z][a-z-]*)'")
NAME_LIST_RE = re.compile(r"[a-z][a-z-]*(,[a-z][a-z-]*)*")
DECLARE_RE = re.compile(r" *" + re.escape(DECLARE_MARK))
EGRESS_INPUT_RE = re.compile(r" *egress-preset: *")
BLOCK_SCALAR_RE = re.compile(r"[>|][-+]?")
MISMATCHED = (
    "declared presets differ from the presets the workflow selects or defaults to"
)
UNDESCRIBED = "preset input descriptions do not name the declared presets"
USAGE = f"usage: {PROG} [--check | --accepted FILE | --derived FILE]"


class DeclarationError(Exception):
    """Raised when a workflow's accepted-presets declaration is invalid."""


def read_text(path: Path) -> str:
    """Return one file's text with its line endings untouched."""
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read()


def split_lines(text: str) -> list[str]:
    """Split text on newlines and strip trailing ``\\r`` for CRLF inputs."""
    lines = [line.removesuffix("\r") for line in text.split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def read_lines(path: Path) -> list[str]:
    """Return the lines of one file the way awk reads its records."""
    return split_lines(read_text(path))


def _indent(line: str) -> int:
    """Return the number of leading spaces."""
    return len(line) - len(line.lstrip(" "))


def _fold(value: str) -> str:
    """Fold runs of blanks to one space and drop one at either end."""
    value = re.sub(r"[ \t]+", " ", value)
    value = value.removeprefix(" ")
    return value.removesuffix(" ")


def input_field(lines: Sequence[str], want: str, name: str) -> str | None:
    """Return one key (``default`` or ``description``) of one input, folded.

    The input is found whatever its indentation; a block scalar (``>-``,
    ``|``) is read to the end of its indentation and a plain value loses one
    pair of double quotes. Returns ``None`` when the input or the key is absent.
    """
    key_re = re.compile(r" *" + re.escape(want) + r": *")
    field_re = re.compile(r"( *)" + re.escape(name) + r":( *)")
    on, key_ind, field_ind = False, 0, 0
    block: list[str] | None = None
    for line in lines:
        if not line.strip(" \t"):
            if block is not None:
                block.append("")
            continue
        if block is not None:
            if _indent(line) > field_ind:
                block.append(line)
                continue
            return _fold(" " + " ".join(block))
        if on and _indent(line) <= key_ind:
            return None
        match = field_re.match(line) if on else None
        if match:
            field_ind = len(match.group(1))
            value = line[match.end() :]
            if BLOCK_SCALAR_RE.fullmatch(value):
                block = []
                continue
            return _fold(re.sub(r'^"|"$', "", value))
        if not on and key_re.fullmatch(line):
            on, key_ind = True, _indent(line)
    return None if block is None else _fold(" " + " ".join(block))


def selectors(text: str) -> list[str]:
    """Return every map selector, reading the file as one squeezed line."""
    return SELECTOR_RE.findall(re.sub(" +", " ", text.replace("\n", " ")))


def preset_inputs(text: str, lines: Sequence[str]) -> list[str]:
    """Return the inputs a selector reads, plus ``egress-preset`` if declared."""
    names = {name for sel in selectors(text) for name in INPUT_RE.findall(sel)}
    if any(EGRESS_INPUT_RE.fullmatch(line) for line in lines):
        names.add("egress-preset")
    return sorted(names)


def derived_presets(path: Path) -> str:
    """Return the presets one workflow selects or defaults to, comma-joined."""
    text = read_text(path)
    lines = read_lines(path)
    found = {name for sel in selectors(text) for name in QUOTED_RE.findall(sel)}
    for name in preset_inputs(text, lines):
        default = input_field(lines, name, "default")
        if default:
            found.add(default)
    return ",".join(sorted(found))


def declared_presets(path: Path) -> str:
    """Return the declared presets of one workflow, exactly as written.

    Raises:
        DeclarationError: Unless there is exactly one declaration and it is a
            sorted, duplicate-free, comma-separated list of names.
    """
    lines = [line for line in read_lines(path) if DECLARE_RE.match(line)]
    if not lines:
        raise DeclarationError(f"no '{DECLARE_MARK}' line")
    if len(lines) > 1:
        raise DeclarationError(f"more than one '{DECLARE_MARK}' line")
    value = lines[0].split(DECLARE_MARK, 1)[1].removeprefix(" ")
    if not NAME_LIST_RE.fullmatch(value):
        raise DeclarationError(
            f"'{value}' is not a comma-separated list of preset names",
        )
    if value != ",".join(sorted(set(value.split(",")))):
        raise DeclarationError(f"'{value}' is not sorted and duplicate-free")
    return value


def accepted_sentence(declared: str) -> str:
    """Return the sentence each preset input description must contain."""
    return f"Accepted presets: {declared.replace(',', ', ')}."


def stale_descriptions(path: Path, declared: str) -> list[str]:
    """Return the preset inputs whose description does not name ``declared``."""
    text = read_text(path)
    lines = read_lines(path)
    want = accepted_sentence(declared)
    return [
        name
        for name in preset_inputs(text, lines)
        if want not in (input_field(lines, name, "description") or "")
    ]


def marker_span(lines: Sequence[str]) -> tuple[int, int] | None:
    """Return ``(begin, end)`` line indices when one ordered pair exists."""
    begins = [i for i, line in enumerate(lines) if BEGIN_MARK in line]
    ends = [i for i, line in enumerate(lines) if END_MARK in line]
    if (
        sum(line.count(BEGIN_MARK) for line in lines) == 1
        and sum(line.count(END_MARK) for line in lines) == 1
        and begins[0] < ends[0]
    ):
        return begins[0], ends[0]
    return None


def splice(lines: Sequence[str], body: str) -> str:
    """Return the workflow with ``body`` between its single ordered marker pair."""
    span = marker_span(lines)
    if span is None:
        raise ValueError("workflow does not have one ordered begin/end marker pair")
    start, end = span
    indent = lines[start][: _indent(lines[start])]
    inserted = [indent + row for row in split_lines(body)]
    out = [*lines[: start + 1], *inserted, *lines[end:]]
    return "".join(f"{line}\n" for line in out)


@dataclass
class Findings:
    """What one run found, in the order it reports it."""

    missing: list[str] = field(default_factory=list)
    empty: list[str] = field(default_factory=list)
    undeclared: list[str] = field(default_factory=list)
    mismatched: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    undescribed: list[str] = field(default_factory=list)
    drifted: list[str] = field(default_factory=list)


def rendered_block(path: Path, presets: Any, accepted: str) -> str:
    """Return the env block one workflow embeds for its declared presets.

    Raises:
        egress_presets.PresetError: When a declared preset is not in the file.
    """
    text = read_text(path)
    options = render.Options(
        selected=accepted,
        with_storage=bool(selectors(text)),
        with_hook_approved=HOOK_READ in text,
    )
    names = render.select(presets.names(), options.selected)
    block: str = render.render_block(presets, names, options)
    return block


def sync_workflow(path: Path, presets: Any, findings: Findings, check: bool) -> None:
    """Check one workflow and, unless ``check``, rewrite its block."""
    name = path.name
    text = read_text(path)
    lines = split_lines(text)
    if marker_span(lines) is None:
        if BEGIN_MARK in text or END_MARK in text or name.startswith("reusable-"):
            findings.missing.append(name)
        return
    derived = derived_presets(path)
    if not derived:
        findings.empty.append(name)
        return
    try:
        accepted = declared_presets(path)
    except DeclarationError as error:
        findings.undeclared.append(f"{name} ({error})")
        return
    # Fail closed: never render a declaration that disagrees with the workflow.
    if accepted != derived:
        findings.mismatched.append(
            f"{name} (declares {accepted}, selects or defaults to {derived})",
        )
        return
    stale = stale_descriptions(path, accepted)
    if stale:
        findings.undescribed.append(
            f"{name}: {','.join(stale)} (want '{accepted_sentence(accepted)}')",
        )
    try:
        body = rendered_block(path, presets, accepted)
    except egress_presets.PresetError as error:
        findings.unknown.append(f"{name} ({error})")
        return
    updated = splice(lines, body)
    if updated == text:
        return
    if check:
        findings.drifted.append(name)
    else:
        render.atomic_write(path, updated.encode("utf-8"))
        print(f"updated {name}")


def report(findings: Findings) -> int:
    """Print every finding on stderr; return the exit status."""
    inline = (
        (findings.missing, f"no {BEGIN_MARK} / {END_MARK} markers in"),
        (findings.empty, "no egress preset selected or defaulted in"),
    )
    listed = (
        (findings.undeclared, f"no valid '{DECLARE_MARK}' declaration"),
        (findings.mismatched, MISMATCHED),
        (findings.unknown, f"declared presets missing from {SOURCE}"),
        (findings.undescribed, UNDESCRIBED),
    )
    for names, message in inline:
        if names:
            print(f"{PROG}: {message}: {' '.join(names)}", file=sys.stderr)
    for entries, message in listed:
        if entries:
            lines = "".join(f"\n  {entry}" for entry in entries)
            print(f"{PROG}: {message}:{lines}", file=sys.stderr)
    if findings.drifted:
        drifted = " ".join(findings.drifted)
        print(
            f"{PROG}: embedded preset map differs from {SOURCE} in: {drifted}",
            file=sys.stderr,
        )
        print(RERUN, file=sys.stderr)
    return int(any(vars(findings).values()))


def sync_snapshot(presets: Any, source: Path, check: bool) -> int:
    """Check or refresh ``presets.json`` beside ``source``; return the status."""
    target = render.snapshot_path(source)
    if render.snapshot_is_current(presets, target):
        return 0
    if check:
        print(f"{PROG}: {target.name} differs from {source.name}", file=sys.stderr)
        print(RERUN, file=sys.stderr)
        return 1
    render.write_snapshot(presets, target)
    return 0


def workflows_dir() -> Path:
    """Return ``WORKFLOWS_DIR``, else ``REPO_ROOT``'s, else this repository's."""
    root = os.environ.get("REPO_ROOT") or str(HERE.parents[2])
    return Path(os.environ.get("WORKFLOWS_DIR") or Path(root) / ".github/workflows")


def sync_all(check: bool) -> int:
    """Check or rewrite every workflow and the snapshot; return the status."""
    directory = workflows_dir()
    if not directory.is_dir():
        print(f"{PROG}: workflows directory not found: {directory}", file=sys.stderr)
        return 1
    source = egress_presets.resolve_path()
    presets = egress_presets.load(source)
    findings = Findings()
    for path in sorted(directory.glob("*.yml")):
        sync_workflow(path, presets, findings, check)
    status = report(findings)
    redirected = bool(os.environ.get("WORKFLOWS_DIR") or os.environ.get("REPO_ROOT"))
    if redirected and not os.environ.get("EGRESS_PRESETS_FILE"):
        return status
    return sync_snapshot(presets, source, check) or status


def run(args: Sequence[str]) -> int:
    """Dispatch one command line; return the exit status."""
    if not args or args == ["--check"]:
        return sync_all(check=bool(args))
    if len(args) != 2 or args[0] not in ("--accepted", "--derived"):
        print(USAGE, file=sys.stderr)
        return 2
    path = Path(args[1])
    if args[0] == "--derived":
        derived = derived_presets(path)
        if derived:
            print(derived)
        return 0
    try:
        print(declared_presets(path))
    except DeclarationError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and map its errors to exit statuses."""
    try:
        return run(list(sys.argv[1:] if argv is None else argv))
    except egress_presets.PresetError as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
