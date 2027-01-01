# SPDX-License-Identifier: MIT
"""Which variables of the caller's job can a step of our actions take over? (#2207)

GitHub gives every step of a composite action the variables of the caller's job. This
module reads the scripts that a step runs and returns the names that are left open.

A name is safe when the step sets it, or when the script reads our own name first, as
``${LGTM_CI_MARKERS=${MARKERS:-}}``, and the step sets that one. The plain name behind
it is for workflows and direct callers. What the caller's code sees does not change,
because nothing is taken away from it and no plain name is added.

It follows the code that the step can reach: the branch of its ``STEP``, the functions
that are called, the libraries those source and the scripts they start. It reads text
and relies on how shfmt lays it out, so it is a help and no proof. In doubt a name
counts as open, which costs a word in the step. Two things are an error: a file that is
not there, and a variable whose name is not written where it is read.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTIONS = PROJECT_ROOT / ".github/actions"
SCRIPTS = PROJECT_ROOT / "scripts/ci"
FILES = {
    path.relative_to(folder).as_posix(): path
    for folder in (SCRIPTS, ACTIONS)
    for path in folder.rglob("*")
    if path.suffix in (".sh", ".py")
}
#: What a caller may set for a whole job; the list is in docs/source-standard.md.
FOR_CALLERS = {
    *("COSIGN_SIGN_MAX_ATTEMPTS", "COSIGN_SIGN_MAX_DELAY", "PYTHON", "VERBOSE"),
    *("PLAYWRIGHT_INSTALL_BUDGET_SECONDS", "PLAYWRIGHT_INSTALL_KILL_GRACE_SECONDS"),
    "PLAYWRIGHT_INSTALL_TIMEOUT_SECONDS",
    # Of the tools we start.
    *("CARGO_HOME", "GH_ENTERPRISE_TOKEN", "GH_TOKEN", "PLAYWRIGHT_BROWSERS_PATH"),
    *("PYTEST_ADDOPTS", "SEMGREP_ENABLE_VERSION_CHECK", "UV_LINK_MODE"),
    # How often and how long the notifications try, see docs/actions/notifications.md.
    *("NOTIFY_CONNECT_TIMEOUT", "NOTIFY_MAX_ATTEMPTS", "NOTIFY_MAX_TIME"),
    *("NOTIFY_RETRY_BACKOFF", "NOTIFY_RETRY_MAX_DELAY"),
    # Which file of a pinned tool is fetched, see docs/contract/supplier-pins.md.
    *("CARGO_BINSTALL_VERSION", "SYFT_DOWNLOAD_ATTEMPTS", "SYFT_DOWNLOAD_BASE_URL"),
    "SYFT_VERSION",
}
#: The names of the runner and of the shell, and those with our own prefix.
SAFE = re.compile(
    r"_?LGTM_CI_|GITHUB_|RUNNER_|ACTIONS_|BASH|"
    r"(?:CI|HOME|PATH|PWD|USER|TMPDIR|SHELL|LANG|OSTYPE|IFS|EUID|UID|RANDOM|SECONDS|"
    r"LINENO|HOSTNAME|REPLY|FUNCNAME|PIPESTATUS|PPID|EPOCHREALTIME|EPOCHSECONDS|"
    r"OPTARG|OPTIND|INIT_CWD|LD_LIBRARY_PATH|LOCALAPPDATA|XDG_CACHE_HOME)$"
)
#: What our own names begin with.
OURS = "LGTM_CI_"
#: The mark of a plain name that stands behind our own one.
BEHIND = "behind "
#: The first step of an action puts this into the job, and that wins over the caller's.
EXPORTED_FIRST = "SCRIPTS_DIR"
#: Its names get a prefix of their own in the next pull request for #2207.
REPORT = "actions/results_report.py"
#: Every script that sources it has these names from there.
PINS = SCRIPTS / "versions.env"

NAME = r"[A-Z][A-Z0-9_]*"
SCRIPT = r"[\w./$\{}-]*?[\w-]+\.(?:sh|py)\b"
#: Where a command can begin.
_BEGIN = r"(?:^|[;&|(){!`]|\$\(|\b(?:if|then|else|elif|while|until|do|trap)\b)"
#: Of a here-document only the variables stay.
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(.*?)^\t*\2$", re.M | re.S)
FUNCTION = re.compile(
    r"^(\t*)([A-Za-z_]\w*)\(\) (?:[{(]\n(.*?)^\1[})]|\{ ([^\n]*)\}$)", re.M | re.S
)
CASE = re.compile(r'^case "\$\{?STEP\b[^\n]*\}?" in\n(.*?)^esac', re.M | re.S)
#: A branch ends at the ``;;`` of its own depth, or on its own line.
BRANCH = re.compile(r"^(\S[^\n]*?)\)(?: ([^\n]*) ;;$|\n(.*?)^\t;;$)", re.M | re.S)
ONLY_IN = re.compile(
    r'^if \[\[ "\$STEP" == "([\w-]+)" \]\]; then\n(.*?)^fi$', re.M | re.S
)
SOURCED = re.compile(
    r"(?:^|[;&|{]|\bthen)\s*(?:source|\.(?= [\"$/\w])) +"
    r"(\"[^\n]*?\"(?=\s|$|;)|[^\s;]+)",
    re.M,
)
CALLED = re.compile(rf"{_BEGIN}\s*(?=['\"]?([A-Za-z_]\w*)(?![\w=(]))", re.M)
#: Functions that start the command they are given.
HANDED = re.compile(r"\b(?:retry\w*|bounded\w*|\w+_run\w*|\w+_without_token)\b[^\n;|]*")
EXPORTED = re.compile(r"^\s*export -f[^\n]*", re.M)
ASKED = re.compile(rf"\$\{{({NAME})(?:\[[^]]*\])?:?[-=+]")
READ = re.compile(rf"\$\{{?#?({NAME})\b")
#: Our own name, with the plain one behind it and its default.
PAIR = re.compile(
    rf"\$\{{{OURS}({NAME})[-=]\$\{{\1(?::?-((?:[^{{}}]|\$\{{[^{{}}]*\}})*))?\}}\}}"
)
#: The question whether a name is set.
TESTED = re.compile(rf"(?<!printf )-v ({NAME})\b")
#: A name that stands in another variable; ``${!PREFIX_@}`` only lists names.
INDIRECT = re.compile(r"\$\{!\w+(?![\w@*]|\[[@*]\])")
GIVEN = re.compile(rf"(?<![\w$\{{-])({NAME})(?:\[[^]]*\])?\+?=")
FILLED = re.compile(
    rf"{_BEGIN}\s*(?:\w+=\S*\s+)?(?:for|read|mapfile|readarray|printf -v|local|declare|"
    r"readonly|unset|comment_read_\w+)\b([^\n;=]*)",
    re.M,
)
#: Always given a value: not in a branch or a loop, which shfmt indents.
SETTLED = re.compile(
    rf"^(?:(?:export|readonly|declare)(?: -\w+)* )?({NAME})=([^\n]*)|^unset ([^\n]*)",
    re.M,
)
#: A name that is handed to one of our Python scripts to read.
BY_FLAG = re.compile(rf"--env[ =]({NAME})\b")
#: Where a variable's name is put together or comes from a caller, with what is read.
REVIEWED: dict[str, set[str]] = {
    # The names after --env, which BY_FLAG finds.
    "_comment_sanitize_fallback": set(),
    "lib/comment_sanitize.py": set(),
    "lib/comment_fields.py": set(),
    # LH_PERFORMANCE and so on, which the function has just set.
    "parse_lighthouse_json": set(),
    # The version and the digest of a pinned tool: docs/contract/supplier-pins.md.
    "_supply_chain_prepare": set(),
    "supply_chain_resolve_digest": set(),
    # Our own names first, put together from those in its list.
    "pm_install_flags": {f"{BEHIND}OMIT_DEV", f"{BEHIND}IGNORE_SCRIPTS"},
}
#: Commands that do not start the script they are given.
NO_START = re.compile(
    r"\s*(?:if |elif |! )*(?:\[|(?:cp|mv|rm|ln|chmod|install|touch|test|echo|printf|"
    r"cat|log_\w+|die|github_annotation)\b)"
)
#: A variable that holds the path of a script.
HOLDS = re.compile(r"\s*(?:(?:readonly|local|declare|export)\b[^=]*?)?\b(\w+)=([^=]*)$")
#: The stage that a script gives to the scripts it starts.
NEXT_STAGE = re.compile(r"\bSTEP=\"?([\w-]+)\"?")


class Lost(LookupError):
    """The reader met code that it cannot follow."""


def unquoted(text: str) -> str:
    """Return a script without comments and without text in single quotes.

    Such text is awk, jq or a message. Double quotes stay, because variables work in
    them, and a command inside them has quotes of its own.
    """
    kept: list[str] = []
    inside = ""  # the open double quotes and parentheses, the innermost last
    at = 0
    while at < len(text):
        char, quoted, end = text[at], inside.endswith('"'), at + 1
        if char == "\\":
            end = at + 2
        elif char == '"':
            inside = inside[:-1] if quoted else f'{inside}"'
        elif text.startswith("$(", at) or (char == "(" and not quoted):
            end = at + 1 + (char == "$")
            inside += "("
        elif char == ")" and inside.endswith("("):
            inside = inside[:-1]
        elif char == "'" and not quoted:
            end = text.find("'", at + 1) + 1 or len(text)
            kept.append("''")
            at = end
            continue
        elif char == "#" and not quoted and text[at - 1 : at].isspace():
            end = text.find("\n", at)
            at = end if end > 0 else len(text)
            continue
        kept.append(text[at:end])
        at = end
    return "".join(kept)


def bare(text: str) -> str:
    """Return a script without what is no code: comments, messages, here-documents."""

    def variables(match: re.Match[str]) -> str:
        """Return the rest of the line and the variables of a here-document."""
        names = [] if match[1] else READ.findall(match[4])
        return " ".join([match[3], *(f'"${name}"' for name in names)]) + "\n"

    text = HEREDOC.sub(variables, text.replace("\\\n", " "))
    return unquoted(EXPORTED.sub("", text))


def outdented(body: str) -> str:
    """Return the body of a function or a branch as if it stood at the top level."""
    return re.sub(r"^\t", "", body, flags=re.M)


@cache
def parts(name: str) -> tuple[str, dict[str, str]]:
    """Return the top level of a script and its functions."""
    functions: dict[str, str] = {}

    def take(match: re.Match[str]) -> str:
        """Keep a function and leave nothing in its place."""
        functions[match[2]] = outdented(match[3] or match[4] or "")
        return ""

    return FUNCTION.sub(take, bare(FILES[name].read_text("utf-8"))), functions


def of_stage(text: str, stage: str) -> str:
    """Return the top level of a script as one value of ``STEP`` runs it.

    A ``*`` in the stage stands for an expression: every branch that fits counts.
    """

    def branch(match: re.Match[str]) -> str:
        """Return the branches of this stage, or all when none is its own."""
        found: list[str] = []
        for labels, short, body in BRANCH.findall(match[1]):
            for label in map(str.strip, labels.split("|")):
                if fnmatchcase(label, stage) or fnmatchcase(stage, label):
                    if "*" in stage or not found:
                        found.append(outdented(body or short))
                    break
        return "\n".join(found) or match[0]

    if not stage:
        return text
    for match in ONLY_IN.finditer(text):
        if match[1] == stage:
            return ONLY_IN.sub("", text[: match.start()]) + outdented(match[2])
    text = CASE.sub(branch, ONLY_IN.sub("", text))
    return re.sub(r"\$\{?STEP\b\}?(?=\.sh)", stage, text)


@cache
def resolve(word: str, near: str) -> str | None:
    """Return the file that a path in a script or a workflow means."""
    tail = [part for part in word.split("/") if part not in ("", ".", "..")]
    for start in range(len(tail)):
        key = "/".join(tail[start:])
        hits = [name for name in FILES if name == key or name.endswith(f"/{key}")]
        home = Path(near)  # lib/github.sh loads what is in lib/github
        beside = [
            one
            for one in hits
            if Path(one).parent in (home.parent, home.with_suffix(""))
        ]
        if hits:
            return min(beside or hits, key=len)
    return None


def _environment(node: ast.expr, others: frozenset[str] = frozenset()) -> bool:
    """Tell whether an expression is the environment: ``os.environ``, ``env``, ..."""
    name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")
    return name in ("env", "environ", "_env") or name in others


def _other_names(tree: ast.Module) -> frozenset[str]:
    """Return the variables that a Python file puts the whole environment in."""
    return frozenset(
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and _environment(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    )


def asked_by_python(tree: ast.Module, name: str) -> set[str]:
    """Return the variables that one Python file asks for.

    One whose name is put together or comes from elsewhere can be any that is written in
    the file.
    """
    asked: list[ast.expr] = []
    others = _other_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and _environment(node.value, others):
            asked += [node.slice] if isinstance(node.ctx, ast.Load) else []
        elif isinstance(node, ast.Call) and node.args:
            call = node.func
            if getattr(call, "attr", getattr(call, "id", "")) == "getenv" or (
                isinstance(call, ast.Attribute)
                and call.attr in ("get", "pop")
                and _environment(call.value, others)
            ):
                asked.append(node.args[0])
        elif isinstance(node, ast.Compare) and any(
            _environment(one, others) for one in node.comparators
        ):
            asked.append(node.left)
    known = {str(key.value) for key in asked if isinstance(key, ast.Constant)}
    if name in REVIEWED:
        return known | REVIEWED[name]
    if not all(isinstance(key, ast.Constant) for key in asked):
        flags = {
            id(part)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr"
            for part in node.args
        }
        words = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and id(node) not in flags
        }
        written = {str(word) for word in words if re.fullmatch(NAME, str(word))}
        if not written:
            raise Lost(f"{name} asks for a variable whose name is not written there")
        known |= written
    known = {word for word in known if re.fullmatch(NAME, word)}
    behind = {
        word.removeprefix(OURS) for word in known if word.startswith(OURS)
    } & known
    plain = {word for word in known - behind if not word.startswith(OURS)}
    return plain | {f"{BEHIND}{word}" for word in behind}


def imported(tree: ast.Module) -> Iterator[str]:
    """Return the paths that the imports of a Python file can mean."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = (node.module or "").replace(".", "/")
            yield f"{base}.py"
            yield from (f"{base}/{one.name}.py".lstrip("/") for one in node.names)
        elif isinstance(node, ast.Import):
            yield from (f"{one.name.replace('.', '/')}.py" for one in node.names)
        elif isinstance(node, ast.Call) and node.args:
            call = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if call == "import_module" and isinstance(node.args[0], ast.Constant):
                yield f"{str(node.args[0].value).lstrip('.').replace('.', '/')}.py"


