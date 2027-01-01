# SPDX-License-Identifier: MIT
"""Nothing of the job or the machine reaches a git that is started closed (#2231)."""

from __future__ import annotations

import os
import shutil
import socket
import ssl
import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SERVER = "https://git.example.com"
TOKEN = "token-of-this-run"  # noqa: S105 - no secret


@pytest.fixture(name="closed")
def fixture_closed(
    tmp_path: Path,
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, str]:
    """Return the environment of a job that has set everything git reads."""
    hook = tmp_path / "template/hooks/post-commit"
    hook.parent.mkdir(parents=True)
    hook.write_text(f"#!/bin/sh\ntouch '{tmp_path}/hooked'\n")
    hook.chmod(0o755)
    (tmp_path / ".gitconfig").write_text("[user]\n\tname = machine\n")
    outside = {
        "HOME": str(tmp_path),
        "GIT_DIR": str(tmp_path / "other"),
        "GIT_WORK_TREE": str(tmp_path),
        "GIT_CONFIG_PARAMETERS": "'user.email=job@example.invalid'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "credential.helper",
        "GIT_CONFIG_VALUE_0": "store",
        "GIT_TEMPLATE_DIR": str(tmp_path / "template"),
        "GIT_ASKPASS": "ask",
        "SSH_ASKPASS": "ask",
        "GIT_SSL_CAINFO": "/company.pem",
        "GH_TOKEN": TOKEN,
        "GITHUB_TOKEN": TOKEN,
    }
    for name, value in outside.items():
        monkeypatch.setenv(name, value)
    module = load_script("scripts/ci/lib/closed_git.py")
    return dict(module.environment(SERVER))


def git(closed: dict[str, str], *words: str) -> str:
    """Run git in this environment."""
    done = subprocess.run(
        ["git", *words], env=closed, check=True, capture_output=True, text=True
    )
    return done.stdout


def test_only_its_own_settings_count(closed: dict[str, str]) -> None:
    """Not the machine's, not the job's; the certificates of a company stay."""
    listed = git(closed, "-C", "/", "config", "--list").splitlines()
    keys = {line.partition("=")[0] for line in listed}
    header = f"http.{SERVER}/.extraheader"
    own = {"core.hookspath", "core.fsmonitor", "credential.helper"}
    assert_that(keys).is_equal_to(own | {"http.followredirects", header})
    assert_that(listed).contains("credential.helper=")
    assert_that(closed["GIT_SSL_CAINFO"]).is_equal_to("/company.pem")
    assert_that(closed).does_not_contain_key("GIT_ASKPASS", "SSH_ASKPASS", "GIT_DIR")
    assert_that([name for name, value in closed.items() if value == TOKEN]).is_empty()


def test_it_works_in_its_own_folder_without_template_or_hook(
    closed: dict[str, str], tmp_path: Path
) -> None:
    """An inherited GIT_DIR made it write into another repository."""
    here = tmp_path / "here"
    here.mkdir()
    at = ("-C", str(here))
    git(closed, *at, "init", "-q")
    who = ("-c", "user.name=x", "-c", "user.email=x@example.invalid")
    git(closed, *at, *who, "commit", "-q", "--allow-empty", "-m", "x")
    assert_that((here / ".git/HEAD").is_file()).is_true()
    assert_that((here / ".git/hooks").exists()).is_false()
    assert_that((tmp_path / "other").exists()).is_false()
    assert_that((tmp_path / "hooked").exists()).is_false()
    assert_that(os.environ["GIT_DIR"]).is_equal_to(str(tmp_path / "other"))


def test_every_way_to_reach_a_server_stays_and_none_to_trust_any(
    closed: dict[str, str],
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The names that git-config(1) has for http.ssl* and http.proxy*, and the proxy."""
    ssl_names = ("CAINFO", "CAPATH", "CERT", "CERT_TYPE", "KEY", "KEY_TYPE")
    kept = {f"GIT_SSL_{name}" for name in (*ssl_names, "VERSION", "CIPHER_LIST")}
    kept |= {f"GIT_PROXY_SSL_{name}" for name in ("CAINFO", "CERT", "KEY")}
    kept |= {"GIT_HTTP_PROXY_AUTHMETHOD", "https_proxy", "HTTPS_PROXY", "NO_PROXY"}
    gone = {"GIT_SSL_NO_VERIFY", "GIT_SSL_CERT_PASSWORD_PROTECTED", "GIT_TRACE_CURL"}
    gone |= {"GIT_PROXY_SSL_CERT_PASSWORD_PROTECTED", "GIT_PROXY_COMMAND"}
    for name in kept | gone:
        monkeypatch.setenv(name, "x")
    now = load_script("scripts/ci/lib/closed_git.py").environment(SERVER)
    assert_that(kept - set(now)).is_empty()
    assert_that(gone & set(now)).is_empty()
    assert_that(closed).does_not_contain_key(*gone)


@pytest.fixture(name="proxy")
def fixture_proxy(tmp_path: Path) -> Iterator[tuple[str, str, list[bytes]]]:
    """Yield an HTTPS proxy: its address, its certificate, and what it was asked."""
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("needs openssl to make a certificate")
    cert, key = str(tmp_path / "proxy.pem"), str(tmp_path / "proxy.key")
    made = [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2"]
    made += ["-keyout", key, "-out", cert, "-subj", "/CN=localhost"]
    made += ["-addext", "subjectAltName=DNS:localhost"]
    subprocess.run(made, check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    asked: list[bytes] = []
    server = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        """Write the first words of each caller down and refuse it."""
        while True:
            try:
                plain, _ = server.accept()
            except OSError:
                return  # closed at the end of the test
            try:
                with context.wrap_socket(plain, server_side=True) as caller:
                    asked.append(caller.recv(4096))
                    caller.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            except OSError:
                plain.close()  # the caller does not trust the certificate

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"https://localhost:{server.getsockname()[1]}", cert, asked
    with suppress(OSError):  # wakes accept() on Linux; closing does it elsewhere
        server.shutdown(socket.SHUT_RDWR)
    server.close()
    thread.join(5)


@pytest.mark.parametrize("trusted", [True, False])
def test_a_proxy_with_a_certificate_of_its_own_is_reached(
    proxy: tuple[str, str, list[bytes]],
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    trusted: bool,
) -> None:
    """When the job names that certificate, and only then."""
    address, cert, asked = proxy
    for name in ("no_proxy", "NO_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("https_proxy", address)
    monkeypatch.setenv("HTTPS_PROXY", address)
    if trusted:
        monkeypatch.setenv("GIT_PROXY_SSL_CAINFO", cert)
    env = load_script("scripts/ci/lib/closed_git.py").environment(SERVER)
    command = ["git", "-C", "/", "ls-remote", f"{SERVER}/acme/x"]
    done = subprocess.run(command, env=env, check=False, capture_output=True)
    assert_that(done.returncode).is_not_zero()
    reached = [words for words in asked if words.startswith(b"CONNECT git.example.com")]
    assert_that(bool(reached)).described_as(str(done.stderr)).is_equal_to(trusted)
