# SPDX-License-Identifier: MIT
"""Every job checks out the tooling it runs, with what that needs itself (#2203)."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest
import tooling_checkout
from assertpy import assert_that
from publisher_run import PROJECT_ROOT

#: A file of this repository as a script writes it, after its folder in a variable.
FILE = re.compile(r"[\w.-]*(?:/[\w.-]+)+\b|[\w-]+\.(?:sh|py|json|txt|mjs)\b")
JOBS = [
    pytest.param(steps, id=name)
    for name, steps in tooling_checkout.jobs()
    if any(tooling_checkout.named(step) for step in steps)
]


@cache
def _files() -> tuple[str, ...]:
    """Return the files a job can need: scripts, schemas and actions."""
    folders = ("scripts/ci", "schemas", ".github/actions")
    return tuple(
        f"/{path.relative_to(PROJECT_ROOT).as_posix()}"
        for folder in folders
        for path in (PROJECT_ROOT / folder).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )


def _imports(text: str) -> Iterator[str]:
    """Yield the modules a script imports, as the end of a path."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            yield from (one.name for one in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, ast.Call) and node.args:
            called, first = ast.unparse(node.func), node.args[0]
            if called.endswith("import_module") and isinstance(first, ast.Constant):
                yield str(first.value)


@cache
def _needs(name: str) -> frozenset[tuple[str, ...]]:
    """Return for each file a script names the places it can be in."""
    path = PROJECT_ROOT / name.strip("/")
    text = path.read_text("utf-8", errors="replace")
    if path.suffix == ".py":
        ends = {f"/{module.replace('.', '/')}.py" for module in _imports(text)}
    else:
        code = re.sub(r"^\s*#.*$", "", text, flags=re.MULTILINE)
        ends = {
            "/" + re.sub(r"^.*\.\./", "", found).strip("/")
            for found in FILE.findall(code)
            if not found.startswith(".github/")  # those of the calling repository
        }
    places = (tuple(one for one in _files() if one.endswith(end)) for end in ends)
    return frozenset(place for place in places if place)


@pytest.mark.parametrize("steps", JOBS)
def test_a_job_has_every_file_its_scripts_need(steps: list[dict[str, str]]) -> None:
    """Also those that a script of another folder brings in."""
    takes = [found for step in steps if (found := tooling_checkout.wanted(step))]
    if not takes and any("tar -xzf" in str(step.get("run")) for step in steps):
        takes = [["scripts/ci"]]  # packed by the job before (pack-hook-tooling.sh)
    place = tooling_checkout.laid([one for take in takes for one in take])
    todo = [f"/{name}" for step in steps for name in tooling_checkout.named(step)]
    missing, seen = set(), set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if not (place / name.strip("/")).exists():
            missing.add(name)
        elif name in _files() and Path(name).suffix in ("", ".py", ".sh"):
            for choice in _needs(name):
                there = [one for one in choice if (place / one.strip("/")).exists()]
                todo += there or choice
    assert_that(missing).is_empty()


def test_a_checkout_of_one_folder_has_no_other(tmp_path: Path) -> None:
    """It is what git leaves: the folder, and the files right in those above it."""
    place = tooling_checkout.laid(["scripts/ci/lib/"])
    assert_that((place / "README.md").is_file()).is_true()
    assert_that((place / "scripts/ci/lib/report/site.py").is_file()).is_true()
    assert_that((place / "scripts/ci/bootstrap").exists()).is_false()
    script = tmp_path / "ask.py"
    script.write_text(
        "from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())"
    )
    there = str(place / "scripts/ci/lib/github_host.py")
    said = subprocess.run(
        [sys.executable, str(script), there], capture_output=True, text=True, check=True
    )
    assert_that(said.stdout).does_not_contain(str(PROJECT_ROOT))
