# SPDX-License-Identifier: MIT
"""Post webhook JSON over HTTPS without exposing URLs or response text in logs."""

import json
import math
import os
import re
import signal
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.client import HTTPException, HTTPSConnection, IncompleteRead
from types import FrameType
from urllib.parse import SplitResult, urlsplit


@dataclass(frozen=True)
class Policy:
    """Retry counts, linear backoff and per-attempt time limits in seconds."""

    attempts: int
    backoff: int
    max_delay: int
    connect_timeout: float
    max_time: float


def _policy() -> Policy:
    """Apply the legacy defaults for unset and empty overrides."""
    return Policy(
        attempts=int(os.getenv("NOTIFY_MAX_ATTEMPTS") or 3),
        backoff=int(os.getenv("NOTIFY_RETRY_BACKOFF") or 2),
        max_delay=int(os.getenv("NOTIFY_RETRY_MAX_DELAY") or 30),
        connect_timeout=float(os.getenv("NOTIFY_CONNECT_TIMEOUT") or 10),
        max_time=float(os.getenv("NOTIFY_MAX_TIME") or 30),
    )


def retry_delay(header: str, body: bytes, fallback: int, cap: int) -> int:
    """Prefer integer Retry-After over Discord seconds, rounding fractions up."""
    if re.fullmatch(r"[0-9]+", header):
        return int(min(float(header), cap))
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict):
        value = str(data.get("retry_after"))
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
            return math.ceil(min(float(value), cap))
    return min(fallback, cap)


def _timeout(_signum: int, _frame: FrameType | None) -> None:
    """Interrupt a request even when its socket keeps receiving data."""
    raise TimeoutError


@contextmanager
def _deadline(seconds: float) -> Iterator[None]:
    """Bound the entire CLI attempt on POSIX, including DNS and body reads."""
    if not seconds or not hasattr(signal, "setitimer"):
        yield
        return
    previous = signal.signal(signal.SIGALRM, _timeout)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _post(target: SplitResult, payload: str, policy: Policy) -> tuple[int, str, bytes]:
    """POST once without following redirects, retaining only rate-limit data."""
    path = target.path or "/"
    if target.query:
        path += "?" + target.query
    with (
        _deadline(policy.max_time),
        closing(
            # Python 3.11+ verifies certificates and hostnames by default.
            HTTPSConnection(  # nosemgrep: httpsconnection-detected
                target.netloc, timeout=policy.connect_timeout or None
            )
        ) as connection,
    ):
        connection.connect()
        if connection.sock:
            connection.sock.settimeout(policy.max_time or None)
        connection.request(
            "POST", path, payload.encode(), {"Content-Type": "application/json"}
        )
        with connection.getresponse() as response:
            # Drain the response to detect interrupted transfers. Keep only a
            # bounded prefix for Discord's small rate-limit JSON document.
            body = response.read(65536) if response.status == 429 else b""
            while response.read(65536):
                pass
            # Sized reads can return EOF without raising IncompleteRead.
            if response.length:
                raise IncompleteRead(b"", response.length)
            headers = response.headers.get_all("Retry-After") or [""]
            return response.status, headers[-1], body


def _attempts(target: SplitResult, payload: str, policy: Policy) -> bool:
    """Retry only transport failures, rate limits and server errors."""
    for attempt in range(1, policy.attempts + 1):
        progress = f"attempt {attempt}/{policy.attempts}"
        delay = policy.backoff * attempt
        try:
            status, header, body = _post(target=target, payload=payload, policy=policy)
        except (HTTPException, OSError):
            # Exceptions can contain the request target, including the webhook.
            print(f"[WARN] notify: transport error ({progress})", file=sys.stderr)
        else:
            if 200 <= status < 300:
                print(
                    f"[SUCCESS] notify: delivered (HTTP {status}, {progress})",
                    file=sys.stderr,
                )
                return True
            if status != 429 and not 500 <= status < 600:
                print(
                    f"[ERROR] notify: webhook rejected the request (HTTP {status})",
                    file=sys.stderr,
                )
                return False
            print(
                f"[WARN] notify: transient HTTP {status} ({progress})", file=sys.stderr
            )
            if status == 429:
                delay = retry_delay(
                    header=header, body=body, fallback=delay, cap=policy.max_delay
                )
        if attempt < policy.attempts:
            print(f"[INFO] notify: retrying in {delay}s...", file=sys.stderr)
            time.sleep(delay)
    print(
        f"[ERROR] notify: delivery failed after {policy.attempts} attempts",
        file=sys.stderr,
    )
    return False


def send(url: str, payload: str) -> bool:
    """Validate the webhook without echoing any portion of its value."""
    if not url:
        print("[ERROR] notify: webhook URL must not be empty", file=sys.stderr)
        return False
    if not url.startswith("https://"):
        print("[ERROR] notify: webhook URL must use https://", file=sys.stderr)
        return False
    if not payload:
        print("[ERROR] notify: payload must not be empty", file=sys.stderr)
        return False
    try:
        target = urlsplit(url)
        if not target.hostname or target.username is not None or re.search(r"\s", url):
            raise ValueError
        return _attempts(target=target, payload=payload, policy=_policy())
    except (ValueError, OverflowError):
        print(
            "[ERROR] notify: invalid webhook URL or delivery settings", file=sys.stderr
        )
        return False
