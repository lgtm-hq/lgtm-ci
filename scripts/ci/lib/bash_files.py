# SPDX-License-Identifier: MIT
"""Tell shell files from others, and Bash from other shells (#1424, #2178).

The one rule of this repository: ``validate_bash_growth.py`` and
``validate_bash_register.py`` ask it which files are Bash or close to it, and
``bats_coverage_scope.py`` which of them kcov can follow. Standard library only.
"""

from __future__ import annotations

import codecs
import re
from enum import Enum
from itertools import takewhile
from pathlib import PurePosixPath

__all__ = ["Shell", "is_bash", "shell_of"]


class Shell(Enum):
    """What a shell file is written for."""

    BASH = "bash"
    #: ``sh`` and ``dash``: Bash can run it, and often another shell does.
    SH = "sh"
    #: Another shell, or a shell's ending on a script for another program.
    OTHER = "other"
    #: A file ending in ``.in``: a script is made from it.
    TEMPLATE = "template"


#: What an ending says when neither the first line nor shellcheck's says more.
_BASH = {
    ".sh": Shell.BASH,
    ".bash": Shell.BASH,
    ".zsh": Shell.OTHER,
    ".ksh": Shell.OTHER,
}
_WORDS = {"bash": Shell.BASH, "sh": Shell.SH, "dash": Shell.SH, "busybox": Shell.SH}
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
# Also bash-static, bash-5.2, ksh93 and the restricted rbash, but neither shfmt nor
# rsh, which runs a command on another machine.
_SHELL = re.compile(r"\b(?:r(?=bash|ksh|zsh))?(bash|dash|ksh|zsh|sh)(?![a-z_])")
# Programs that take a script of their own: a shell named after one of them is
# its argument. Everything else (env, sudo, nice, ...) only starts the next one.
_OTHER_PROGRAM = re.compile(
    r"(?:python|pypy|ipython|uv|uvx|pipx|poetry|node|deno|bun|bunx|npx|tsx|ts-node|ruby"
    r"|perl|php|lua|Rscript|awk|gawk|sed|make|just|pwsh|osascript|expect|tclsh)[\d.]*",
)
_DIRECTIVE = re.compile(rb"#\s*shellcheck\s(?:.*\s)?shell=([a-z]*)")


def _shell_interpreter(line: bytes) -> str:
    """Return the shell a shebang starts, directly or through a wrapper, or none."""
    for word in re.split(r"[\s'\"]+", line[2:].decode("utf-8", errors="replace")):
        word = word.removeprefix("--split-string=").removeprefix("-S")
        if re.match(r"[A-Za-z_]\w*=", word):
            continue  # env sets a variable: its value is not a program.
        name = PurePosixPath(word).name
        if _OTHER_PROGRAM.fullmatch(name):
            return ""
        if found := _SHELL.search(name):
            return found[1]
    return ""


def shell_of(path: str, text: bytes) -> Shell | None:
    """Return what a shell file is written for, or None when it is no shell file.

    A shell's ending makes a file one, in upper or lower case and before an ``.in``.
    So does a first line that is not blank and names a shell as the interpreter,
    whatever the ending is. A file without a known ending is also one when the
    comments at its start tell shellcheck which shell it is.

    Which shell it is says the first line, then the comment for shellcheck, then the
    ending.

    Args:
        path: The file's path.
        text: The file's content, or as much of it as its leading comments need.

    Returns:
        The kind of shell file.
    """
    name = path.lower()
    ending = PurePosixPath(name.removesuffix(".in")).suffix
    own = _BASH.get(ending)
    stripped = map(bytes.strip, text.removeprefix(codecs.BOM_UTF8).splitlines())
    lines = [line for line in stripped if line]
    if lines and lines[0].startswith(b"#!"):
        shell = _shell_interpreter(lines[0])
        found = _WORDS.get(shell, Shell.OTHER) if shell or own else None
    else:
        comments = takewhile(lambda line: line.startswith(b"#"), lines)
        said = next(filter(None, map(_DIRECTIVE.match, comments)), None)
        if said and (own or ending not in _OTHER):
            found = _WORDS.get(said[1].decode("ascii"), Shell.OTHER)
        else:
            found = own
    return Shell.TEMPLATE if found and name.endswith(".in") else found


def is_bash(path: str, text: bytes) -> bool:
    """Return whether a file is Bash, a shell close to it, or a template of one."""
    return shell_of(path, text) is not None
