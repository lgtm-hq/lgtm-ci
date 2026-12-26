#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the generate-sbom inputs and publish the SBOM without following links (#2048).

Usage: ``python3 -I sbom_output.py check|publish``

``check`` reads TARGET, TARGET_TYPE and OUTPUT_FILE and writes the outputs
``target``, ``target-type`` and ``output-file``: the values every later step
uses. They are trimmed as ``getInput()`` of the Actions toolkit trims them, so
the value checked here is the value ``anchore/sbom-action`` reads.

``publish`` copies ``sbom.out`` from SBOM_TOOLING_STAGE, the private directory
``sbom-action`` wrote it to, to OUTPUT_FILE.

Both refuse an OUTPUT_FILE that goes through a symbolic link at any level below
the workspace, RUNNER_TEMP or, for another absolute path, the root. Each
directory is opened relative to the one before it with O_NOFOLLOW, and the file
relative to the last one, so a link created after the check is not followed
either. Windows has no such calls: there each level is checked before use.

This file imports nothing but the standard library, because move-sbom-tooling.sh
stages it alone.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

# What String.prototype.trim() removes. str.strip() differs: it keeps U+FEFF
# and removes U+001C to U+001F and U+0085.
JS_WHITESPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
    "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
TARGET_TYPES = ("dir", "image", "file")
STAGED_SBOM = "sbom.out"
NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
DIRECTORY = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
RELATIVE_OPEN = bool(NO_FOLLOW) and os.open in os.supports_dir_fd


class OutputError(Exception):
    """An input that is refused; the message says why."""


def trimmed(name: str) -> str:
    """Return an environment value trimmed as the Actions toolkit trims it.

    Args:
        name: The variable's name.

    Returns:
        The trimmed value, "" when the variable is not set.

    Raises:
        OutputError: When a control character or line separator is left.
    """
    value = os.environ.get(name, "").strip(JS_WHITESPACE)
    if any(unicodedata.category(char) in {"Cc", "Zl", "Zp"} for char in value):
        raise OutputError(f"{name} contains a control character.")
    return value


@dataclass(frozen=True)
class Folder:
    """A directory reached without following a link below its starting point.

    Attributes:
        path: Its path, for messages and for systems without relative opens.
        handle: Its open descriptor, or None on those systems.
    """

    path: str
    handle: int | None

    @classmethod
    def start(cls, path: str) -> Folder:
        """Open the starting point, a directory the caller's files cannot change."""
        return cls(path, os.open(path, DIRECTORY) if RELATIVE_OPEN else None)

    def _name(self, name: str) -> str:
        """Return how to name an entry in a call that also takes ``handle``."""
        return os.path.join(self.path, name) if self.handle is None else name

    def close(self) -> None:
        """Close the descriptor."""
        if self.handle is not None:
            os.close(self.handle)

    def mode(self, name: str) -> int | None:
        """Return the mode of an entry itself, or None when there is none.

        Raises:
            OutputError: When the entry is a symbolic link.
        """
        try:
            mode = os.stat(
                self._name(name),
                dir_fd=self.handle,
                follow_symlinks=False,
            ).st_mode
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(mode):
            raise OutputError(
                f"The SBOM output file goes through a symbolic link"
                f" ({os.path.join(self.path, name)})."
                " Remove the link or set output-file to another path.",
            )
        return mode

    def enter(self, name: str) -> Folder:
        """Open a directory in this one.

        Raises:
            OutputError: When it is missing, a link or not a directory.
        """
        path = os.path.join(self.path, name)
        mode = self.mode(name)
        if mode is None or not stat.S_ISDIR(mode):
            raise OutputError(f"The SBOM output directory does not exist: {path}")
        if self.handle is None:
            return Folder(path, None)
        return Folder(path, os.open(name, DIRECTORY | NO_FOLLOW, dir_fd=self.handle))

    def check_file(self, name: str) -> None:
        """Refuse an entry that exists and is not a regular file.

        Raises:
            OutputError: When it is a link, a directory or a special file.
        """
        mode = self.mode(name)
        if mode is not None and not stat.S_ISREG(mode):
            path = os.path.join(self.path, name)
            raise OutputError(f"The SBOM output file is not a regular file: {path}")

    def write(self, name: str, source: Path) -> None:
        """Copy ``source`` over the regular file ``name``, or create it.

        Raises:
            OutputError: When ``name`` is not a regular file.
        """
        self.check_file(name)
        flags = os.O_WRONLY | os.O_CREAT | NO_FOLLOW
        # Without O_NONBLOCK, opening a FIFO that replaced the file would hang.
        flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        # The source first: without it, no empty output file is left behind.
        with source.open("rb") as sbom:
            handle = os.open(self._name(name), flags, 0o644, dir_fd=self.handle)
            with os.fdopen(handle, "wb") as output:
                # Emptied only now, once it is known to be a regular file.
                if not stat.S_ISREG(os.fstat(output.fileno()).st_mode):
                    raise OutputError("The SBOM output file is not a regular file.")
                output.truncate(0)
                shutil.copyfileobj(sbom, output)


