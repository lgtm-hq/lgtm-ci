# SPDX-License-Identifier: MIT
"""What a managed tool-pin bump may change (#1946). Pure; no I/O.

Used by ``tool-pin-release-gate.py``. A commit qualifies only when every file
it touches is a modified (not added, removed or renamed) managed tool-pin
location and every changed line is a version or digest swap of a pin there:
compared pairwise per hunk, one changed line per annotated pin, with no
downgrade (pre-releases count as lower). Versions are ordered by their
ecosystem: PEP 440 for Python pins, SemVer for everything else (#1971). A
SemVer pin must stay an exact ``major.minor.patch[-pre]`` version, so a
bump never turns it into a range; npm manifests also refuse a ``v`` prefix.
Lock files may change only beside their manifest, only on their registry
hosts and only for the same package; any other line may not change a URL.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlsplit

try:
    import version_order
except ImportError:  # python3 -I leaves scripts/ci/lib off sys.path
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
    import version_order

# Dotted versions of two or three numeric parts, optionally v-prefixed, with a
# pre-release or build suffix. Four-part numbers (IP addresses) never match.
_VERSION = r"v?\d+(?:\.\d+){1,2}(?:[-+][0-9A-Za-z.]+)?"
# Version and digest tokens a pin bump may change: sha256 digests, 40/64-hex
# commit or content digests, and versions. Each kind keeps its own
# placeholder, so a version can never be swapped for a digest (#1971).
PIN_TOKEN = re.compile(
    r"(?P<sha256>sha256:[0-9a-f]{64})"
    r"|(?P<hex64>(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f]))"
    r"|(?P<hex40>(?<![0-9a-f])[0-9a-f]{40}(?![0-9a-f]))"
    rf"|(?P<version>(?<![\w.]){_VERSION}(?![\w.]))",
)
# A version token as written: v?, numbers, then any suffix characters. The
# suffix is parsed strictly by version_key; anything it cannot order fails.
VERSION_TOKEN = re.compile(r"(?<![\w.])(v?)(\d+(?:\.\d+)+)([0-9A-Za-z.+_-]*)")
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
# An exact SemVer 2.0.0 version as written: optional v, three ASCII numeric
# parts without leading zeros, an optional well-formed pre-release.
SEMVER_EXACT = re.compile(
    r"(v?)(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?",
)
PEP440 = "pep440"
SEMVER = "semver"
# SemVer as npm manifests and lock files hold it: no v prefix.
NPM = "npm"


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
    # How versions here are ordered. None: from the renovate annotation
    # (datasource=pypi is PEP 440, anything else SemVer).
    ecosystem: str | None = SEMVER


LINTRO_IMAGE = "py-lintro@sha256:"
PYPI_HOSTS = ("files.pythonhosted.org", "pypi.org")
CLI_DIR = "scripts/ci/ai-review-cli"
MANAGED: tuple[Location, ...] = (
    Location("scripts/ci/versions.env", annotated=True, ecosystem=None),
    Location("pyproject.toml", needle='"lintro', ecosystem=PEP440),
    Location(
        "uv.lock",
        manifest="pyproject.toml",
        hosts=PYPI_HOSTS,
        ecosystem=PEP440,
    ),
    Location(
        f"{CLI_DIR}/claude/package.json",
        needle='"@anthropic-ai/claude-code"',
        ecosystem=NPM,
    ),
    Location(f"{CLI_DIR}/codex/package.json", needle='"@openai/codex"', ecosystem=NPM),
    Location(
        f"{CLI_DIR}/*/package-lock.json",
        manifest="package.json",
        hosts=("registry.npmjs.org",),
        ecosystem=NPM,
    ),
    Location(".github/workflows/reusable-quality-lint.yml", needle=LINTRO_IMAGE),
    Location(".github/workflows/reusable-security-audit.yml", needle=LINTRO_IMAGE),
    Location(".github/actions/run-quality/action.yml", needle=LINTRO_IMAGE),
    Location("scripts/ci/quality/resolve-lintro-image.sh", needle=LINTRO_IMAGE),
    Location("README.md", needle=LINTRO_IMAGE),
    Location("docs/README.md", needle=LINTRO_IMAGE),
    Location(".github/actions/README.md", needle=LINTRO_IMAGE),
    Location("docs/reference/*.md", needle=LINTRO_IMAGE),
    Location(
        ".github/actions/scan-vulnerabilities/action.yml",
        annotated=True,
        ecosystem=None,
    ),
    Location(".github/actions/setup-python/action.yml", annotated=True, ecosystem=None),
    Location(".github/actions/setup-node/action.yml", annotated=True, ecosystem=None),
    Location(".github/actions/run-pytest/action.yml", annotated=True, ecosystem=None),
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
    """Replace every version and digest token with a placeholder of its kind."""
    return PIN_TOKEN.sub(lambda m: f"<{m.lastgroup}>", line)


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


def ecosystem_of(loc: Location, context: str | None) -> str:
    """Return how ``loc`` orders versions; annotated pins say via datasource."""
    if loc.ecosystem is not None:
        return loc.ecosystem
    return PEP440 if context and "datasource=pypi" in context.split() else SEMVER


def semver_key(token: str, prefix_allowed: bool = True) -> tuple[object, ...]:
    """Order an exact SemVer 2.0.0 version: a pre-release sorts below its release.

    The token is validated as written, before any normalization, so a pin can
    never become a partial version or range (1.3), gain leading zeros
    (01.2.4) or carry an empty pre-release identifier (1.2.4-rc.).

    Raises:
        UnorderedVersion: The token is not ``major.minor.patch[-pre]`` with
            ASCII numeric parts and no leading zeros, carries "+" build
            metadata or a PEP 440 suffix (rc1, .post1), or has a ``v``
            prefix where ``prefix_allowed`` is False (npm).
    """
    exact = SEMVER_EXACT.fullmatch(token)
    if exact is None or (exact.group(1) and not prefix_allowed):
        raise UnorderedVersion(token)
    release = tuple(int(exact.group(n)) for n in (2, 3, 4))
    if exact.group(5) is None:
        return (release, 1, ())
    ids = tuple(
        (0, int(item), "") if item.isdigit() else (1, 0, item)
        for item in exact.group(5).split(".")
    )
    return (release, 0, ids)


def version_key(numbers: str, suffix: str) -> tuple[object, ...]:
    """Order a version per PEP 440 (lib version_order): dev < a < b < rc <
    final < post, trailing zero release parts dropped (1.2 == 1.2.0).

    Raises:
        UnorderedVersion: PEP 440 cannot read it (for example -nightly,
            -hotfix, -next.4), it has a local "+..." label PEP 440 would
            ignore, a "-N" suffix (PEP 440 post, semver pre-release), or more
            than three release parts.
    """
    key: tuple[object, ...] | None = version_order.pep440_key(f"{numbers}{suffix}")
    # "-1" is a PEP 440 post-release but a semver pre-release (below the
    # release): ecosystems disagree on its direction, so never order it.
    ambiguous = suffix[:1] == "-" and suffix[1:2].isdigit()
    if key is None or ambiguous or "+" in suffix or len(numbers.split(".")) > 3:
        raise UnorderedVersion(f"{numbers}{suffix}")
    return key


def _versions(line: str) -> list[tuple[str, str, str]]:
    """Return the (v, numbers, suffix) version tokens of a line, as written.

    URLs are removed: lock URLs keep their own versions, and a changed URL on
    any other line is refused before ordering.
    """
    return VERSION_TOKEN.findall(URL.sub(" ", line))


def downgraded(old: str, new: str, ecosystem: str = PEP440) -> bool:
    """Return whether any changed version in ``new`` is lower than in ``old``.

    Raises:
        UnorderedVersion: A changed version has a suffix this cannot order,
            or the two lines do not hold the same number of versions.
    """
    before, after = _versions(old), _versions(new)
    if len(before) != len(after):
        raise UnorderedVersion(f"{len(before)} versions against {len(after)}")

    def key(token: tuple[str, str, str]) -> tuple[object, ...]:
        """Return the sort key of one (v, numbers, suffix) token."""
        prefix, numbers, suffix = token
        if ecosystem == PEP440:
            # A sentence may end right after a version ("... 1.2.3.").
            return version_key(numbers, suffix.rstrip("."))
        return semver_key(f"{prefix}{numbers}{suffix}", ecosystem != NPM)

    return any(key(b) > key(a) for b, a in zip(before, after, strict=True) if b != a)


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
            ecosystem = ecosystem_of(loc, context)
            for old, new in zip(removed, added, strict=True):
                problems.extend(_pair_problems(loc, path, (old, new), ecosystem))
    if not changed:
        problems.append(f"{path}: no change to verify")
    return problems


def _order_problems(path: str, old: str, new: str, ecosystem: str) -> list[str]:
    """Refuse a downgrade, and any changed version this cannot order."""
    try:
        if downgraded(old, new, ecosystem):
            return [f"{path}: downgrades a pin"]
    except UnorderedVersion as err:
        return [f"{path}: cannot order version {err}; a person must merge this"]
    return []


def _pair_problems(
    loc: Location,
    path: str,
    pair: tuple[str, str],
    ecosystem: str,
) -> list[str]:
    """Return why one removed/added line pair is not a pin swap."""
    old, new = pair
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
        # URL versions cannot be ordered (#1971): outside lock files a URL
        # never changes, so https://x/v2.0.0/bin -> .../v1.0.0/bin fails.
        if URL.findall(old) != URL.findall(new):
            return [f"{path}: changes a URL; a person must merge this"]
        same = normalize(old) == normalize(new)
    if old == new or not same:
        return [f"{path}: changes more than version or digest tokens"]
    if loc.needle is not None and (loc.needle not in old or loc.needle not in new):
        return [f"{path}: changes a line that is not its managed pin"]
    return _order_problems(path, old, new, ecosystem)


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
