# SPDX-License-Identifier: MIT
"""Scripts find the modules beside them, whatever ran before (#2089).

``python3 -I`` leaves a script's folder off ``sys.path``, so these scripts add
it when it is missing. Within one test process, only the first script to need a
folder does so: which one that is, and so the coverage, followed the test order.
"""

from __future__ import annotations

import importlib
import re
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "ci"
ADDS_WHEN_MISSING = re.compile(
    r"not in sys\.path|except ImportError:\n +sys\.path\.insert"
)
CHECKED = sorted(
    path.relative_to(ROOT).as_posix()
    for path in SCRIPTS.rglob("*.py")
    if ADDS_WHEN_MISSING.search(path.read_text(encoding="utf-8"))
)


def ours(location: str | None) -> bool:
    """Return whether a path entry or module file lies under ``scripts/ci``."""
    return bool(location) and Path(str(location)).is_relative_to(SCRIPTS)


def our_modules() -> dict[str, ModuleType]:
    """Return the loaded modules that come from ``scripts/ci``."""
    return {
        name: module
        for name, module in list(sys.modules.items())
        if ours(getattr(module, "__file__", None))
    }


@pytest.fixture(name="fresh_imports")
def fixture_fresh_imports(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Hide what other tests loaded, and put it back afterwards."""
    before = our_modules()
    for name in before:
        del sys.modules[name]
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if not ours(entry)])
    yield
    for name in our_modules():
        del sys.modules[name]
    sys.modules.update(before)


def load_member(script: str) -> bool:
    """Import a module of a package by its full name; return whether it is one."""
    path = ROOT / script
    packages = [folder for folder in path.parents if (folder / "__init__.py").is_file()]
    if not packages:
        return False
    home = packages[-1].parent
    if str(home) not in sys.path:
        sys.path.append(str(home))
    name = ".".join(path.relative_to(home).with_suffix("").parts)
    for loaded in our_modules():
        del sys.modules[loaded]
    importlib.import_module(name)
    return True


@pytest.mark.usefixtures("fresh_imports")
@pytest.mark.parametrize("script", CHECKED)
def test_script_loads_with_and_without_its_folder_on_the_path(
    load_script: Callable[[str], ModuleType], script: str
) -> None:
    """The first load adds the missing folders; the second adds none again."""
    for _ in range(2):
        if not load_member(script):
            load_script(script)

    added = [entry for entry in sys.path if ours(entry)]
    assert_that(added).does_not_contain_duplicates()
