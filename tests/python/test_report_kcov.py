# SPDX-License-Identifier: MIT
"""What the shell workflow makes of the files kcov leaves (#2123).

The step that runs kcov is a stand-in that leaves files; the steps after it are the
workflow's own. What each case guards against happened: a report of one part that
stood for the whole run (#1720), a comment that was read as the report, and numbers
that are none (#1692).
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path

import publisher_run as base
import pytest
import report_scenes as scenes
from assertpy import assert_that
from report import codec, render, view
from report import page as web
from workflow_run import Done, Scene, Stand

REAL = (scenes.RUNNERS / "bats/passed/cobertura.xml").read_text("utf-8")
SHARD = base.FIXTURES / "coverage/kcov-shards/merged-1-4.xml"
STEP = "Run BATS tests with coverage"
NOTHING_MISSED = '{"not_measured": []}'
PAGE = '<td class="covered">99%</td>\n'


def _root(covered: int, total: int, rate: str = "") -> str:
    """Return a kcov report of one file with this many covered lines."""
    lines = "".join(
        f'<line number="{number}" hits="{int(number <= covered)}"/>'
        for number in range(1, total + 1)
    )
    rate = rate or f"{covered / total if total else 0:.3f}"
    return (
        f'<?xml version="1.0" ?>\n<coverage line-rate="{rate}" branch-rate="1.0" '
        f'lines-covered="{covered}" lines-valid="{total}" branches-covered="0" '
        'branches-valid="0" version="1.9"><packages><package name="s"><classes>'
        f'<class name="a_sh" filename="a.sh" line-rate="{rate}"><lines>{lines}</lines>'
        "</class></classes></package></packages></coverage>\n"
    )


EMPTY, FULL, LITTLE = _root(0, 0), _root(5, 5), _root(15, 105)
QUOTED = '<!-- <coverage line-rate="1" lines-covered="0" lines-valid="0"/> -->'
COMMENT = _root(1, 10).replace("<coverage ", f"{QUOTED}\n<coverage ", 1)


def _judge(root: Path, files: Mapping[str, str], **inputs: object) -> Done:
    """Run the job of the tests, whose kcov left these files."""

    def lay(workspace: Path) -> None:
        """Leave the results of BATS and the files of kcov."""
        stand = scenes.ran(scenes.LANGUAGES["shell"], "passed")
        if stand.does:
            stand.does(workspace)
        # A real run always leaves the list beside its report (#2178).
        for name, text in {"not-measured.json": NOTHING_MISSED, **files}.items():
            path = workspace / "coverage-report" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    given = {"test_path": "tests", "coverage": True, "coverage_threshold": 84.0}
    scene = Scene(root, "reusable-test-shell.yml", **{**given, **inputs})
    step = Stand(outputs={"exit-code": "0"}, does=lay)
    done = scene.job("test", {"Run BATS tests with coverage": step})
    if done is None:
        raise AssertionError("the workflow skipped its test job")
    return done


@pytest.mark.parametrize(
    ("text", "percent", "green"),
    [
        (REAL, "57.14", False),
        (_root(84, 100), "84", True),
        (_root(8399, 10000), "83.99", False),
        (SHARD.read_text("utf-8"), None, None),
        (COMMENT, "10", False),
    ],
    ids=["real", "met", "almost", "merged shards", "a rate in a comment"],
)
def test_the_threshold_judges_the_exact_figure(
    tmp_path: Path, text: str, percent: str | None, green: bool | None
) -> None:
    """83.99% is not 84%, and only the report's own root is read."""
    done = _judge(tmp_path, {"cov.xml": text})
    figure = done.outputs["coverage-percent"]
    if percent is None:
        assert_that(float(figure)).is_between(0, 100)
        green = float(figure) >= 84
    else:
        assert_that(figure).is_equal_to(percent)
    assert_that(done.result).is_equal_to("success" if green else "failure")


def test_an_old_page_never_overrules_the_report(tmp_path: Path) -> None:
    """kcov's page is not read at all, so 99% on it changes nothing (#2151)."""
    done = _judge(tmp_path, {"cov.xml": _root(1, 10), "index.html": PAGE})
    assert_that(done.outputs["coverage-percent"]).is_equal_to("10")
    assert_that(done.result).is_equal_to("failure")


@pytest.mark.parametrize("policy", ["fail", "not-applicable"])
@pytest.mark.parametrize(
    "files",
    [
        {"bats.111/cov.xml": FULL, "kcov-merged/cov.xml": LITTLE},
        {"bats.111/cov.xml": FULL},
        {"kcov-merged/cobertura.xml": FULL},
        {"bats.111/cov.xml": FULL, "index.html": PAGE},
        {},
    ],
    ids=["two parts", "one part", "merged part", "a page", "nothing"],
)
def test_a_report_of_a_part_never_stands_for_the_run(
    tmp_path: Path, files: dict[str, str], policy: str
) -> None:
    """There is no figure then, and the threshold is not met."""
    done = _judge(tmp_path, files, coverage_on_empty=policy)
    assert_that(done.outputs["coverage-percent"]).is_empty()
    assert_that(done.result).is_equal_to("failure")
    assert_that(done.page).does_not_contain("100.00%").does_not_contain("99%")


