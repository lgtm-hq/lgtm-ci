# SPDX-License-Identifier: MIT
"""Post webhook JSON over HTTPS without exposing URLs or response text in logs."""

import base64
import ipaddress
import json
import math
import os
import re
import socket
import sys
import threading
import time
from concurrent.futures import Future
from contextlib import closing, suppress
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPResponse, HTTPSConnection, IncompleteRead
from time import monotonic
from urllib.parse import SplitResult, unquote_to_bytes, urlsplit

# Available in CPython 3.11+, omitted from the bundled urllib stubs.
from urllib.request import (  # type: ignore[attr-defined]
    getproxies_environment,
    proxy_bypass_environment,
)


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


def _ip_entry(entry: str, port: int) -> str | None:
    """Unwrap a NO_PROXY network and discard entries for other ports."""
    entry = entry.strip()
    if entry.startswith("["):
        match = re.fullmatch(r"\[([^]]+)\](/[0-9]+)?(?::([0-9]+))?", entry)
        if not match:
            return None
        host, prefix, required = match.groups()
        entry = host + (prefix or "")
    elif entry.count(":") == 1 or ":" in entry.partition("/")[2]:
        # A bare IPv6 address ends in a hextet, never a port. A colon
        # following the CIDR prefix length is unambiguous in either family.
        entry, _, required = entry.rpartition(":")
    else:
        return entry
    return entry if required is None or required == str(port) else None


def _bypass_proxy(target: SplitResult, proxies: dict[str, str]) -> bool:
    """Match literal IPs without DNS and leave hostname rules to urllib."""
    exclusions = proxies.get("no", "")
    try:
        address = ipaddress.ip_address(target.hostname or "")
    except ValueError:
        authority = f"{target.hostname}:{target.port or 443}"
        return bool(proxy_bypass_environment(authority, proxies))

    if exclusions.strip() == "*":
        return True
    for item in exclusions.split(","):
        entry = _ip_entry(item, target.port or 443)
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue
        if network.version == address.version and address in network:
            return True
    return False


def _connection(target: SplitResult, timeout: float | None) -> HTTPSConnection:
    """Connect directly or tunnel through the configured HTTP forward proxy."""
    proxies = getproxies_environment()
    address = proxies.get("https") or proxies.get("all")
    # Python 3.11+ verifies the target certificate and hostname in both cases.
    if not address or _bypass_proxy(target, proxies):
        return HTTPSConnection(  # nosemgrep: httpsconnection-detected
            target.netloc, timeout=timeout
        )

    # HTTPSConnection wraps the socket in TLS *after* CONNECT. Never downgrade
    # an encrypted proxy to plain HTTP, or bypass a malformed proxy setting.
    proxy = urlsplit(address if "://" in address else "http://" + address)
    if proxy.scheme != "http" or not proxy.hostname or proxy.port == 0:
        raise ValueError
    if proxy.path not in ("", "/") or proxy.query or proxy.fragment:
        raise ValueError
    if re.search(r"\s", address) or not target.hostname:
        raise ValueError
    headers = {}
    if proxy.username is not None:
        user = unquote_to_bytes(proxy.username)
        password = unquote_to_bytes(proxy.password or "")
        encoded = base64.b64encode(user + b":" + password).decode("ascii")
        headers["Proxy-Authorization"] = f"Basic {encoded}"
    connection = HTTPSConnection(  # nosemgrep: httpsconnection-detected
        proxy.hostname, proxy.port or 80, timeout=timeout
    )
    connection.set_tunnel(target.hostname, target.port or 443, headers=headers)
    return connection


def _remaining(deadline: float | None) -> float | None:
    """Allow an immediate poll for a result already available at the deadline."""
    return None if deadline is None else max(0.0, deadline - monotonic())


@dataclass
class _Attempt:
    """Share one attempt's deadlines and socket with the waiting caller."""

    deadline: float | None
    connect_deadline: float | None
    connect_done: threading.Event = field(default_factory=threading.Event)
    aborted: threading.Event = field(default_factory=threading.Event)
    connection: HTTPSConnection | None = None
    sock: socket.socket | None = None

    def check_deadline(self, deadline: float | None) -> float | None:
        """Refuse to start new I/O after cancellation or expiry."""
        remaining = _remaining(deadline)
        if self.aborted.is_set() or remaining == 0:
            raise TimeoutError
        return remaining

    def abort(self) -> None:
        """Interrupt active I/O even if getresponse detached the socket."""
        self.aborted.set()
        sock = self.sock
        if sock is None and self.connection is not None:
            sock = self.connection.sock
        if sock is not None:
            # Interrupt the underlying transport. The worker owns TLS cleanup.
            with suppress(OSError):
                socket.socket.shutdown(sock, socket.SHUT_RDWR)

    def exchange(
        self, target: SplitResult, payload: str, timeout: float | None
    ) -> tuple[int, str, bytes]:
        """POST once without following redirects, retaining only rate-limit data."""
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        with closing(_connection(target=target, timeout=timeout)) as connection:
            self.connection = connection
            self.check_deadline(self.connect_deadline)
            connection.connect()
            # A resolver can finish after the caller has timed out. Publish the
            # socket before checking the deadline so no late POST can escape.
            self.sock = connection.sock
            self.check_deadline(self.connect_deadline)
            if self.sock is None:
                raise OSError
            self.connect_done.set()
            self.sock.settimeout(self.check_deadline(self.deadline))
            connection.request(
                "POST", path, payload.encode(), {"Content-Type": "application/json"}
            )
            with connection.getresponse() as response:
                return _read_response(response)


def _read_response(response: HTTPResponse) -> tuple[int, str, bytes]:
    """Drain the response and keep a bounded prefix for rate-limit JSON."""
    body = response.read(65536) if response.status == 429 else b""
    while response.read(65536):
        pass
    # Sized reads can return EOF without raising IncompleteRead.
    if response.length:
        raise IncompleteRead(b"", response.length)
    headers = response.headers.get_all("Retry-After") or [""]
    return response.status, headers[-1], body


def _post(target: SplitResult, payload: str, policy: Policy) -> tuple[int, str, bytes]:
    """Bound caller wait across DNS, CONNECT, TLS, upload and response reads."""
    limits = (policy.connect_timeout, policy.max_time)
    if not all(0 <= limit <= threading.TIMEOUT_MAX for limit in limits):
        raise ValueError
    timeout = min((limit for limit in limits if limit), default=None)
    start = monotonic()
    attempt = _Attempt(
        deadline=start + policy.max_time if policy.max_time else None,
        connect_deadline=start + timeout if timeout else None,
    )
    if timeout is None:
        return attempt.exchange(target=target, payload=payload, timeout=None)
    result: Future[tuple[int, str, bytes]] = Future()

    def run() -> None:
        """Propagate failures to the caller without a worker traceback."""
        try:
            reply = attempt.exchange(target=target, payload=payload, timeout=timeout)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            result.set_exception(exc)
        else:
            result.set_result(reply)
        finally:
            # Wake the caller even when connection setup itself failed.
            attempt.connect_done.set()

    # A blocking system resolver cannot be cancelled by Python. Never join it
    # on timeout or interpreter exit. A late connection fails the pre-POST check.
    threading.Thread(target=run, daemon=True).start()
    try:
        if not attempt.connect_done.wait(timeout=_remaining(attempt.connect_deadline)):
            raise TimeoutError
        return result.result(timeout=_remaining(attempt.deadline))
    except TimeoutError:
        attempt.abort()
        raise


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
            "[ERROR] notify: invalid webhook URL, proxy or delivery settings",
            file=sys.stderr,
        )
        return False
