# SPDX-License-Identifier: MIT
"""Which tool wrote a JUnit file, as far as the file itself says so (#2123).

Only the forms of a known tool are taken out of a failure (``forms.py``). A mark is
what the tool writes by itself: its name for the whole run, the schema of its files,
or the way it writes every failure. The mark of a suite holds for that suite, because
a file can be joined from several tools. Without one the caller's name of the tool
counts, and without that nothing is taken out.
"""

from __future__ import annotations

import re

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
from .junit_tree import Result, Suite, TestCase
from .places import bats_said, is_go
from .values import plain

#: How a tool calls its run, in the suite around its tests.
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


#: How node:test prints its own error in the text, with the message in the attribute.
_NODE = re.compile(r"\s*\[?Error(?: \[ERR_TEST_FAILURE\])?: ")


def forms_of_file(tree: Suite, tool: str | None = None) -> Forms:
    """Return the forms for the suites of a file that do not name a tool themselves.

    Args:
        tree: The root suite.
        tool: The caller's name of the tool.

    Returns:
        Those the root names, or its only suite; ``UNKNOWN`` when nobody says it.
    """
    known = TOOLS.get((tool or "").casefold(), UNKNOWN)
    only = tree.suites[0] if len(tree.suites) == 1 and not tree.cases else tree
    return forms_of_suite(tree, forms_of_suite(only, known))


def forms_of_suite(suite: Suite, around: Forms) -> Forms:
    """Return the forms of the tool that a suite says it is from.

    Args:
        suite: The suite. What it says holds for it and the suites in it.
        around: The forms of the suite around it, for one that says nothing.
    """
    forms = RUNS.get(suite.attrs.get("name", ""), around)
    if "go.version" in suite.properties:
        forms = GO
    elif any(value.endswith(SUREFIRE) for value in suite.attrs.values()):
        forms = JAVA
    elif suite.attrs.get("package", "").endswith(".dll"):
        forms = DOTNET
    return forms


def forms_of(result: Result, suite: Forms, case: TestCase) -> Forms:
    """Return the forms for one result, which can bear the mark of its tool.

    Args:
        result: The failure or the skip.
        suite: The forms of its suite.
        case: Its test case.

    Returns:
        Those of the suite, unless nobody says its tool and the result does.
    """
    if suite is not UNKNOWN:
        return suite
    kind, text = result.attrs.get("type", ""), result.text
    # Java prints an exception as its class, its message and its stack.
    java = "." in kind and text.startswith(kind) and "\n\tat " in text
    marks = (
        (BATS, bats_said(text) is not None),
        (GO, is_go(text)),
        (NODE, _NODE.match(text) and "code: 'ERR_TEST_FAILURE'" in text),
        (PLACES, case.attrs.get("file", "").endswith(".php")),
        (JAVA, java),
        (PLAYWRIGHT, untitled(text, case) is not None),
    )
    return next((forms for forms, found in marks if found), UNKNOWN)


def untitled(text: str, case: TestCase) -> str | None:
    """Return a text of Playwright below the title of the test, or None without one.

    The title is the first line: the project, file, line and column, the suites and
    the test, and a rule up to the edge when there is room for one. The case has the
    file and the names, so any path and any title can be told from a message.
    """
    head, _, rest = text.lstrip().partition("\n")
    line = plain(head).rstrip("─ \t\r")
    # With includeProjectInTestName the case has the project before its name as well.
    project = line.partition("] › ")[0] + "] " if line.startswith("[") else ""
    name = "|".join(map(re.escape, (case.name, case.name.removeprefix(project))))
    names = rf"{re.escape(case.classname)}:\d+:\d+ › (?:{name})"
    known = case.classname and re.search(rf"(?:^|[ /]){names}(?: @\S+)*$", line)
    return rest if known else None
