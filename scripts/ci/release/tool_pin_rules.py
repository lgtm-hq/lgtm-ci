# SPDX-License-Identifier: MIT
"""What a managed tool-pin bump may change (#1946). Pure; no I/O.

Used by ``tool-pin-release-gate.py``. A commit qualifies only when every file
it touches is a managed tool-pin location and every changed line is a
version or digest swap of a pin there, compared pairwise per hunk, with no
downgrade. Lock files may change only beside their manifest and only within
the package registry hosts.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

# Version and digest tokens a pin bump may change: sha256 digests, 40/64-hex
# commit or content digests, and dotted versions (optionally v-prefixed, with
# a pre-release or build suffix).
PIN_TOKEN = re.compile(
    r"sha256:[0-9a-f]{64}"
    r"|(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])"
    r"|(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])"
    r"|(?<![\w.])v?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.]+)?(?![\w.])",
)
VERSION = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)+)(?![\w.])")
URL = re.compile(r"https?://[^\s\"'<>]+")
# Lock-file fields that legitimately change with a version: URLs (host kept),
# integrity hashes, sizes and upload times.
LOCK_FIELD = re.compile(
    r"https?://([^/\s\"']+)[^\s\"']*"
    r"|sha(?:256|384|512)[:-][A-Za-z0-9+/=]+"
    r"|(?<=size = )\d+"
    r'|(?<=upload-time = ")[^"]+',
)
ANNOTATION = "# renovate:"


@dataclass(frozen=True)
class Location:
    """A managed tool-pin path and what each changed line must look like."""

    glob: str
    # Each changed line must contain this text (None: no line constraint).
    needle: str | None = None
    # Each changed block must follow a context line with a renovate annotation.
    annotated: bool = False
    # A lock file: its manifest (same directory) must change in the commit.
    manifest: str | None = None
    hosts: tuple[str, ...] = ()


LINTRO_IMAGE = "py-lintro@sha256:"
MANAGED: tuple[Location, ...] = (
    Location("scripts/ci/versions.env", annotated=True),
    Location("pyproject.toml", needle='"lintro'),
    Location(
        "uv.lock",
        manifest="pyproject.toml",
        hosts=("files.pythonhosted.org", "pypi.org"),
    ),
    Location(
        "scripts/ci/ai-review-cli/claude/package.json",
        needle='"@anthropic-ai/claude-code"',
    ),
    Location("scripts/ci/ai-review-cli/codex/package.json", needle='"@openai/codex"'),
    Location(
        "scripts/ci/ai-review-cli/*/package-lock.json",
        manifest="package.json",
        hosts=("registry.npmjs.org",),
    ),
    Location(".github/workflows/reusable-quality-lint.yml", needle=LINTRO_IMAGE),
    Location(".github/workflows/reusable-security-audit.yml", needle=LINTRO_IMAGE),
    Location(".github/actions/run-quality/action.yml", needle=LINTRO_IMAGE),
    Location("scripts/ci/quality/resolve-lintro-image.sh", needle=LINTRO_IMAGE),
    Location("README.md", needle=LINTRO_IMAGE),
    Location("docs/README.md", needle=LINTRO_IMAGE),
    Location(".github/actions/README.md", needle=LINTRO_IMAGE),
    Location("docs/reference/*.md", needle=LINTRO_IMAGE),
    Location(".github/actions/scan-vulnerabilities/action.yml", annotated=True),
    Location(".github/actions/setup-python/action.yml", annotated=True),
    Location(".github/actions/setup-node/action.yml", annotated=True),
    Location(".github/actions/run-pytest/action.yml", annotated=True),
)


def location(path: str) -> Location | None:
    """Return the managed location for ``path``, or None when it is not one."""
    return next((loc for loc in MANAGED if fnmatch.fnmatchcase(path, loc.glob)), None)


def hunks(patch: str) -> list[list[tuple[str, str]]]:
    """Split a GitHub file patch into hunks of (op, text) lines.

    Every line after a hunk header is content, whatever it starts with: a
    removed line reading ``-- x`` is a removal, not a header.
    """
    result: list[list[tuple[str, str]]] = []
    for line in patch.split("\n"):
        if line.startswith("@@"):
            result.append([])
        elif result and line[:1] in ("-", "+", " "):
            result[-1].append((line[0], line[1:]))
        elif result and line.startswith("\\"):
            continue
        elif line:
            raise ValueError(f"unexpected patch line: {line[:40]!r}")
    return result


def blocks(
    hunk: list[tuple[str, str]],
) -> list[tuple[str | None, list[str], list[str]]]:
    """Return each change block as (preceding context, removed, added)."""
    found: list[tuple[str | None, list[str], list[str]]] = []
    context: str | None = None
    removed: list[str] = []
    added: list[str] = []
    for op, text in [*hunk, (" ", "")]:
        if op == " ":
            if removed or added:
                found.append((context, removed, added))
                removed, added = [], []
            context = text
        elif op == "-":
            if added:
                found.append((context, removed, added))
                removed, added, context = [], [], None
            removed.append(text)
        else:
            added.append(text)
    return found


def normalize(line: str) -> str:
    """Replace every version and digest token with a placeholder."""
    return PIN_TOKEN.sub("<pin>", line)


def lock_normalize(line: str) -> str:
    """Normalize a lock-file line: keep URL hosts, drop hashes and sizes."""
    return normalize(LOCK_FIELD.sub(lambda m: f"<{m.group(1) or 'field'}>", line))


def downgraded(old: str, new: str) -> bool:
    """Return whether any version in ``new`` is lower than its partner in ``old``."""
    pairs = zip(VERSION.findall(old), VERSION.findall(new), strict=False)
    return any(
        tuple(map(int, after.split("."))) < tuple(map(int, before.split(".")))
        for before, after in pairs
    )


def line_problems(loc: Location, path: str, patch: str) -> list[str]:
    """Return why one file's diff is not a pin-only change at ``loc``."""
    problems: list[str] = []
    changed = 0
    for hunk in hunks(patch):
        for context, removed, added in blocks(hunk):
            changed += 1
            if len(removed) != len(added):
                problems.append(f"{path}: adds or removes lines, not only swaps pins")
                continue
            if loc.annotated and (context is None or ANNOTATION not in context):
                problems.append(
                    f"{path}: changes a line without a renovate annotation above it"
                )
            for old, new in zip(removed, added, strict=True):
                problems.extend(_pair_problems(loc, path, old, new))
    if not changed:
        problems.append(f"{path}: no change to verify")
    return problems


