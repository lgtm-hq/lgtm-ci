# SPDX-License-Identifier: MIT
"""Ask each release channel which version it shows (#1937).

``observe`` answers what a channel shows now, ``check`` whether it shows the
expected version. Ported from the version-skew script this check replaces;
its rules for reading a Homebrew formula and ordering versions are kept.
"""

from __future__ import annotations

import re
import sys
import urllib.parse
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# pylint: disable=wrong-import-position
from release_channel_config import (  # noqa: E402
    GHCR,
    HOMEBREW,
    NPM,
    PYPI,
    RELEASE_ASSETS,
    VERSION,
    Config,
)
from release_channel_http import (  # noqa: E402
    GITHUB_API,
    Fetcher,
    NotFound,
    Unreachable,
    fetch_object,
    rows,
    table,
)
from release_channel_versions import (  # noqa: E402
    is_prerelease,
    same_version,
    version_key,
)

_MANIFEST_TYPES = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ),
)
_FORMULA_VERSION = re.compile(r'^\s*version\s+"([^"]+)"', re.MULTILINE)
_FORMULA_SDIST = re.compile(
    r'^\s*url\s+"https://files\.pythonhosted\.org/packages/[0-9a-f/]+/'
    r'([A-Za-z0-9._-]+)-(\d[^-/"]*)\.tar\.gz"',
    re.MULTILINE,
)


class Target(NamedTuple):
    """One thing to look up: a channel kind and the name within it."""

    kind: str
    name: str

    @property
    def label(self) -> str:
        """Return the channel name shown in the table."""
        if self.kind == RELEASE_ASSETS:
            return "GitHub release"
        title = {PYPI: "PyPI", NPM: "npm", HOMEBREW: "Homebrew", GHCR: "GHCR"}
        return f"{title[self.kind]} `{self.name}`"


class Observation(NamedTuple):
    """The version a channel shows, and when it appeared if known."""

    version: str
    published_at: datetime | None = None


@dataclass(frozen=True)
class ChannelState:
    """The verdict on one channel.

    Attributes:
        target: What was looked up.
        version: The version it shows, when it shows one.
        published_at: When that version appeared, when known.
        problem: What is definitely wrong (behind, ahead or missing).
        error: Why the channel gave no usable answer.
        skipped: Whether prereleases do not publish here.
    """

    target: Target
    version: str | None = None
    published_at: datetime | None = None
    problem: str | None = None
    error: str | None = None
    skipped: bool = False

    @property
    def settled(self) -> bool:
        """Return whether nothing is wrong or unknown."""
        return self.problem is None and self.error is None


def _timestamp(value: object) -> datetime | None:
    """Parse an ISO 8601 time, or return None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _readable(value: object, source: str) -> str:
    """Return a version read from a registry; anything else is no answer."""
    text = value.strip().lstrip("vV") if isinstance(value, str) else ""
    if not VERSION.fullmatch(text):
        raise Unreachable(f"no readable version in {source}")
    return text


def _pypi(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the version PyPI shows for a project."""
    del config
    payload = fetch_object(fetcher, f"https://pypi.org/pypi/{_pypi_name(name)}/json")
    version = _readable(table(payload, "info").get("version"), "info.version")
    files = payload.get("urls")
    stamps = [
        stamp
        for entry in (files if isinstance(files, list) else [])
        if isinstance(entry, dict)
        and (stamp := _timestamp(entry.get("upload_time_iso_8601")))
    ]
    return Observation(version, min(stamps, default=None))


