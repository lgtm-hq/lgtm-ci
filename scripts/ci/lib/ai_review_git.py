#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Give Lintro a private Git context without loading the reviewed checkout.

GitHub can refuse large PR diffs. Lintro reconstructs those from verified
commits, using this fresh bare repository and a repository-scoped read helper.
No worktree, repository configuration, hook, or persisted token is imported.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit


def repository_url(env: Mapping[str, str]) -> str:
    """Validate the workflow's repository and HTTPS GitHub server identity."""
    repo = env.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid review repository")
    if repo.split("/")[-1] in {".", ".."}:
        raise ValueError("Invalid review repository")
    server = env.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    parsed = urlsplit(server)
    if (
        parsed.scheme != "https"
        or not re.fullmatch(r"[A-Za-z0-9.-]+(?::[0-9]+)?", parsed.netloc)
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid review GitHub server")
    return f"{server}/{repo}.git"


def prepare_git_context(home: Path, env: dict[str, str]) -> None:
    """Initialize token-free metadata inside the invocation's private HOME.

    Args:
        home: Newly created, owned invocation home, denied to the provider CLI.
        env: Trusted Lintro environment, updated with its private Git context.
    """
    origin = repository_url(env)
    directory = home / "context.git"
    directory.mkdir(mode=0o700)
    setup_env = {
        "PATH": env["PATH"],
        "HOME": str(home),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    helper = "!" + shlex.join([sys.executable, "-I", str(Path(__file__).resolve())])
    commands = [
        ["git", "init", "--quiet", "--bare", "--template=", str(directory)],
        ["git", "--git-dir", str(directory), "config", "core.hooksPath", os.devnull],
        ["git", "--git-dir", str(directory), "config", "remote.origin.url", origin],
        ["git", "--git-dir", str(directory), "config", "credential.helper", helper],
        [
            "git",
            "--git-dir",
            str(directory),
            "config",
            "credential.useHttpPath",
            "true",
        ],
    ]
    for arguments in commands:
        subprocess.run(
            arguments,
            env=setup_env,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    env.update(setup_env)
    env["GIT_DIR"] = str(directory)


def credential(request: str, env: Mapping[str, str]) -> str:
    """Return the read token only for the configured HTTPS repository.

    Git's credential protocol (git-credential(1)) sends one ``key=value`` per
    line. A key ending in ``[]`` is multi-valued and may repeat: Git sends
    ``capability[]`` (2.46 and later) and one ``wwwauth[]`` per
    ``WWW-Authenticate`` header (2.41 and later) to every helper. Neither is
    needed to choose the answer, so they are skipped; any other repeated key
    is ambiguous and refused.

    Args:
        request: Git's credential protocol request.
        env: Trusted repository identity and workflow read token.

    Returns:
        A credential protocol answer, or nothing for another destination.
    """
    origin = urlsplit(repository_url(env))
    fields: dict[str, str] = {}
    for line in request.splitlines():
        if not line:
            break
        key, separator, value = line.partition("=")
        if not separator:
            return ""
        if key.endswith("[]"):
            continue
        if key in fields:
            return ""
        fields[key] = value
    if (
        fields.get("protocol") != origin.scheme
        or fields.get("host") != origin.netloc
        or fields.get("path") != origin.path.lstrip("/")
    ):
        return ""
    token = env.get("GH_TOKEN", "")
    if not token or any(ord(char) < 33 or ord(char) > 126 for char in token):
        return ""
    return f"username=x-access-token\npassword={token}\n\n"


def main() -> int:
    """Serve Git credential get requests only; never store any credentials."""
    if sys.argv[1:] != ["get"]:
        return 0
    request = sys.stdin.read(8193)
    if len(request) > 8192:
        return 1
    sys.stdout.write(credential(request=request, env=os.environ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
