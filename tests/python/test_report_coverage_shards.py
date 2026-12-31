# SPDX-License-Identifier: MIT
"""Shards of real tools give what the tool's own merge gives, or say why not (#2123).

Every case reads files that a real tool wrote, and its truth is the report the same
tool wrote after it merged its own data. What a format cannot join is left out and
not judged: never a pass, never a failure, and one sentence that says what to hand
in instead.
"""

from __future__ import annotations

import re
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
import report_build as build
import report_coverage as sample
import report_coverage_workers as workers
from assertpy import assert_that
from report import declare, publish, write
from report.given import Given

RUNNERS = build.ROOT / "tests" / "fixtures" / "runners"
paths = import_module("report.readers.coverage_paths")
relocate = import_module("report.readers.coverage_relocate")
BRANCHES, FUNCTIONS = declare.MetricName.BRANCHES, declare.MetricName.FUNCTIONS
NOT_MEASURED, MET = declare.Verdict.NOT_MEASURED, declare.Verdict.MET


def _raw(case: str) -> tuple[str, bytes]:
    """Return one real file of the collection under a name without a folder."""
    return case.replace("/", "-"), (RUNNERS / case).read_bytes()


def _read(*cases: str, root: Any = "/work") -> Any:
    """Read real files of the collection as shards, sent from the workspace ``root``."""
    files = [(name, sample.sent(raw, root)) for name, raw in map(_raw, cases)]
    return sample.coverage_read.read(files)


def _figures(coverage: Any) -> dict[str, tuple[int, int]]:
    """Return covered and total of every metric a coverage holds."""
    return {name: found[:2] for name, found in sample.figures(coverage).items()}


@pytest.mark.parametrize(
    ("shards", "merged"),
    [
        # The file that one shard never loaded gives way, in either order.
        ("c8/yes c8/none", "c8/merged-yes-none"),
        ("c8/none c8/yes", "c8/merged-yes-none"),
        ("c8/none c8/yes c8/none", "c8/merged-yes-none"),
        # No shard loaded it: it counts, and nothing in it ran.
        ("c8/none c8/none", "c8/none"),
        # Each shard of coverage.py takes one arm; its own combination has both.
        ("coverage-py/arm-one coverage-py/arm-two", "coverage-py/arms-combined"),
    ],
)
def test_json_of_shards_is_what_the_tool_merges_itself(
    shards: str, merged: str
) -> None:
    """The JSON reports of shards give the figures of the tool's own merge."""
    name = "coverage.json" if "coverage-py" in merged else "coverage-final.json"
    together = _read(*(f"{case}/{name}" for case in shards.split()))
    assert_that(together.reason).is_none()
    assert_that(_figures(together)).is_equal_to(_figures(_read(f"{merged}/{name}")))


def test_one_lcov_file_says_what_its_tool_states() -> None:
    """Istanbul's own merge and coverage.py's exempted branch are read as written."""
    merged = _read("istanbul-maps/one-line-merged/lcov.info")
    assert_that(_figures(merged)).is_equal_to(
        {"lines": (1, 1), "branches": (2, 6), "functions": (1, 3)}
    )
    exempt = _read("coverage-py/no-branch/coverage.lcov")
    assert_that(_figures(exempt)).is_equal_to(
        {"lines": (6, 7), "branches": (2, 2), "functions": (1, 2)}
    )
    twice = _read(*["coverage-py/no-branch/coverage.lcov"] * 2)
    assert_that(_figures(twice)).is_equal_to({"lines": (6, 7)})
    assert_that(twice.reason).is_equal_to(
        sample.left_out("Branches and functions", "lcov")
    )


def test_cobertura_of_shards_joins_its_lines_and_does_not_judge_its_branches() -> None:
    """A line of Cobertura says how many of its branches ran, not which."""
    cases = ("arm-one", "arm-two")
    together = _read(*(f"coverage-py/{case}/coverage.xml" for case in cases))
    assert_that(_figures(together)).is_equal_to({"lines": (4, 4)})
    assert_that(together.reason).is_equal_to(sample.left_out("Branches", "cobertura"))
    verdict = together.judged({BRANCHES: "50.00"}).thresholds[0].verdict
    assert_that(verdict).is_equal_to(NOT_MEASURED)


