# SPDX-License-Identifier: MIT
"""The Node workflow tells Vitest where its coverage goes (#2207)."""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Done, Stand

SAMPLE = scenes.RUNNERS / "vitest/passed"
SUMMARY = "coverage-summary.json"
STEP = scenes.LANGUAGES["node"].step
NAMED = "--coverage.reportsDirectory"
#: Vitest whose configuration has ``root: './src'``; like the real one it deletes first.
VITEST = f"""#!/usr/bin/env bash
folder=src/coverage
for word in "$@"; do
  case "$word" in
  {NAMED}=/*) folder="${{word#*=}}" ;;
  {NAMED}=*) folder="src/${{word#*=}}" ;;
  --outputFile=*) cp "$SAMPLE/vitest-report.json" "${{word#*=}}" ;;
  esac
done
rm -rf "$folder"
mkdir -p "$folder"
cp "$SAMPLE/coverage/{SUMMARY}" "$folder/"
"""


@pytest.fixture(autouse=True)
def _vitest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Put the stand-in for Vitest where npm would start the real one."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "npx").write_text(VITEST.replace("$SAMPLE", str(SAMPLE)), "utf-8")
    (tools / "npx").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")


def _source(path: Path) -> None:
    """Write a file of the project."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("a source", "utf-8")


def _run(
    root: Path,
    folder: str = ".",
    sources: str = "",
    stands: Mapping[str, Stand] | None = None,
    **inputs: object,
) -> tuple[Done, Path]:
    """Run the workflow with our own Vitest step; return its job and the project.

    Args:
        root: A folder for this run.
        folder: The working directory.
        sources: A file of the project that is there before the tests.
        stands: What other steps of the job do.
        inputs: Inputs of the caller.
    """

    def lay(workspace: Path) -> None:
        """Make the project."""
        for name in filter(None, ("src/index.js", sources)):
            _source(workspace / folder / name)

    given: dict[str, object] = {"coverage": True, "upload_coverage": True}
    given |= {"coverage_threshold": 20.0, "working_directory": folder, **inputs}
    steps = {STEP: Stand(real=True), "Setup vitest": Stand(does=lay), **(stands or {})}
    played = scenes.play(root / "run", "node", "passed", stands=steps, **given)
    done = played.tests[0]
    app = done.workspace / folder
    store = played.scene.store
    (kept,) = [Path(store[name]) for name in store if "-coverage-" in name]
    sent = (kept / folder / "coverage" / SUMMARY).is_file()
    assert_that(sent).is_equal_to((app / "coverage" / SUMMARY).is_file())
    return done, app


@pytest.mark.parametrize("form", ["json", "lcov", "html"])
@pytest.mark.parametrize("folder", [".", "packages/my app"])
def test_the_report_is_where_the_record_looks(
    tmp_path: Path, folder: str, form: str
) -> None:
    """The configuration of the project cannot move it away."""
    done, app = _run(tmp_path, folder, coverage_format=form)
    assert_that(done.result).described_as(done.page).is_equal_to("success")
    assert_that(done.outputs["coverage-percent"]).is_not_empty()
    assert_that((app / "coverage" / SUMMARY).is_file()).is_true()
    assert_that((app / "src/coverage").exists()).is_false()


@pytest.mark.parametrize(
    ("inputs", "place"),
    [
        ({"coverage_summary_file": f"src/coverage/{SUMMARY}"}, "src/coverage"),
        (
            {
                "coverage_summary_file": f"src/out/{SUMMARY}",
                "extra_args": f"{NAMED}=out",
            },
            "src/out",
        ),
    ],
    ids=["the file", "file and argument"],
)
def test_a_place_the_caller_names_stays(
    tmp_path: Path, inputs: dict[str, Any], place: str
) -> None:
    """Then the caller's configuration or argument decides, as before."""
    done, app = _run(tmp_path, **inputs)
    assert_that(done.result).described_as(done.page).is_equal_to("success")
    assert_that((app / place / SUMMARY).is_file()).is_true()
    assert_that((app / "coverage").exists()).is_false()


def test_vitest_gets_one_folder_only(tmp_path: Path) -> None:
    """Vitest refuses the argument twice, so the one of the caller is the only one."""
    done, app = _run(tmp_path, extra_args=f"--bail=1 {NAMED}=out")
    assert_that(done.log.count(NAMED)).is_equal_to(1)
    assert_that((app / "src/out" / SUMMARY).is_file()).is_true()
    assert_that(done.result).is_equal_to("failure")


def test_a_command_after_the_tests_finds_the_report(tmp_path: Path) -> None:
    """It may move the report from the project's own folder to ``coverage/`` itself."""

    def move(workspace: Path) -> None:
        """Do what the caller's command does."""
        shutil.move(workspace / "src/coverage", workspace / "coverage")

    after = {"Run post-test command": Stand(does=move)}
    done, _ = _run(tmp_path, stands=after, post_test_command="mv src/coverage .")
    assert_that(done.result).described_as(done.page).is_equal_to("success")


def test_a_folder_of_the_project_is_never_handed_over(tmp_path: Path) -> None:
    """Vitest deletes its folder first, and ``coverage/`` can hold sources."""
    done, app = _run(tmp_path, sources="coverage/index.js")
    assert_that((app / "coverage/index.js").read_text("utf-8")).is_equal_to("a source")
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).contains("there is no coverage report")


def test_the_coverage_of_another_package_is_not_taken(tmp_path: Path) -> None:
    """The caller's command after the tests can lay down any file."""
    given = {
        "coverage": True,
        "working_directory": "packages/app",
        "extra_args": f"{NAMED}=../../outside",
        "post_test_command": "copy the report of another package",
    }

    def lay(workspace: Path) -> None:
        """Copy the report of another package into the project."""
        app = workspace / "packages/app"
        assert_that((app / "../outside" / SUMMARY).is_file()).is_true()
        shutil.copytree(app / "../outside", app / "vendor/example/coverage")

    stands = {
        "Setup vitest": Stand(does=lambda place: _source(place / "packages/app/src/a")),
        STEP: Stand(real=True),
        "Run post-test command": Stand(does=lay),
    }
    played = scenes.play(tmp_path / "run", "node", "passed", stands=stands, **given)
    assert_that(played.tests[0].result).is_equal_to("failure")
    assert_that(played.tests[0].page).contains("there is no coverage report")


def test_working_directory_named_like_artifact_is_preserved(tmp_path: Path) -> None:
    """Staging under runner temp never deletes a directory named node-coverage-22."""
    done, app = _run(tmp_path, folder="node-coverage-22", sources="keep.js")
    assert_that(done.result).described_as(done.page).is_equal_to("success")
    assert_that((app / "keep.js").read_text("utf-8")).is_equal_to("a source")
    assert_that((app / "coverage" / SUMMARY).is_file()).is_true()


def test_leading_dot_slash_summary_path_stages_coverage(tmp_path: Path) -> None:
    """./coverage/coverage-summary.json is treated identically to the default path."""
    done, app = _run(
        tmp_path,
        folder="apps/web",
        coverage_summary_file=f"./coverage/{SUMMARY}",
    )
    assert_that(done.result).described_as(done.page).is_equal_to("success")
    assert_that((app / "coverage" / SUMMARY).is_file()).is_true()
