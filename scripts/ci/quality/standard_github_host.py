# SPDX-License-Identifier: MIT
"""Find scripts that start gh past ``lib/github/run-gh``, or name a fixed API (#2183).

``run-gh`` gives ``gh`` the server and the token of the run. A command that is ``gh``
itself, in Bash or Python, asks github.com with the token of another server. The rule
sees the words of commands, so a message that mentions ``gh`` is fine. It finds what
somebody writes without thinking of another server, not what somebody hides.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _path in (HERE.parent / "lib", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# pylint: disable=wrong-import-position
import standard_shell  # noqa: E402
from bash_files import is_bash  # noqa: E402
from standard_offence import Offence  # noqa: E402

RULE = "github-host"
#: The launcher, and files that name the address of github.com and send no token.
KNOWN = (
    "scripts/ci/catalog/consumer_privacy.py",
    "scripts/ci/lib/github/gh_launcher.py",
    "scripts/ci/lib/github/run-chosen-gh",
    "scripts/ci/lib/github/run-gh",
    "scripts/ci/lib/github_host.py",
    "scripts/ci/quality/standard_github_host.py",
)
GH = "starts gh without lib/github/run-gh"
API = "names https://api.github.com; use api_url() of lib/github_host.py"
_FIXED = "https://api.github.com"
_GH = re.compile(r"""["']?(?:[^\s"']*/)?gh["']?""")
_NAMED = re.compile(
    r"""^\s*\w+=["']?(?:\$\{\w+:-)?(?:[^\s"'$]*/)?gh\}?["']?\s*$""", re.M
)
_WORDS = re.compile(
    r"(?:\S*/)?gh"
    r"(?: (?:api|attestation|auth|issue|label|pr|release|repo|run|workflow)\b.*)?",
    re.DOTALL,
)
GIT = (
    "sends git to a fixed github.com for a repository of the run; use GITHUB_SERVER_URL"
)
_ASKS = re.compile(r"(?:type|hash|which|for) |command -p?[vV]")  # whether gh is there
#: github.com with a login, or with an owner that is only known in the run.
_OWN = re.compile(r"""@github\.com\b|//github\.com/["']?\$""")


def _bash(text: str) -> Iterator[tuple[int, str]]:
    """Yield the line and the fault of each command of a Bash script."""
    for match in _NAMED.finditer(text):
        yield text.count("\n", 0, match.end()) + 1, GH
    for line, words in standard_shell.commands(text):
        if any(map(_GH.fullmatch, words)) and not _ASKS.match(" ".join(words)):
            yield line, GH
        if "git" in words and any(map(_OWN.search, words)):
            yield line, GIT
        if any(_FIXED in word for word in words):
            yield line, API


def _python(text: str) -> Iterator[tuple[int, str]]:
    """Yield the line and the fault of each word of a Python script."""
    tree = ast.parse(text)
    # The runner sets GITHUB_API_URL; the address beside it is only its default.
    default = {
        id(part)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and "'GITHUB_API_URL'" in ast.dump(call)
        for part in call.args
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.List | ast.Tuple) and _git(node):
            yield node.lineno, GIT
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if _WORDS.fullmatch(node.value):
            yield node.lineno, GH
        elif node.value.startswith(_FIXED) and id(node) not in default:
            yield node.lineno, API


def _git(command: ast.List | ast.Tuple) -> bool:
    """Tell whether a list of words is git with an own repository on github.com."""
    words = [
        "".join(
            str(part.value) if isinstance(part, ast.Constant) else "$"
            for part in getattr(word, "values", [word])
        )
        for word in command.elts
    ]
    return words[:1] == ["git"] and any(map(_OWN.search, words))


def offences(repo: Path) -> Iterator[Offence]:
    """Yield each fault in our Python and shell files, by whatever name."""
    files = (
        path
        for root in ("scripts", ".github/actions")
        for path in (repo / root).rglob("*")
        if path.is_file()
    )
    for path in sorted(files):
        name = path.relative_to(repo).as_posix()
        python = path.suffix == ".py"
        if name not in KNOWN and (python or is_bash(path.name, path.read_bytes())):
            read = _python if python else _bash
            for line, what in read(path.read_text(encoding="utf-8")):
                yield Offence(name, line, RULE, what)
