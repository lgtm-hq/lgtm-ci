# SPDX-License-Identifier: MIT
"""Tell Bash files from others (#1424).

Shared by ``validate_bash_growth.py`` and ``validate_bash_register.py``, so
both mean the same files. Standard library only.
"""

from __future__ import annotations

import codecs
import re
from itertools import takewhile
from pathlib import PurePosixPath

__all__ = ["is_bash"]

_BASH = {".sh", ".bash", ".zsh", ".ksh"}
# Files with these endings can quote Bash, but are not Bash.
_OTHER = {
    ".allowlist",
    ".awk",
    ".cfg",
    ".css",
    ".csv",
    ".env",
    ".go",
    ".html",
    ".ini",
    ".j2",
    ".jq",
    ".js",
    ".json",
    ".lock",
    ".md",
    ".mjs",
    ".pl",
    ".ps1",
    ".py",
    ".rb",
    ".rs",
    ".rst",
    ".sql",
    ".toml",
    ".ts",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
# bash-static, bash-5.2 and ksh93 are shells too; shfmt is not.
_SHELL = re.compile(r"(?:bash|dash|ksh|zsh|sh)(?![a-z_])")
_WRAPPERS = {"env", "sudo", "busybox"}
_WITH_VALUE = {"-u", "--unset", "-C", "--chdir", "-a", "--argv0"}
_DIRECTIVE = re.compile(rb"#\s*shellcheck\s(?:.*\s)?shell=")


def _shell_interpreter(line: bytes) -> bool:
    """Check the program a shebang starts, ignoring that program's arguments."""
    text = line[2:].decode("utf-8", errors="replace")
    # env takes a whole command as one value: -S "bash -e", --split-string=bash.
    text = re.sub(r"\s(?:-S|--split-string)[\s=]*", " ", text)
    words = iter(re.split(r"[\s'\"]+", text.strip()))
    for word in words:
        if word in _WITH_VALUE:
            next(words, None)
        elif word and not word.startswith("-") and "=" not in word:
            command = PurePosixPath(word).name
            if command not in _WRAPPERS:
                return bool(_SHELL.match(command))
    return False


def is_bash(path: str, text: bytes) -> bool:
    """Return whether a file is Bash, or a shell close to it.

    A shell's ending decides, in upper or lower case and before an ``.in``. So
    does a first line that is not blank and names a shell as the interpreter,
    whatever the ending is. A file without a known ending is also Bash when the
    comments at its start tell shellcheck which shell it is.

    Args:
        path: The file's path.
        text: The file's content.

    Returns:
        True for a Bash file.
    """
    ending = PurePosixPath(path.lower().removesuffix(".in")).suffix
    if ending in _BASH:
        return True
    stripped = map(bytes.strip, text.removeprefix(codecs.BOM_UTF8).splitlines())
    lines = [line for line in stripped if line]
    if lines and lines[0].startswith(b"#!"):
        return _shell_interpreter(lines[0])
    comments = takewhile(lambda line: line.startswith(b"#"), lines)
    return ending not in _OTHER and any(_DIRECTIVE.match(line) for line in comments)
