# SPDX-License-Identifier: MIT
"""The coverage workflow never adds up a part of the coverage it was given (#2123)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from assertpy import assert_that
from publisher_run import PROJECT_ROOT
from workflow_run import Done, Scene

HIT = "SF:src/{0}.js\nDA:1,1\nLF:1\nLH:1\nend_of_record\n"
MISS = "SF:src/{0}.js\nDA:1,0\nLF:1\nLH:0\nend_of_record\n"
CHECK = "Check that no coverage file replaced another"
SCRIPT = PROJECT_ROOT / "scripts/ci/actions/coverage_download.py"


def _command(folder: Path, name: str, **env: str) -> int:
    """Run the script as the workflow does, in a workspace."""
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), name],
        cwd=folder,
        env=env,
        capture_output=True,
        check=False,
    )
    return done.returncode


def _run(root: Path, artifacts: dict[str, dict[str, str]], **inputs: str) -> Done:
    """Run the workflow on the coverage artifacts of other jobs."""
    scene = Scene(root, "reusable-coverage.yml", threshold=90.0, **inputs)
    for name, files in artifacts.items():
        folder = root / "uploads" / name
        for file, text in files.items():
            (folder / file).parent.mkdir(parents=True, exist_ok=True)
            (folder / file).write_text(text, "utf-8")
        scene.store[name] = folder
    done = scene.job("coverage")
    if done is None:
        raise AssertionError("the job did not run")
    return done


def test_a_file_that_replaced_another_is_red(tmp_path: Path) -> None:
    """Of two files with one name the flat folder keeps one; 1 of 1 would be a lie."""
    files = {
        "a-coverage": {"lcov.info": MISS.format("a")},
        "b-coverage": {"lcov.info": HIT.format("b")},
    }
    done = _run(tmp_path, files)
    assert_that(done.steps[CHECK]).is_equal_to("failure")
    assert_that(done.log).contains("a-coverage/lcov.info was replaced")
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.outputs["passed"]).is_equal_to("false")
    assert_that(done.page).contains(CHECK)


def test_a_copy_elsewhere_does_not_stand_in_for_a_replaced_file(tmp_path: Path) -> None:
    """The low file is still there, in a folder with the name of its artifact."""
    low = MISS.format("a")
    files = {
        "a-coverage": {"lcov.info": low},
        "b-coverage": {"lcov.info": HIT.format("b"), "a-coverage/lcov.info": low},
    }
    done = _run(tmp_path, files)
    assert_that(done.steps[CHECK]).is_equal_to("failure")
    assert_that(done.log).contains("a-coverage/lcov.info was replaced")
    assert_that(done.result).is_equal_to("failure")


@pytest.mark.parametrize(
    "files",
    [
        {"a-coverage": {"lcov.info": HIT.format("a")}},
        {"a-coverage": {"unit/lcov.info": HIT.format("a")}},
        {
            "a-coverage": {"a/lcov.info": HIT.format("a")},
            "b-coverage": {"b/lcov.info": HIT.format("b")},
        },
        {
            "a-coverage": {"lcov.info": HIT.format("a")},
            "b-coverage": {"lcov.info": HIT.format("a")},
        },
    ],
    ids=["one", "one in a folder", "two folders", "the same file twice"],
)
def test_a_download_that_kept_every_file(
    tmp_path: Path, files: dict[str, dict[str, str]]
) -> None:
    """One artifact has no folder of its own, and equal files are no loss."""
    assert_that(_run(tmp_path, files).steps[CHECK]).is_equal_to("success")


def test_the_folder_is_emptied_before_the_download(tmp_path: Path) -> None:
    """The names of an earlier run's artifacts would stay there and be added up."""
    folder = tmp_path / "coverage-artifacts"
    (folder / "old").mkdir(parents=True)
    (folder / "old/lcov.info").write_text(MISS.format("old"), "utf-8")
    (tmp_path / "kept.txt").write_text("the caller's", "utf-8")
    assert_that(_command(tmp_path, "empty", FLAT_DIR=folder.name)).is_equal_to(0)
    assert_that([path.name for path in tmp_path.iterdir()]).is_equal_to(["kept.txt"])


@pytest.mark.parametrize("name", [".", "..", "/", "link", "sub/../..", ""])
def test_nothing_else_is_ever_emptied(tmp_path: Path, name: str) -> None:
    """Only a real folder below the workspace; anything else is a mistake."""
    work = tmp_path / "work"
    for place in (work / "sub", tmp_path / "other"):
        place.mkdir(parents=True)
        (place / "file").write_text("x", "utf-8")
    (work / "link").symlink_to(tmp_path / "other")
    assert_that(_command(work, "empty", FLAT_DIR=name)).is_equal_to(2)
    assert_that((work / "sub/file").is_file()).is_true()
    assert_that((tmp_path / "other/file").is_file()).is_true()


@pytest.mark.parametrize("entry", ["gone.info", "gone/*.info", "folder", "f*r"])
def test_an_entry_that_finds_no_file_is_red(tmp_path: Path, entry: str) -> None:
    """The other entries alone would be a part of what the caller named."""

    def lay(workspace: Path) -> None:
        """Leave one of the two files."""
        (workspace / "a.info").write_text(HIT.format("a"), "utf-8")
        (workspace / "folder").mkdir()

    scene = Scene(tmp_path, "reusable-coverage.yml")
    given = {"input_format": "lcov"}
    done = scene.action(
        "collect-coverage", before=lay, coverage_files=f"a.info, {entry}", **given
    )
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains(f"No file matches the coverage-files entry {entry}")
    alone = scene.action(
        "collect-coverage", before=lay, coverage_files="a.info", **given
    )
    assert_that(alone.outputs["coverage-percent"]).is_equal_to("100")


def test_files_of_an_earlier_job_are_not_looked_for(tmp_path: Path) -> None:
    """A self-hosted runner keeps the workspace, and this job has no checkout."""

    def lay(workspace: Path) -> None:
        """Leave a file of an earlier job beside the folder of this one."""
        for folder, name in ((".", "old"), ("coverage-artifacts", "new")):
            (workspace / folder).mkdir(exist_ok=True)
            text = (MISS if name == "old" else HIT).format(name)
            (workspace / folder / "lcov.info").write_text(text, "utf-8")

    scene = Scene(tmp_path, "reusable-coverage.yml")
    done = scene.action("collect-coverage", before=lay, search_dir="coverage-artifacts")
    assert_that(done.outputs["coverage-percent"]).is_equal_to("100")
