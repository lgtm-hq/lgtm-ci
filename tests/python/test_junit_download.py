# SPDX-License-Identifier: MIT
"""Each JUnit artifact is one job, whatever the number of matches (#1959).

``actions/download-artifact`` lays a single match down without a folder. So the
workflow that posts uploads a sentinel and downloads it with the caller's artifacts.
These tests run the workflow's own steps over that layout.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
from assertpy import assert_that
from workflow_run import Done, Scene

PASSED = base.FIXTURES / "runners/pytest/passed/junit.xml"
MARK = "lgtm-ci-junit-sentinel"
SIBLING = f"{MARK}-7-1-{'a' * 32}"


@pytest.fixture(name="scene")
def _scene(tmp_path: Path) -> Scene:
    """Return a workflow run with one JUnit artifact."""
    scene = Scene(tmp_path, "reusable-test-e2e.yml")
    _upload(scene, "reports-a", "junit.xml", PASSED.read_text("utf-8"))
    return scene


def _upload(scene: Scene, artifact: str, name: str, content: str) -> None:
    """Upload one file."""
    folder = scene.root / "uploads" / artifact
    folder.mkdir(parents=True)
    (folder / name).write_text(content)
    scene.store[artifact] = folder


def _post(scene: Scene, pattern: str, **inputs: Any) -> Done:
    """Call the workflow that posts with a pattern of the caller."""
    given = {"test-suite-name": "Unit", "comment-marker": "unit"} | inputs
    return scene.post(
        base.publisher_inputs({"with": {**given, "junit-artifact": pattern}}, {})
    )


@pytest.mark.parametrize(
    ("pattern", "reason"),
    [
        ("!reports", "must not start with ! or #"),
        ("#x", "must not start with ! or #"),
        ("..", "must not match a name starting with ."),
        ("{a,.x}", "must not match a name starting with ."),
        ("{a,b", "has unbalanced braces"),
        ("a}b", "has unbalanced braces"),
        ("reports\\", "ends with a backslash"),
        ("a\nb", "holds a control character"),
        ("  \t ", "is empty"),
    ],
    ids=[
        "not",
        "hash",
        "dots",
        "dot in braces",
        "open",
        "closed",
        "\\",
        "line",
        "blank",
    ],
)
def test_a_pattern_the_sentinel_would_change(
    scene: Scene, pattern: str, reason: str
) -> None:
    """It is refused before anything is downloaded, and nothing is posted."""
    done = _post(scene, pattern)
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.log).contains(f"junit-artifact {reason}")
    assert_that(done.steps["Download JUnit reports"]).is_equal_to("skipped")
    assert_that(scene.comment).is_none()


@pytest.mark.parametrize(
    "pattern", ["reports-a", "reports-*", "{unit,reports}-a", " reports-a "]
)
def test_the_pattern_of_the_caller_keeps_its_meaning(
    scene: Scene, pattern: str
) -> None:
    """The one match is one job, and the sentinel is none."""
    _upload(scene, "other", "junit.xml", "<broken")
    done = _post(scene, pattern, **{"results-expected-count": "1"})
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    assert_that(scene.comment).contains("All tests passed")


def test_each_call_has_a_sentinel_of_its_own(scene: Scene) -> None:
    """Two calls of one attempt never share a name."""
    for _ in range(2):
        _post(scene, "reports-a")
    names = [name for name in scene.store if name.startswith(MARK)]
    assert_that(names).is_length(2)
    for name in names:
        assert_that(re.fullmatch(rf"{MARK}-\d+-1-[0-9a-f]{{32}}", name)).is_not_none()


def test_the_sentinel_of_another_call_is_no_job(scene: Scene) -> None:
    """A wide pattern takes it too; alone it is no result."""
    _upload(scene, SIBLING, MARK, f"{SIBLING}\n")
    done = _post(scene, "*", **{"results-expected-count": "1"})
    assert_that(done.result).described_as(done.log).is_equal_to("success")
    del scene.store["reports-a"]
    _post(scene, "*")
    assert_that(scene.comment).contains("No artifact is called")


@pytest.mark.parametrize("content", ["other\n", f"{SIBLING}\nmore\n", SIBLING])
def test_an_artifact_that_only_looks_like_a_sentinel(
    scene: Scene, content: str
) -> None:
    """It is never dropped in silence: it has no report and says so."""
    _upload(scene, SIBLING, MARK, content)
    _post(scene, "*", **{"job-result": "success"})
    assert_that(scene.comment).contains("⚠️ No report")
