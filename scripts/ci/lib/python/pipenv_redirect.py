#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check a Pipenv 2026.19 redirect before querying the venv and again at removal.

Pipenv writes the physical environment path plus a newline, the project
directory in .project, and the redirect's device, inode and modification
time in .pipenv-redirect. Require all three to agree. Never resolve a
path supplied by the redirect or accept a prefix of its contents.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path


def _read(path: Path) -> tuple[bytes, os.stat_result]:
    """Read a small regular file without following a symlink.

    Args:
        path: The redirect or a Pipenv ownership record.

    Returns:
        The whole file and its metadata.

    Raises:
        ValueError: The file is not regular, was replaced or is too large.
    """
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
        raise ValueError
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        data = stream.read(info.st_size + 1)
    if len(data) != info.st_size:
        raise ValueError
    return data, info


def _check(root: Path) -> tuple[Path, str]:
    """Verify the redirect and both records in the named job environment.

    Args:
        root: The job's canonical venvs directory.

    Returns:
        The environment path and Pipenv's redirect identity.

    Raises:
        ValueError: The redirect is not attributable to this project.
    """
    data, info = _read(Path(".venv"))
    raw = data.decode("utf-8").removesuffix(os.linesep)
    if "\n" in raw or "\r" in raw or "\x00" in raw:
        raise ValueError
    target = Path(raw)
    if (
        target.parent != root
        or target.name == ".."
        or data != f"{target}{os.linesep}".encode()
    ):
        raise ValueError
    if not stat.S_ISDIR(target.lstat().st_mode):
        raise ValueError
    identity = f"{info.st_dev}:{info.st_ino}:{info.st_mtime_ns}"
    if not info.st_ino or _read(target / ".pipenv-redirect")[0] != identity.encode():
        raise ValueError
    # Pipenv records the directory as the shell named it, so a project reached
    # through a symlink has another spelling. Compare the directory itself.
    project = Path(_read(target / ".project")[0].decode("utf-8"))
    if not project.is_absolute() or not project.samefile(Path.cwd()):
        raise ValueError
    return target, identity


def main(args: list[str]) -> int:
    """Print the identity, or remove only the same file for the verified venv.

    Args:
        args: The venvs directory, optionally followed by identity and venv.

    Returns:
        Zero on success, one when ownership is uncertain or cleanup fails.
    """
    try:
        target, identity = _check(Path(args[0]))
        if len(args) == 1:
            print(identity)
        elif args[1] == identity and Path(args[2]) == target:
            Path(".venv").unlink()
        else:
            return 1
    except (OSError, ValueError):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
