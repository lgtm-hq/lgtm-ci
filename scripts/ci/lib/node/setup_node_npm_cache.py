#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Name the npm cache entry actions/setup-node saves, for restore-only (#1778).

The Node test facades call ``actions/setup-node`` at the pinned commit
949feb24 (v7.1.0) without a ``cache`` input. With ``package-manager-cache``
at its default (true) it then caches npm by itself when the ``package.json``
at the workspace root names npm (``getNameFromPackageManagerField`` in
``src/main.ts``): ``devEngines.packageManager`` (an object or an array of
them) with a ``name``, or a top-level ``packageManager``, matching
``^(\\^)?npm(@.*)?$``. It restores the exact key (no restore-keys) and saves
in its post step (``src/cache-restore.ts``, ``src/cache-save.ts``)::

    key:  node-cache-<RUNNER_OS>-<os.arch()>-npm-<hashFiles(lock file)>
    path: the output of `npm config get cache`, run in GITHUB_WORKSPACE

where the lock file is the first of ``package-lock.json``,
``npm-shrinkwrap.json`` and ``yarn.lock`` in the workspace root
(``findLockFile``) and ``hashFiles`` is the sha256 of the file's sha256
digest (``@actions/glob``).

setup-node has no restore-only mode: its post step saves on every miss. With
``cache-mode: restore-only`` the facade therefore turns that cache off
(``package-manager-cache: false``) and restores the same entry with
``actions/cache/restore``, which never saves. This script prints that key
and path as the step outputs ``key`` and ``path``. Both are empty when
setup-node would not cache (the package.json does not name npm, or there is
no lock file): then there is nothing to restore. A key that cannot be
computed (an unknown ``RUNNER_ARCH``, ``npm config get cache`` failing) is a
``::warning`` and empty outputs, so the job restores nothing rather than a
wrong entry.

Environment variables:
    GITHUB_WORKSPACE - The caller's checkout root.
    RUNNER_OS, RUNNER_ARCH - Set by the runner.
    GITHUB_OUTPUT - Step output file; receives key= and path=.

Exit: 0, also when nothing is restored; 1 when a required variable is unset.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess  # nosec B404 - runs the fixed command npm config get cache
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)

# pylint: disable=wrong-import-position
from js_json import JS_WHITESPACE, parse  # noqa: E402

# JavaScript's `.` matches anything but LF, CR, U+2028 and U+2029.
NPM = re.compile(r"\^?npm(@[^\n\r\u2028\u2029]*)?")
LOCK_FILES = ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock")
# RUNNER_ARCH to Node's os.arch().
NODE_ARCH = {"X64": "x64", "ARM64": "arm64", "X86": "ia32", "ARM": "arm"}
NPM_TIMEOUT_SECONDS = 120
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Unknown(ValueError):
    """The key or path cannot be computed as setup-node computes it."""


def names_npm(workspace: Path) -> bool:
    """Return whether setup-node detects npm in the root package.json.

    Args:
        workspace: The checkout root.

    Returns:
        True when setup-node would turn on its npm cache.
    """
    try:
        text = (workspace / "package.json").read_bytes().decode("utf-8", "replace")
        package = parse(text)
    except (OSError, ValueError):
        return False  # setup-node's try/catch returns undefined
    if not isinstance(package, dict):
        return False
    dev_engines = package.get("devEngines")
    wanted = None
    if isinstance(dev_engines, dict):
        wanted = dev_engines.get("packageManager")
    candidates = wanted if isinstance(wanted, list) else [wanted]
    names = [item.get("name") for item in candidates if isinstance(item, dict)]
    names.append(package.get("packageManager"))
    return any(_is_npm(name) for name in names)


def _is_npm(value: object) -> bool:
    """Return whether a packageManager value names npm, as setup-node tests it.

    Args:
        value: The JSON value; only a string can name npm.

    Returns:
        True for ``npm``, ``npm@...`` or ``^npm@...``.
    """
    return isinstance(value, str) and NPM.fullmatch(value) is not None


def lock_file_hash(workspace: Path) -> str:
    """Return setup-node's hash of the root lock file, or "" without one.

    Args:
        workspace: The checkout root.

    Returns:
        The hex sha256 of the lock file's sha256 digest, or "" when none of
        the lock file names is a regular file in the workspace root.
    """
    for name in LOCK_FILES:
        candidate = workspace / name
        if candidate.exists():
            # findLockFile takes the first name present; hashFiles skips a
            # directory, which leaves setup-node no key.
            if not candidate.is_file():
                return ""
            digest = hashlib.sha256(candidate.read_bytes()).digest()
            return hashlib.sha256(digest).hexdigest()
    return ""


def npm_cache_path(workspace: Path) -> str:
    """Return `npm config get cache`, trimmed as JavaScript's trim() does.

    Args:
        workspace: The directory to run npm in.

    Returns:
        The npm cache directory.

    Raises:
        Unknown: When npm fails or prints no single-line path.
    """
    try:
        result = subprocess.run(  # nosec B603 B607 - fixed argv, npm from PATH
            ["npm", "config", "get", "cache"],
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=NPM_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise Unknown(f"npm config get cache did not run ({error})") from error
    path = result.stdout.strip(JS_WHITESPACE)
    if result.returncode != 0 or not path:
        raise Unknown(f"npm config get cache failed (exit {result.returncode})")
    if CONTROL.search(path):
        raise Unknown("npm config get cache printed more than one line")
    return path


def plan(workspace: Path, runner_os: str, runner_arch: str) -> tuple[str, str]:
    """Return the key and path setup-node would cache npm under.

    Args:
        workspace: The checkout root.
        runner_os: RUNNER_OS.
        runner_arch: RUNNER_ARCH.

    Returns:
        ``(key, path)``, both empty when setup-node would not cache npm.

    Raises:
        Unknown: When setup-node would cache but the key or path is unknown.
    """
    if not names_npm(workspace):
        print("package.json does not name npm: setup-node caches nothing")
        return "", ""
    lock_hash = lock_file_hash(workspace)
    if not lock_hash:
        print("no npm lock file in the workspace root: setup-node caches nothing")
        return "", ""
    arch = NODE_ARCH.get(runner_arch)
    if arch is None or not runner_os or CONTROL.search(runner_os):
        raise Unknown(f"unknown runner {runner_os!r}/{runner_arch!r}")
    key = f"node-cache-{runner_os}-{arch}-npm-{lock_hash}"
    return key, npm_cache_path(workspace)


def main() -> int:
    """Write the key and path outputs.

    Returns:
        The exit status.
    """
    try:
        workspace = Path(os.environ["GITHUB_WORKSPACE"])
        output = Path(os.environ["GITHUB_OUTPUT"])
    except KeyError as error:
        print(f"{error.args[0]} is required", file=sys.stderr)
        return 1
    try:
        key, path = plan(
            workspace,
            os.environ.get("RUNNER_OS", ""),
            os.environ.get("RUNNER_ARCH", ""),
        )
    except Unknown as error:
        print(
            f"::warning title=npm cache not restored::{error}; restore-only"
            " restores no npm cache in this run",
        )
        key, path = "", ""
    if key:
        print(f"npm cache: {key} at {path}")
    with output.open("a", encoding="utf-8") as handle:
        handle.write(f"key={key}\npath={path}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
