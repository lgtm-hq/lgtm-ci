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
# Also bash-static, bash-5.2 and ksh93, but not shfmt.
_SHELL = re.compile(r"\b(?:bash|dash|ksh|zsh|sh)(?![a-z_])")
# Programs that take a script of their own: a shell named after one of them is
# its argument. Everything else (env, sudo, nice, ...) only starts the next one.
_OTHER_PROGRAM = re.compile(
    r"(?:python|pypy|ipython|uv|uvx|pipx|poetry|node|deno|bun|bunx|npx|tsx|ts-node|ruby"
    r"|perl|php|lua|Rscript|awk|gawk|sed|make|just|pwsh|osascript|expect|tclsh)[\d.]*",
)
_DIRECTIVE = re.compile(rb"#\s*shellcheck\s(?:.*\s)?shell=")


def _shell_interpreter(line: bytes) -> bool:
    """Return whether a shebang starts a shell, directly or through a wrapper."""
    for word in re.split(r"[\s'\"]+", line[2:].decode("utf-8", errors="replace")):
        word = word.removeprefix("--split-string=").removeprefix("-S")
        if re.match(r"[A-Za-z_]\w*=", word):
            continue  # env sets a variable: its value is not a program.
        name = PurePosixPath(word).name
        if _OTHER_PROGRAM.fullmatch(name):
            return False
        if _SHELL.search(name):
            return True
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
