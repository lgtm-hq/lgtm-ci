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
_SHELL = re.compile(rb"#!.*\b(?:bash|dash|ksh|zsh|sh)\b")
_DIRECTIVE = re.compile(rb"#\s*shellcheck\s(?:.*\s)?shell=")


def is_bash(path: str, text: bytes) -> bool:
    """Return whether a file is Bash, or a shell close to it.

    The ending decides when it is known, in upper or lower case and before an
    ``.in``. Any other file is Bash when its first line that is not blank names
    a shell as the interpreter, or when the comments at its start tell
    shellcheck which shell it is.

    Args:
        path: The file's path.
        text: The file's content.

    Returns:
        True for a Bash file.
    """
    ending = PurePosixPath(path.lower().removesuffix(".in")).suffix
    if ending in _BASH or ending in _OTHER:
        return ending in _BASH
    stripped = map(bytes.strip, text.removeprefix(codecs.BOM_UTF8).splitlines())
    lines = [line for line in stripped if line]
    if lines and lines[0].startswith(b"#!"):
        return bool(_SHELL.match(lines[0]))
    comments = takewhile(lambda line: line.startswith(b"#"), lines)
    return any(_DIRECTIVE.match(line) for line in comments)