@cache
def of_python(name: str) -> frozenset[str]:
    """Return the variables a Python script and the modules it imports ask for."""
    names: set[str] = set()
    seen, todo = {name}, [name]
    while todo:
        tree = ast.parse(FILES[one := todo.pop()].read_text("utf-8"))
        names |= asked_by_python(tree, one)
        for module in (resolve(word, one) for word in imported(tree)):
            if module and module not in seen:
                seen.add(module)
                todo.append(module)
    return frozenset(names)


def sourced(piece: str, near: str) -> list[str]:
    """Return the files that a piece of Bash sources."""
    found = []
    for word in SOURCED.findall(piece):
        file = resolve(script[0], near) if (script := FILE.search(word)) else None
        if word.strip('"') == "/dev/null" or PINS.name in word:
            continue
        if file is None:
            raise Lost(f"{near} sources {word}, which is not there")
        found.append(file)
    return found


def reached(script: str, stage: str) -> dict[str, str]:
    """Return every piece of Bash that a script runs in one of its stages.

    A piece is the top level of a file, whose title ends with a colon, or a function.
    """
    top, functions = parts(script)
    functions = dict(functions)
    homes = {f"{script}:": script} | dict.fromkeys(functions, script)
    pieces = {f"{script}:": of_stage(top, stage)}
    todo = [*pieces]
    while todo:
        title = todo.pop(0)
        for file in sourced(pieces[title], homes[title]):
            if f"{file}:" not in pieces:
                pieces[f"{file}:"], own = parts(file)
                functions |= own
                homes |= {f"{file}:": file} | dict.fromkeys(own, file)
                todo = [*pieces]  # who called its functions before is read again
        words = {*CALLED.findall(pieces[title])}
        handed = " ".join(HANDED.findall(pieces[title]))
        words.update(re.findall(r"[A-Za-z_]\w*", handed))
        for word in sorted(words & set(functions)):
            if word not in pieces:
                pieces[word] = functions[word]
                todo.append(word)
    return pieces