def _in_folder(case: str, folder: str, name: str = "util.py") -> tuple[str, bytes]:
    """Return a real report of coverage.py with another source folder and name."""
    text = (RUNNERS / "coverage-py" / case / "coverage.xml").read_text("utf-8")
    text = re.sub("<source>.*?</source>", lambda _: f"<source>{folder}</source>", text)
    return case, text.replace('filename="util.py"', f'filename="{name}"').encode()


@pytest.mark.parametrize(
    ("root", "one", "two", "lines"),
    [
        # The workspace itself is a source folder like any below it.
        ("/work", "/work", "/work", (2, 2)),
        ("/work", "/work/", ".", (2, 2)),
        # A space at the end is part of a name: two folders.
        ("/work", "/work/src", "/work/src ", (3, 4)),
        ("/work", "/work/pkg", "/work/π", (3, 4)),
        # A drive, with either slash, and a path that starts nowhere.
        (r"C:\work", r"C:\work\pkg", r"C:\work\pkgB", (3, 4)),
        (r"C:\work", r"C:\work\pkg", "c:/work/pkg", (2, 2)),
        (r"C:\work", r"C:\work\pkg\\", "pkg", (2, 2)),
        # A share of a network is a root of its own.
        (r"\\server\build", r"\\server\build\pkg", "pkg", (2, 2)),
        (r"\\server\build", r"\\server\build\pkg", r"\\SERVER\build\other", (3, 4)),
    ],
)
def test_a_source_folder_and_a_name_are_one_place_below_the_workspace(
    root: str, one: str, two: str, lines: tuple[int, int]
) -> None:
    """Two real reports of one util.py each, below the folders a tool could name."""
    files = [_in_folder("package-alpha", one), _in_folder("package-beta", two)]
    together = sample.coverage_read.read(
        [(name, sample.sent(raw, root)) for name, raw in files]
    )
    assert_that(together.reason).is_none()
    assert_that(_figures(together)).is_equal_to({"lines": lines})


@pytest.mark.parametrize(
    ("root", "one", "two"),
    [
        (r"C:\work", r"C:\work\pkg", r"D:\work\pkg"),
        ("/work", r"\\runner1\build\pkg", r"\\runner2\build\pkg"),
        ("/work", "/app/pkg", "/other/pkg"),
        ("/work", "/work/pkg", "/elsewhere/pkg"),
    ],
)
def test_a_file_outside_the_workspace_is_refused_and_never_named(
    root: str, one: str, two: str
) -> None:
    """Two runners name a file outside in two ways: no sum, and no folder in words."""
    files = [_in_folder("package-alpha", one), _in_folder("package-beta", two)]
    together = sample.coverage_read.read(
        [(name, sample.sent(raw, root)) for name, raw in files]
    )
    assert_that(together.metrics).is_none()
    assert_that(together.reason).contains("outside the workspace")
    for folder in (one, two, "pkg", "runner", "app"):
        assert_that(together.reason).does_not_contain(folder)


@pytest.mark.parametrize(
    ("case", "name"),
    [
        ("coverage-py/arm-one", "coverage.xml"),
        ("coverage-py/arm-one", "coverage.json"),
        ("coverage-py/arm-one", "coverage.lcov"),
        ("c8/yes", "coverage-final.json"),
        ("vitest/passed/coverage", "coverage-summary.json"),
        ("jest/passed/coverage", "lcov.info"),
    ],
)
def test_a_worker_writes_every_path_from_its_workspace(case: str, name: str) -> None:
    """What leaves a worker reads the same and holds no folder of that worker."""
    real = (RUNNERS / case / name).read_bytes()
    here = real.replace(b"/work", b"/srv/worker 7/checkout")
    sent = relocate.relocated(here, ["/srv/worker 7/checkout"])
    assert_that(sent.decode("utf-8")).does_not_contain("worker 7")
    read = sample.coverage_read.read
    assert_that(_figures(read([(name, sent)]))).is_equal_to(
        _figures(read([(name, real)]))
    )
    if "summary" not in name:  # a summary holds totals, which no shards add up
        again = read([(name, sent), (name, relocate.relocated(real, ["/work"]))])
        assert_that(_figures(again)["lines"]).is_equal_to(
            _figures(read([(name, real)]))["lines"]
        )


