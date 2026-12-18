#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail when a lintro pin exists that Renovate does not update (#1943).

lintro is pinned in a few deliberate places: ``DEFAULT_LINTRO_VERSION`` in
``scripts/ci/versions.env`` (AI review), ``lintro==`` in ``pyproject.toml``
(local tooling) and the ``ghcr.io/lgtm-hq/py-lintro`` image digest in the
quality and security workflows and their docs. Each is updated by a Renovate
manager. A pin no manager sees drifts silently, which is how consumers end up
on an old lintro. This check finds every lintro version or image pin in the
repository (shapes in ``lintro_pin_rules.py``) and fails unless one of these
holds:

* a regex ``customManagers`` entry in ``renovate.json`` captures it;
* it is a requirement string in a ``pyproject.toml`` dependency table, which
  Renovate's pep621 manager updates (not a comment or a ``[tool.*]`` value);
* it is listed in ``ALLOWLIST`` in ``lintro_pin_rules.py`` with a reason.

It also fails when the image digest copies disagree, and when an allowlist
entry no longer matches anything. Offline; reads files only.

Usage:
    python3 scripts/ci/maintenance/check-lintro-pins.py [--root DIR]
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import argparse
import os
import runpy
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[3]
MATCHER_PATH = Path(__file__).resolve().parent / "match-renovate-pins.py"
RULES_PATH = Path(__file__).resolve().parent / "lintro_pin_rules.py"


def load_namespace(path: Path) -> SimpleNamespace:
    """Run a sibling script and return its globals (``python3 -I`` drops the dir).

    Args:
        path: File to run; it only defines names.

    Returns:
        The script's top-level names as attributes.
    """
    return SimpleNamespace(**runpy.run_path(str(path)))


rules = load_namespace(path=RULES_PATH)
PinKind = rules.PinKind
PIN_PATTERNS = rules.PIN_PATTERNS
DIGEST = rules.DIGEST
EXCLUDED_PREFIXES = rules.EXCLUDED_PREFIXES
EXCLUDED_FILES = rules.EXCLUDED_FILES
SKIPPED_DIRS = rules.SKIPPED_DIRS
PEP621_FILE = rules.PEP621_FILE
PEP621_TABLES = rules.PEP621_TABLES
TABLE_HEADER = rules.TABLE_HEADER
ALLOWLIST = rules.ALLOWLIST


@dataclass(frozen=True)
class Pin:
    """One lintro pin found in a file."""

    path: str
    line: int
    kind: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Report:
    """Outcome of a scan."""

    unmanaged: list[Pin]
    digests: dict[str, list[Pin]]
    stale_allowlist: list[tuple[str, str, str]]

    @property
    def ok(self) -> bool:
        """Return whether the scan found nothing to fix."""
        return (
            not self.unmanaged and len(self.digests) <= 1 and not self.stale_allowlist
        )


def load_matcher() -> SimpleNamespace:
    """Load match-renovate-pins.py, which owns the renovate.json regex logic.

    Returns:
        The matcher's functions as attributes.
    """
    return load_namespace(path=MATCHER_PATH)


def is_excluded(rel_path: str) -> bool:
    """Return whether a repo-relative path is out of scope.

    Args:
        rel_path: Repo-relative POSIX path.

    Returns:
        True for test fixtures, lock files and history.
    """
    return rel_path in EXCLUDED_FILES or rel_path.startswith(EXCLUDED_PREFIXES)


def list_files(root: Path) -> list[str]:
    """List candidate files: tracked files in a git checkout, else a walk.

    Args:
        root: Repository root.

    Returns:
        Sorted repo-relative POSIX paths.
    """
    if (root / ".git").exists():
        result = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(root), "ls-files", "-z"],  # noqa: S607 - git on PATH
            check=True,
            capture_output=True,
        )
        paths = [p for p in result.stdout.decode("utf-8").split("\0") if p]
    else:
        paths = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIPPED_DIRS]
            for name in filenames:
                full = Path(dirpath) / name
                paths.append(full.relative_to(root).as_posix())
    return sorted(p for p in paths if not is_excluded(p))


def read_text(path: Path) -> str | None:
    """Read a text file, or None for binary or unreadable files.

    Args:
        path: File to read.

    Returns:
        File contents, or None.
    """
    try:
        return path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def find_pins(rel_path: str, text: str) -> list[Pin]:
    """Find lintro pins in one file.

    Args:
        rel_path: Repo-relative POSIX path.
        text: File contents.

    Returns:
        Pins in file order.
    """
    pins: list[Pin] = []
    for kind, pattern in PIN_PATTERNS:
        for match in pattern.finditer(text):
            pins.append(
                Pin(
                    path=rel_path,
                    line=text.count("\n", 0, match.start()) + 1,
                    kind=kind,
                    text=match.group(0),
                    start=match.start(),
                    end=match.end(),
                ),
            )
    return sorted(pins, key=lambda pin: pin.start)