def split(output_file: str) -> tuple[str, list[str]]:
    """Return the trusted starting directory of a path and the names below it.

    The runner made the workspace and RUNNER_TEMP, so a link above them (macOS
    has one at ``/var``) is not the caller's repository's doing.

    Args:
        output_file: The trimmed output path, not empty.

    Returns:
        The starting directory, and each name to go through from there.

    Raises:
        OutputError: When the path ends in a directory.
    """
    workspace = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
    # Judged on the text: Path drops a trailing separator or "." and would name
    # the file before it.
    if output_file == "." or output_file.endswith(("/", "\\", "/.", "\\.")):
        raise OutputError(f"The SBOM output file is a directory: {output_file}")
    path = Path(output_file)
    start, below = Path(workspace), path
    if path.is_absolute():
        roots = [Path(workspace), Path(os.environ.get("RUNNER_TEMP") or workspace)]
        start = next((r for r in roots if path.is_relative_to(r)), Path(path.anchor))
        below = path.relative_to(start)
    names = list(below.parts)
    if not names or names[-1] == "..":
        raise OutputError(f"The SBOM output file is a directory: {output_file}")
    return str(start), names


def open_parent(output_file: str) -> tuple[Folder, str]:
    """Open the directory that holds the output file.

    Args:
        output_file: The trimmed output path, not empty.

    Returns:
        The directory, for the caller to close, and the file's name in it.
    """
    start, names = split(output_file)
    folder = Folder.start(start)
    for name in names[:-1]:
        try:
            child = folder.enter(name)
        finally:
            folder.close()
        folder = child
    return folder, names[-1]


def check() -> None:
    """Check the inputs and write the values the later steps use.

    Raises:
        OutputError: When an input is refused.
    """
    target, target_type = trimmed("TARGET"), trimmed("TARGET_TYPE").lower()
    if target_type not in TARGET_TYPES:
        raise OutputError(f"target-type must be one of: {', '.join(TARGET_TYPES)}.")
    if not target:
        raise OutputError("The SBOM target is empty.")
    output_file = trimmed("OUTPUT_FILE")
    if output_file:
        folder, name = open_parent(output_file)
        try:
            folder.check_file(name)
        finally:
            folder.close()
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
        outputs.write(f"target={target}\ntarget-type={target_type}\n")
        outputs.write(f"output-file={output_file}\n")


def publish() -> None:
    """Copy the staged SBOM to the output file.

    Raises:
        OutputError: When the output file is refused.
    """
    source = Path(os.environ["SBOM_TOOLING_STAGE"]) / STAGED_SBOM
    output_file = trimmed("OUTPUT_FILE")
    if not output_file:
        raise OutputError("OUTPUT_FILE is empty.")
    folder, name = open_parent(output_file)
    try:
        folder.write(name, source)
    finally:
        folder.close()


def main(arguments: list[str]) -> int:
    """Run one command.

    Args:
        arguments: The command-line arguments, without the program's name.

    Returns:
        0 on success, 1 when an input is refused, 2 for a wrong command.
    """
    commands = {"check": check, "publish": publish}
    if len(arguments) != 1 or arguments[0] not in commands:
        print("usage: sbom_output.py check|publish", file=sys.stderr)
        return 2
    try:
        commands[arguments[0]]()
    except (OutputError, OSError) as error:
        # Escaped as workflow command data: a path may hold a percent sign.
        text = str(error).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error::{text}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
