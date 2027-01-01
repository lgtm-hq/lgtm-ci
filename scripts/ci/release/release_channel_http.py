# SPDX-License-Identifier: MIT
"""HTTPS reads for the release channel check (#1937), standard library only.

A read ends in one of three ways, and the difference is the point: a body, a
definite "not there" (:class:`NotFound`), or :class:`Unreachable` when the
registry gave no usable answer. Only the second may count against a channel.
"""

from __future__ import annotations

import http.client
import importlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Any, NamedTuple, Protocol

HERE = Path(__file__).resolve().parent
for _path in (HERE.parent / "lib", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# pylint: disable-next=wrong-import-position
from release_channel_text import plain  # noqa: E402

network_detail = importlib.import_module("workflow_command").network_detail

github_host: Any = importlib.import_module("github_host")
#: Of the run's own server, the only one that gets the token.
GITHUB_API = github_host.api_url()
TIMEOUT_SECONDS = 30.0


class Unreachable(Exception):
    """The registry gave no usable answer, so nothing is known."""


class NotFound(Exception):
    """The registry answered that the resource does not exist."""


class Response(NamedTuple):
    """A successful read."""

    body: str
    headers: Mapping[str, str]


class Fetcher(Protocol):  # pylint: disable=too-few-public-methods
    """Callable that reads one URL."""

    def __call__(
        self,
        url: str,
        headers: Mapping[str, str] | None = None,
        *,
        timeout: float = TIMEOUT_SECONDS,
    ) -> Response:
        """Return the response to a GET of ``url``."""


class SameHostRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects on one host only: urllib re-sends the token header."""

    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Refuse a redirect that leaves the host or HTTPS."""
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc) != (new.scheme, new.netloc):
            raise Unreachable(f"HTTP {code}: redirected to another host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Deadline(urllib.request.BaseHandler):
    """Give each request of one read, redirects included, only the time left.

    Args:
        seconds: Time limit of the read, from now.
    """

    def __init__(self, seconds: float) -> None:
        self._end = time.monotonic() + seconds

    def https_request(self, req: urllib.request.Request) -> urllib.request.Request:
        """Limit ``req`` to the time left; urllib calls this before every send."""
        left = self._end - time.monotonic()
        if left <= 0:
            raise Unreachable("the time limit passed first")
        req.timeout = left
        return req


def _reason(exc: Exception, detail: object) -> str:
    """Describe a transport error in characters safe for Markdown and logs."""
    return f"{type(exc).__name__}: {plain(network_detail(str(detail)))}"


def fetch(
    url: str,
    headers: Mapping[str, str] | None = None,
    *,
    timeout: float = TIMEOUT_SECONDS,
) -> Response:
    """GET ``url`` and return its body and headers.

    Args:
        url: Absolute ``https://`` URL.
        headers: Extra request headers.
        timeout: Seconds the server may stay silent, capped at
            ``TIMEOUT_SECONDS``. Redirects share them, and none is followed
            once they have passed.

    Returns:
        The decoded body and the response headers.

    Raises:
        NotFound: On HTTP 404.
        Unreachable: On any other status, a transport error or a bad encoding.
        ValueError: When ``url`` is not an ``https://`` URL.
    """
    if not url.startswith("https://"):
        raise ValueError("Refusing to fetch non-HTTPS URL")
    request = urllib.request.Request(  # noqa: S310 - scheme asserted above
        url,
        headers={"User-Agent": "release-channel-check", **(headers or {})},
    )
    token = os.environ.get("GITHUB_TOKEN", "")
    if token and url.startswith(f"{GITHUB_API}/"):
        request.add_header("Authorization", f"Bearer {token}")
    seconds = min(timeout, TIMEOUT_SECONDS)
    opener = urllib.request.build_opener(SameHostRedirects, Deadline(seconds))
    try:
        # nosemgrep: dynamic-urllib-use-detected
        with opener.open(request, timeout=seconds) as response:
            return Response(response.read().decode("utf-8"), response.headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise NotFound("HTTP 404") from exc
        raise Unreachable(f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise Unreachable(_reason(exc, exc.reason)) from exc
    except (OSError, http.client.HTTPException, UnicodeDecodeError) as exc:
        raise Unreachable(_reason(exc, exc)) from exc


def reading_once(fetcher: Fetcher) -> Fetcher:
    """Return ``fetcher`` with every answer, failures included, kept for reuse."""
    answers: dict[object, Response | NotFound | Unreachable] = {}

    def remembering(
        url: str,
        headers: Mapping[str, str] | None = None,
        *,
        timeout: float = TIMEOUT_SECONDS,
    ) -> Response:
        """Answer from memory, or read ``url`` for the first time."""
        request = (url, frozenset((headers or {}).items()))
        if request not in answers:
            try:
                answers[request] = fetcher(url, headers, timeout=timeout)
            except (NotFound, Unreachable) as exc:
                answers[request] = exc
        answer = answers[request]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return remembering


def reading_until(
    deadline: float,
    fetcher: Fetcher,
    clock: Callable[[], float],
) -> Fetcher:
    """Return ``fetcher`` with each request limited to the time left."""

    def bounded(
        url: str,
        headers: Mapping[str, str] | None = None,
        *,
        timeout: float = TIMEOUT_SECONDS,
    ) -> Response:
        """Read ``url``, unless the time limit has passed."""
        left = deadline - clock()
        if left <= 0:
            raise Unreachable("the time limit passed first")
        return fetcher(url, headers, timeout=min(timeout, left))

    return bounded


def fetch_object(
    fetcher: Fetcher,
    url: str,
    headers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Read ``url`` as a JSON object.

    Args:
        fetcher: Reader to use.
        url: Absolute URL.
        headers: Extra request headers.

    Returns:
        The decoded object.

    Raises:
        Unreachable: When the body is not a JSON object.
    """
    try:
        payload = json.loads(fetcher(url, headers).body)
    except ValueError as exc:
        raise Unreachable("the response is not JSON") from exc
    if not isinstance(payload, dict):
        raise Unreachable("the response is not a JSON object")
    return payload


def table(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    """Return the nested object at ``key``, or an empty one."""
    value = payload.get(key)
    return value if isinstance(value, dict) else {}


def rows(payload: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
    """Return the objects of the list at ``key``; fail when it is no list."""
    value = payload.get(key)
    if not isinstance(value, list):
        raise Unreachable(f"the response has no {key} list")
    return [row for row in value if isinstance(row, dict)]
