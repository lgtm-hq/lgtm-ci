# SPDX-License-Identifier: MIT
"""A generated workflow lists the inputs that its steps still set (#2207)."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SYNC = ROOT / "scripts/ci/workflows/sync-readonly-variants.sh"
OMIT = "# lgtm-ci-readonly:omit:"
HEAD = f"""---
name: Demo
{OMIT}begin
# lgtm-ci-readonly-variant: reusable-demo-run.yml
{OMIT}end
on:
  workflow_call:
jobs:
  test:
    runs-on: ubuntu-24.04
    steps:
"""


def _step(listed: list[str], gone: set[str]) -> str:
    """Return a step that sets all names; the generator leaves some of them out.

    Args:
        listed: The lines of its list.
        gone: The names that stand in an omitted region.
    """
    env = ""
    for name in " ".join(listed).split():
        line = f"          {name}: x\n"
        mark = f"          {OMIT}"
        env += f"{mark}begin\n{line}{mark}end\n" if name in gone else line
    lines = "\n          ".join(listed)
    return (
        f"      - name: Report\n        env:\n          # a comment\n{env}"
        f"        run: >-\n          python3 -I results_report.py write\n"
        f'          --inputs "{lines}"\n'
    )


LISTS = [
    ["GONE"],
    ["GONE ALSO"],
    ["GONE A MY_GONE"],
    ["A GONE B"],
    ["A GONE"],
    ["GONE", "A B"],
    ["A", "GONE", "B"],
    ["A B", "GONE"],
    ["GONE", "ALSO", "A"],
    ["A GONE_TOO GONE", "ALSO B"],
]


@pytest.mark.parametrize("listed", LISTS, ids=" / ".join)
def test_an_omitted_name_leaves_the_list(tmp_path: Path, listed: list[str]) -> None:
    """Wherever it stands, and the run line stays one line for the shell."""
    gone = {"GONE", "ALSO"}
    text = HEAD + _step(listed, gone) + _step(["GONE A"], set())
    (tmp_path / "reusable-demo.yml").write_text(text)
    done = subprocess.run(
        [shutil.which("bash") or "bash", str(SYNC)],
        env={"WORKFLOWS_DIR": str(tmp_path), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).described_as(done.stderr).is_equal_to(0)
    made = yaml.safe_load((tmp_path / "reusable-demo-run.yml").read_text("utf-8"))
    first, second = made["jobs"]["test"]["steps"]
    assert_that(first["run"]).does_not_contain("\n")
    words = shlex.split(first["run"])
    assert_that(words[-2:]).is_equal_to(["--inputs", " ".join(first["env"] or {})])
    assert_that(gone & set(first["env"] or {})).is_empty()
    assert_that(shlex.split(second["run"])[-1]).is_equal_to("GONE A")


OTHERS = {
    "another command": """      - run: >-
          python3 -I scripts/build.py
          --inputs "src/a.py GONE"
""",
    "a comment": """      # results_report.py gets --inputs "GONE" below
      - run: echo
""",
    "a start without a list": """      - run: >-
          python3 -I results_report.py write
          && build --inputs "GONE"
""",
}


@pytest.mark.parametrize("other", OTHERS.values(), ids=OTHERS)
def test_any_other_text_stays_as_it_is(
    load_script: Callable[[str], ModuleType], other: str
) -> None:
    """Only the list of a report is ours to change."""
    script = load_script("scripts/ci/workflows/own_inputs.py")
    text = HEAD + other + _step(["A"], set())
    assert_that(script.own_inputs(text)).is_equal_to(text)


WRONG = {
    "env below run": """      - name: Report
        run: >-
          python3 -I results_report.py coverage
          --inputs "COVERAGE_PERCENT COVERAGE_THRESHOLD"
        env:
          COVERAGE_PERCENT: "50"
          COVERAGE_THRESHOLD: "80"
""",
    "on one line": """      - env:
          A: x
        run: python3 -I results_report.py write --inputs "A GONE"
""",
}


@pytest.mark.parametrize("step", WRONG.values(), ids=WRONG)
def test_a_step_that_is_written_in_another_way_stops_it(
    tmp_path: Path, step: str
) -> None:
    """A guess could drop a threshold; no workflow is written then."""
    (tmp_path / "reusable-demo.yml").write_text(HEAD + step + _step(["A"], set()))
    done = subprocess.run(
        [shutil.which("bash") or "bash", str(SYNC)],
        env={"WORKFLOWS_DIR": str(tmp_path), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(done.returncode).is_not_equal_to(0)
    assert_that(done.stderr).contains("own_inputs.py: ")
    assert_that((tmp_path / "reusable-demo-run.yml").exists()).is_false()


def test_a_list_that_is_right_stays_as_it_is(
    load_script: Callable[[str], ModuleType],
) -> None:
    """Also one that is broken into other lines than this script would choose."""
    script = load_script("scripts/ci/workflows/own_inputs.py")
    text = HEAD + _step(["A", "B C"], set()) + _step([""], set())
    assert_that(script.own_inputs(text)).is_equal_to(text)
