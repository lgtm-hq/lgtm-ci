# SPDX-License-Identifier: MIT
"""Tell Bash files from others (#1424).

Shared by ``validate_bash_growth.py`` and ``validate_bash_register.py``, so
both mean the same files. Standard library only.
"""

from __future__ import annotations

import codecs
import re

__all__ = ["is_bash"]

_NAMES = (".sh", ".bash", ".zsh", ".ksh")
_MARK = re.compile(rb"#!.*\b(?:bash|dash|ksh|zsh|sh)\b|#\s*shellcheck\s(?:.*\s)?shell=")
_HEAD = 5


def is_bash(path: str, text: bytes) -> bool:
    """Return whether a file is Bash, or a shell close to it.

    Args:
        path: The file's path.
        text: The file's content.

    Returns:
        True when the name says so, or when one of the first five lines that are
        not blank names a shell as the interpreter or for shellcheck.
    """
    if path.endswith(_NAMES):
        return True
    lines = map(bytes.strip, text.removeprefix(codecs.BOM_UTF8).splitlines())
    return any(_MARK.match(line) for line in [line for line in lines if line][:_HEAD])
