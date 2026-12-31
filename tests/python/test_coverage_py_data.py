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


@pytest.mark.parametrize("cut", [16, 100, 4096, -4097])
@pytest.mark.parametrize(
    "named",
    [
        ".coverage.one,.coverage.two",
        ".coverage.two,.coverage.one",
        ".coverage.one,.coverage.three,.coverage.two",
        ".coverage.two",
    ],
)
def test_a_damaged_file_is_no_smaller_report(
    project: Path, collect: Collect, named: str, cut: int
) -> None:
    """coverage.py only warns about it, and joined the others to a green report."""
    damaged = project / ".coverage.two"
    damaged.write_bytes(damaged.read_bytes()[:cut])
    before = _files(project)
    done = collect("merge", COVERAGE_FILES=named, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).is_not_equal_to(0)
    errors = [line for line in done.stdout.splitlines() if "::error" in line]
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains("no report of .coverage.two.")
    assert_that(_files(project)).is_equal_to(before)


def test_the_same_data_twice_is_no_missing_file(
    project: Path, collect: Collect
) -> None:
    """coverage.py skips a copy of a file that it has, and counts it as used."""
    shutil.copy(project / ".coverage.two", project / ".coverage.copy")
    named = ".coverage.one,.coverage.two,.coverage.copy"
    done = collect("merge", COVERAGE_FILES=named, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    totals = json.loads((project / "joined.json").read_text("utf-8"))["totals"]
    assert_that(totals["covered_lines"]).is_equal_to(6)


@pytest.mark.parametrize(
    "name", [".coverage.one two", "a b/.coverage", ".coverage.*wo", "-a/.coverage"]
)
def test_a_name_is_taken_as_it_is(project: Path, collect: Collect, name: str) -> None:
    """Split at the blank, the first word found the file beside it."""
    path = project / name.replace("*", " ")
    path.parent.mkdir(exist_ok=True)
    (project / ".coverage.two").rename(path)
    done = collect("merge", COVERAGE_FILES=name, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    (found,) = json.loads((project / "joined.json").read_text("utf-8"))[
        "files"
    ].values()
    assert_that(found["executed_lines"]).is_equal_to([1, 3, 4, 5, 7])


@pytest.mark.parametrize(
    ("named", "missing"),
    [
        ("\n .coverage.one,\n .coverage.two\n", ""),
        (".coverage.one .coverage.two", ""),  # as YAML folds lines after `>-`
        (".coverage.one  .coverage.tw*", ""),
        ("*/.coverage.one .coverage.two", "*/.coverage.one"),
        (".coverage.one two", "two"),  # a file that is gone: not the one beside it
        (".coverage.one .coverage.gone", ".coverage.gone"),
    ],
)
def test_a_list_with_blanks_is_whole_or_an_error(
    project: Path, collect: Collect, named: str, missing: str
) -> None:
    """Every word has to find a file; none is left out without a word."""
    done = collect("merge", COVERAGE_FILES=named, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(bool(missing))
    if missing:
        assert_that(done.stdout).contains(f"the coverage-files entry {missing}\n")
        return
    totals = json.loads((project / "joined.json").read_text("utf-8"))["totals"]
    assert_that(totals["covered_lines"]).is_equal_to(6)


def test_nobody_guesses_what_a_blank_means(project: Path, collect: Collect) -> None:
    """Two globs, or one: `.coverage.two .coverage.three` is a file as well."""
    shutil.copy(project / ".coverage.two", project / ".coverage.two .coverage.three")
    done = collect("merge", COVERAGE_FILES=".coverage.t* .coverage.th*")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains("Separate entries with commas or line breaks")


def test_a_glob_that_finds_a_folder_with_a_dash(
    project: Path, collect: Collect
) -> None:
    """No tool takes the name for one of its options."""
    (project / "-a").mkdir()
    (project / ".coverage.two").rename(project / "-a" / ".coverage")
    done = collect("merge", COVERAGE_FILES="*a/.coverage", OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)


@pytest.mark.parametrize("name", [".coverage.t[w]o", ".coverage.one t[w]o"])
def test_the_file_of_that_very_name_comes_first(
    project: Path, collect: Collect, name: str
) -> None:
    """As a glob it would find another file, and only that one was protected."""
    (project / name.replace("[w]", "w")).write_text("no data", "utf-8")
    shutil.copy(project / ".coverage.one", project / name)
    done = collect("merge", COVERAGE_FILES=name, OUTPUT_FILE=name)
    assert_that(done.stdout).contains("is the same file as the input")
    done = collect("merge", COVERAGE_FILES=name, OUTPUT_FILE="joined.json")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)


@pytest.mark.parametrize("step", ["merge", "convert"])
def test_a_folder_is_no_output(project: Path, collect: Collect, step: str) -> None:
    """Nothing is put into it."""
    (project / "out").mkdir()
    given = {"COVERAGE_FILES": ".coverage.one", "INPUT_FILE": ".coverage.one"}
    done = collect(step, **given, OUTPUT_FILE="out")
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains("The output file out is a folder")
    assert_that(list((project / "out").iterdir())).is_empty()


@pytest.mark.parametrize("link", ["", "symbolic", "hard"])
@pytest.mark.parametrize("step", ["merge", "convert"])
def test_the_output_is_never_one_of_the_inputs(
    project: Path, collect: Collect, step: str, link: str
) -> None:
    """The report took the place of the data file it was made of."""
    named = project / ".coverage.one"
    output = project / ("report" if link else named.name)
    if link == "symbolic":
        output.symlink_to(named.name)
    elif link == "hard":
        output.hardlink_to(named)
    before = _files(project)
    given = {"COVERAGE_FILES": f"{named.name},.coverage.two"}
    given |= {"INPUT_FILE": named.name, "OUTPUT_FORMAT": "lcov"}
    done = collect(step, OUTPUT_FILE=output.name, **given)
    assert_that(done.returncode).is_equal_to(1)
    assert_that(done.stdout).contains(f"is the same file as the input {named.name}")
    assert_that(_files(project)).is_equal_to(before)


def test_a_link_to_another_file_is_replaced_and_not_followed(
    project: Path, collect: Collect
) -> None:
    """The file behind it was overwritten too."""
    (project / "report").symlink_to("code.py")
    done = collect("merge", COVERAGE_FILES=".coverage.one", OUTPUT_FILE="report")
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    assert_that((project / "code.py").read_text("utf-8")).is_equal_to(CODE)
    assert_that((project / "report").is_symlink()).is_false()


@pytest.mark.parametrize("damaged", [False, True])
@pytest.mark.parametrize("ending", ["", ".info"])
def test_no_file_name_is_a_command(
    project: Path, collect: Collect, ending: str, damaged: bool
) -> None:
    """A name can hold a line break, and GitHub reads each line of the log."""
    name = f".coverage.x\n::notice::from a name{ending}"
    content = (project / ".coverage.two").read_bytes()
    (project / name).write_bytes(content[:100] if damaged else content)
    done = collect("merge", COVERAGE_FILES=".coverage.x*,.coverage.one")
    lines = f"{done.stdout}\n{done.stderr}".splitlines()
    assert_that([x for x in lines if x.startswith("::notice::from")]).is_empty()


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
