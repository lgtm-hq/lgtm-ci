# SPDX-License-Identifier: MIT
"""Exercise the actual HTTPS client against loopback CONNECT and TLS endpoints."""

import base64
import shutil
import ssl
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that


@dataclass
class Traffic:
    """Capture proxy and origin headers separately, without server logs."""

    output: Path
    origin: str
    proxy: str
    tunnels: list[tuple[str, str | None]] = field(default_factory=list)
    posts: list[tuple[str, str | None]] = field(default_factory=list)
    reject: bool = False


@pytest.fixture(scope="module", name="certificate")
def fixture_certificate(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Trust only the two synthetic origin names, never the proxy IP."""
    folder = tmp_path_factory.mktemp("notify")
    cert, key = folder / "cert.pem", folder / "key.pem"
    key_options = ["-newkey", "rsa:2048", "-nodes", "-keyout", str(key)]
    names = ["-addext", "subjectAltName=DNS:localhost,DNS:notify.invalid"]
    subprocess.run(
        [
            shutil.which("openssl") or "openssl",
            "req",
            "-x509",
            *key_options,
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            *names,
            "-out",
            str(cert),
        ],
        check=True,
        timeout=60,
        capture_output=True,
    )
    return cert, key


@pytest.fixture(name="traffic")
def fixture_traffic(
    certificate: tuple[Path, Path], output: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Traffic]:
    """Serve the webhook directly and inside an authenticated CONNECT tunnel."""
    cert, key = certificate
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certfile=cert, keyfile=key)
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    monkeypatch.setenv("NOTIFY_RETRY_BACKOFF", "0")
    monkeypatch.setenv("WEBHOOK_URL", "https://notify.invalid/example")

    class Origin(BaseHTTPRequestHandler):
        """Record the POST as received after the TLS handshake."""

        def log_message(self, *_args: object) -> None:
            """Keep the request path out of stderr."""

        def do_POST(self) -> None:  # pylint: disable=invalid-name
            """Consume the JSON and check for proxy credential forwarding."""
            self.rfile.read(int(self.headers["Content-Length"]))
            traffic.posts.append((self.path, self.headers.get("Proxy-Authorization")))
            self.send_response(204)
            self.end_headers()

    class Proxy(BaseHTTPRequestHandler):
        """Terminate CONNECT locally and speak TLS as the synthetic origin."""

        def log_message(self, *_args: object) -> None:
            """Keep the tunnel destination out of stderr."""

        def do_CONNECT(self) -> None:  # pylint: disable=invalid-name
            """Record authentication and either deny the tunnel or accept TLS."""
            traffic.tunnels.append((self.path, self.headers.get("Proxy-Authorization")))
            if traffic.reject:
                self.send_response(403, "proxy rejected notify.invalid/example")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            with tls.wrap_socket(self.connection, server_side=True) as channel:
                Origin(channel, self.client_address, self.server)

    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Origin) as origin,
        ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy,
    ):
        origin.socket = tls.wrap_socket(origin.socket, server_side=True)
        traffic = Traffic(
            output=output,
            origin=f"https://localhost:{origin.server_port}/direct",
            proxy=f"127.0.0.1:{proxy.server_port}",
        )
        threads = [
            threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
            for server in (origin, proxy)
        ]
        for thread in threads:
            thread.start()
        try:
            yield traffic
        finally:
            origin.shutdown()
            proxy.shutdown()
            for thread in threads:
                thread.join()


@pytest.mark.parametrize("variable", ["HTTPS_PROXY", "https_proxy", "ALL_PROXY"])
def test_authenticated_connect(
    cli: ModuleType,
    traffic: Traffic,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
) -> None:
    """Verify TLS to the origin and send decoded Basic credentials only on CONNECT."""
    monkeypatch.setenv("ALL_PROXY", "socks5://example.invalid")
    monkeypatch.setenv(variable, f"http://sample%40user:abc%3Adef@{traffic.proxy}")
    assert_that(cli.main(["--platform", "slack"])).is_zero()
    encoded = base64.b64encode(b"sample@user:abc:def").decode()
    assert_that(traffic.tunnels).is_equal_to(
        [("notify.invalid:443", f"Basic {encoded}")]
    )
    assert_that(traffic.posts).is_equal_to([("/example", None)])
    captured = capsys.readouterr()
    assert_that(captured.out + captured.err).does_not_contain(
        traffic.proxy, "sample", "abc", encoded, "notify.invalid", "/example"
    )


def test_proxy_without_credentials(
    cli: ModuleType, traffic: Traffic, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit origin port survives CONNECT without an authorization header."""
    monkeypatch.setenv("https_proxy", traffic.proxy)
    assert_that(cli.deliver.send(url=traffic.origin, payload="{}")).is_true()
    authority = traffic.origin.split("/")[2]
    assert_that(traffic.tunnels).is_equal_to([(authority, None)])
    assert_that(traffic.posts).is_equal_to([("/direct", None)])


def test_no_proxy(
    cli: ModuleType, traffic: Traffic, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A matching NO_PROXY connects to the HTTPS origin directly."""
    monkeypatch.setenv("HTTPS_PROXY", f"http://{traffic.proxy}")
    monkeypatch.setenv("NO_PROXY", "example.invalid,localhost")
    assert_that(cli.deliver.send(url=traffic.origin, payload="{}")).is_true()
    assert_that(traffic.tunnels).is_empty()
    assert_that(traffic.posts).is_equal_to([("/direct", None)])


def test_proxy_failure(
    cli: ModuleType,
    traffic: Traffic,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Retry denied CONNECT requests without disclosing proxy or webhook information."""
    traffic.reject = True
    monkeypatch.setenv("https_proxy", f"http://sample:example@{traffic.proxy}")
    assert_that(cli.main(["--platform", "discord"])).is_equal_to(1)
    assert_that(traffic.output.read_bytes()).is_equal_to(b"delivered=false\n")
    assert_that(traffic.tunnels).is_length(3)
    assert_that(traffic.posts).is_empty()
    captured = capsys.readouterr()
    assert_that(captured.err.count("transport error")).is_equal_to(3)
    assert_that(captured.out + captured.err).does_not_contain(
        "127.0.0.1",
        traffic.proxy,
        "sample",
        "example",
        "notify.invalid",
        "Basic",
        "Traceback",
        "proxy rejected",
    )


@pytest.mark.parametrize("scheme", ["https", "socks5", "invalid"])
def test_unsupported_proxy(
    cli: ModuleType,
    traffic: Traffic,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scheme: str,
) -> None:
    """Fail closed without attempting a direct POST or a plaintext downgrade."""
    monkeypatch.setenv("HTTPS_PROXY", f"{scheme}://sample:example@{traffic.proxy}")
    assert_that(cli.deliver.send(url=traffic.origin, payload="{}")).is_false()
    assert_that(traffic.tunnels).is_empty()
    assert_that(traffic.posts).is_empty()
    captured = capsys.readouterr()
    assert_that(captured.out + captured.err).does_not_contain(
        "127.0.0.1", "localhost", "sample", "example", "Traceback"
    )
