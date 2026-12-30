# SPDX-License-Identifier: MIT
"""Exercise webhook delivery against a scripted loopback HTTP server."""

import os
import signal
import socket
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from assertpy import assert_that

URL = "https://example.invalid/example?format=json"
# Seconds no machine needs for a loopback request. A test that waited for the wrong
# thing takes this long; a slow machine does not (#2141).
LONG = 60


@dataclass
class Webhook:
    """Script the server responses and record what the action sent."""

    output: Path
    statuses: list[int] = field(default_factory=list)
    headers: list[tuple[str, str]] = field(default_factory=list)
    body: bytes = b""
    requests: list[tuple[str, str, bytes]] = field(default_factory=list)
    sleeps: list[int] = field(default_factory=list)
    timeouts: list[float | None] = field(default_factory=list)


@dataclass
class Activity:
    """Track socket shutdown and worker lifetimes during deadline tests."""

    disconnected: threading.Event = field(default_factory=threading.Event)
    workers: list[threading.Thread] = field(default_factory=list)


@pytest.fixture(name="activity")
def fixture_activity() -> Activity:
    """Create independent worker and shutdown observations per test."""
    return Activity()


@pytest.fixture(name="hook")
def fixture_hook(
    cli: ModuleType, output: Path, monkeypatch: pytest.MonkeyPatch, activity: Activity
) -> Iterator[Webhook]:
    """Replace only the TLS connection with a local socket and record sleeps."""
    hook = Webhook(output=output)
    finished = threading.Event()
    received = threading.Event()

    class TimeoutConnection(HTTPConnection):
        """Start the short socket timeout only after the POST has arrived."""

        def getresponse(self) -> HTTPResponse:
            """Give DNS and connection setup the ordinary test budget."""
            assert_that(received.wait(timeout=LONG)).is_true()
            received.clear()
            if self.sock is None:
                raise AssertionError("POST did not open a socket")
            self.sock.settimeout(0.1)
            return super().getresponse()

    class Handler(BaseHTTPRequestHandler):
        """Record POSTs and answer from the scripted sequence."""

        # pylint: disable-next=redefined-builtin
        def log_message(self, format: str, *args: object) -> None:
            """Avoid printing the request path into captured diagnostics."""

        def do_POST(self) -> None:  # pylint: disable=invalid-name
            """Use zero to simulate a server that accepts but never replies."""
            data = self.rfile.read(int(self.headers["Content-Length"]))
            hook.requests.append((self.path, self.headers["Content-Type"], data))
            status = hook.statuses.pop(0)
            if not status:
                received.set()
                finished.wait(timeout=LONG)
                return
            if status == 203:
                finished.wait(timeout=1.5)
            self.send_response(status)
            if status == 202:
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                # Never leave the connection idle for a socket timeout.
                try:
                    for _ in range(LONG * 100):
                        self.wfile.write(b"1\r\nx\r\n")
                        if finished.wait(0.01):
                            break
                except OSError:
                    activity.disconnected.set()
                return
            if status == 201:
                # Close before sending all the bytes advertised by this response.
                self.send_header("Content-Length", str(len(hook.body) + 1))
            for name, value in hook.headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(hook.body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:

        def connect(host: str, timeout: float | None) -> HTTPConnection:
            """Redirect the synthetic HTTPS endpoint to this test's server."""
            assert_that(host).is_equal_to("example.invalid")
            activity.workers.append(threading.current_thread())
            hook.timeouts.append(timeout)
            connection = (
                TimeoutConnection if hook.statuses[:1] == [0] else HTTPConnection
            )
            return connection("127.0.0.1", server.server_port, timeout=timeout)

        monkeypatch.setenv("WEBHOOK_URL", URL)
        monkeypatch.setattr(cli.deliver, "HTTPSConnection", connect)
        monkeypatch.setattr(
            cli.deliver, "time", SimpleNamespace(sleep=hook.sleeps.append)
        )
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield hook
        finally:
            finished.set()
            server.shutdown()
            thread.join()


@pytest.mark.parametrize(
    ("platform", "statuses"),
    [
        ("slack", [200]),
        ("discord", [204]),
        ("slack", [500, 500, 200]),
        ("discord", [429, 204]),
    ],
)
def test_delivery(
    cli: ModuleType,
    hook: Webhook,
    capsys: pytest.CaptureFixture[str],
    platform: str,
    statuses: list[int],
) -> None:
    """POST the same JSON on retries and record success on the final 2xx."""
    hook.statuses = statuses.copy()
    assert_that(cli.main(["--platform", platform])).is_zero()
    assert_that(hook.output.read_bytes()).is_equal_to(b"delivered=true\n")
    assert_that(hook.sleeps).is_equal_to([2, 4][: len(statuses) - 1])
    assert_that(hook.requests).is_length(len(statuses))
    body = cli.payload.build(platform=platform, env=os.environ).encode()
    assert_that(hook.requests).contains_only(
        ("/example?format=json", "application/json", body)
    )
    logs = capsys.readouterr().err
    assert_that(logs).contains(
        f"delivered (HTTP {statuses[-1]}, attempt {len(statuses)}/3)",
        "notification sent",
    ).does_not_contain(URL)
    for count, status in enumerate(statuses[:-1], 1):
        assert_that(logs).contains(f"transient HTTP {status} (attempt {count}/3)")


@pytest.mark.parametrize(
    ("platform", "status"),
    [("slack", 404), ("discord", 401), ("slack", 400), ("discord", 302)],
)
def test_rejection(
    cli: ModuleType,
    hook: Webhook,
    capsys: pytest.CaptureFixture[str],
    platform: str,
    status: int,
) -> None:
    """Hard failures never retry, follow redirects or print echoed webhook text."""
    hook.statuses = [status, 200]
    hook.headers = [("Location", URL)]
    hook.body = URL.encode()
    assert_that(cli.main(["--platform", platform])).is_equal_to(1)
    assert_that(hook.output.read_bytes()).is_equal_to(b"delivered=false\n")
    assert_that(hook.requests).is_length(1)
    assert_that(hook.sleeps).is_empty()
    (
        assert_that(capsys.readouterr().err)
        .contains(f"webhook rejected the request (HTTP {status})", "delivery failed")
        .does_not_contain(URL)
        .does_not_contain("format=json")
    )


@pytest.mark.parametrize(
    ("header", "body", "seconds"),
    [
        ("7", '{"retry_after": 2}', 7),
        ("", '{"retry_after": 2.5}', 3),
        ("120", "", 30),
        ("", '{"retry_after": 99}', 30),
        ("bad", '{"retry_after": "3.01"}', 4),
        ("0", "", 0),
        ("9" * 5000, "", 30),
        ("", "not json", 2),
        ("", "[]", 2),
        ("", '{"retry_after": -1}', 2),
        ("", "", 2),
    ],
)
def test_rate_limit(
    cli: ModuleType, hook: Webhook, header: str, body: str, seconds: int
) -> None:
    """Honor case-insensitive headers, rounded JSON hints and capped fallback."""
    hook.statuses = [429, 204]
    hook.headers = [("rEtRy-AfTeR", header)]
    hook.body = body.encode()
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_true()
    assert_that(hook.sleeps).is_equal_to([seconds])
    assert_that(hook.requests).is_length(2)


def test_overrides(
    cli: ModuleType, hook: Webhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Apply custom attempt, backoff, connect timeout and rate-limit settings."""
    monkeypatch.setenv("NOTIFY_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("NOTIFY_CONNECT_TIMEOUT", "1.5")
    monkeypatch.setenv("NOTIFY_RETRY_BACKOFF", "3")
    monkeypatch.setenv("NOTIFY_RETRY_MAX_DELAY", "8")
    hook.headers = [("Retry-After", "90")]
    hook.statuses = [500, 500, 429, 429, 200]
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_true()
    assert_that(hook.sleeps).is_equal_to([3, 6, 8, 8])
    assert_that(hook.timeouts).is_equal_to([1.5] * 5)


@pytest.mark.parametrize("status", [503, 0])
def test_exhaustion(
    cli: ModuleType,
    hook: Webhook,
    status: int,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhaust retries on persistent 503s or real socket timeouts."""
    hook.statuses = [status] * 3
    if not status:
        monkeypatch.setenv("NOTIFY_MAX_TIME", str(LONG))
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_false()
    assert_that(hook.sleeps).is_equal_to([2, 4])
    assert_that(hook.requests).is_length(3)
    message = "transient HTTP 503" if status else "transport error"
    assert_that(capsys.readouterr().err).contains(
        message, "delivery failed after 3 attempts"
    )


@pytest.mark.parametrize(
    ("url", "payload", "message"),
    [
        ("", "{}", "webhook URL must not be empty"),
        ("http://example.invalid/path", "{}", "must use https://"),
        (URL, "", "payload must not be empty"),
        ("https://[bad", "{}", "invalid webhook URL"),
        ("https://example.invalid/\npath", "{}", "invalid webhook URL"),
    ],
)
def test_invalid_delivery(
    cli: ModuleType,
    url: str,
    payload: str,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject malformed input without logging the URL."""
    assert_that(cli.deliver.send(url=url, payload=payload)).is_false()
    (
        assert_that(capsys.readouterr().err)
        .contains(message)
        .does_not_contain("example.invalid")
        .does_not_contain("[bad")
    )


def test_interrupted_response(cli: ModuleType, hook: Webhook) -> None:
    """A truncated success response is a transport error and is retried."""
    hook.statuses = [201, 200]
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_true()
    assert_that(hook.sleeps).is_equal_to([2])
    assert_that(hook.requests).is_length(2)


def test_transport_diagnostics(
    cli: ModuleType,
    hook: Webhook,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A connection error containing the webhook cannot leak it to either stream."""

    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError(URL)

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    monkeypatch.setenv("NOTIFY_CONNECT_TIMEOUT", str(LONG))
    start = time.monotonic()
    assert_that(cli.main(["--platform", "slack"])).is_equal_to(1)
    assert_that(time.monotonic() - start).is_less_than(LONG / 2)
    captured = capsys.readouterr()
    assert_that(captured.out).is_empty()
    assert_that(captured.err).contains("transport error").does_not_contain(URL)
    assert_that(hook.sleeps).is_equal_to([2, 4])
    assert_that(hook.output.read_bytes()).is_equal_to(b"delivered=false\n")


def test_completed_reply(
    cli: ModuleType, hook: Webhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep a timely 204 even if the caller resumes after the deadline."""
    now = 0.0
    result = Future.result

    def resume_late(
        future: Future[tuple[int, str, bytes]], timeout: float | None = None
    ) -> tuple[int, str, bytes]:
        """Advance the clock only after the real HTTP exchange has completed."""
        nonlocal now
        reply = result(future, timeout)
        now += 31
        return reply

    monkeypatch.setattr(cli.deliver, "monotonic", lambda: now)
    monkeypatch.setattr(Future, "result", resume_late)
    hook.statuses = [204] * 3
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_true()
    assert_that(hook.requests).is_length(1)
    assert_that(hook.sleeps).is_empty()


@pytest.mark.parametrize("background", [False, True])
def test_total_deadline(
    cli: ModuleType,
    hook: Webhook,
    monkeypatch: pytest.MonkeyPatch,
    background: bool,
    activity: Activity,
) -> None:
    """Abort a continuously active read, then retry on a new socket exactly once."""
    if not background:
        monkeypatch.delattr(signal, "setitimer", raising=False)
    monkeypatch.setenv("NOTIFY_MAX_TIME", "1")
    hook.statuses = [202, 204]
    start = time.monotonic()
    if background:
        with ThreadPoolExecutor(max_workers=1) as pool:
            sent = pool.submit(cli.deliver.send, url=URL, payload="{}").result()
    else:
        sent = cli.deliver.send(url=URL, payload="{}")
    assert_that(time.monotonic() - start).is_between(0.95, LONG / 2)
    assert_that(sent).is_true()
    assert_that(activity.disconnected.wait(timeout=LONG)).is_true()
    assert_that(hook.sleeps).is_equal_to([2])
    assert_that(hook.requests).is_length(2)
    for worker in activity.workers:
        worker.join(timeout=LONG)
        assert_that(worker.is_alive()).is_false()


def test_unbounded_transfer(
    cli: ModuleType, hook: Webhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A connect-only limit permits a longer response after establishment."""
    monkeypatch.setenv("NOTIFY_CONNECT_TIMEOUT", "1")
    monkeypatch.setenv("NOTIFY_MAX_TIME", "0")
    hook.statuses = [203]
    assert_that(cli.deliver.send(url=URL, payload="{}")).is_true()
    assert_that(hook.sleeps).is_empty()


@pytest.mark.parametrize(
    "limits",
    # With a second attempt the limit is longer: that one has to succeed within it.
    [(0.2, LONG, 1), (0.2, 0, 1), (LONG, 0.2, 1), (0, 1, 2), (1, LONG, 2)],
)
def test_expired_dns(
    cli: ModuleType,
    hook: Webhook,
    monkeypatch: pytest.MonkeyPatch,
    activity: Activity,
    limits: tuple[float, float, int],
) -> None:
    """Enforce the shorter positive limit and prevent a late POST after DNS."""
    connect, total, attempts = limits
    release = threading.Event()
    resolve = socket.getaddrinfo

    def slow_first_lookup(*args: Any, **kwargs: Any) -> object:
        """Hold the first connection in name resolution past the attempt limit."""
        if len(activity.workers) == 1:
            release.wait(timeout=LONG)
        return resolve(*args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", slow_first_lookup)
    monkeypatch.setenv("NOTIFY_CONNECT_TIMEOUT", str(connect))
    monkeypatch.setenv("NOTIFY_MAX_TIME", str(total))
    monkeypatch.setenv("NOTIFY_MAX_ATTEMPTS", str(attempts))
    hook.statuses = [204] * attempts
    start = time.monotonic()
    try:
        assert_that(cli.deliver.send(url=URL, payload="{}")).is_equal_to(attempts == 2)
        assert_that(time.monotonic() - start).is_between(0.15, LONG / 2)
        assert_that(hook.sleeps).is_equal_to([2] if attempts == 2 else [])
    finally:
        release.set()
    assert_that(activity.workers).is_length(attempts)
    for worker in activity.workers:
        worker.join(timeout=LONG)
        assert_that(worker.is_alive()).is_false()
    assert_that(hook.requests).is_length(attempts - 1)
