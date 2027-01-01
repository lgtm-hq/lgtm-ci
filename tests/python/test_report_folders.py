# SPDX-License-Identifier: MIT
"""No record and no report holds a folder of the runner (#2123).

``report_rules.faults`` and ``report_run.Workflow.write`` check this law on every
report and record of the tests. Here the runner's folders really stand in the files:
the workspace is reached through a link, and each tool wrote one of its two forms.
"""

from __future__ import annotations

import json
import ntpath
import shutil
from pathlib import Path
from typing import Any

import pytest
import report_rules
import report_run as run
from assertpy import assert_that
from report import folders, given

HOME = "/home/runner"


def _linked(tmp_path: Path) -> tuple[Path, Path]:
    """Return a workspace as it is given, behind a link, and as it resolves."""
    real = tmp_path / "disk" / "work"
    real.mkdir(parents=True)
    (tmp_path / "jobs").symlink_to(tmp_path / "disk")
    return tmp_path / "jobs" / "work", real.resolve()


def _moved(case: Path, target: Path, root: Path) -> Path:
    """Copy a real run as if the tool had run in another folder."""
    shutil.copytree(case, target)
    for path in target.rglob("*"):
        if path.is_file() and path.name not in ("run.json", "expected.json"):
            path.write_bytes(path.read_bytes().replace(b"/work", str(root).encode()))
    return target


@pytest.mark.parametrize("form", [0, 1], ids=["given", "resolved"])
@pytest.mark.parametrize("tool", run.ROUTES)
def test_a_workspace_behind_a_link(tmp_path: Path, tool: str, form: int) -> None:
    """Files are named from the workspace, whichever form the tool wrote."""
    both = _linked(tmp_path)
    case = _moved(
        run.samples.RUNNERS / tool / "failed", tmp_path / tool / "failed", both[form]
    )
    workflow = run.Workflow(both[0], RUNNER_TEMP=str(tmp_path), HOME=HOME)
    plain = run.Workflow(tmp_path / "disk")
    more = {"TESTS_ROOT": "", "GITHUB_STEP_SUMMARY": str(both[1] / "s.md")}
    record = workflow.write_case(case, **more)
    wanted = plain.write_case(run.samples.RUNNERS / tool / "failed")
    assert_that(record.tests).is_equal_to(wanted.tests)
    assert_that(record.coverage).is_equal_to(wanted.coverage)
    texts = [workflow.report(TOOL=tool, JOB_RESULT="failure")]
    texts += [(both[1] / name).read_text("utf-8") for name in ("s.md",)]
    texts += [next(both[1].rglob("results.v2.json")).read_text("utf-8")]
    for text in texts:
        for folder in (*map(str, both), str(tmp_path), "/work/"):
            assert_that(text).does_not_contain(folder)
        assert_that(report_rules.folders(text)).is_empty()


@pytest.fixture(name="own")
def _own(tmp_path: Path) -> folders.Folders:
    """Return the folders of a runner."""
    linked, _ = _linked(tmp_path)
    env = {
        "GITHUB_WORKSPACE": str(linked),
        "HOME": HOME,
        "RUNNER_TEMP": f"{HOME}/_temp",
    }
    return folders.Folders(given.Given(env))


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("{given}/src/a.py", "src/a.py"),
        ("{real}/src/a.py", "src/a.py"),
        ("file://{given}/src/a.mjs", "src/a.mjs"),
        ("src/a.py", "src/a.py"),
        ("src/../lib/a.py", "lib/a.py"),
        ("../../etc/passwd", "passwd"),
        ("{given}/../other/a.py", "a.py"),
        ("{given}-old/a.py", "a.py"),
        ("/usr/lib/python3/ast.py", "ast.py"),
        ("/home/runner/.cache/a.js", "a.js"),
        (r"D:\a\repo\src\a.cs", "a.cs"),
    ],
)
def test_the_path_of_a_file(
    own: folders.Folders, tmp_path: Path, written: str, shown: str
) -> None:
    """In the workspace it is relative, outside only the last part is left."""
    both = {"given": tmp_path / "jobs" / "work", "real": tmp_path / "disk" / "work"}
    assert_that(own.path(written.format(**both))).is_equal_to(shown)


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("no such file: '{given}/data/x'", "no such file: 'data/x'"),
        ("cwd is {real}", "cwd is ."),
        ("at file://{given}/a.mjs:3:1", "at a.mjs:3:1"),
        ("in /home/runner/_temp/x and /tmp/y", "in …/x and …/y"),
        ("/home/runner/.npmrc", "~/.npmrc"),
        ("GET /home/runner{s} returns 200", "GET /home/runner{s} returns 200"),
        ("https://example.com/home/runner/x", "https://example.com/home/runner/x"),
        ("/api/users returns ../x", "/api/users returns ../x"),
        ("{given}", "."),
        ("{real}/", "."),
        ("", ""),
    ],
)
def test_a_text_keeps_everything_else(
    own: folders.Folders, tmp_path: Path, written: str, shown: str
) -> None:
    """Only folders the runner has are taken away, where a path begins."""
    both = {"given": tmp_path / "jobs" / "work", "real": tmp_path / "disk" / "work"}
    words: dict[str, object] = {
        **both,
        "s": "s",
    }  # a longer name that begins like the runner's home
    assert_that(own.text(written.format(**words))).is_equal_to(shown.format(**words))