def test_two_checkouts_of_one_file_are_one_file_for_the_collector(
    tmp_path: Path,
) -> None:
    """Each shard has a workspace of its own; the collector knows neither."""
    arrived = publish.Arrived()
    for index, arm in (("1", "one"), ("2", "two")):
        root = tmp_path / f"worker {index}"
        root.mkdir()
        real = (RUNNERS / "coverage-py" / f"arm-{arm}" / "coverage.xml").read_bytes()
        (root / "coverage.xml").write_bytes(real.replace(b"/work", str(root).encode()))
        env = {"REPORT_CALL": "sample", "SHARD_TOTAL": "2", "SHARD_INDEX": index}
        env |= {"GITHUB_WORKSPACE": str(root), "COVERAGE": "true", "STARTED_AT": "1"}
        given = Given({**env, "COVERAGE_FILES": str(root / "coverage.xml")})
        covered = write.raw_files(given)
        found = import_module("report.evidence").coverage(given, covered)
        raws = write.raw_coverage(given, covered)
        found = replace(found, raw_files=write.named(raws))
        arrived.records[index] = build.leg(
            index, ("1", "2"), group="shards", coverage=found
        )
        arrived.folders[index] = tmp_path / "arrived" / index
        (arrived.folders[index] / publish.RAW).mkdir(parents=True)
        for name, raw in raws.items():
            assert_that(raw.decode("utf-8")).does_not_contain("worker")
            (arrived.folders[index] / publish.RAW / name).write_bytes(raw)
    env = {"REPORT_CALL": "sample", "SHARD_TOTAL": "2", "COVERAGE": "true"}
    env |= {"GITHUB_WORKSPACE": str(tmp_path / "collector")}
    whole: Any = publish.whole(
        Given({**env, "COVERAGE_THRESHOLD_LINES": "90.00"}), arrived, build.record()
    )
    assert_that(_figures(whole.coverage)).is_equal_to({"lines": (4, 4)})
    assert_that(whole.coverage.thresholds[0].verdict).is_equal_to(MET)
    assert_that(str(whole)).does_not_contain("worker")


@pytest.mark.parametrize(
    ("path", "workspaces", "place"),
    [
        ("/work/src/a.py", ["/work"], "src/a.py"),
        ("/work", ["/work"], "."),
        ("/work/./src//a.py", ["/work/"], "src/a.py"),
        ("/work/../etc/passwd", ["/work"], None),
        ("../a.py", ["/work"], None),
        ("src/a.py", [], "src/a.py"),
        ("src\\a.py", ["/work"], "src\\a.py"),
        ("src\\a.py", [r"C:\work"], "src/a.py"),
        ("c:/Work/a.py", [r"C:\Work"], "a.py"),
        (r"C:\work\a.py", [r"C:\Work"], None),
        ("//host/share/a.py", [r"\\HOST\Share"], "a.py"),
        (r"\\host\other\a.py", [r"\\host\share"], None),
        ("/private/tmp/ws/a.py", ["/tmp/ws", "/private/tmp/ws"], "a.py"),
        ("/workspace/a.py", ["/work"], None),
    ],
)
def test_a_path_has_one_place_below_the_workspace_or_none(
    path: str, workspaces: list[str], place: str | None
) -> None:
    """Roots, drives and shares; the text of a name is kept as it is."""
    written = paths.written(path, workspaces)
    assert_that(paths.place(written)).is_equal_to(place)
    assert_that(paths.written(written, ["/joins/here"])).is_equal_to(written)
    if place is None:
        assert_that(written).is_equal_to(path)


def test_what_a_tool_does_not_measure_is_not_judged_as_none() -> None:
    """kcov always writes 0 of 0 branches with a rate of 1; Istanbul looked for them."""
    kcov = _read("bats/passed/cobertura.xml")
    assert_that(_figures(kcov)).is_equal_to({"lines": (4, 7)})
    verdict = kcov.judged({BRANCHES: "100.00"}).thresholds[0].verdict
    assert_that(verdict).is_equal_to(NOT_MEASURED)
    istanbul = _read("istanbul-cobertura/no-branches/cobertura.xml")
    assert_that(istanbul.none_of(BRANCHES)).is_true()
    verdict = istanbul.judged({BRANCHES: "100.00"}).thresholds[0].verdict
    assert_that(verdict).is_equal_to(MET)


