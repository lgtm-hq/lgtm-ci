# SPDX-License-Identifier: MIT
"""Offline Git reconstruction and credential scoping for isolated PR reviews."""

from __future__ import annotations

import base64
import json
import os
import shutil
import ssl
import subprocess
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that
from lintro.ai.review.context import pr_diff_fallback
from lintro.ai.review.enums.review_context_error_code import ReviewContextErrorCode
from lintro.ai.review.exceptions import ReviewContextError
from lintro.ai.review.models.pr_metadata import PRMetadata


@pytest.fixture(name="context")
def fixture_context(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> tuple[ModuleType, Path, dict[str, str]]:
    """Prepare private metadata with dummy credentials, without network access."""
    module = load_script("scripts/ci/lib/ai_review_git.py")
    home = tmp_path / "private home"
    home.mkdir(mode=0o700)
    env = {
        "PATH": os.defpath,
        "GH_TOKEN": "dummy-read-token",
        "GITHUB_TOKEN": "dummy-write-token",
        "GITHUB_REPOSITORY": "owner/project",
        "GITHUB_SERVER_URL": "https://github.com",
    }
    module.prepare_git_context(home=home, env=env)
    return module, home, env


def git(
    env: dict[str, str],
    *args: str,
    text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Invoke real Git against dummy private metadata, never ambient config."""
    return subprocess.run(
        ["git", *args],
        env=env,
        input=text,
        capture_output=True,
        text=True,
        check=check,
        timeout=30,
    )


def test_context_imports_no_worktree_config_or_credentials(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """The bare store contains only fixed settings and a token-free helper."""
    _module, home, env = context
    bare = git(env, "rev-parse", "--is-bare-repository").stdout.strip()
    assert_that(bare).is_equal_to("true")
    config = (home / "context.git/config").read_text(encoding="utf-8")
    assert_that(config).contains("https://github.com/owner/project.git")
    assert_that(config).does_not_contain("dummy-read-token", "dummy-write-token")
    assert_that(list((home / "context.git/hooks").glob("*"))).is_empty()
    hooks = git(env, "config", "core.hooksPath").stdout.strip()
    assert_that(hooks).is_equal_to(os.devnull)
    assert_that(env["GIT_CONFIG_GLOBAL"]).is_equal_to(os.devnull)
    assert_that(env["GIT_CONFIG_NOSYSTEM"]).is_equal_to("1")


def test_git_credential_protocol_uses_only_read_token(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """Real Git invokes the quoted helper even with spaces in the private path."""
    _module, _home, env = context
    result = git(
        env,
        "credential",
        "fill",
        text="protocol=https\nhost=github.com\npath=owner/project.git\n\n",
    )
    assert_that(result.stdout).contains("password=dummy-read-token")
    assert_that(result.stdout + result.stderr).does_not_contain("dummy-write-token")


@pytest.mark.parametrize(
    "attributes",
    [
        "capability[]=authtype\ncapability[]=state\n",
        'wwwauth[]=Basic realm="GitHub"\nwwwauth[]=Bearer realm="GitHub"\n',
        "capability[]=authtype\ncapability[]=state\nwwwauth[]=Basic realm=x\n",
    ],
)
def test_multi_valued_attributes_from_git_still_get_the_read_token(
    context: tuple[ModuleType, Path, dict[str, str]],
    attributes: str,
) -> None:
    """Git forwards repeated ``key[]`` attributes to helpers: not an ambiguity."""
    _module, _home, env = context
    result = git(
        env,
        "credential",
        "fill",
        text=f"{attributes}protocol=https\nhost=github.com\npath=owner/project.git\n\n",
    )
    assert_that(result.stdout).contains(
        "username=x-access-token\n",
        "password=dummy-read-token\n",
    )


class _ChallengeHandler(BaseHTTPRequestHandler):
    """Challenge like GitHub with two schemes, then record the credentials sent."""

    received: list[str] = []

    # http.server dispatches GET requests to this exact method name.
    def do_GET(self) -> None:  # noqa: N802  # pylint: disable=invalid-name
        """Answer 401 without credentials, 404 once Git sends some."""
        authorization = self.headers.get("Authorization")
        if authorization is None:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
            self.send_header("WWW-Authenticate", 'Bearer realm="GitHub"')
        else:
            self.received.append(authorization)
            self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        """Keep the test output quiet."""


@pytest.fixture(name="https_origin")
def fixture_https_origin(tmp_path: Path) -> Iterator[tuple[str, Path, list[str]]]:
    """Serve a local HTTPS origin with a throwaway self-signed certificate."""
    openssl = shutil.which("openssl")
    assert_that(openssl).described_as("openssl for the test certificate").is_not_none()
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            str(openssl),
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        capture_output=True,
        check=True,
        timeout=60,
    )
    received: list[str] = []
    handler = type("Handler", (_ChallengeHandler,), {"received": received})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certfile=cert, keyfile=key)
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_address[1]}", cert, received
    finally:
        server.shutdown()
        server.server_close()


def test_real_git_fetch_authenticates_with_the_read_token(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    https_origin: tuple[str, Path, list[str]],
) -> None:
    """Real Git over HTTPS sends the helper's read token, never the write token."""
    module = load_script("scripts/ci/lib/ai_review_git.py")
    server, cert, received = https_origin
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    env = {
        "PATH": os.environ["PATH"],
        "GH_TOKEN": "dummy-read-token",
        "GITHUB_TOKEN": "dummy-write-token",
        "GITHUB_REPOSITORY": "owner/project",
        "GITHUB_SERVER_URL": server,
    }
    module.prepare_git_context(home=home, env=env)
    trusted = dict(env, GIT_SSL_CAINFO=str(cert))
    result = git(trusted, "ls-remote", "origin", check=False)
    expected = base64.b64encode(b"x-access-token:dummy-read-token").decode()
    assert_that(received).is_equal_to([f"Basic {expected}"])
    assert_that(result.returncode).is_not_zero()
    assert_that(result.stderr).does_not_contain("dummy-read-token", "dummy-write-token")


@pytest.mark.parametrize(
    "credential_request",
    [
        "protocol=http\nhost=github.com\npath=owner/project.git\n\n",
        "protocol=https\nhost=other.test\npath=owner/project.git\n\n",
        "protocol=https\nhost=github.com\npath=other/project.git\n\n",
        "protocol=https\nhost=github.com\n\n",
        "protocol=https\nhost=github.com\nhost=other.test\npath=owner/project.git\n\n",
        "protocol=https\nhost=github.com\npath=owner/project.git\npath=other/x.git\n\n",
        "protocol=https\nhost github.com\npath=owner/project.git\n\n",
    ],
)
def test_helper_refuses_other_or_ambiguous_destinations(
    context: tuple[ModuleType, Path, dict[str, str]],
    credential_request: str,
) -> None:
    """An alternate host, repository or duplicate field cannot obtain the read token."""
    module, _home, env = context
    assert_that(module.credential(request=credential_request, env=env)).is_empty()


@pytest.mark.parametrize(
    "key,value",
    [
        ("GITHUB_REPOSITORY", "../project"),
        ("GITHUB_REPOSITORY", "owner/.."),
        ("GITHUB_REPOSITORY", "owner/project?x=1"),
        ("GITHUB_SERVER_URL", "http://github.com"),
        ("GITHUB_SERVER_URL", "https://user@github.com"),
        ("GITHUB_SERVER_URL", "https://github.com/untrusted"),
    ],
)
def test_malformed_identity_cannot_initialize_a_context(
    context: tuple[ModuleType, Path, dict[str, str]],
    tmp_path: Path,
    key: str,
    value: str,
) -> None:
    """Validation occurs before creating or configuring any Git metadata."""
    module, _home, env = context
    env[key] = value
    destination = tmp_path / "uninitialized"
    with pytest.raises(ValueError, match="Invalid review"):
        module.prepare_git_context(home=destination, env=env)
    assert_that(destination.exists()).is_false()


def test_context_never_reuses_existing_metadata(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """A pre-existing repository is refused rather than importing its settings."""
    module, home, env = context
    with pytest.raises(FileExistsError):
        module.prepare_git_context(home=home, env=env)


def test_provider_cli_cannot_inherit_the_git_context(
    context: tuple[ModuleType, Path, dict[str, str]],
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """The real provider shim drops fetch/post tokens and all Git environment keys."""
    auth = load_script("scripts/ci/actions/ai_review_auth.py")
    _module, home, env = context
    binary_dir = tmp_path / "trusted-cli"
    binary_dir.mkdir()
    binary = binary_dir / "claude"
    binary.write_text(
        "#!/usr/bin/env python3\nimport os, json\n"
        "print(json.dumps([key for key in os.environ "
        "if key.startswith('GIT_') or key in ('GH_TOKEN', 'GITHUB_TOKEN')]))\n",
        encoding="utf-8",
    )
    binary.chmod(0o700)
    env["PATH"] = str(binary_dir) + os.pathsep + os.environ["PATH"]
    selected = ["anthropic", "cli", "api_key"]
    row = next(row for row in auth.matrix_rows() if row[:3] == selected)
    auth.stage_cli_boundary(home, env, row)
    result = subprocess.run(
        [str(home / "bin/claude"), "--version"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert_that(json.loads(result.stdout)).is_empty()
    assert_that(env).contains_key("GIT_DIR", "GH_TOKEN", "GITHUB_TOKEN")


@pytest.fixture(name="upstream")
def fixture_large_upstream(
    context: tuple[ModuleType, Path, dict[str, str]],
    tmp_path: Path,
) -> tuple[dict[str, str], str, str]:
    """Build a real two-commit PR graph without a checkout or network access."""
    module, _home, env = context
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    source_env = dict(env)
    source_env.update(
        GIT_AUTHOR_NAME="Fixture",
        GIT_AUTHOR_EMAIL="fixture@example.test",
        GIT_COMMITTER_NAME="Fixture",
        GIT_COMMITTER_EMAIL="fixture@example.test",
    )
    module.prepare_git_context(home=upstream, env=source_env)
    empty = git(source_env, "mktree", text="").stdout.strip()
    base = git(source_env, "commit-tree", empty, text="base\n").stdout.strip()
    contents = "large diff fixture\n" * 21001
    blob = git(source_env, "hash-object", "-w", "--stdin", text=contents).stdout.strip()
    tree = git(
        source_env,
        "mktree",
        text=f"100644 blob {blob}\tlarge.txt\n",
    ).stdout.strip()
    head = git(
        source_env,
        "commit-tree",
        tree,
        "-p",
        base,
        text="head\n",
    ).stdout.strip()
    git(source_env, "update-ref", "refs/pull/42/head", head)
    return source_env, base, head


def test_lintro_reconstructs_a_large_pr_in_an_empty_directory(
    context: tuple[ModuleType, Path, dict[str, str]],
    upstream: tuple[dict[str, str], str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise pinned Lintro's size-refusal fallback with real commits and fetches."""
    _module, _home, env = context
    source_env, base, head = upstream
    # Only the test substitutes a local remote. Production accepts HTTPS only.
    git(env, "config", "remote.origin.url", source_env["GIT_DIR"])
    work = tmp_path / "empty"
    work.mkdir()
    monkeypatch.chdir(work)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    def api(*, args: list[str]) -> subprocess.CompletedProcess[str]:
        """Model only GitHub's immutable compare endpoint; refuse all other reads."""
        assert_that(args).is_equal_to(
            ["api", f"repos/owner/project/compare/{base}...owner:{head}"],
        )
        return subprocess.CompletedProcess(
            args=args,
            returncode=0,
            stdout=json.dumps({"merge_base_commit": {"sha": base}}),
        )

    monkeypatch.setattr(pr_diff_fallback, "_run_gh", api)
    result = pr_diff_fallback.build_local_pr_diff(
        metadata=PRMetadata(
            title="Fixture",
            body="",
            number=42,
            repo="owner/project",
            changed_files=1,
            head_owner="owner",
        ),
        base=base,
        head=head,
        refusal=ReviewContextError(
            "HTTP 406: diff exceeded maximum lines",
            code=ReviewContextErrorCode.GH_DIFF_SIZE_REFUSED,
        ),
    )
    assert_that(result.diff_source).is_equal_to("local-git")
    assert_that(result.head_ref).is_equal_to(head)
    assert_that(result.unified_diff.count("+large diff fixture")).is_equal_to(21001)
    assert_that(list(work.iterdir())).is_empty()