def _pypi_name(name: str) -> str:
    """Return the normalised project name, which PyPI serves without redirect."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _pypi_prerelease(name: str, expected: str, fetcher: Fetcher) -> ChannelState:
    """Look a prerelease up in the full list: ``info.version`` never shows it."""
    target = Target(PYPI, name)
    payload = fetch_object(
        fetcher,
        f"https://pypi.org/simple/{_pypi_name(name)}/",
        {"Accept": "application/vnd.pypi.simple.v1+json"},
    )
    versions = payload.get("versions")
    if not isinstance(versions, list):
        raise Unreachable("the response has no versions list")
    if any(isinstance(v, str) and same_version(v, expected) for v in versions):
        return ChannelState(target, version=expected)
    return ChannelState(target, problem=f"{expected} is not published")


def _npm(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the version an npm dist-tag points at."""
    url = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}"
    payload = fetch_object(fetcher, url)
    tag = config.npm_dist_tag
    version = _readable(table(payload, "dist-tags").get(tag), f"dist-tags.{tag}")
    return Observation(version, _timestamp(table(payload, "time").get(version)))


def formula_version(
    body: str,
    source_repository: str,
    pypi_packages: tuple[str, ...] = (),
) -> str | None:
    """Read the version a Homebrew formula installs.

    The tag in the first release-asset ``url`` of ``source_repository`` wins.
    An explicit ``version`` line comes next (``brew audit --strict`` rejects
    it beside such a url), then the sdist ``url`` of one of ``pypi_packages``.
    Release and sdist urls of anything else are pinned resources and never
    count.

    Args:
        body: The formula source.
        source_repository: Repository whose release the formula installs.
        pypi_packages: PyPI projects the same release publishes.

    Returns:
        The version, or None when the formula shows none of these.
    """
    # Only owner/name compares case-insensitively, as on GitHub.
    release_url = re.compile(
        rf'^\s*url\s+"https://github\.com/(?i:{re.escape(source_repository)})/'
        r'releases/download/v?([^/"]+)/[^"]+"',
        re.MULTILINE,
    )
    match = release_url.search(body) or _FORMULA_VERSION.search(body)
    if match:
        return match[1].strip()
    own = {_pypi_name(name) for name in pypi_packages}
    for name, version in _FORMULA_SDIST.findall(body):
        if _pypi_name(name) in own:
            return str(version)
    return None


