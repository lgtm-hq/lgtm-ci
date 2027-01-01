#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Send a request to the GitHub server this run is on, with its token (#2183).

``gh`` is started through ``lib/github/run-gh``. This is for what does not use ``gh``:
``api_url`` for a request with the token, ``url`` for a link. At a terminal
``GITHUB_SERVER_URL`` is not set, and both are those of github.com.

What github.com holds for everybody is read with ``public``: on github.com with ``gh``
and the token of the run, as always, and from any other server without a token.
``action`` does so for an action that the own server does not have, and only for a
repository this library uses itself: the name of any other can be a secret.

Usage: github_host.py {public|action} ENDPOINT

Standard library only.
"""

from __future__ import annotations

import http.client
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

GITHUB = str(Path(__file__).resolve().parent / "github")
if GITHUB not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, GITHUB)
# pylint: disable-next=wrong-import-position
from gh_launcher import launcher  # noqa: E402

PUBLIC = "https://github.com"
SECONDS = 30
#: The actions this library pins, which are public.
ACTIONS = frozenset(
    [
        "actions/attest",
        "actions/attest-build-provenance",
        "actions/cache",
        "actions/checkout",
        "actions/configure-pages",
        "actions/create-github-app-token",
        "actions/dependency-review-action",
        "actions/deploy-pages",
        "actions/download-artifact",
        "actions/labeler",
        "actions/setup-node",
        "actions/upload-artifact",
        "actions/upload-pages-artifact",
        "amannn/action-semantic-pull-request",
        "anchore/sbom-action",
        "anchore/scan-action",
        "aquasecurity/trivy-action",
        "astral-sh/setup-uv",
        "docker/build-push-action",
        "docker/login-action",
        "docker/metadata-action",
        "docker/setup-buildx-action",
        "docker/setup-qemu-action",
        "dorny/paths-filter",
        "dtolnay/rust-toolchain",
        "github/codeql-action",
        "lgtm-hq/lgtm-ci",
        "lycheeverse/lychee-action",
        "ossf/scorecard-action",
        "oven-sh/setup-bun",
        "pnpm/action-setup",
        "ruby/setup-ruby",
        "rubygems/configure-rubygems-credentials",
        "sigstore/cosign-installer",
        "step-security/harden-runner",
    ]
)


def url() -> str:
    """Return the address of the run's server.

    Raises:
        ValueError: When it is no plain address. The token of another server must not go
            to github.com instead.
    """
    address = os.environ.get("GITHUB_SERVER_URL") or PUBLIC
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+/?", address):
        raise ValueError("GITHUB_SERVER_URL is not https:// and a host name")
    return address.rstrip("/")


def api_url() -> str:
    """Return the address of the REST API of the run's server."""
    address = url()
    if address == PUBLIC or address.endswith(".ghe.com"):
        return address.replace("https://", "https://api.", 1)
    return f"{address}/api/v3"


def own(endpoint: str, token: str, accept: str = "json") -> tuple[int, bytes]:
    """Return the status and the body of an answer of the run's server.

    It needs no ``gh``, and the token is not handed on to another server. What may pass
    is asked up to three times, within about half a minute.

    Args:
        endpoint: The path below the address of the API.
        token: The token of the run.
        accept: "json", or "raw" for the content of a file.

    Returns:
        The status, 0 when there was no answer, and the body.
    """
    request = urllib.request.Request(
        f"{api_url()}/{endpoint}",
        headers={
            "User-Agent": "github-host",
            "Accept": f"application/vnd.github{'.raw' if accept == 'raw' else ''}+json",
        },
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    status = 0
    for wait in (2, 5, 0):
        try:
            opener = urllib.request.build_opener()
            with opener.open(request, timeout=8) as answer:
                return answer.status, bytes(answer.read())
        except urllib.error.HTTPError as error:
            status = error.code
            if status < 500 and status != 429:
                break
        except (OSError, http.client.HTTPException):
            status = 0
        time.sleep(wait)
    return status, b""


def public(endpoint: str, seconds: float = SECONDS) -> bytes:
    """Return what github.com answers everybody.

    Args:
        endpoint: The path of the API.
        seconds: The longest wait for the server; never more than ``SECONDS``.

    Raises:
        OSError: When github.com does not answer the request.
        subprocess.CalledProcessError: The same, on a run of github.com.
    """
    if url() == PUBLIC:
        command = [launcher(), "api", endpoint]
        return subprocess.run(command, check=True, stdout=subprocess.PIPE).stdout
    request = urllib.request.Request(
        f"https://api.github.com/{endpoint}",
        headers={"User-Agent": "github-host", "Accept": "application/vnd.github+json"},
    )
    opener = urllib.request.build_opener()
    with opener.open(request, timeout=min(seconds, SECONDS)) as answer:
        return bytes(answer.read())


def may_ask(endpoint: str) -> None:
    """Return when github.com may be asked about an action the own server lacks.

    Raises:
        LookupError: When github.com is not asked. It says so, unless the server of the
            run is github.com and has answered already.
    """
    if url() == PUBLIC:
        raise LookupError
    name = "/".join(endpoint.split("/")[1:3])
    if name.lower() not in ACTIONS:
        raise LookupError(
            f"{name}: not found on this server, and not asked on github.com"
        )


def action(endpoint: str) -> bytes:
    """Return what github.com says about an action the own server does not have.

    Raises:
        LookupError: As ``may_ask``.
    """
    may_ask(endpoint)
    return public(endpoint)


def main(argv: list[str]) -> int:
    """Print one answer; exit 1 when there is none."""
    ask = {"public": public, "action": action}.get(argv[0] if argv else "")
    if len(argv) != 2 or ask is None:
        print("usage: github_host.py {public|action} ENDPOINT", file=sys.stderr)
        return 2
    try:
        sys.stdout.buffer.write(ask(argv[1]))
    except LookupError as error:
        print(*error.args, sep="\n", end="\n" if error.args else "", file=sys.stderr)
        return 1
    except (
        OSError,
        ValueError,
        http.client.HTTPException,
        subprocess.CalledProcessError,
    ) as error:
        # An answer can quote anything, so only the kind of error is said.
        print(f"github.com gave no answer: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
