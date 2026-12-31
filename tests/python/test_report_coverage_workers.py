# SPDX-License-Identifier: MIT
"""A source file gets its place on the worker, and nowhere else (#2123).

Each test sends real coverage files through the worker's command and the
command of the job that joins them, and compares with what the tool itself says
about the same runs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import report_coverage as sample
import report_coverage_workers as workers
from assertpy import assert_that
from report import declare, gate

METRIC, VERDICT, STATE = declare.MetricName, declare.Verdict, declare.CoverageState
LINES_90 = {"COVERAGE_THRESHOLD_LINES": "90.00"}


def _figures(coverage: Any) -> dict[str, tuple[int, int]]:
    """Return covered and total of every metric a coverage holds."""
    return {name: found[:2] for name, found in sample.figures(coverage).items()}


def _native(case: str) -> dict[str, tuple[int, int]]:
    """Return the figures of a report that the tool merged itself."""
    return _figures(sample.coverage_read.read([("merged", workers.real(case))]))


def _named(case: str, source: str, name: str) -> bytes:
    """Return a real report of coverage.py with another source folder and name."""
    text = workers.real(f"coverage-py/{case}/coverage.xml").decode("utf-8")
    text = re.sub("<source>.*?</source>", lambda _: f"<source>{source}</source>", text)
    return text.replace('filename="util.py"', f'filename="{name}"').encode()


def test_a_parent_folder_in_a_name_is_read_from_its_source_folder(
    tmp_path: Path,
) -> None:
    """Two packages write ``../util.js`` below their own folder of tests."""
    shards = [
        workers.shard(f"istanbul-maps/root-{name}/cobertura-coverage.xml")
        for name in ("a", "b")
    ]
    whole = workers.collected(tmp_path, shards, **LINES_90)
    native = _native("istanbul-maps/roots-merged/cobertura-coverage.xml")
    assert_that(_figures(whole.coverage)).is_equal_to(native)
    assert_that(native).is_equal_to({"lines": (3, 4)})
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(VERDICT.MISSED)
    assert_that(gate.passes(whole)).is_false()


@pytest.mark.parametrize("joins_in", ["/tmp/elsewhere", "/srv/unrelated", "/work"])
def test_the_job_that_joins_never_compares_with_its_own_workspace(
    joins_in: str, tmp_path: Path
) -> None:
    """A file outside one worker's workspace is inside no other job's workspace."""
    shards = [
        workers.shard("coverage-py/package-alpha/coverage.xml"),
        workers.shard("coverage-py/outside/coverage.xml"),
    ]
    whole = workers.collected(tmp_path, shards, **LINES_90, TESTS_ROOT=joins_in)
    assert_that(whole.coverage.state).is_equal_to(STATE.UNREADABLE)
    assert_that(whole.coverage.metrics).is_none()
    assert_that(whole.coverage.reason).contains("outside the workspace")
    assert_that(str(whole)).does_not_contain("elsewhere")
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(VERDICT.NOT_MEASURED)


def test_a_worker_on_windows_and_one_on_linux_mean_the_same_file(
    tmp_path: Path,
) -> None:
    """A name with a backslash is a path where the worker says that it is one."""
    shards = [
        workers.Shard(
            _named("package-alpha", "C:\\ws", "src\\util.py"), workspace="C:\\ws"
        ),
        workers.Shard(_named("package-beta", "/work", "src/util.py")),
    ]
    whole = workers.collected(tmp_path, shards, **LINES_90)
    assert_that(whole.coverage.reason).is_none()
    assert_that(_figures(whole.coverage)).is_equal_to({"lines": (2, 2)})
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(VERDICT.MET)


def test_a_backslash_in_a_name_is_no_folder_on_linux(tmp_path: Path) -> None:
    """Only the worker knows: on Linux ``src\\util.py`` is one name in the workspace."""
    shards = [
        workers.Shard(_named("package-alpha", "/work", "src\\util.py")),
        workers.Shard(_named("package-beta", "/work", "src/util.py")),
    ]
    whole = workers.collected(tmp_path, shards)
    assert_that(_figures(whole.coverage)).is_equal_to({"lines": (3, 4)})


@pytest.mark.parametrize("order", [("yes", "none"), ("none", "yes")])
@pytest.mark.parametrize("workspace", ["/work", "/somewhere/else"])
def test_a_file_that_was_only_listed_gives_way_wherever_it_lies(
    order: tuple[str, str], workspace: str, tmp_path: Path
) -> None:
    """c8 lists a file no test loaded; inside the workspace or outside, it gives way."""
    shards = [
        workers.shard(f"c8/{case}/coverage-final.json", workspace) for case in order
    ]
    whole = workers.collected(tmp_path, shards, **LINES_90)
    assert_that(whole.coverage.reason).is_none()
    assert_that(_figures(whole.coverage)).is_equal_to(
        _native("c8/merged-yes-none/coverage-final.json")
    )
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(VERDICT.MET)


@pytest.mark.parametrize("order", [("loaded", "listed"), ("listed", "loaded")])
def test_a_function_that_stands_for_a_listed_file_is_gone_with_it(
    order: tuple[str, str], tmp_path: Path
) -> None:
    """The file has no function: c8 says 0 of 0, and so do its shards."""
    shards = [workers.shard(f"c8/plain-{case}/coverage-final.json") for case in order]
    whole = workers.collected(tmp_path, shards, COVERAGE_THRESHOLD_FUNCTIONS="100.00")
    native = sample.coverage_read.read(
        [("merged", workers.real("c8/merged-plain/coverage-final.json"))]
    )
    assert_that(native.none_of(METRIC.FUNCTIONS)).is_true()
    assert_that(whole.coverage.none_of(METRIC.FUNCTIONS)).is_true()
    assert_that(_figures(whole.coverage)).is_equal_to(_figures(native))
    assert_that(whole.coverage.reason).is_none()
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(VERDICT.MET)


@pytest.mark.parametrize(
    ("cases", "version", "said"),
    [
        (("coverage-py/arm-one", "coverage-py/arm-two"), "7.18.1", None),
        (
            ("coverage-py-mixed/imported-then", "coverage-py-mixed/called-now"),
            None,
            "The files are of coverage.py 7.10.7 and 7.18.1.",
        ),
    ],
)
def test_the_version_of_the_tool_is_named_where_all_shards_agree(
    cases: tuple[str, str], version: str | None, said: str | None, tmp_path: Path
) -> None:
    """One version is the version of the run; two are said, and none is named."""
    shards = [workers.shard(f"{case}/coverage.json") for case in cases]
    found = workers.collected(tmp_path, shards).coverage
    assert_that(found.tool.name).is_equal_to("coverage.py")
    assert_that(found.tool.version).is_equal_to(version)
    if said is None:
        assert_that(found.reason).is_none()
    else:
        assert_that(found.reason).ends_with(said)