def _homebrew(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the version of a formula on the tap's default branch."""
    repo_url = f"{GITHUB_API}/repos/{config.tap_repository}"
    path = f"Formula/{urllib.parse.quote(name)}.rb"
    try:
        body = fetcher(
            f"{repo_url}/contents/{path}",
            {"Accept": "application/vnd.github.raw+json"},
        ).body
    except NotFound:
        # GitHub also answers 404 for a repository the token cannot read.
        try:
            fetcher(repo_url)
        except NotFound as exc:
            raise Unreachable("the tap does not exist or is not readable") from exc
        raise
    return Observation(
        _readable(
            formula_version(body, config.repository, config.pypi_packages),
            f"{name}.rb",
        ),
    )


def _latest_release(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the repository's latest published release."""
    del name
    url = f"{GITHUB_API}/repos/{config.repository}/releases/latest"
    payload = fetch_object(fetcher, url)
    return Observation(
        _readable(payload.get("tag_name"), "tag_name"),
        _timestamp(payload.get("published_at")),
    )


_OBSERVERS: dict[str, Callable[[Config, str, Fetcher], Observation]] = {
    PYPI: _pypi,
    NPM: _npm,
    RELEASE_ASSETS: _latest_release,
    HOMEBREW: _homebrew,
}


def _check_release(config: Config, expected: str, fetcher: Fetcher) -> ChannelState:
    """Check that the version's release holds every expected asset."""
    target = Target(RELEASE_ASSETS, "")
    url = f"{GITHUB_API}/repos/{config.repository}/releases/tags/v{expected}"
    try:
        payload = fetch_object(fetcher, urllib.parse.quote(url, safe=":/"))
    except NotFound:
        return ChannelState(target, problem=f"no published release v{expected}")
    present = {
        asset.get("name")
        for asset in rows(payload, "assets")
        if asset.get("state") == "uploaded"
    }
    wanted = [name.replace("{version}", expected) for name in config.release_assets]
    absent = [name for name in wanted if name not in present]
    return ChannelState(
        target,
        version=expected,
        published_at=_timestamp(payload.get("published_at")),
        problem=f"missing assets: {', '.join(absent)}" if absent else None,
    )


def _check_image(
    config: Config,
    image: str,
    expected: str,
    fetcher: Fetcher,
) -> ChannelState:
    """Check a public GHCR image's version tag, and optionally ``latest``."""
    target = Target(GHCR, image)
    scope = f"service=ghcr.io&scope=repository:{image}:pull"
    # Anonymous: GHCR answers 403 for an image that is private or absent.
    token = fetch_object(fetcher, f"https://ghcr.io/token?{scope}").get("token")
    if not isinstance(token, str) or not token:
        raise Unreachable("GHCR issued no pull token")

    def digest(tag: str) -> str:
        """Return the digest of the index or manifest behind ``tag``."""
        response = fetcher(
            f"https://ghcr.io/v2/{image}/manifests/{urllib.parse.quote(tag)}",
            {"Authorization": f"Bearer {token}", "Accept": _MANIFEST_TYPES},
        )
        value = response.headers.get("Docker-Content-Digest")
        if not value:
            raise Unreachable("GHCR sent no manifest digest")
        return str(value)

    try:
        released = digest(expected)
    except NotFound:
        return ChannelState(target, problem=f"no tag {expected}")
    problem = None
    if config.ghcr_check_latest and not is_prerelease(expected):
        try:
            if digest("latest") != released:
                problem = f"latest is not the {expected} image"
        except NotFound:
            problem = "no tag latest"
    return ChannelState(target, version=expected, problem=problem)


def targets(config: Config) -> Iterator[Target]:
    """Yield every configured channel, in table order."""
    yield from (Target(PYPI, name) for name in config.pypi_packages)
    yield from (Target(NPM, name) for name in config.npm_packages)
    if config.release_assets:
        yield Target(RELEASE_ASSETS, "")
    yield from (Target(HOMEBREW, name) for name in config.homebrew_formulas)
    yield from (Target(GHCR, name) for name in config.ghcr_images)


def observe(target: Target, config: Config, fetcher: Fetcher) -> ChannelState | None:
    """Return the version a channel shows now, or None if its kind shows none."""
    if target.kind not in _OBSERVERS:
        return None
    try:
        seen = _OBSERVERS[target.kind](config, target.name, fetcher)
    except NotFound:
        return ChannelState(target, problem="not found")
    except Unreachable as exc:
        return ChannelState(target, error=str(exc))
    return ChannelState(target, version=seen.version, published_at=seen.published_at)


def _look_up(
    target: Target,
    config: Config,
    expected: str,
    fetcher: Fetcher,
) -> ChannelState:
    """Compare one channel with ``expected`` in the way its kind allows."""
    if target.kind == RELEASE_ASSETS:
        return _check_release(config, expected, fetcher)
    if target.kind == GHCR:
        return _check_image(config, target.name, expected, fetcher)
    if target.kind == PYPI and is_prerelease(expected):
        return _pypi_prerelease(target.name, expected, fetcher)
    seen = _OBSERVERS[target.kind](config, target.name, fetcher)
    problem = None
    if not same_version(seen.version, expected):
        older = version_key(seen.version) < version_key(expected)
        problem = f"{'behind' if older else 'ahead'}, expected {expected}"
    return ChannelState(
        target,
        version=seen.version,
        published_at=seen.published_at,
        problem=problem,
    )


def check(
    target: Target,
    config: Config,
    expected: str,
    fetcher: Fetcher,
) -> ChannelState:
    """Return whether one channel shows ``expected``.

    Args:
        target: The channel to look up.
        config: The run's configuration.
        expected: Version the channel must show.
        fetcher: Reader to use.

    Returns:
        The channel's state.
    """
    if is_prerelease(expected) and target.kind not in config.prerelease_channels:
        return ChannelState(target, skipped=True)
    try:
        return _look_up(target, config, expected, fetcher)
    except NotFound:
        return ChannelState(target, problem=f"not found, expected {expected}")
    except Unreachable as exc:
        return ChannelState(target, error=str(exc))