def _lasts(value: str) -> bool:
    """Tell whether an assignment stays, or is only for the command that follows it."""
    depth, quoted = 0, False
    for at, char in enumerate(value):
        if char == '"' and depth == 0:
            quoted = not quoted
        elif char in "({":
            depth += 1
        elif char in ")}":
            depth -= 1
            if depth < 0:
                return True
        elif quoted or depth:
            continue
        elif char in ";&|":
            return True
        elif char.isspace() and not re.match(r"\s*(?:$|[;&|)]|\w+=)", value[at:]):
            return False
    return True


def _given(piece: str) -> dict[str, int]:
    """Return the names that a piece gives a value, and where it does so first."""
    places: dict[str, int] = {}
    for match in GIVEN.finditer(piece):
        if _lasts(piece[match.end() :].split("\n", 1)[0]):
            places.setdefault(match[1], match.start())
    for match in FILLED.finditer(piece):
        for name in re.findall(NAME, match[1]):
            places[name] = min(places.get(name, match.start()), match.start())
    return places


def _settled(piece: str) -> set[str]:
    """Return the names that a piece always gives a value of its own."""
    settled: set[str] = set()
    for name, value, dropped in SETTLED.findall(piece):
        settled.update(re.findall(NAME, dropped))
        if name and name not in READ.findall(value) and _lasts(value):
            settled.add(name)
    return settled