def test_a_changed_text_says_so(tmp_path: Path) -> None:
    """The record names it, the report says it, and equal failures stay one."""
    names = run.matrix(["a", "b"])
    workflow = run.Workflow(tmp_path, HOME=HOME, **names)
    for job, home in (("a", HOME), ("b", "/home/b")):
        lost = f"no file {home}/.cache/x"
        case = (
            f'<testcase name="t" classname="c"><failure message="{lost}"/></testcase>'
        )
        (tmp_path / f"{job}.xml").write_text(f"<testsuite>{case}</testsuite>")
        more = {"TESTS_FORMAT": "junit", "TESTS_FILES": f"{job}.xml", "HOME": home}
        record = workflow.write(job, MATRIX_VALUE=job, EXIT_CODE="1", **more)
        failed = record.tests.failed.tests[0]
        assert_that(failed.message).is_equal_to("no file ~/.cache/x")
        assert_that(failed.hidden).is_equal_to(("message",))
        assert_that(failed.cut).is_empty()
    report = workflow.report(JOB_RESULT="failure")
    assert_that(report).contains("Without the runner's folders here: message")
    assert_that(report).contains("the same test everywhere")
    assert_that(report.count("no file ~/.cache/x")).is_equal_to(1)


@pytest.mark.parametrize("name", ["HOME", "TMPDIR"])
@pytest.mark.parametrize("value", ["app", "../private"])
def test_a_folder_that_is_given_by_a_relative_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """The path it leads to is in no record, page or comment; its name is a word."""
    work, private = tmp_path / "work", tmp_path / "private"
    work.mkdir()
    private.mkdir()
    (work / "app").symlink_to(private)
    monkeypatch.chdir(work)
    message = f"no file {private}/cache/data in app and ../private"
    case = f'<testcase name="t" classname="c"><failure message="{message}"/></testcase>'
    (work / "junit.xml").write_text(f"<testsuite>{case}</testsuite>")
    more = {"TESTS_FORMAT": "junit", "TESTS_FILES": "junit.xml", "EXIT_CODE": "1"}
    page = {"GITHUB_STEP_SUMMARY": str(work / "page.md"), name: value}
    workflow = run.Workflow(work, **page)
    workflow.write(**more)
    texts = [workflow.report(JOB_RESULT="failure"), (work / "page.md").read_text()]
    record = json.loads((work / "records/job/results.v2.json").read_text("utf-8"))
    texts.append(json.dumps(record, ensure_ascii=False))
    sign = {"HOME": "~", "TMPDIR": "…"}[name]
    for text in texts:
        assert_that(text).does_not_contain(str(private))
        assert_that(text).contains(f"no file {sign}/cache/data in app and ../private")


def test_an_empty_text_is_neither_shown_nor_marked(tmp_path: Path) -> None:
    """A record has no empty text, and nothing was taken out of this one."""
    case = '<testcase name="t" classname="c"><failure message=""/></testcase>'
    (tmp_path / "junit.xml").write_text(f"<testsuite>{case}</testsuite>")
    more = {"TESTS_FORMAT": "junit", "TESTS_FILES": "junit.xml", "EXIT_CODE": "1"}
    test = run.Workflow(tmp_path, HOME=HOME).write(**more).tests.failed.tests[0]
    assert_that(test.message).is_none()
    assert_that(test.hidden).is_empty()


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("cov.json", r"app\cov.json"),
        (r"D:\out\cov.json", r"D:\out\cov.json"),
        ("D:/out/cov.json", "D:/out/cov.json"),
        ("a.json || D:/b.json", r"app\a.json || D:/b.json"),
    ],
)
def test_an_absolute_path_on_windows_stays_as_it_is(
    monkeypatch: pytest.MonkeyPatch, name: str, found: str
) -> None:
    """Only a relative one starts in the folder of ``FILES_FROM``."""
    env = {"FILES_FROM": "app", "COVERAGE_FILES": name}
    with monkeypatch.context() as windows:
        windows.setattr(given, "join", ntpath.join)
        options = given.Given(env).options("COVERAGE_FILES")
    assert_that(options).is_equal_to([found.split(" || ")])


def test_an_unchanged_text_says_nothing(tmp_path: Path) -> None:
    """A place that became relative is no changed text."""
    case = run.samples.RUNNERS / "pytest" / "failed"
    record = run.Workflow(tmp_path).write_case(case)
    assert_that(record.tests.failed.tests[0].hidden).is_empty()


def test_a_path_the_workflow_names_outside_the_workspace(tmp_path: Path) -> None:
    """Neither the reason nor the list of files shows where it lies."""
    workflow = run.Workflow(tmp_path)
    for name in ("../../etc/passwd", "/etc/passwd", "../*/none.xml"):
        more: dict[str, Any] = {"TESTS_FORMAT": "junit", "TESTS_FILES": name}
        tests = workflow.write(**more).tests
        assert_that(tests.reason).does_not_contain("..")
        assert_that(tests.reason).does_not_contain("etc")
