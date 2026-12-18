# SPDX-License-Identifier: MIT
"""What a managed tool-pin bump may change (#1946). Pure; no I/O.

Used by ``tool-pin-release-gate.py``. A commit qualifies only when every file
it touches is a modified (not added, removed or renamed) managed tool-pin
location and every changed line is a version or digest swap of a pin there:
compared pairwise per hunk, one changed line per annotated pin, with no
downgrade (pre-releases count as lower). Lock files may change only beside
their manifest, only on their registry hosts and only for the same package.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from urllib.parse import urlsplit

# Dotted versions of two or three numeric parts, optionally v-prefixed, with a
# pre-release or build suffix. Four-part numbers (IP addresses) never match.
_VERSION = r"v?\d+(?:\.\d+){1,2}(?:[-+][0-9A-Za-z.]+)?"
# Version and digest tokens a pin bump may change: sha256 digests, 40/64-hex
# commit or content digests, and versions.
PIN_TOKEN = re.compile(
    r"sha256:[0-9a-f]{64}"
    r"|(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])"
    r"|(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f])"
    rf"|(?<![\w.]){_VERSION}(?![\w.])",
)
# A version token as written: v?, numbers, then any suffix characters. The
# suffix is parsed strictly by version_key; anything it cannot order fails.
VERSION_TOKEN = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+)+)([0-9A-Za-z.+_-]*)")
# PEP 440 suffixes: pre-release, then post-release, then development release
# (semver -alpha.1 / -beta.2 / -rc.3 fits the pre-release part).
VERSION_SUFFIX = re.compile(
    r"(?:[-_.]?(a|alpha|b|beta|c|rc|pre|preview)[-_.]?(\d*))?"
    r"(?:[-_.]?(post|rev|r)[-_.]?(\d*))?"
    r"(?:[-_.]?(dev)[-_.]?(\d*))?",
    re.IGNORECASE,
)
PRE_RANK = {
    "a": 0,
    "alpha": 0,
    "b": 1,
    "beta": 1,
    "c": 2,
    "rc": 2,
    "pre": 2,
    "preview": 2,
}
# Anything URL-shaped, any scheme, backslashes included, so a strict check
# sees exactly what a client would parse.
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'<>]*", re.IGNORECASE)
# The only lock-file URL form accepted: https, a bare registry host (no
# userinfo, port or backslash), a plain path, no query or fragment.
STRICT_URL = re.compile(r"https://([a-z0-9.-]+)/[A-Za-z0-9@._/+-]+")
# Inside a URL path: a hex segment (PyPI's ab/cd/<hash> directories) and a
# version inside a file name (codex-0.177.4.tgz, lintro-0.191.0-py3...whl).
HEX_SEGMENT = re.compile(r"[0-9a-f]{2}|[0-9a-f]{32,128}")
SEGMENT_VERSION = re.compile(r"\d+(?:\.\d+){1,2}(?:(?:a|b|rc|dev|post)\d+)?")
# Lock-file fields that legitimately change with a version.
LOCK_FIELD = re.compile(
    r"sha(?:256|384|512)[:-][A-Za-z0-9+/=]+"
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
    # Each change is one line right below a renovate annotation.
    annotated: bool = False
    # A lock file: its manifest (same directory) must change in the commit.
    manifest: str | None = None
    hosts: tuple[str, ...] = ()


LINTRO_IMAGE = "py-lintro@sha256:"
PYPI_HOSTS = ("files.pythonhosted.org", "pypi.org")
CLI_DIR = "scripts/ci/ai-review-cli"
MANAGED: tuple[Location, ...] = (
    Location("scripts/ci/versions.env", annotated=True),
    Location("pyproject.toml", needle='"lintro'),
    Location("uv.lock", manifest="pyproject.toml", hosts=PYPI_HOSTS),
    Location(f"{CLI_DIR}/claude/package.json", needle='"@anthropic-ai/claude-code"'),
    Location(f"{CLI_DIR}/codex/package.json", needle='"@openai/codex"'),
    Location(
        f"{CLI_DIR}/*/package-lock.json",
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


def glob_match(path: str, glob: str) -> bool:
    """Match ``path`` against ``glob`` segment by segment; ``*`` never spans ``/``."""
    parts, globs = path.split("/"), glob.split("/")
    return len(parts) == len(globs) and all(map(fnmatchcase, parts, globs))


def location(path: str) -> Location | None:
    """Return the managed location for ``path``, or None when it is not one."""
    return next((loc for loc in MANAGED if glob_match(path, loc.glob)), None)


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


def _url_shape(match: re.Match[str]) -> str:
    """Keep a URL's host and package path; blank hash segments and versions."""
    url = urlsplit(match.group(0))
    segments = [
        "<h>" if HEX_SEGMENT.fullmatch(seg) else SEGMENT_VERSION.sub("<v>", seg)
        for seg in url.path.split("/")
    ]
    return f"<{url.hostname}{'/'.join(segments)}>"


