# SPDX-License-Identifier: MIT
"""Offline Git context, PR head checkout and credential scoping for reviews."""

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
from lintro.ai.review import pr_head, pr_head_cache
from lintro.ai.review.context import pr_diff_fallback
from lintro.ai.review.enums.review_context_error_code import ReviewContextErrorCode
from lintro.ai.review.exceptions import ReviewContextError
from lintro.ai.review.models.pr_metadata import PRMetadata


@pytest.fixture(name="context")
def fixture_context(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> tuple[ModuleType, Path, dict[str, str]]:
    """Prepare the review cwd with dummy credentials, without network access."""
    module = load_script("scripts/ci/lib/ai_review_git.py")
    work = tmp_path / "private work"
    work.mkdir(mode=0o700)
    (work / ".lintro-config.yaml").write_text("{}\n", encoding="utf-8")
    env = {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "GIT_DIR": "/inherited/elsewhere.git",
        "GH_TOKEN": "dummy-read-token",
        "GITHUB_TOKEN": "dummy-write-token",
        "GITHUB_REPOSITORY": "owner/project",
        "GITHUB_SERVER_URL": "https://github.com",
    }
    module.prepare_git_context(work=work, env=env)
    return module, work, env


def git(
    env: dict[str, str],
    *args: str,
    cwd: Path | None = None,
    text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Invoke real Git against dummy private metadata, never ambient config."""
    return subprocess.run(
        ["git", *args],
        env=env,
        cwd=cwd,
        input=text,
        capture_output=True,
        text=True,
        check=check,
        timeout=30,
    )


def test_review_cwd_holds_only_an_empty_repository_and_config(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """The cwd is a token-free repository with no commit and no PR file (#1954)."""
    _module, work, env = context
    entries = sorted(entry.name for entry in work.iterdir())
    assert_that(entries).is_equal_to([".git", ".lintro-config.yaml"])
    assert_that((work / ".lintro-config.yaml").read_text()).is_equal_to("{}\n")
    top = git(env, "rev-parse", "--show-toplevel", cwd=work).stdout.strip()
    assert_that(Path(top).resolve()).is_equal_to(work.resolve())
    bare = git(env, "rev-parse", "--is-bare-repository", cwd=work).stdout.strip()
    assert_that(bare).is_equal_to("false")
    head = git(env, "rev-parse", "--verify", "-q", "HEAD", cwd=work, check=False)
    assert_that(head.returncode).is_not_zero()
    tracked = git(env, "ls-files", cwd=work).stdout
    assert_that(tracked).is_empty()
    config = (work / ".git/config").read_text(encoding="utf-8")
    assert_that(config).contains("https://github.com/owner/project.git")
    (
        assert_that(config)
        .does_not_contain("dummy-read-token")
        .does_not_contain("dummy-write-token")
    )
    assert_that(list((work / ".git").glob("hooks/*"))).is_empty()
    hooks = git(env, "config", "core.hooksPath", cwd=work).stdout.strip()
    assert_that(hooks).is_equal_to(os.devnull)
    assert_that(env).does_not_contain_key("GIT_DIR")
    assert_that(env["GIT_CONFIG_GLOBAL"]).is_equal_to(os.devnull)
    assert_that(env["GIT_CONFIG_NOSYSTEM"]).is_equal_to("1")
    for path in work.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert_that(content).does_not_contain(b"dummy-read-token")
            assert_that(content).does_not_contain(b"dummy-write-token")


@pytest.mark.parametrize("planted", ["AGENTS.md", "src"])
def test_review_cwd_with_other_content_is_refused(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    planted: str,
) -> None:
    """Anything besides the empty config is refused before Git runs."""
    module = load_script("scripts/ci/lib/ai_review_git.py")
    work = tmp_path / "work"
    work.mkdir()
    (work / planted).mkdir()
    env = {"PATH": os.defpath, "GITHUB_REPOSITORY": "owner/project"}
    with pytest.raises(ValueError, match="must be empty"):
        module.prepare_git_context(work=work, env=env)
    assert_that((work / ".git").exists()).is_false()


def test_git_credential_protocol_uses_only_read_token(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """Real Git invokes the quoted helper even with spaces in the private path."""
    _module, work, env = context
    result = git(
        env,
        "credential",
        "fill",
        cwd=work,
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
    _module, work, env = context
    result = git(
        env,
        "credential",
        "fill",
        cwd=work,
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
    work = tmp_path / "work"
    work.mkdir(mode=0o700)
    env = {
        "PATH": os.environ["PATH"],
        "GH_TOKEN": "dummy-read-token",
        "GITHUB_TOKEN": "dummy-write-token",
        "GITHUB_REPOSITORY": "owner/project",
        "GITHUB_SERVER_URL": server,
    }
    module.prepare_git_context(work=work, env=env)
    trusted = dict(env, GIT_SSL_CAINFO=str(cert))
    result = git(trusted, "ls-remote", "origin", cwd=work, check=False)
    expected = base64.b64encode(b"x-access-token:dummy-read-token").decode()
    assert_that(received).is_equal_to([f"Basic {expected}"])
    assert_that(result.returncode).is_not_zero()
    (
        assert_that(result.stderr)
        .does_not_contain("dummy-read-token")
        .does_not_contain("dummy-write-token")
    )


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
    module, _work, env = context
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
    module, _work, env = context
    env[key] = value
    destination = tmp_path / "uninitialized"
    with pytest.raises(ValueError, match="Invalid review"):
        module.prepare_git_context(work=destination, env=env)
    assert_that(destination.exists()).is_false()


def test_context_never_reuses_existing_metadata(
    context: tuple[ModuleType, Path, dict[str, str]],
) -> None:
    """A pre-existing repository is refused rather than importing its settings."""
    module, work, env = context
    with pytest.raises(FileExistsError):
        module.prepare_git_context(work=work, env=env)


def test_provider_cli_cannot_inherit_the_git_context(
    context: tuple[ModuleType, Path, dict[str, str]],
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
) -> None:
    """The real provider shim drops fetch/post tokens and all Git environment keys."""
    auth = load_script("scripts/ci/actions/ai_review_auth.py")
    _module, _work, env = context
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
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
    assert_that(env).contains_key("GIT_CONFIG_GLOBAL", "GH_TOKEN", "GITHUB_TOKEN")


@pytest.fixture(name="upstream")
def fixture_large_upstream(
    context: tuple[ModuleType, Path, dict[str, str]],
    tmp_path: Path,
) -> tuple[dict[str, str], str, str]:
    """Build a real two-commit PR graph without a checkout or network access."""
    _module, _work, env = context
    upstream = tmp_path / "upstream.git"
    source_env = dict(env)
    source_env.update(
        GIT_DIR=str(upstream),
        GIT_AUTHOR_NAME="Fixture",
        GIT_AUTHOR_EMAIL="fixture@example.test",
        GIT_COMMITTER_NAME="Fixture",
        GIT_COMMITTER_EMAIL="fixture@example.test",
    )
    git(source_env, "init", "--quiet", "--bare", "--template=", str(upstream))
    empty = git(source_env, "mktree", text="").stdout.strip()
    base = git(source_env, "commit-tree", empty, text="base\n").stdout.strip()
    contents = "large diff fixture\n" * 21001
    blob = git(source_env, "hash-object", "-w", "--stdin", text=contents).stdout.strip()
    planted = git(
        source_env,
        "hash-object",
        "-w",
        "--stdin",
        text="planted agent instructions\n",
    ).stdout.strip()
    config = git(
        source_env,
        "hash-object",
        "-w",
        "--stdin",
        text="ai:\n  review:\n    depth: 3\n",
    ).stdout.strip()
    tree = git(
        source_env,
        "mktree",
        text=(
            f"100644 blob {config}\t.lintro-config.yaml\n"
            f"100644 blob {planted}\tAGENTS.md\n"
            f"100644 blob {blob}\tlarge.txt\n"
        ),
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


def test_lintro_reconstructs_a_large_pr_in_the_empty_repository(
    context: tuple[ModuleType, Path, dict[str, str]],
    upstream: tuple[dict[str, str], str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise pinned Lintro's size-refusal fallback with real commits and fetches."""
    _module, work, env = context
    source_env, base, head = upstream
    # Only the test substitutes a local remote. Production accepts HTTPS only.
    git(env, "config", "remote.origin.url", source_env["GIT_DIR"], cwd=work)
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
    entries = sorted(entry.name for entry in work.iterdir())
    assert_that(entries).is_equal_to([".git", ".lintro-config.yaml"])


@pytest.fixture(name="lintro_repo")
def fixture_lintro_repo(
    context: tuple[ModuleType, Path, dict[str, str]],
    upstream: tuple[dict[str, str], str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path, str]:
    """Run as Lintro does: cwd at the prepared repository, private cache aside."""
    _module, work, env = context
    source_env, _base, head = upstream
    git(env, "config", "remote.origin.url", source_env["GIT_DIR"], cwd=work)
    cache = tmp_path / "private cache"
    cache.mkdir(mode=0o700)
    monkeypatch.chdir(work)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv(pr_head_cache.CACHE_DIR_ENV, str(cache))
    # Linux's shared /tmp fails Lintro's ancestor check; stop the walk at
    # this test's private root, as Lintro's own suite does.
    monkeypatch.setattr(pr_head_cache, "_ANCESTOR_ROOT", tmp_path)
    return work, cache, head


def test_lintro_checks_out_the_verified_head_outside_the_cwd(
    lintro_repo: tuple[Path, Path, str],
) -> None:
    """Pinned Lintro fetches, verifies and masks the head in its cache (#1954)."""
    work, cache, head = lintro_repo
    worktree = pr_head.checkout_pr_head(pr_number=42, head_oid=head)
    try:
        if worktree is None:
            pytest.fail("Lintro did not check out the PR head")
        tree = Path(worktree.path)
        assert_that(worktree.head_oid).is_equal_to(head)
        assert_that(worktree.masked).is_true()
        assert_that(worktree.masked_paths).contains("AGENTS.md")
        assert_that(tree.resolve().is_relative_to(cache.resolve())).is_true()
        assert_that((tree / "large.txt").is_file()).is_true()
        assert_that((tree / "AGENTS.md").exists()).is_false()
        entries = sorted(entry.name for entry in work.iterdir())
        assert_that(entries).is_equal_to([".git", ".lintro-config.yaml"])
        # The head's own config stays in the head tree; the cwd keeps ``{}``.
        assert_that((work / ".lintro-config.yaml").read_text()).is_equal_to("{}\n")
    finally:
        pr_head.remove_pr_head(worktree)


def test_lintro_has_no_tree_when_the_head_does_not_match(
    lintro_repo: tuple[Path, Path, str],
) -> None:
    """A moved head is refused: the run degrades to no tree, never the ambient cwd."""
    work, _cache, _head = lintro_repo
    worktree = pr_head.checkout_pr_head(pr_number=42, head_oid="0" * 40)
    assert_that(worktree).is_none()
    entries = sorted(entry.name for entry in work.iterdir())
    assert_that(entries).is_equal_to([".git", ".lintro-config.yaml"])


class _GitHttpBackend(BaseHTTPRequestHandler):
    """Serve one bare repository via git http-backend behind a token challenge."""

    project_root = Path()
    expected = ""
    received: list[str] = []

    def _cgi_env(self, path: str, query: str, length: int) -> dict[str, str]:
        """Build the CGI environment git http-backend reads."""
        cgi = {
            "PATH": os.environ["PATH"],
            "GIT_PROJECT_ROOT": str(self.project_root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "REQUEST_METHOD": self.command,
            "PATH_INFO": path,
            "QUERY_STRING": query,
            "CONTENT_TYPE": self.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": str(length),
            "REMOTE_USER": "x-access-token",
        }
        for header, key in (
            ("Git-Protocol", "GIT_PROTOCOL"),
            ("Content-Encoding", "HTTP_CONTENT_ENCODING"),
        ):
            if self.headers.get(header):
                cgi[key] = self.headers[header]
        return cgi

    def _serve(self) -> None:
        """Challenge without the read token; otherwise run the CGI backend."""
        authorization = self.headers.get("Authorization")
        if authorization is not None:
            self.received.append(authorization)
        if authorization != self.expected:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        path, _, query = self.path.partition("?")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        output = subprocess.run(
            ["git", "http-backend"],
            env=self._cgi_env(path, query, len(body)),
            input=body,
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
        head, _, payload = output.partition(b"\r\n\r\n")
        status, headers = 200, []
        for line in head.decode().split("\r\n"):
            name, _, value = line.partition(":")
            if name.lower() == "status":
                status = int(value.split()[0])
            elif name:
                headers.append((name, value.strip()))
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    # http.server dispatches requests to these exact method names.
    def do_GET(self) -> None:  # noqa: N802  # pylint: disable=invalid-name
        """Serve the ref advertisement."""
        self._serve()

    def do_POST(self) -> None:  # noqa: N802  # pylint: disable=invalid-name
        """Serve upload-pack requests."""
        self._serve()

    def log_message(self, *_args: object) -> None:
        """Keep the test output quiet."""


READ_AUTHORIZATION = (
    "Basic " + base64.b64encode(b"x-access-token:dummy-read-token").decode()
)


@pytest.fixture(name="git_https_origin")
def fixture_git_https_origin(
    upstream: tuple[dict[str, str], str, str],
    https_origin: tuple[str, Path, list[str]],
    tmp_path: Path,
) -> Iterator[tuple[str, Path, list[str]]]:
    """Serve the upstream as ``owner/project.git`` over token-gated HTTPS."""
    source_env, _base, _head = upstream
    _challenge, cert, _ = https_origin
    root = tmp_path / "served"
    (root / "owner").mkdir(parents=True)
    (root / "owner/project.git").symlink_to(source_env["GIT_DIR"])
    received: list[str] = []
    handler = type(
        "Handler",
        (_GitHttpBackend,),
        {"project_root": root, "expected": READ_AUTHORIZATION, "received": received},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certfile=cert, keyfile=tmp_path / "key.pem")
    server.socket = tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"https://127.0.0.1:{server.server_address[1]}", cert, received
    finally:
        server.shutdown()
        server.server_close()


def assert_no_token_on_disk(root: Path) -> None:
    """Fail when any regular file under ``root`` holds a dummy token."""
    secrets = (
        b"dummy-read-token",
        b"dummy-write-token",
        READ_AUTHORIZATION.split()[1].encode(),
    )
    files = [
        path for path in root.rglob("*") if path.is_file() and not path.is_symlink()
    ]
    assert_that(files).is_not_empty()
    for path in files:
        content = path.read_bytes()
        for secret in secrets:
            assert_that(content).described_as(str(path)).does_not_contain(secret)


def run_as_lintro(
    env: dict[str, str],
    work: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enter the prepared repository with Lintro's private cache beside it."""
    cache = tmp_path / "private cache"
    cache.mkdir(mode=0o700)
    monkeypatch.chdir(work)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv(pr_head_cache.CACHE_DIR_ENV, str(cache))
    # Linux's shared /tmp fails Lintro's ancestor check; stop at tmp_path.
    monkeypatch.setattr(pr_head_cache, "_ANCESTOR_ROOT", tmp_path)


def test_authenticated_https_checkout_leaves_no_token_on_disk(
    context: tuple[ModuleType, Path, dict[str, str]],
    upstream: tuple[dict[str, str], str, str],
    git_https_origin: tuple[str, Path, list[str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetch and check out the head over token-gated HTTPS, then scan the disk.

    Combines the helper's HTTPS authentication with Lintro's real PR head
    checkout (#1268, #1954): after the fetch, neither the read nor the write
    token is persisted anywhere under the review cwd, Lintro's cache or HOME.
    """
    _module, work, env = context
    head = upstream[2]
    origin, cert, received = git_https_origin
    env.update(GITHUB_SERVER_URL=origin, PATH=os.environ["PATH"])
    git(env, "config", "remote.origin.url", f"{origin}/owner/project.git", cwd=work)
    run_as_lintro(env, work, tmp_path, monkeypatch)
    monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
    worktree = pr_head.checkout_pr_head(pr_number=42, head_oid=head)
    try:
        if worktree is None:
            pytest.fail("Lintro did not check out the PR head over HTTPS")
        assert_that(worktree.head_oid).is_equal_to(head)
        assert_that((Path(worktree.path) / "large.txt").is_file()).is_true()
        # Git authenticated with the read token, and only with it.
        assert_that(set(received)).is_equal_to({READ_AUTHORIZATION})
        # HOME is tmp_path: the review cwd, Lintro's cache and the upstream.
        assert_no_token_on_disk(Path(env["HOME"]))
        config = git(env, "config", "--list", "--show-origin", cwd=work).stdout
        assert_that(config).does_not_contain("dummy-read-token")
    finally:
        pr_head.remove_pr_head(worktree)
