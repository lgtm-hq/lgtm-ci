# SPDX-License-Identifier: MIT
"""Find the files that write a message by themselves (#2209).

Every message comes from ``lib/report``: a topic fills a ``Message`` and ``place.py``
writes it. ``message-writers.txt`` lists the files that do not work that way yet, each
with the places it writes to. The list only gets shorter.

A file writes a message when it uses a transport (a command, a file or an address of
GitHub or a chat) or calls a function of ``scripts/ci/lib`` that does. Those functions
are read from the library, so a new one is known. It finds what somebody writes without
knowing the rule, not what somebody hides. A generated copy in a workflow counts for its
source, not for each workflow.

The list has no number for each place: most of these files print error lines, and a
number would stop whoever adds one there for another reason.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# pylint: disable-next=wrong-import-position
import standard_ratchet  # noqa: E402

LIST = "scripts/ci/quality/message-writers.txt"
SCRIPT = "scripts/ci/quality/message_writers.py"
ROOTS = ("scripts", ".github/actions", ".github/workflows")
#: The shared code itself, and the rule.
SHARED = ("scripts/ci/lib/report/place.py", SCRIPT)
#: What each place is reached with. Commands are read with single blanks and no quotes,
#: so a list of words in Python looks as in Bash.
PLACES = {
    "chat": r"WEBHOOK_URL\b|\bdeliver\.send\(|hooks\.slack\.com|discord\.com/api",
    "comment": r"\bCOMMENT_(?:OUTPUT|FILE|BODY)\b|\bcomment_chrome_\w+"
    r"|gh\w*\}? pr comment\b",
    "error line": r"::(?:error|warning|notice)\b|\bgithub_annotation\b",
    "issue": r"gh\w*\}? issue (?:create|comment)\b",
    "page": r"\bGITHUB_STEP_SUMMARY\b",
}
_FOUND = {place: re.compile(words, re.IGNORECASE) for place, words in PLACES.items()}
#: Addresses of the API; a file that also writes to it with a method writes there.
_API = {
    "comment": re.compile(r"/comments(?![?\w])"),
    "issue": re.compile(r"/issues(?![/?\w])"),
}
_WRITES = re.compile(r"(?:--method|-X|method) ?=? ?(?:POST|PATCH)\b|\bapi_write\b")
#: gh api up to its fields; it sends them with POST unless a method is given.
_FIELDS = re.compile(
    r"\bapi (?!graphql)(?:(?!\bapi ).){0,400}?"
    r"(?: -[fF] ?(?:f )?[\w.\[\]]+=| --(?:raw-)?field[ =]| --input[ =])"
)
_METHOD = re.compile(r"(?:--method|-X) ?=?(?:GET|DELETE|PUT|HEAD)\b")
_FUNCTION = re.compile(r"^(\w+)\(\) \{\n(.*?)^\}", re.MULTILINE | re.DOTALL)
_LIBRARY = "scripts/ci/lib"
_WORDS = re.compile(r"""[\s"',\[\]\\]+""")
_COPY = re.compile(r"# lgtm-ci-inline:begin .*?# lgtm-ci-inline:end", re.DOTALL)
_COMMENT = re.compile(r"^\s*#.*$", re.MULTILINE)
_CODE = {".py", ".sh", ".yml", ".yaml", ".js", ".pl", ""}


def writers(repo: Path) -> dict[str, list[str]]:
    """Return each file that writes a message itself, with the places."""
    texts = {path.relative_to(repo).as_posix(): _code(path) for path in _files(repo)}
    calls = _library(texts)
    found = {}
    for name, text in texts.items():
        places = _places(text, calls)
        if places and name not in SHARED:
            found[name] = places
    return found


def _code(path: Path) -> str:
    """Return what a file does: no comment, no docstring and no generated copy."""
    text = path.read_text("utf-8", "replace")
    if path.suffix == ".py":
        text = _undocumented(text)
    return _COMMENT.sub("", _COPY.sub("", text))


def _undocumented(text: str) -> str:
    """Take the docstrings out of Python; they only talk about a place."""
    lines = text.splitlines()
    try:
        tree = ast.parse(text)
    except SyntaxError:  # the source standard itself reports it
        return text
    kinds = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if isinstance(node, kinds) and ast.get_docstring(node, clean=False) is not None:
            said = node.body[0]
            lines[said.lineno - 1 : said.end_lineno] = [""] * (
                (said.end_lineno or said.lineno) - said.lineno + 1
            )
    return "\n".join(lines)


def _library(texts: Mapping[str, str]) -> dict[str, re.Pattern[str]]:
    """Return for each place a pattern of the library functions that write there."""
    bodies = {
        function: body
        for name, text in texts.items()
        if name.startswith(_LIBRARY) and name.endswith(".sh")
        for function, body in _FUNCTION.findall(text)
    }
    # Not for error lines: many helpers print one when they themselves fail.
    known: dict[str, set[str]] = {p: set() for p in PLACES if p != "error line"}
    calls: dict[str, re.Pattern[str]] = {}
    for _ in range(3):  # a function can call another one
        for function, body in bodies.items():
            for place in known.keys() & set(_places(body, calls)):
                known[place].add(function)
        calls = {
            place: re.compile(rf"(?<![\w-])(?:{'|'.join(sorted(names))})(?![\w(-])")
            for place, names in known.items()
            if names
        }
    return calls


def _places(text: str, calls: Mapping[str, re.Pattern[str]]) -> list[str]:
    """Return the places a text writes to, by a transport or a function."""
    flat = _WORDS.sub(" ", text)
    writes = _WRITES.search(flat) or any(
        not _METHOD.search(sent) for sent in _FIELDS.findall(flat)
    )
    return [
        place
        for place, words in _FOUND.items()
        if words.search(flat)
        or (place in calls and calls[place].search(flat))
        or (writes and place in _API and _API[place].search(flat))
    ]


def _files(repo: Path) -> Iterator[Path]:
    """Yield the files with code, in order."""
    for root in ROOTS:
        for path in sorted((repo / root).rglob("*")):
            if path.is_file() and path.suffix in _CODE:
                yield path


def parse(text: str) -> set[tuple[str, str]]:
    """Return each file and place of the list; a line is ``path: place, place``."""
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    pairs = [line.partition(": ") for line in lines]
    return {(name, one) for name, _, all_ in pairs for one in all_.split(", ")}


def problems(repo: Path, base: str | None) -> list[str]:
    """Return what is wrong with the list, one line for each.

    Args:
        repo: The repository root.
        base: The revision the change is built on, or None when none is known.
    """
    path = repo / LIST
    listed = parse(path.read_text("utf-8")) if path.is_file() else set()
    now = {(name, one) for name, places in writers(repo).items() for one in places}
    found = [
        f"{name}: writes its own {place}; fill a Message of lib/report instead"
        for name, place in sorted(now - listed)
    ]
    found += [
        f"{LIST}: {name} writes no own {place} any more; take it out"
        for name, place in sorted(listed - now)
    ]
    if base is not None:
        if not standard_ratchet.has_commit(repo, base):
            # Without it, a new entry would pass unseen.
            return [
                *found,
                f"{LIST}: the base revision {base} is not available; fetch it",
            ]
        names = ("the list of writers", "no list of writers")
        before, _ = standard_ratchet.base_file(repo, base, (LIST, SCRIPT), names)
        grown = set() if before is None else listed - parse(before)
        found += [f"{LIST}: new entry {name}: {place}" for name, place in sorted(grown)]
    return found
