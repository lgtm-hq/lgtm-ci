# SPDX-License-Identifier: MIT
"""Stubbed registries for the release channel check tests (#1937)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, TypeAlias

RELEASE_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts/ci/release"
if str(RELEASE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(RELEASE_SCRIPTS))

# pylint: disable=wrong-import-position
from release_channel_config import Config, load_config  # noqa: E402
from release_channel_http import NotFound, Response, Unreachable  # noqa: E402

REPO = "example/tool"
TAP = "example/homebrew-tap"
PUBLISHED = "2026-01-01T00:00:00Z"
API = f"https://api.github.com/repos/{REPO}"
PYPI_URL = "https://pypi.org/pypi/tool/json"
SIMPLE_URL = "https://pypi.org/simple/tool/"
NPM_URL = "https://registry.npmjs.org/@example%2Ftool"
FORMULA_URL = f"https://api.github.com/repos/{TAP}/contents/Formula/tool.rb"
TAP_URL = f"https://api.github.com/repos/{TAP}"
LATEST_RELEASE_URL = f"{API}/releases/latest"
RUNS_URL = f"{API}/actions/workflows/publish.yml/runs?per_page=100&page=1"
JOBS_URL = f"{API}/actions/runs/7/jobs?per_page=100&page=1"
GHCR_TOKEN_URL = (
    "https://ghcr.io/token?service=ghcr.io&scope=repository:example/tool:pull"
)

Reply: TypeAlias = Response | Exception
Replies: TypeAlias = dict[str, Reply]

#: Every channel, configured for the stubs below.
ENV = {
    "CHECK_MODE": "audit",
    "GITHUB_REPOSITORY": REPO,
    "PYPI_PACKAGES": "tool",
    "NPM_PACKAGES": "@example/tool",
    "RELEASE_ASSETS": "tool-{version}.tar.gz SHA256SUMS",
    "TAP_FORMULAS": "tool",
    "TAP_REPOSITORY": TAP,
    "GHCR_IMAGES": "ghcr.io/example/tool",
    "GHCR_CHECK_LATEST": "true",
    "PRERELEASE_CHANNELS": "pypi release-assets ghcr",
}


def body(payload: object) -> Response:
    """Return a JSON answer."""
    return Response(json.dumps(payload), {})


def pypi(version: str) -> Response:
    """Return PyPI's project document."""
    files = [{"upload_time_iso_8601": PUBLISHED}]
    return body({"info": {"version": version}, "urls": files})


def npm(version: str, *, tag: str = "latest", **tags: str) -> Response:
    """Return an npm packument with ``tag`` (and ``tags``) set."""
    return body({"dist-tags": {**tags, tag: version}, "time": {version: PUBLISHED}})


def formula(version: str) -> Response:
    """Return a formula that installs a release asset of the repository."""
    url = f"https://github.com/{REPO}/releases/download/v{version}/tool-macos-arm64"
    return Response(f'class Tool < Formula\n  url "{url}"\nend\n', {})


def release(version: str, assets: list[str] | None = None) -> Response:
    """Return a GitHub release holding ``assets``."""
    names = [f"tool-{version}.tar.gz", "SHA256SUMS"] if assets is None else assets
    return body(
        {
            "tag_name": f"v{version}",
            "published_at": PUBLISHED,
            "assets": [{"name": name, "state": "uploaded"} for name in names],
        },
    )


def release_url(version: str) -> str:
    """Return the API URL of one version's release."""
    return f"{API}/releases/tags/v{version}"


def manifest_url(tag: str) -> str:
    """Return the GHCR manifest URL of one tag."""
    return f"https://ghcr.io/v2/example/tool/manifests/{tag}"


def digest(value: str) -> Response:
    """Return a manifest answer with a content digest."""
    return Response("{}", {"Docker-Content-Digest": f"sha256:{value}"})


def runs(*entries: Mapping[str, Any]) -> Response:
    """Return a workflow run listing."""
    return body({"workflow_runs": list(entries)})


def registries(version: str = "1.2.3") -> Replies:
    """Return answers in which every channel shows ``version``."""
    return {
        PYPI_URL: pypi(version),
        NPM_URL: npm(version),
        LATEST_RELEASE_URL: release(version),
        release_url(version): release(version),
        FORMULA_URL: formula(version),
        TAP_URL: body({"full_name": TAP}),
        GHCR_TOKEN_URL: body({"token": "anonymous"}),
        manifest_url(version): digest("a"),
        manifest_url("latest"): digest("a"),
    }


def stub(replies: Mapping[str, Reply]) -> Callable[..., Response]:
    """Return a fetcher over ``replies``; any other URL is not found."""

    def fetcher(
        url: str,
        headers: Mapping[str, str] | None = None,
        *,
        timeout: float = 0,
    ) -> Response:
        """Answer one read."""
        del headers, timeout
        reply = replies.get(url, NotFound("HTTP 404"))
        if isinstance(reply, Exception):
            raise reply
        return reply

    return fetcher


def down() -> Unreachable:
    """Return the failure of a registry that is not answering."""
    return Unreachable("HTTP 503")


def config(**overrides: str) -> Config:
    """Return the configuration of every channel, with ``overrides``."""
    return load_config({**ENV, **overrides})
