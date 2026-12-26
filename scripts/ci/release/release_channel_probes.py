# SPDX-License-Identifier: MIT
"""Ask each release channel which version it shows (#1937).

``observe`` answers what a channel shows now, ``check`` whether it shows the
expected version. Ported from the version-skew script this check replaces;
its rules for ordering versions are kept.
"""

from __future__ import annotations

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
    Config,
)
from release_channel_formula import formula_versions, pypi_name  # noqa: E402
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
    valid_version,
    version_key,
    without_v,
)

_MANIFEST_TYPES = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ),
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
    """What a channel shows.

    Attributes:
        version: The version, the newest one if its platforms differ.
        published_at: When it appeared, when known.
        split: Every version shown, oldest first, if its platforms differ.
    """

    version: str
    published_at: datetime | None = None
    split: tuple[str, ...] = ()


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
    text = value.strip() if isinstance(value, str) else ""
    # Validated before the v is removed: vv1.2.3 must not pass as v1.2.3.
    if not valid_version(text):
        raise Unreachable(f"no readable version in {source}")
    return str(without_v(text))


def _pypi(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the version PyPI shows for a project."""
    del config
    payload = fetch_object(fetcher, f"https://pypi.org/pypi/{pypi_name(name)}/json")
    version = _readable(table(payload, "info").get("version"), "info.version")
    files = payload.get("urls")
    stamps = [
        stamp
        for entry in (files if isinstance(files, list) else [])
        if isinstance(entry, dict)
        and (stamp := _timestamp(entry.get("upload_time_iso_8601")))
    ]
    return Observation(version, min(stamps, default=None))


def _pypi_prerelease(name: str, expected: str, fetcher: Fetcher) -> ChannelState:
    """Look a prerelease up in the full list: ``info.version`` never shows it."""
    target = Target(PYPI, name)
    payload = fetch_object(
        fetcher,
        f"https://pypi.org/simple/{pypi_name(name)}/",
        {"Accept": "application/vnd.pypi.simple.v1+json"},
    )
    versions = payload.get("versions")
    if not isinstance(versions, list):
        raise Unreachable("the response has no versions list")
    if any(isinstance(v, str) and same_version(v, expected) for v in versions):
        return ChannelState(target, version=expected)
    return ChannelState(target, problem=f"{expected} is not published")


def _npm(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the version an npm dist-tag points at.

    Raises:
        NotFound: When the package's dist-tags lack this one.
    """
    url = f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}"
    payload = fetch_object(fetcher, url)
    tag, tags = config.npm_dist_tag, payload.get("dist-tags")
    # An empty table is an answer; a missing or malformed one is not.
    if isinstance(tags, dict) and tag not in tags:
        raise NotFound(f"no dist-tag {tag}")
    version = _readable(table(payload, "dist-tags").get(tag), f"dist-tags.{tag}")
    return Observation(version, _timestamp(table(payload, "time").get(version)))


def _homebrew(config: Config, name: str, fetcher: Fetcher) -> Observation:
    """Read the versions of a formula on the tap's default branch."""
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
    shown = formula_versions(body, config.repository, config.pypi_packages)
    versions = sorted(
        (_readable(version, f"{name}.rb") for version in shown or (None,)),
        key=version_key,
    )
    differ = not same_version(versions[0], versions[-1])
    return Observation(versions[-1], split=tuple(versions) if differ else ())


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
    try:
        token = fetch_object(fetcher, f"https://ghcr.io/token?{scope}").get("token")
    except NotFound as exc:
        raise Unreachable(f"the GHCR token endpoint answered {exc}") from exc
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
    except NotFound as exc:
        return ChannelState(target, problem=f"not found ({exc})")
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
    if seen.split:
        problem = f"platforms differ: {', '.join(seen.split)}; expected {expected}"
    elif not same_version(seen.version, expected):
        older = version_key(seen.version) < version_key(expected)
        problem = f"{'behind' if older else 'ahead'}, expected {expected}"
    return ChannelState(
        target,
        version=seen.version,
        published_at=seen.published_at,
        problem=problem,
    )


def skips(target: Target, config: Config, version: str) -> bool:
    """Return whether ``version`` is a prerelease this channel does not get."""
    return target.kind not in config.prerelease_channels and is_prerelease(version)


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
    if skips(target, config, expected):
        return ChannelState(target, skipped=True)
    try:
        return _look_up(target, config, expected, fetcher)
    except NotFound as exc:
        return ChannelState(target, problem=f"not found ({exc}), expected {expected}")
    except Unreachable as exc:
        return ChannelState(target, error=str(exc))
