# SPDX-License-Identifier: MIT
"""Tests for the check that follows the canary's Python scripts (#2080)."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[3]
HELPER = "tests/helpers/canary_python_files.py"


def test_names_the_order_script_and_its_record(
    load_script: Callable[[str], ModuleType], capsys: pytest.CaptureFixture[str]
) -> None:
    """The record decides the order, so it has to be watched like the script."""
    script = ROOT / "scripts/ci/canary/dispatch_order.py"

    code = load_script(HELPER).main([str(ROOT), str(script)])

    assert_that(code).is_equal_to(0)
    assert_that(capsys.readouterr().out.splitlines()).is_equal_to(
        ["scripts/ci/canary/dispatch_order.py", "scripts/ci/canary/durations.json"]
    )


@pytest.mark.parametrize(
    "source",
    [
        "from sys import path\npath.insert(0, 'x')",
        "import sys\nsys.path.insert(0, 'x')",
        "import sys\nother = sys\nother.path",
        "import sys as other\nother.path",
        "import sys\nsys.modules",
        "import os\nos.system('x')",
        "from os import system\nsystem('x')",
        "import json, os",
        "import subprocess",
        "import helper",
        "from . import helper",
        "from pathlib import *",
        "import pathlib\npathlib.os.system('x')",
        "import json\njson.codecs.builtins",
        "__import__('os')",
        "exec ('x')",
        "run = eval\nrun('x')",
        "getattr(print, 'x')",
        "print.__self__",
        "open('x')",
        "from pathlib import Path\nPath('unwatched/x.json').read_text()",
        "from pathlib import Path\nPath('x' + '.json').read_text()",
        "from pathlib import Path\nPath(__file__).read_text()",
        "from pathlib import Path\nPath(__file__).resolve().parent",
        "from pathlib import Path\nPath(__file__).resolve().with_name('../x.json')",
        "from pathlib import Path\nPath(__file__).resolve().with_name('gone.json')",
        "from pathlib import Path\nPath('x') / 'y'",
        "def broken(",
    ],
)
def test_refuses_every_other_way_to_a_file(
    load_script: Callable[[str], ModuleType],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
) -> None:
    """A file that this check cannot see would run or be read unwatched."""
    script = tmp_path / "script.py"
    script.write_text(source, encoding="utf-8")

    code = load_script(HELPER).main([str(tmp_path), str(script)])

    printed = capsys.readouterr()
    assert_that(code).is_equal_to(1)
    assert_that(printed.out).is_empty()
    assert_that(printed.err).starts_with("script.py: ")