def _pair_problems(loc: Location, path: str, old: str, new: str) -> list[str]:
    """Return why one removed/added line pair is not a pin swap."""
    if loc.manifest is not None:
        for url in URL.findall(old + " " + new):
            host = urlsplit(url).hostname or ""
            if host not in loc.hosts:
                return [
                    f"{path}: URL on {host or 'no host'}, not {', '.join(loc.hosts)}"
                ]
        same = lock_normalize(old) == lock_normalize(new)
    else:
        same = normalize(old) == normalize(new)
    if old == new or not same:
        return [f"{path}: changes more than version or digest tokens"]
    if loc.needle is not None and (loc.needle not in old or loc.needle not in new):
        return [f"{path}: changes a line that is not its managed pin"]
    if downgraded(old, new):
        return [f"{path}: downgrades a pin"]
    return []


def file_problems(path: str, patch: str | None, paths: set[str]) -> list[str]:
    """Return why a changed file is not a managed tool-pin bump."""
    loc = location(path)
    if loc is None:
        return [f"{path} is not a managed tool-pin location"]
    if loc.manifest is not None:
        manifest = (
            f"{path.rsplit('/', 1)[0]}/{loc.manifest}" if "/" in path else loc.manifest
        )
        if manifest not in paths:
            return [f"{path} changes without {manifest}"]
    if patch is None:
        return [f"{path}: no diff to verify (too large or binary)"]
    try:
        return line_problems(loc, path, patch)
    except ValueError as err:
        return [f"{path}: {err}"]