def _named(title: str, pieces: Mapping[str, str]) -> set[str]:
    """Return the names that a piece can read through another variable.

    They are written in the piece itself or where it is called.
    """
    if title in REVIEWED:
        return REVIEWED[title]
    words = re.findall(rf"\b{NAME}\b", INDIRECT.sub("", pieces[title]))
    for piece in pieces.values() if not title.endswith(":") else ():
        for call in re.findall(rf"\b{title}\b([^\n|]*)", piece):
            words += re.findall(rf"\b{NAME}\b", call)
    names = {word for word in words if "_" in word}
    if not names or any(name.endswith("_") for name in names):
        raise Lost(f"{title} reads a variable whose name is not written there")
    return names


@cache
def of_script(script: str, stage: str = "") -> frozenset[str]:
    """Return the names a script takes from its environment.

    One that stands behind our own name has the mark ``BEHIND``.
    """
    if script == REPORT:
        return frozenset()
    if script.endswith(".py"):
        return of_python(script)
    paired: set[str] = set()

    def ours_only(match: re.Match[str]) -> str:
        """Leave our own name and the default, and remember the plain one."""
        paired.add(f"{BEHIND}{match[1]}")
        return f"${{{OURS}{match[1]}={match[2] or ''}}}"

    pieces = {
        title: PAIR.sub(ours_only, piece)
        for title, piece in reached(script, stage).items()
    }
    given = {title: _given(piece) for title, piece in pieces.items()}
    pins = set(GIVEN.findall(PINS.read_text("utf-8")))
    settled = set().union(*map(_settled, pieces.values()))
    names: set[str] = set()
    for title, piece in pieces.items():
        others = set().union(*(given[one] for one in given if one != title))
        for match in READ.finditer(piece):
            first = given[title].get(match[1], len(piece))
            if match.start() < first and match[1] not in others:
                names.add(match[1])
        names |= {*ASKED.findall(piece), *TESTED.findall(piece)} - settled
        for match in BY_FLAG.finditer(piece):
            names |= (
                {match[1]} - settled - {*GIVEN.findall(_command(piece, match.start()))}
            )
        if INDIRECT.search(piece):
            names |= _named(title, pieces) - settled
        names |= _of_started(script, piece, pieces) - settled
    names = {name for name in names if not name.startswith(OURS)}
    return frozenset((names - pins) | (names & pins & FOR_CALLERS) | paired)


