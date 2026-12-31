# SPDX-License-Identifier: MIT
"""The shell workflow when a shard, or the whole run, did not come to its end (#2123).

kcov and BATS are stand-ins that leave files; the steps after them are the workflow's
own. Each case happened: a cancelled shard whose numbers looked complete (#1531), a
shard that never arrived (#1562), and console output that looked like results (#1539).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
import report_scenes as scenes
from assertpy import assert_that
from workflow_run import Scene, Stand

CLEAN = "1..3\nok 1 alpha\nok 2 beta\nok 3 gamma\n"
#: What kcov mixes into the console: a quoted result, and an address in a line.
POLLUTED = (
    "1..3\nok 1 alpha\nnot ok 2 second == *--allow-empty-suite* ]]\nok 2 beta\n"
    "ok 3api.github.com:443\n"
)


def _files(files: Mapping[str, str], **outputs: str) -> Stand:
    """Return a run of the tests that leaves these files."""

    def lay(workspace: Path) -> None:
        """Write each file."""
        for name, text in files.items():
            path = workspace / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    return Stand(outputs={k.replace("_", "-"): v for k, v in outputs.items()}, does=lay)


def _red(played: scenes.Play, *words: str) -> None:
    """Check that the run is red everywhere and says why."""
    assert_that(played.last.result).is_equal_to("failure")
    assert_that(played.last.outputs["passed"]).is_equal_to("false")
    assert_that(played.scene.comment).contains(*words)
    assert_that(played.scene.comment).does_not_contain("[!TIP]").does_not_contain(
        "All tests passed"
    )


def test_a_shard_whose_record_never_arrived(tmp_path: Path) -> None:
    """The others are green and complete, and the run is neither."""
    played = scenes.shards(tmp_path, "passed", "passed", "passed", lose={1})
    _red(played, "incomplete", "1 of 3 shards gave no full result")


@pytest.mark.parametrize(
    "outputs",
    [{}, {"exit_code": "124"}, {"exit_code": "0", "interrupted": "true"}],
    ids=["cancelled", "timed out", "a signal"],
)
def test_a_shard_that_was_stopped(tmp_path: Path, outputs: dict[str, str]) -> None:
    """Its files hold a part of its tests, and a part of the coverage is no figure."""
    stopped = _files({"bats-report.tap": "1..10\nok 1 a\nok 2 b\n"}, **outputs)
    played = scenes.shards(tmp_path, "passed", "passed", stands={1: stopped})
    _red(played, "incomplete")
    assert_that(played.last.outputs["coverage-percent"]).is_empty()


def test_a_shard_with_no_test_of_its_own(tmp_path: Path) -> None:
    """The plan gave it no file. It is not lost, and it takes nothing away."""
    empty = _files(
        {"bats-report.tap": "1..0\n", "coverage-report/EMPTY_SHARD": "shard=2/3\n"},
        exit_code="0",
    )
    alone = scenes.shards(tmp_path / "one", "passed", "passed")
    three = ("passed", "passed", "passed")
    played = scenes.shards(tmp_path / "two", *three, stands={2: empty})
    assert_that(played.last.result).described_as(played.last.log).is_equal_to("success")
    for name in ("tests-passed", "tests-total", "coverage-percent"):
        same = alone.last.outputs[name]
        assert_that(played.last.outputs[name]).described_as(name).is_equal_to(same)


@pytest.mark.parametrize(
    ("files", "passed"),
    [
        ({"bats-report.tap": CLEAN, "bats-output.tap": POLLUTED}, "3"),
        ({"bats-output.tap": CLEAN}, "3"),
    ],
    ids=["its own report", "the console alone"],
)
def test_the_report_of_bats_counts_before_its_console(
    tmp_path: Path, files: dict[str, str], passed: str
) -> None:
    """The console of a run under kcov holds lines that only look like results."""
    scene = Scene(tmp_path, "reusable-test-shell.yml", test_path="tests")
    done = scene.job("test", {"Run BATS tests": _files(files, exit_code="0")})
    assert_that(done.result if done else "").is_equal_to("success")
    assert_that(done.outputs["tests-passed"] if done else "").is_equal_to(passed)
    assert_that(done.outputs["tests-failed"] if done else "").is_equal_to("0")


def test_a_plan_that_was_cut_short(tmp_path: Path) -> None:
    """Two of ten tests ran: that is no green run of two."""
    scene = Scene(tmp_path, "reusable-test-shell.yml", test_path="tests")
    short = _files({"bats-report.tap": "1..10\nok 1 a\nok 2 b\n"}, exit_code="0")
    done = scene.job("test", {"Run BATS tests": short})
    assert_that(done.result if done else "").is_equal_to("failure")
    assert_that(done.page if done else "").contains("incomplete", "10")


def test_a_title_of_bats_is_no_directive(tmp_path: Path) -> None:
    """Other tools write ``- title # TODO`` for a failure they expect, BATS does not."""
    scene = Scene(tmp_path, "reusable-test-shell.yml", test_path="tests")
    text = (
        "1..2\nok 1 fine\nnot ok 2 - verify # TODO\n# (in test file a.bats, line 3)\n"
    )
    done = scene.job(
        "test", {"Run BATS tests": _files({"bats-report.tap": text}, exit_code="1")}
    )
    assert_that(done.outputs if done else {}).contains_entry(
        {"tests-failed": "1"}, {"tests-xfailed": "0"}, {"passed": "false"}
    )
    assert_that(done.page if done else "").contains("verify # TODO")