def url_problem(url: str, hosts: tuple[str, ...]) -> str | None:
    """Return why a lock-file URL is not a plain https URL on a registry host."""
    strict = STRICT_URL.fullmatch(url)
    if strict is None:
        return f"URL {url[:60]!r} is not a plain https registry URL"
    if strict.group(1) not in hosts:
        return f"URL on {strict.group(1)}, not {', '.join(hosts)}"
    return None


def lock_normalize(line: str) -> str:
    """Normalize a lock-file line: same host and package, any version or hash."""
    return normalize(LOCK_FIELD.sub("<field>", URL.sub(_url_shape, line)))


class UnorderedVersion(ValueError):
    """A changed pin version the downgrade check cannot order: fail closed."""


VersionKey = tuple[tuple[int, ...], tuple[int, int], int, int]


def version_key(numbers: str, suffix: str) -> VersionKey:
    """Order a version per PEP 440: dev < a < b < rc < final < post.

    Trailing zero release parts are dropped (1.2 == 1.2.0).

    Raises:
        UnorderedVersion: The suffix is not a PEP 440 / semver pre, post or
            dev suffix (for example -nightly, -hotfix, -next.4 or +build).
    """
    found = VERSION_SUFFIX.fullmatch(suffix)
    if found is None or len(numbers.split(".")) > 3:
        raise UnorderedVersion(f"{numbers}{suffix}")
    pre, pre_n, post, post_n, dev, dev_n = found.groups()
    release = tuple(map(int, numbers.split(".")))
    while len(release) > 1 and release[-1] == 0:
        release = release[:-1]
    if pre:
        pre_key = (PRE_RANK[pre.lower()], int(pre_n or 0))
    elif dev and not post:
        pre_key = (-1, 0)  # 1.0.dev1 sorts before 1.0a1
    else:
        pre_key = (len(PRE_RANK), 0)  # no pre-release: after every one
    post_key = int(post_n or 0) if post else -1
    dev_key = int(dev_n or 0) if dev else 2**31
    return release, pre_key, post_key, dev_key


def _versions(line: str) -> list[tuple[str, str]]:
    """Return the version tokens of a line, URLs removed (lock URLs keep theirs)."""
    return [
        (numbers, suffix.rstrip("."))
        for numbers, suffix in VERSION_TOKEN.findall(URL.sub(" ", line))
    ]


def downgraded(old: str, new: str) -> bool:
    """Return whether any changed version in ``new`` is lower than in ``old``.

    Raises:
        UnorderedVersion: A changed version has a suffix this cannot order.
    """
    pairs = zip(_versions(old), _versions(new), strict=False)
    return any(
        version_key(*after) < version_key(*before)
        for before, after in pairs
        if before != after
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
            if loc.annotated and (
                len(removed) != 1 or context is None or ANNOTATION not in context
            ):
                problems.append(
                    f"{path}: changes other than one line under a renovate annotation",
                )
            for old, new in zip(removed, added, strict=True):
                problems.extend(_pair_problems(loc, path, old, new))
    if not changed:
        problems.append(f"{path}: no change to verify")
    return problems


def _order_problems(path: str, old: str, new: str) -> list[str]:
    """Refuse a downgrade, and any changed version this cannot order."""
    try:
        if downgraded(old, new):
            return [f"{path}: downgrades a pin"]
    except UnorderedVersion as err:
        return [f"{path}: cannot order version {err}; a person must merge this"]
    return []


def _pair_problems(loc: Location, path: str, old: str, new: str) -> list[str]:
    """Return why one removed/added line pair is not a pin swap."""
    if loc.manifest is not None:
        old_urls, new_urls = URL.findall(old), URL.findall(new)
        if len(old_urls) != len(new_urls):
            return [f"{path}: adds or drops a URL, not only swaps a version"]
        for url in old_urls + new_urls:
            problem = url_problem(url, loc.hosts)
            if problem is not None:
                return [f"{path}: {problem}"]
        same = lock_normalize(old) == lock_normalize(new)
    else:
        same = normalize(old) == normalize(new)
    if old == new or not same:
        return [f"{path}: changes more than version or digest tokens"]
    if loc.needle is not None and (loc.needle not in old or loc.needle not in new):
        return [f"{path}: changes a line that is not its managed pin"]
    return _order_problems(path, old, new)


def file_problems(
    path: str,
    patch: str | None,
    paths: set[str],
    status: str = "modified",
) -> list[str]:
    """Return why a changed file is not a managed tool-pin bump."""
    if status != "modified":
        return [f"{path} is {status}, not modified in place"]
    loc = location(path)
    if loc is None:
        return [f"{path} is not a managed tool-pin location"]
    if loc.manifest is not None:
        directory = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        manifest = f"{directory}{loc.manifest}"
        if manifest not in paths:
            return [f"{path} changes without {manifest}"]
    if patch is None:
        return [f"{path}: no diff to verify (too large or binary)"]
    try:
        return line_problems(loc, path, patch)
    except ValueError as err:
        return [f"{path}: {err}"]
