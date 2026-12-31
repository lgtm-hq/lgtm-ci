# SPDX-License-Identifier: MIT
"""Which tool wrote a JUnit file, as far as the file itself says so (#2123).

Only the forms of a known tool are taken out of a failure (``forms.py``). A mark is
what the tool writes by itself: its name for the whole run, the schema of its files,
or the way it begins every failure. Without one the caller's name of the tool counts,
and without that nothing is taken out.
"""

from __future__ import annotations

from .forms import (
    BATS,
    DOTNET,
    GO,
    JAVA,
    JAVASCRIPT,
    JEST,
    NODE,
    PLACES,
    PLAYWRIGHT,
    PYTHON,
    RUST,
    UNKNOWN,
    VITEST,
    Forms,
)
from .junit_tree import Result, Suite
from .places import bats_said, go_said

#: How a tool calls its run, in the root of the file or in the only suite.
RUNS = {
    "bun test": JAVASCRIPT,
    "jest tests": JEST,
    "Mocha Tests": JAVASCRIPT,
    "nextest-run": RUST,
    "pytest": PYTHON,
    "pytest tests": PYTHON,
    "rspec": PLACES,
    "vitest tests": VITEST,
}
#: How a workflow calls its tool.
TOOLS = {
    "bats": BATS,
    "bun": JAVASCRIPT,
    "cargo-nextest": RUST,
    "jest": JEST,
    "mocha": JAVASCRIPT,
    "nextest": RUST,
    "node:test": NODE,
    "playwright": PLAYWRIGHT,
    "pytest": PYTHON,
    "vitest": VITEST,
}
SUREFIRE = "surefire-test-report.xsd"


def forms_of_file(tree: Suite, tool: str | None = None) -> Forms:
    """Return the forms of the tool that wrote a file.

    Args:
        tree: The root suite.
        tool: The caller's name of the tool.

    Returns:
        ``UNKNOWN`` when neither says it.
    """
    if tree.comments:  # node:test writes its totals so
        return NODE
    case = next((case for suite in tree.walk() for case in suite.cases), None)
    if case and case.attrs.get("file", "").endswith(".php"):
        return PLACES
    marks = filter(None, map(_mark, (tree, *tree.suites[:1])))
    return next(marks, None) or TOOLS.get((tool or "").casefold(), UNKNOWN)


def _mark(suite: Suite) -> Forms | None:
    """Return the forms of the tool that a suite says it is from."""
    forms = RUNS.get(suite.attrs.get("name", ""))
    if "go.version" in suite.properties:
        forms = GO
    elif any(value.endswith(SUREFIRE) for value in suite.attrs.values()):
        forms = JAVA
    elif suite.attrs.get("package", "").endswith(".dll"):
        forms = DOTNET
    return forms


def forms_of(result: Result, file: Forms) -> Forms:
    """Return the forms for one failure, which can bear the mark of its tool.

    Args:
        result: The failure.
        file: The forms of the file.

    Returns:
        Those of the file, unless it does not say its tool and the failure does.
    """
    if file is not UNKNOWN:
        return file
    kind, text = result.attrs.get("type", ""), result.text
    if bats_said(text) is not None:
        return BATS
    if go_said(text) is not None:
        return GO
    # Java prints an exception as its class, its message and its stack.
    if "." in kind and text.startswith(kind) and "\n\tat " in text:
        return JAVA
    title = PLAYWRIGHT.title
    return PLAYWRIGHT if title and title.match(text) else UNKNOWN