def managed_spans(
    matcher: SimpleNamespace,
    config: dict[str, object],
    rel_path: str,
    text: str,
) -> list[tuple[int, int]]:
    """Return the spans Renovate regex managers capture as a value or digest.

    Args:
        matcher: The match-renovate-pins module.
        config: Parsed renovate.json.
        rel_path: Repo-relative POSIX path.
        text: File contents.

    Returns:
        (start, end) spans of captured currentValue/currentDigest groups.
    """
    spans: list[tuple[int, int]] = []
    for manager in matcher.regex_managers(config=config):
        if not matcher.file_matches_manager(rel_path=rel_path, manager=manager):
            continue
        for match in matcher.iter_matches(
            text=text,
            match_strings=manager.get("matchStrings", []),
        ):
            for group in ("currentValue", "currentDigest"):
                if match.groupdict().get(group) is not None:
                    spans.append(match.span(group))
    return spans


def pep621_requirements(text: str) -> list[str]:
    """Return the requirement strings Renovate's pep621 manager reads.

    Args:
        text: pyproject.toml contents.

    Returns:
        Strings from project.dependencies, project.optional-dependencies and
        dependency-groups; empty when the file does not parse.
    """
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return []
    project = data.get("project", {})
    groups: list[object] = [project.get("dependencies", [])]
    groups.extend(project.get("optional-dependencies", {}).values())
    groups.extend(data.get("dependency-groups", {}).values())
    return [
        item
        for group in groups
        if isinstance(group, list)
        for item in group
        if isinstance(item, str)
    ]


def is_pep621_managed(pin: Pin, text: str, requirements: list[str]) -> bool:
    """Return whether a pyproject.toml pin is a real dependency entry.

    Args:
        pin: The pin.
        text: pyproject.toml contents.
        requirements: Output of pep621_requirements for the same text.

    Returns:
        True when the pin sits uncommented in a dependency table and is part
        of a requirement string the pep621 manager reads.
    """
    if pin.path != PEP621_FILE or pin.kind != PinKind.PYPI:
        return False
    line_start = text.rfind("\n", 0, pin.start) + 1
    if "#" in text[line_start : pin.start]:
        return False
    headers = [m for m in TABLE_HEADER.finditer(text) if m.start() < pin.start]
    if not headers or headers[-1].group(1) not in PEP621_TABLES:
        return False
    return any(pin.text in requirement for requirement in requirements)


def is_managed(pin: Pin, spans: list[tuple[int, int]], text: str) -> bool:
    """Return whether a pin is captured by a regex manager or the pep621 one.

    Args:
        pin: The pin.
        spans: Captured spans in the pin's file.
        text: The pin's file contents.

    Returns:
        True when Renovate updates this pin.
    """
    if is_pep621_managed(
        pin=pin,
        text=text,
        requirements=pep621_requirements(text=text) if pin.path == PEP621_FILE else [],
    ):
        return True
    return any(start < pin.end and pin.start < end for start, end in spans)


def scan(root: Path) -> Report:
    """Scan a repository for lintro pins.

    Args:
        root: Repository root holding renovate.json.

    Returns:
        The scan report.
    """
    matcher = load_matcher()
    config = matcher.load_renovate_config(path=root / "renovate.json")
    unmanaged: list[Pin] = []
    digests: dict[str, list[Pin]] = {}
    allowlist_hits: set[tuple[str, str, str]] = set()
    for rel_path in list_files(root=root):
        text = read_text(path=root / rel_path)
        if text is None or "lintro" not in text.lower():
            continue
        pins = find_pins(rel_path=rel_path, text=text)
        if not pins:
            continue
        spans = managed_spans(
            matcher=matcher, config=config, rel_path=rel_path, text=text
        )
        for pin in pins:
            digest = DIGEST.search(pin.text)
            if digest is not None:
                digests.setdefault(digest.group(1), []).append(pin)
            if is_managed(pin=pin, spans=spans, text=text):
                continue
            key = (pin.path, pin.kind, pin.text)
            if key in ALLOWLIST:
                allowlist_hits.add(key)
                continue
            unmanaged.append(pin)
    stale = sorted(set(ALLOWLIST) - allowlist_hits)
    return Report(unmanaged=unmanaged, digests=digests, stale_allowlist=stale)


def render(report: Report) -> list[str]:
    """Render a report as GitHub annotation lines.

    Args:
        report: The scan report.

    Returns:
        Lines to print; empty when the report is clean.
    """
    lines = [
        f"::error file={pin.path},line={pin.line}::unmanaged lintro pin {pin.text!r}: "
        "add it to a renovate.json manager (or read it from scripts/ci/versions.env)"
        for pin in report.unmanaged
    ]
    if len(report.digests) > 1:
        for digest, pins in sorted(report.digests.items()):
            where = ", ".join(f"{pin.path}:{pin.line}" for pin in pins)
            lines.append(
                f"::error::py-lintro digest copies disagree: {digest} at {where}"
            )
    lines.extend(
        f"::error::stale ALLOWLIST entry in lintro_pin_rules.py: {path} ({kind})"
        f" has no {text!r}"
        for path, kind, text in report.stale_allowlist
    )
    return lines


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments.

    Args:
        argv: Argument vector without the program name.

    Returns:
        Parsed arguments.
    """
    parser = argparse.ArgumentParser(
        description="Fail on lintro pins Renovate does not update."
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Run the check.

    Args:
        argv: Argument vector without the program name.

    Returns:
        0 when every lintro pin is managed and consistent, else 1.
    """
    args = parse_args(argv=argv)
    report = scan(root=args.root.resolve())
    for line in render(report=report):
        print(line)
    if report.ok:
        print("lintro pins: every pin is Renovate-managed and the image digests agree")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main(argv=sys.argv[1:]))
