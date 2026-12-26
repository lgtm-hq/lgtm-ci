# SPDX-License-Identifier: MIT
"""Read and validate the inputs of the release channel check (#1937).

Every value arrives through the environment and ends up in a registry URL, a
Markdown table or a step output, so each one is matched in full against the
shape its registry allows before anything is fetched. A flag, a path, a URL or
a line break never matches.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from release_channel_text import quoted
from release_channel_versions import valid_version, without_v

RELEASE_GATE = "release-gate"
AUDIT = "audit"

PYPI = "pypi"
NPM = "npm"
RELEASE_ASSETS = "release-assets"
HOMEBREW = "homebrew"
GHCR = "ghcr"
CHANNEL_KINDS = (PYPI, NPM, RELEASE_ASSETS, HOMEBREW, GHCR)

_DOTTED = re.compile(r"[vV]?[0-9]+\.[0-9].*")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/(?!\.\.?$)[A-Za-z0-9._-]+")
_PYPI_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
_NPM_NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~][a-z0-9._~-]*")
_NPM_TAG = re.compile(r"[A-Za-z][A-Za-z0-9._-]*")
_ASSET_NAME = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9._+-]|\{version\})*")
_FORMULA = re.compile(r"[a-z0-9][a-z0-9+_.@-]*")
_IMAGE_PART = r"[a-z0-9]+(?:[._-]+[a-z0-9]+)*"
_IMAGE = re.compile(rf"(?:ghcr\.io/)?{_IMAGE_PART}(?:/{_IMAGE_PART})+")
_WORKFLOW = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*\.ya?ml")
_JOB_PREFIX = re.compile(r"[^\x00-\x1f\x7f]{0,100}")
_MAX_NAME = 214
#: Minutes of the job left for setup and the last round of requests.
_JOB_MARGIN_MINUTES = 5


class ConfigError(ValueError):
    """An input that is missing, malformed or out of range."""


@dataclass(frozen=True)
class Config:  # pylint: disable=too-many-instance-attributes
    """Validated inputs of one run.

    Attributes:
        mode: ``release-gate`` or ``audit``.
        repository: Repository whose release is checked, as ``owner/name``.
        expected: Version every channel must show, or None for newest wins.
        pypi_packages: PyPI project names.
        npm_packages: npm package names.
        npm_dist_tag: Dist-tag compared for every npm package.
        release_assets: Asset names, ``{version}`` standing for the version.
        homebrew_formulas: Formula names in the tap.
        tap_repository: The Homebrew tap, as ``owner/name``.
        ghcr_images: Image names without the registry host.
        ghcr_check_latest: Also compare the ``latest`` digest.
        prerelease_channels: Channel kinds prereleases publish to.
        settle_minutes: Audit: age under which a new version may still lag.
        release_workflow: Audit: workflow whose unfinished run excuses lag.
        npm_job_prefix: Audit: npm job that must not be waited for silently.
        poll_timeout_seconds: Release gate: how long to wait for the channels.
        poll_interval_seconds: Release gate: pause between two rounds.
    """

    mode: str
    repository: str
    expected: str | None
    pypi_packages: tuple[str, ...]
    npm_packages: tuple[str, ...]
    npm_dist_tag: str
    release_assets: tuple[str, ...]
    homebrew_formulas: tuple[str, ...]
    tap_repository: str
    ghcr_images: tuple[str, ...]
    ghcr_check_latest: bool
    prerelease_channels: frozenset[str]
    settle_minutes: int
    release_workflow: str
    npm_job_prefix: str
    poll_timeout_seconds: int
    poll_interval_seconds: int


def _text(env: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> str:
    """Return one optional value, or fail unless ``pattern`` matches all of it."""
    value = env.get(name, "").strip()
    if value and not pattern.fullmatch(value):
        raise ConfigError(f"{name}: {quoted(value)} is not allowed")
    return value


def _names(
    env: Mapping[str, str],
    name: str,
    pattern: re.Pattern[str],
) -> tuple[str, ...]:
    """Return a whitespace-separated list without repeats, each entry checked."""
    entries = tuple(dict.fromkeys(env.get(name, "").split()))
    for entry in entries:
        if len(entry) > _MAX_NAME or not pattern.fullmatch(entry):
            raise ConfigError(f"{name}: {quoted(entry)} is not allowed")
    return entries


def _number(
    env: Mapping[str, str],
    name: str,
    *,
    default: int,
    low: int,
    high: int,
) -> int:
    """Return a whole number between ``low`` and ``high``."""
    text = env.get(name, "").strip() or str(default)
    if not re.fullmatch(r"[0-9]{1,6}", text) or not low <= int(text) <= high:
        raise ConfigError(
            f"{name}: {quoted(text)} is not a number from {low} to {high}",
        )
    return int(text)


def _flag(env: Mapping[str, str], name: str) -> bool:
    """Return a boolean workflow input."""
    text = env.get(name, "").strip() or "false"
    if text not in ("true", "false"):
        raise ConfigError(f"{name}: {quoted(text)} is not true or false")
    return text == "true"


def _expected(env: Mapping[str, str]) -> str | None:
    """Return the expected version without a leading ``v``, or None."""
    value = _text(env, "EXPECTED_VERSION", _DOTTED)
    if value and not valid_version(value):
        # Guessing here would read it as a prerelease and skip channels.
        raise ConfigError(
            f"EXPECTED_VERSION: {quoted(value)} is not a SemVer or PEP 440 version",
        )
    return without_v(value) or None


def _check_combination(config: Config, *, job_minutes: int) -> None:
    """Reject inputs that are valid alone but cannot reach a verdict together."""
    reports_version = (
        config.pypi_packages
        or config.npm_packages
        or config.release_assets
        or config.homebrew_formulas
    )
    if not reports_version and not config.ghcr_images:
        raise ConfigError("no channel is configured; set at least one channel input")
    if config.homebrew_formulas and not config.tap_repository:
        raise ConfigError("TAP_REPOSITORY is required with TAP_FORMULAS")
    if config.expected is None:
        if config.mode == RELEASE_GATE:
            # Newest-wins would pass while all channels show the last release.
            raise ConfigError("EXPECTED_VERSION is required in release-gate mode")
        if not reports_version:
            raise ConfigError("GHCR_IMAGES alone needs EXPECTED_VERSION")
    if config.mode == RELEASE_GATE:
        poll_minutes = config.poll_timeout_seconds // 60
        if poll_minutes + _JOB_MARGIN_MINUTES > job_minutes:
            raise ConfigError(
                f"POLL_TIMEOUT_MINUTES ({poll_minutes}) must be at least "
                f"{_JOB_MARGIN_MINUTES} below timeout-minutes ({job_minutes})",
            )


def load_config(env: Mapping[str, str]) -> Config:
    """Read every input from ``env``.

    Args:
        env: The process environment.

    Returns:
        The validated configuration.

    Raises:
        ConfigError: When an input is missing, malformed or out of range.
    """
    mode = env.get("CHECK_MODE", "").strip()
    if mode not in (RELEASE_GATE, AUDIT):
        raise ConfigError(
            f"CHECK_MODE: {quoted(mode)} is not {RELEASE_GATE} or {AUDIT}",
        )
    repository = _text(env, "GITHUB_REPOSITORY", _REPOSITORY)
    if not repository:
        raise ConfigError("GITHUB_REPOSITORY is required")
    prerelease = frozenset(env.get("PRERELEASE_CHANNELS", "").split())
    if unknown := sorted(prerelease.difference(CHANNEL_KINDS)):
        raise ConfigError(
            f"PRERELEASE_CHANNELS: {quoted(unknown[0])} is not one of "
            + ", ".join(CHANNEL_KINDS),
        )
    images = _names(env, "GHCR_IMAGES", _IMAGE)
    minutes = _number(env, "POLL_TIMEOUT_MINUTES", default=30, low=1, high=330)
    config = Config(
        mode=mode,
        repository=repository,
        expected=_expected(env),
        pypi_packages=_names(env, "PYPI_PACKAGES", _PYPI_NAME),
        npm_packages=_names(env, "NPM_PACKAGES", _NPM_NAME),
        npm_dist_tag=_text(env, "NPM_DIST_TAG", _NPM_TAG) or "latest",
        release_assets=_names(env, "RELEASE_ASSETS", _ASSET_NAME),
        homebrew_formulas=_names(env, "TAP_FORMULAS", _FORMULA),
        tap_repository=_text(env, "TAP_REPOSITORY", _REPOSITORY),
        ghcr_images=tuple(dict.fromkeys(i.removeprefix("ghcr.io/") for i in images)),
        ghcr_check_latest=_flag(env, "GHCR_CHECK_LATEST"),
        prerelease_channels=prerelease,
        settle_minutes=_number(
            env,
            "SETTLE_MINUTES",
            default=120,
            low=0,
            high=43200,
        ),
        release_workflow=_text(env, "RELEASE_WORKFLOW", _WORKFLOW),
        npm_job_prefix=_text(env, "NPM_JOB_PREFIX", _JOB_PREFIX).lower(),
        poll_timeout_seconds=minutes * 60,
        poll_interval_seconds=_number(
            env,
            "POLL_INTERVAL_SECONDS",
            default=60,
            low=10,
            high=3600,
        ),
    )
    _check_combination(
        config,
        job_minutes=_number(
            env,
            "JOB_TIMEOUT_MINUTES",
            default=45,
            low=1,
            high=360,
        ),
    )
    return config
