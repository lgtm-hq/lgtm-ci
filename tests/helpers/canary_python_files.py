# SPDX-License-Identifier: MIT
"""List the repository files a Python script of the canary uses, or refuse it (#2080).

Usage: python3 -I canary_python_files.py REPO_ROOT SCRIPT

The BATS test that lists every file the canary can run calls this for each
``python3 -I`` script. It prints the script and the data file beside it.

It allows only what it knows, so a new way to load or run a file fails until it
is judged here: a few names of a few standard modules, a few built-ins and a few
attributes. ``Path(__file__).resolve().with_name("<file>")`` is the one form that
reads a file of the repository.
"""

import ast
import builtins
import re
import sys
from pathlib import Path

FROM_IMPORTS = {
    "__future__": {"annotations"},
    "collections.abc": {"Iterable", "Mapping"},
    "pathlib": {"Path"},
}
MODULES = {
    "json": {"dumps", "loads"},
    "math": {"inf"},
    "sys": {"argv", "exit", "stderr", "stdin"},
}
BUILTINS = {
    "all",
    "any",
    "bool",
    "dict",
    "int",
    "isinstance",
    "list",
    "print",
    "sorted",
    "str",
    "OSError",
    "ValueError",
    "__name__",
}
# Methods of texts, mappings and of a path that was given or is its own.
ATTRIBUTES = {
    "get",
    "items",
    "join",
    "name",
    "read_text",
    "rstrip",
    "values",
    "write_text",
}
DATA_NAME = re.compile(r"[A-Za-z0-9_-]+\.[a-z]+")
# A slash or a file ending: text that can name a file.
FILE_LIKE = re.compile(r"/|\.\w+$")


class Refused(Exception):
    """The script does something this check does not follow."""


def data_file(node: ast.AST) -> tuple[str, set[ast.AST]] | None:
    """Return the file a data expression names, and the nodes that make it up."""
    match node:
        case ast.Call(
            func=ast.Attribute(
                value=ast.Call(
                    func=ast.Attribute(
                        value=ast.Call(
                            func=ast.Name(id="Path"),
                            args=[ast.Name(id="__file__")],
                            keywords=[],
                        ),
                        attr="resolve",
                    ),
                    args=[],
                    keywords=[],
                ),
                attr="with_name",
            ),
            args=[ast.Constant(value=str() as name)],
            keywords=[],
        ) if DATA_NAME.fullmatch(name):
            return name, set(ast.walk(node))
    return None


def docstrings(tree: ast.AST) -> set[ast.AST]:
    """Return the nodes that are only documentation."""
    found: set[ast.AST] = set()
    for node in ast.walk(tree):
        match node:
            case (
                ast.Module(
                    body=[ast.Expr(value=ast.Constant(value=str())) as first, *_]
                )
                | ast.FunctionDef(
                    body=[ast.Expr(value=ast.Constant(value=str())) as first, *_]
                )
                | ast.ClassDef(
                    body=[ast.Expr(value=ast.Constant(value=str())) as first, *_]
                )
            ):
                found.add(first.value)
    return found


def check_import(node: ast.Import | ast.ImportFrom) -> None:
    """Refuse an import that is not on the list, renamed or relative."""
    names = {alias.name for alias in node.names}
    if isinstance(node, ast.Import):
        allowed = names <= MODULES.keys()
    else:
        allowed = not node.level and names <= FROM_IMPORTS.get(node.module or "", set())
    if not allowed or any(alias.asname for alias in node.names):
        raise Refused(f"import of {', '.join(sorted(names))}")


def check_node(node: ast.AST, bases: set[ast.AST], own: set[str]) -> None:
    """Refuse one node that is not known to be harmless."""
    match node:
        case ast.Import() | ast.ImportFrom():
            check_import(node)
        case ast.Attribute(value=ast.Name(id=module), attr=attr) if module in MODULES:
            if attr not in MODULES[module]:
                raise Refused(f"{module}.{attr}")
        case ast.Attribute(attr=attr) if attr not in ATTRIBUTES:
            raise Refused(f"attribute {attr}")
        case ast.Name(id=name) if name in MODULES and node not in bases:
            raise Refused(f"{name} used as a value")
        case ast.Name(id=name) if name.startswith("__") and name not in BUILTINS:
            raise Refused(name)
        case ast.Name(id=name) if (
            hasattr(builtins, name) and name not in BUILTINS and name not in own
        ):
            raise Refused(f"built-in {name}")
        case ast.Constant(value=str() as text) if FILE_LIKE.search(text):
            raise Refused(f"text {text!r} can name a file")
        case ast.BinOp(op=ast.Div()):
            raise Refused("a path put together with /")


def files_of(root: Path, script: Path) -> list[str]:
    """Return the script and its data files, relative to ``root``."""
    tree = ast.parse(script.read_text(encoding="utf-8"))
    skipped = docstrings(tree)
    files = [script]
    for node in ast.walk(tree):
        if found := data_file(node):
            files.append(script.with_name(found[0]))
            skipped |= found[1]
    bases: set[ast.AST] = {
        node.value for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    }
    # A parameter may carry the name of a built-in; the built-in is then hidden.
    own = {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}
    for node in ast.walk(tree):
        if node not in skipped:
            check_node(node, bases, own)
    for file in files:
        if not file.is_file() or file.is_symlink():
            raise Refused(f"{file.name} is not a file of the repository")
    return [str(file.relative_to(root)) for file in files]


def main(argv: list[str]) -> int:
    """Print the files, or the reason why the script is refused."""
    root, script = (Path(argument).resolve() for argument in argv)
    try:
        print("\n".join(files_of(root, script)))
    except (OSError, SyntaxError, ValueError, Refused) as err:
        print(f"{script.name}: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