def _command(piece: str, at: int) -> str:
    """Return the command that a place in a piece belongs to, up to that place."""
    return re.split(r"[;&|\n(]", piece[:at])[-1]


def _starts(command: str, pieces: Mapping[str, str]) -> bool:
    """Tell whether a script can be started where its path stands.

    When a variable holds the path, that depends on what is done with the variable.
    """
    held = HOLDS.match(command)
    if not held or not _lasts(held[2]):
        return not NO_START.match(command)
    return any(
        not NO_START.match(_command(piece, use.start()))
        for piece in pieces.values()
        for use in re.finditer(rf"\$\{{?{held[1]}\b", piece)
    )


def _of_started(script: str, piece: str, pieces: Mapping[str, str]) -> set[str]:
    """Return the names that the scripts named in a piece take, whoever starts them."""
    names: set[str] = set()
    given = {*re.findall(rf"\bexport ({NAME})\b", piece)}
    piece = SOURCED.sub("", piece)
    for word in FILE.finditer(piece):
        other, command = resolve(word[0], script), _command(piece, word.start())
        if not _starts(command, pieces):
            continue
        if other is None and "/" in word[0]:
            raise Lost(f"{script} starts {word[0]}, which is not there")
        if other is None:
            continue  # a word, as coverage.py in a message
        stages = NEXT_STAGE.findall(command) or NEXT_STAGE.findall(piece)
        for stage in stages if other.endswith(".sh") else [""]:
            names |= _of_child(other, stage) - given - {*GIVEN.findall(command)}
        if not stages and other != script:
            names |= _of_child(other, "") - given - {*GIVEN.findall(command)}
    return names