@pytest.mark.parametrize(
    ("policy", "green"), [("fail", False), ("not-applicable", True)]
)
def test_no_line_to_measure_follows_the_callers_choice(
    tmp_path: Path, policy: str, green: bool
) -> None:
    """It is no percentage, and never 0% or 100%."""
    done = _judge(tmp_path, {"cov.xml": EMPTY}, coverage_on_empty=policy)
    assert_that(done.outputs["coverage-percent"]).is_empty()
    assert_that(done.result).is_equal_to("success" if green else "failure")
    assert_that(done.page).does_not_contain("| 0% ").does_not_contain("100%")


@pytest.mark.parametrize(
    "text",
    [
        _root(1, 1, rate="1..0"),
        _root(1, 1, rate="nan"),
        _root(1, 1).replace("</coverage>", ""),
        _root(1, 10, rate="1"),
        _root(1, 1).replace('branch-rate="1.0"', 'branch-rate="nan"'),
        f"<report>{FULL.partition('?>')[2]}</report>",
        '<coverage line-rate="0" branch-rate="0" lines-valid="0"/>',
        # The lines of the classes say otherwise (#2151).
        _root(0, 1).replace('lines-valid="1"', 'lines-valid="0"'),
        _root(0, 1)
        .replace('line-rate="0.000" branch', 'line-rate="1" branch')
        .replace('lines-covered="0"', 'lines-covered="1"'),
    ],
    ids=[
        "rate",
        "nan",
        "cut off",
        "contradiction",
        "branches",
        "inside",
        "half",
        "hidden lines",
        "inflated",
    ],
)
def test_a_report_nobody_can_trust_is_red(tmp_path: Path, text: str) -> None:
    """Whatever a page beside it says, and also without a threshold."""
    files = {"cov.xml": text, "index.html": PAGE}
    for number, least in enumerate((84.0, 0.0)):
        given = {"coverage_threshold": least, "coverage_on_empty": "not-applicable"}
        done = _judge(tmp_path / str(number), files, **given)
        assert_that(done.outputs["coverage-percent"]).is_empty()
        assert_that(done.result).is_equal_to("failure")
        assert_that(done.page).contains("could not be read")


SCOPE = base.FIXTURES / "coverage/kcov-scope"
SH_WHY = "It is written for `sh`, and none of its lines ran in Bash"


def _lay(name: str) -> Stand:
    """Return the step of a real run: kcov's report and its list."""

    def lay(workspace: Path) -> None:
        """Leave both beside the results of BATS."""
        stand = scenes.ran(scenes.LANGUAGES["shell"], "passed")
        if stand.does:
            stand.does(workspace)
        folder = workspace / "coverage-report"
        folder.mkdir()
        shutil.copy(SCOPE / f"{name}.xml", folder / "cov.xml")
        if (SCOPE / f"{name}.json").is_file():
            shutil.copy(SCOPE / f"{name}.json", folder / "not-measured.json")

    return Stand(outputs={"exit-code": "0"}, does=lay)


def _named(report: str) -> dict[str, str]:
    """Return the files in the fold, each with its reason."""
    return dict(re.findall(r"^\| `(lib/[^`]+)` \| (.*) \|$", report, re.MULTILINE))


def test_files_that_are_not_measured_stand_beside_the_percentage(
    tmp_path: Path,
) -> None:
    """They are named with their reason, and do not fail a threshold that is met."""
    given = {"coverage": True, "coverage_threshold": 69.0}
    scene = Scene(tmp_path, "reusable-test-shell.yml", **given)
    done = scene.job("test", {STEP: _lay("whole")})
    for name in ("shard-setup", "test-sharded", "aggregate"):
        scene.job(name)
    scene.publish()
    assert_that(done.result if done else "").is_equal_to("success")
    for report in (scene.comment or "", done.page if done else ""):
        assert_that(report).contains("**69.23%**", "| 9 / 13 | 6, **3 not measured** |")
        named = _named(report)
        assert_that(list(named)).is_equal_to(
            ["lib/colours.bash", "lib/posix.sh", "lib/prompt.zsh"]
        )
        assert_that(named["lib/colours.bash"]).contains("No test ran it")
        assert_that(named["lib/posix.sh"]).contains(SH_WHY)
        assert_that(named["lib/prompt.zsh"]).contains("not written for Bash")


