# SPDX-License-Identifier: MIT
"""Only the named data files of coverage.py count, and none of them changes (#2206).

The real coverage.py reads real data files. Since 7.14.0 it joins and deletes what lies
beside a data file before each report, so every case has files beside the named ones.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
COLLECT = ROOT / "scripts/ci/actions/collect-coverage.sh"
#: Four functions of two lines; importing the file runs the four lines with ``def``.
CODE = "".join(f"def f{number}():\n    return {number}\n" for number in range(4))
#: Each data file of the project, and the functions its run called.
DATA = {
    ".coverage": [0],
    ".coverage.one": [0],
    ".coverage.two": [1],
    ".coverage.three": [2],
    ".coverage.nobody-names-it": [3],
    "a/.coverage": [0],
    "b/.coverage": [1],
    "../elsewhere/.coverage.far": [3],
}
Collect = Callable[..., subprocess.CompletedProcess[str]]
#: Writes data files with coverage.py's own class: a name and its lines for each.
WRITE = """
import json, sys
from coverage import CoverageData
source, files = json.loads(sys.argv[1])
for name, lines in files.items():
    data = CoverageData(basename=name)
    data.add_lines({source: lines})
    data.write()
"""


@pytest.fixture(name="project")
def _project(tmp_path: Path) -> Path:
    """Return a project with data files of several runs."""
    project = tmp_path / "project"
    files = {}
    for name, called in DATA.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [1, 3, 5, 7, *(2 * number + 2 for number in called)]
        files[str(path)] = lines
    given = json.dumps([str(project / "code.py"), files])
    subprocess.run([sys.executable, "-c", WRITE, given], check=True)
    (project / "code.py").write_text(CODE, "utf-8")
    return project


@pytest.fixture(name="collect")
def _collect(project: Path, tmp_path: Path) -> Collect:
    """Return a function that runs a step of the action in the project."""

    def run(step: str, **env: str) -> subprocess.CompletedProcess[str]:
        """Run the step with the coverage.py of these tests."""
        path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
        given = {"PATH": path, "HOME": str(tmp_path), "STEP": step}
        return subprocess.run(
            ["bash", str(COLLECT)],
            cwd=project,
            env=given | {"GITHUB_OUTPUT": str(tmp_path / "output")} | env,
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def _files(project: Path) -> dict[str, bytes]:
    """Return the content of every file the caller has."""
    top = project.parent
    found = (
        path for path in top.rglob("*") if path.is_file() and path.name != "output"
    )
    return {str(path.relative_to(top)): path.read_bytes() for path in found}


@pytest.mark.parametrize(
    "setting",
    ["", "parallel = true", "data_file = own", "data_file = own\nparallel = true"],
)
@pytest.mark.parametrize(
    ("named", "called"),
    [
        (".coverage", 1),
        (".coverage.one", 1),
        (".coverage.one,.coverage.two", 2),
        (".coverage.one,.coverage.two,.coverage.three", 3),
        ("a/.coverage,b/.coverage", 2),
        (".coverage.one,../elsewhere/.coverage.far", 2),
    ],
)
def test_only_the_named_files_count_and_none_changes(
    project: Path, collect: Collect, named: str, called: int, setting: str
) -> None:
    """75% stood where 50% was right, and the files of the caller were gone."""
    if setting:
        (project / ".coveragerc").write_text(f"[run]\n{setting}\n", "utf-8")
    before = _files(project)
    done = collect("merge", COVERAGE_FILES=named, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    totals = json.loads((project / "joined.json").read_text("utf-8"))["totals"]
    assert_that(totals["covered_lines"]).is_equal_to(4 + called)
    (project / "joined.json").unlink()
    assert_that(_files(project)).is_equal_to(before)


@pytest.mark.parametrize(
    ("step", "env", "hit"),
    [
        ("merge", {"OUTPUT_FORMAT": "lcov"}, "LH:5"),
        ("merge", {"OUTPUT_FORMAT": "cobertura"}, 'lines-covered="5"'),
        ("convert", {"OUTPUT_FORMAT": "lcov"}, "LH:5"),
    ],
)
def test_every_format_is_made_of_the_named_file(
    project: Path, collect: Collect, step: str, env: dict[str, str], hit: str
) -> None:
    """Each report command of coverage.py joins the files beside its data file."""
    before = _files(project)
    given = {"COVERAGE_FILES": ".coverage", "INPUT_FILE": ".coverage"} | env
    done = collect(step, OUTPUT_FILE="report", **given)
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    assert_that((project / "report").read_text("utf-8")).contains(hit)
    (project / "report").unlink()
    assert_that(_files(project)).is_equal_to(before)


def test_data_files_without_coverage_py_are_named(
    collect: Collect, tmp_path: Path
) -> None:
    """Several of them were called XML or JSON reports, which they are not."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in (
        "bash",
        "python3",
        "jq",
        "dirname",
        "basename",
        "head",
        "mktemp",
        "rm",
    ):
        (tools / name).symlink_to(str(shutil.which(name)))
    named = ".coverage.one,.coverage.two"
    done = collect("merge", COVERAGE_FILES=named, PATH=str(tools))
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stderr + done.stdout).contains(
        "without the coverage CLI: .coverage.one .coverage.two"
    )