@pytest.mark.parametrize(
    ("shards", "merged"),
    [
        # V8 numbers its branches anew in each run: the same number, another arm.
        ("c8/yes c8/no", "c8/merged-yes-no"),
        ("c8/yes c8/none", "c8/merged-yes-none"),
        # Istanbul numbers what it instruments, on one line or on several.
        (
            "istanbul-maps/first-left-out istanbul-maps/last-left-out",
            "istanbul-maps/merged",
        ),
        (
            "istanbul-maps/one-line-first istanbul-maps/one-line-last",
            "istanbul-maps/one-line-merged",
        ),
        # coverage.py names a branch in words; the rule is the same for all.
        ("coverage-py/arm-one coverage-py/arm-two", "coverage-py/arms-combined"),
        # Two methods on one line, each (anonymous_0) in its own file: 1 of 2.
        (
            "istanbul-maps/pair-first istanbul-maps/pair-last",
            "istanbul-maps/pair-merged",
        ),
        # c8 lists a function on line 1 for a file no test loaded; the real one
        # begins on line 2 and is the only one.
        ("c8/strict-called c8/strict-listed", "c8/merged-strict"),
        # coverage.py 7.10.7 begins a function at its def, 7.18.1 at its docstring.
        (
            "coverage-py-mixed/imported-then coverage-py-mixed/called-now",
            "coverage-py-mixed/combined",
        ),
    ],
)
def test_no_function_of_lcov_is_judged_across_files(shards: str, merged: str) -> None:
    """One function per line or one name proves nothing: the lines are joined."""
    name = "coverage.lcov" if "coverage-py" in merged else "lcov.info"
    files = [_raw(f"{case}/{name}") for case in shards.split()]
    together = sample.coverage_read.read(files)
    native = sample.coverage_read.read([_raw(f"{merged}/{name}")])
    assert_that(_figures(together)).is_equal_to({"lines": _figures(native)["lines"]})
    assert_that(together.reason).is_equal_to(
        sample.left_out("Branches and functions", "lcov")
    )
    assert_that(together.reason).contains("itself: c8 report on the raw V8 files")
    for metric in (BRANCHES, FUNCTIONS):
        verdict = together.judged({metric: "90.00"}).thresholds[0].verdict
        assert_that(verdict).is_equal_to(NOT_MEASURED)


def test_a_space_before_a_name_is_part_of_the_name() -> None:
    """coverage.py measured util.py and a file whose name begins with a space."""
    spaced = _raw("coverage-py/spaced/coverage.lcov")
    alone = sample.coverage_read.read([spaced])
    assert_that(_figures(alone)).is_equal_to({"lines": (3, 4), "functions": (1, 2)})
    twice = sample.coverage_read.read([spaced, spaced])
    assert_that(_figures(twice)).is_equal_to({"lines": (3, 4)})


def test_one_report_of_llvm_cov_keeps_the_lines_its_tool_counts(tmp_path: Path) -> None:
    """cargo llvm-cov says 6 of 7 lines and fails at 90; the file names 6, all run."""
    file = workers.shard("llvm-cov-closure/passed/lcov.info")
    alone = workers.one_job(tmp_path, [file], COVERAGE_THRESHOLD_LINES="90")
    assert_that(_figures(alone)["lines"]).is_equal_to((6, 7))
    assert_that(alone.thresholds[0].verdict).is_equal_to(declare.Verdict.MISSED)


@pytest.mark.parametrize("order", [("passed", "merged"), ("merged", "passed")])
@pytest.mark.parametrize("collected", [False, True], ids=["one job", "collected"])
def test_reports_of_llvm_cov_do_not_join_lines_that_no_file_names(
    order: tuple[str, str], collected: bool, tmp_path: Path
) -> None:
    """The count beyond the lines named is in no file: no union, and no pass at 90."""
    files = [workers.shard(f"llvm-cov-closure/{case}/lcov.info") for case in order]
    env = {"COVERAGE_THRESHOLD_LINES": "90"}
    found = (
        workers.collected(tmp_path, files, **env).coverage
        if collected
        else workers.one_job(tmp_path, files, **env)
    )
    assert_that(found.metrics).is_none()
    assert_that(found.state).is_equal_to(sample.STATE.UNREADABLE)
    assert_that(found.reason).contains(
        sample.nothing_joins("lines and functions", "lcov")
    ).contains("merge the raw profiles with cargo llvm-cov and export once")
    assert_that(found.thresholds[0].verdict).is_equal_to(NOT_MEASURED)