def test_shards_name_only_what_none_of_them_measured(tmp_path: Path) -> None:
    """A script that one shard ran is measured, and the figures are those of one job."""
    given = {"coverage": True, "coverage_shards": 2.0, "coverage_threshold": 69.0}
    scene = Scene(tmp_path, "reusable-test-shell.yml", **given)
    scene.job("test")
    setup = "Generate coverage shard matrix"
    scene.job(
        "shard-setup", {setup: Stand(outputs={"matrix": '{"shard": ["0", "1"]}'})}
    )
    for number in ("0", "1"):
        shard = scene.job("test-sharded", {STEP: _lay(f"shard-{number}")}, shard=number)
        page = shard.page if shard else ""
        assert_that("lib/sourced.sh" in _named(page)).is_equal_to(number == "1")
    done = scene.job("aggregate")
    scene.publish()
    assert_that(done.outputs["coverage-percent"] if done else "").is_equal_to("69.23")
    assert_that(done.result if done else "").is_equal_to("success")
    comment = scene.comment or ""
    assert_that(comment).contains("| 9 / 13 | 6, **3 not measured** |")
    assert_that(_named(comment)).is_length(3)
    assert_that(comment).does_not_contain("lib/sourced.sh")


def test_a_run_that_measured_every_file_says_nothing_more(tmp_path: Path) -> None:
    """A project with only Bash scripts sees no change."""
    files = {"cov.xml": _root(5, 5), "not-measured.json": '{"not_measured": []}'}
    page = _judge(tmp_path, files).page
    assert_that(page).contains("| 5 / 5 |").does_not_contain("not measured")


@pytest.mark.parametrize("text", ["{", "[]", '{"not_measured": [{"file": "a"}]}'])
def test_a_list_nobody_can_read_leaves_no_percentage(tmp_path: Path, text: str) -> None:
    """The figure alone would look like one about every file."""
    done = _judge(tmp_path, {"cov.xml": FULL, "not-measured.json": text})
    assert_that(done.outputs["coverage-percent"]).is_empty()
    assert_that(done.result).is_equal_to("failure")


@pytest.mark.parametrize(
    "text", [None, "old", "folder"], ids=["lost", "stale", "no file"]
)
def test_a_list_that_did_not_arrive_leaves_no_percentage(
    tmp_path: Path, text: str | None
) -> None:
    """The workflow names it, so its absence is not silence about every file."""

    def lay(workspace: Path) -> None:
        """Leave kcov's report, and the list in a way nobody can use."""
        stand = scenes.ran(scenes.LANGUAGES["shell"], "passed")
        if stand.does:
            stand.does(workspace)
        folder = workspace / "coverage-report"
        folder.mkdir()
        (folder / "cov.xml").write_text(FULL, encoding="utf-8")
        listed = folder / "not-measured.json"
        if text == "folder":
            listed.mkdir()
        elif text:
            listed.write_text(NOTHING_MISSED, encoding="utf-8")
            os.utime(listed, (1, 1))

    scene = Scene(tmp_path, "reusable-test-shell.yml", coverage=True)
    done = scene.job("test", {STEP: Stand(outputs={"exit-code": "0"}, does=lay)})
    assert_that(done.outputs["coverage-percent"] if done else "x").is_empty()
    page = done.page if done else ""
    assert_that(page).contains("The list of files that were not measured")
    assert_that(page).does_not_contain("100.00%")


def test_a_coverage_step_that_never_ran_is_missing_as_before(tmp_path: Path) -> None:
    """Neither file is there, and the reason is the report, not the list."""
    given = {"coverage": True, "coverage_threshold": 84.0}
    scene = Scene(tmp_path, "reusable-test-shell.yml", **given)
    done = scene.job("test", {"Install BATS and helpers": Stand("failure")})
    page = done.page if done else ""
    assert_that(page).does_not_contain("list of files")
    assert_that(done.outputs["coverage-percent"] if done else "x").is_empty()


@pytest.mark.parametrize("least", ["60", "80"])
def test_no_percentage_stands_without_the_files_it_is_not_about(
    tmp_path: Path, least: str
) -> None:
    """The web page and the line of the history say it too (R4.6)."""
    given = {"coverage": True, "coverage_threshold": float(least)}
    scene = Scene(tmp_path, "reusable-test-shell.yml", **given)
    scene.job("test", {STEP: _lay("whole")})
    for name in ("shard-setup", "test-sharded", "aggregate"):
        scene.job(name)
    scene.publish()
    path = next(iter(scene.store["shell-results-tests"].glob("*.json")))
    record = codec.loads(path.read_text("utf-8"))
    entries = view.line_up([record])
    html = web.html("Shell", entries)
    assert_that(html).contains(
        "<td>69.23% · 3 files not measured</td>",
        "<h2>Files not measured</h2>",
        "1: No test ran it, and kcov cannot see it",
        "runs bash &lt;file&gt;",
    )
    assert_that(html).does_not_contain("colours.bash")
    line = render.history_line(entries)
    for text in (html, line, scene.comment or ""):
        for found in re.finditer(r"69\.23%(.{0,24})", text):
            assert_that(found[1]).matches(r"not measured|\*\* \|")
    if least == "80":
        assert_that(line).contains("69.23% (3 files not measured) is below")