def _of_child(script: str, stage: str) -> frozenset[str]:
    """Return the names of a script that another starts; two can start each other."""
    if (script, stage) in _OPEN:
        return frozenset()
    _OPEN.append((script, stage))
    try:
        return of_script(script, stage)
    finally:
        _OPEN.pop()


#: The scripts and stages that are being read.
_OPEN: list[tuple[str, str]] = []
FILE = re.compile(SCRIPT)


def steps() -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Return every step of our actions that runs something, with its action."""
    for path in sorted(ACTIONS.glob("*/action.yml")):
        for step in yaml.safe_load(path.read_text("utf-8"))["runs"].get("steps", []):
            if "run" in step:
                yield path.parent.name, step


def stage_of(step: Mapping[str, Any]) -> str:
    """Return the ``STEP`` of a step; an expression can be anything."""
    given = str((step.get("env") or {}).get("STEP", ""))
    return re.sub(r"\$\{\{.*?\}\}", "*", given)


def scripts_of(action: str, step: Mapping[str, Any]) -> Iterator[str]:
    """Return the scripts that a step starts."""
    for word in FILE.findall(bare(str(step["run"]))):
        script = resolve(word, f"{action}/action.yml")
        if script is None:
            raise Lost(f"{action}, {step.get('name')}: there is no {word}")
        yield script


def of_step(action: str, step: Mapping[str, Any]) -> set[str]:
    """Return the names by which a variable of the caller's job reaches a step."""
    env = step.get("env") or {}
    run = bare(str(step["run"]))
    names = set(READ.findall(run)) - set(GIVEN.findall(run))
    for script in scripts_of(action, step):
        names |= of_script(script, stage_of(step))
    # Behind our own name the plain one counts only when the step does not set ours.
    behind = {name.removeprefix(BEHIND) for name in names if name.startswith(BEHIND)}
    names = {name for name in names if not name.startswith(BEHIND)}
    names |= {name for name in behind if f"{OURS}{name}" not in env}
    open_names = names - set(env) - FOR_CALLERS - {EXPORTED_FIRST}
    return {name for name in open_names if not SAFE.match(name)}


def with_plain(action: str, step: Mapping[str, Any]) -> set[str]:
    """Return our own names that have a plain one behind them in a step's scripts."""
    found = set()
    for script in scripts_of(action, step):
        names = of_script(script, stage_of(step))
        found |= {name for name in names if name.startswith(BEHIND)}
    return {name.replace(BEHIND, OURS) for name in found}


def defaults(action: str, step: Mapping[str, Any]) -> dict[str, set[str]]:
    """Return what our own names mean in the scripts of a step when nobody sets them."""
    found: dict[str, set[str]] = {}
    for script in scripts_of(action, step):
        if script.endswith(".sh"):
            for piece in reached(script, stage_of(step)).values():
                for match in PAIR.finditer(piece):
                    found.setdefault(f"{OURS}{match[1]}", set()).add(match[2] or "")
    return found
