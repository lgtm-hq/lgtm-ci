# SPDX-License-Identifier: MIT
"""Tests for the catalog's ``outside-test`` line and its check (#2206).

Covers ``scripts/ci/catalog/outside_test.py`` with a made-up repository and test
project, and ``scripts/ci/canary/outside_tests.py``, which reads the real one, with
made-up answers of GitHub.
"""

# pytest injects fixtures by parameter name; the shadowing is the mechanism.
# pylint: disable=redefined-outer-name
from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from governance_helpers import PROJECT_ROOT  # pylint: disable=import-error

ORG = "lgtm-hq/lgtm-ci/.github"
PIN = "0123456789abcdef0123456789abcdef01234567"
TOOLING = "./.lgtm-ci-tooling/.github/actions"
#: A workflow that calls one action, which calls another one.
FILES = {
    "reusable-outer": f"jobs:\n  a:\n    steps:\n      - uses: {TOOLING}/inner\n",
    "inner": f"runs:\n  steps:\n    - uses: {TOOLING}/deep\n",
    "deep": "runs:\n  steps: []\n",
    "alone": "runs:\n  steps: []\n",
}


@pytest.fixture(scope="session")
def outside(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load ``outside_test.py`` once per session."""
    return load_script("scripts/ci/catalog/outside_test.py")


@pytest.fixture(scope="session")
def check(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load ``outside_tests.py`` once per session."""
    return load_script("scripts/ci/canary/outside_tests.py")


def entry(name: str, value: Any = None, tier: str = "preview") -> dict[str, Any]:
    """Return a catalog entry; without a value it has no line."""
    kind = "reusable-workflow" if name.startswith("reusable-") else "composite-action"
    line = {} if value is None else {"outside-test": value}
    return {"id": name, "kind": kind, "tier": tier, **line}


def workflow(*uses: str) -> str:
    """Return a workflow of the test project that calls these in jobs or steps."""
    jobs: dict[str, Any] = {}
    for number, one in enumerate(uses):
        call = {"uses": f"{ORG}/{one}@{PIN}"}
        jobs[f"j{number}"] = call if "workflows/" in one else {"steps": [call]}
    text: str = yaml.safe_dump({"jobs": jobs})
    return text


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Write the made-up workflow and actions."""
    for name, text in FILES.items():
        folder = tmp_path / ".github"
        path = folder / "workflows" / f"{name}.yml"
        if not name.startswith("reusable-"):
            path = folder / "actions" / name / "action.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "python.yaml",
        "../python.yml",
        "soon",
        {"publishes": ""},
        {"publishes": "two\nlines"},
        {"costs-money": "Ours."},
        {"publishes": "Ours.", "public-log": "Ours."},
        ["python.yml"],
    ],
)
def test_a_missing_or_wrong_line_is_an_error(outside: ModuleType, value: Any) -> None:
    """The message shows how to write it, and every word there is."""
    report = outside.Report()
    outside.check_field(report, [entry("alone", value)])
    (message,) = report.errors
    assert_that(message).starts_with("alone: `outside-test` is missing or malformed")
    assert_that(message).contains(
        "not-yet", *outside.WORDS, "governance.md#outside-tests"
    )


def test_a_stable_entry_names_a_workflow(outside: ModuleType) -> None:
    """Its tier says that it ran outside."""
    report = outside.Report()
    cannot = {"publishes": "Ours."}
    for value in ("python.yml", "not-yet", cannot):
        outside.check_field(report, [entry("alone", value, tier="stable")])
    assert_that(report.errors).is_length(2)
    outside.check_field(report, [entry("alone", cannot), entry("deep", "not-yet")])
    assert_that(report.errors).is_length(2)


@pytest.mark.parametrize(
    ("name", "file", "problem"),
    [
        ("reusable-outer", "uses.yml", None),
        # Through the workflow, and through an action inside it.
        ("inner", "uses.yml", None),
        ("deep", "uses.yml", None),
        ("alone", "uses.yml", "uses.yml does not use it"),
        ("alone", "gone.yml", "the test project has no gone.yml"),
        ("alone", "alone-negative.yml", "alone-negative.yml is meant to fail"),
        (
            "alone",
            "release-tamper-hook.yml",
            "release-tamper-hook.yml is meant to fail",
        ),
        ("alone", "scan-failure.yml", "scan-failure.yml is meant to fail"),
        ("alone", "scan-failure-probe.yml", "scan-failure-probe.yml is meant to fail"),
    ],
)
def test_a_named_workflow_has_to_use_the_entry(
    outside: ModuleType, tree: Path, name: str, file: str, problem: str | None
) -> None:
    """So the field cannot promise what is not true."""
    project = {
        "uses.yml": workflow("workflows/reusable-outer.yml"),
        "alone-negative.yml": workflow("actions/alone"),
        "release-tamper-hook.yml": workflow("actions/alone"),
        "scan-failure.yml": workflow("actions/alone"),
        "scan-failure-probe.yml": workflow("actions/alone"),
    }
    entries = [entry(one, "not-yet") for one in FILES if one != name]
    report = outside.Report()
    outside.against(report, [entry(name, file), *entries], tree, project)
    expected = [] if problem is None else [f"{name}: `outside-test`: {problem}"]
    assert_that(report.errors).is_equal_to(expected)


@pytest.mark.parametrize(
    "jobs",
    [
        "text",
        "{one: text}",
        "{one: [text]}",
        "{one: {steps: text}}",
        "{one: {steps: 3}}",
        "{one: {steps: [text, 3, null]}}",
    ],
)
def test_a_malformed_job_calls_nothing(outside: ModuleType, jobs: str) -> None:
    """So its name in the catalog is an error with a reason, and not a crash."""
    assert_that(outside.called(f"jobs: {jobs}")).is_empty()


def test_an_entry_that_is_used_and_not_named_is_a_notice(
    outside: ModuleType, tree: Path
) -> None:
    """Only a call of the test project itself; what is meant to fail does not count."""
    project = {
        "uses.yml": workflow("workflows/reusable-outer.yml"),
        "negative.yml": workflow("actions/alone"),
    }
    report = outside.Report()
    outside.against(report, [entry(one, "not-yet") for one in FILES], tree, project)
    assert_that(report.errors).is_empty()
    assert_that(report.notices).is_equal_to(
        ["reusable-outer: uses.yml uses it; name it"]
    )


def test_the_page_shows_what_is_tried_and_what_is_not(outside: ModuleType) -> None:
    """With a link, a reason, and a list of what is open."""
    entries = [
        entry("reusable-outer", "uses.yml"),
        entry("alone", "not-yet"),
        entry("deep", {"public-log": "Ours."}),
    ]
    bullets, section = outside.page_parts(entries, "example/project")
    assert_that(bullets["reusable-outer"][0]).contains(
        "[`uses.yml`](https://github.com/example/project/blob/main/.github/workflows/"
    )
    assert_that(bullets["alone"]).is_equal_to(["- **Outside test:** not yet"])
    assert_that(bullets["deep"][0]).contains("left out, because each run").ends_with(
        "delete. Ours."
    )
    assert_that(section).contains(
        "| Reusable workflows | 1 | 0 | 0 |",
        "| Composite actions | 0 | 1 | 1 |",
        "- Reusable workflows, not yet: none",
        "- Composite actions, not yet: [`alone`](#alone)",
    )


def test_every_word_of_the_catalog_is_explained(outside: ModuleType) -> None:
    """In the comment of the catalog and in the documents."""
    for name in ("catalog/catalog.yml", "docs/governance.md"):
        text = (PROJECT_ROOT / name).read_text(encoding="utf-8")
        assert_that(text).contains(*outside.WORDS)


def _answer(*files: tuple[str, str | None, bool]) -> bytes:
    """Return what GitHub says about the workflows of a repository."""
    entries = [
        {"name": name, "object": {"text": text, "isTruncated": cut}}
        for name, text, cut in files
    ]
    found = {"data": {"repository": {"object": {"entries": entries}}}}
    return json.dumps(found).encode()


@pytest.fixture
def github(check: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Let GitHub give these answers, one for each request; an error is raised."""
    answers: list[Any] = []

    def run(argv: list[str], **_kwargs: Any) -> Any:
        """Give the next answer."""
        assert_that(argv[:3]).is_equal_to(["gh", "api", "graphql"])
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(argv, 0, stdout=answer)

    monkeypatch.setattr(check, "launcher", lambda: "gh")
    monkeypatch.setattr(check.subprocess, "run", run)
    monkeypatch.setattr(check.time, "sleep", lambda _seconds: None)
    return answers


FAILED = subprocess.CalledProcessError(1, ["gh"], stderr=b"HTTP 502")


def test_the_workflows_of_the_project_are_read(
    check: ModuleType, github: list[Any]
) -> None:
    """After a second try, and without other files."""
    github += [
        FAILED,
        _answer(("a.yml", "jobs: {}", False), ("README.md", None, False)),
    ]
    assert_that(check.workflows("example/project")).is_equal_to({"a.yml": "jobs: {}"})


@pytest.mark.parametrize(
    ("answers", "says"),
    [
        ([FAILED] * 3, "exit 1: HTTP 502"),
        ([b"<html>"] * 3, "Expecting value"),
        ([_answer()], "it has no workflow"),
        ([b'{"data": {"repository": null}}'], "it has no workflow"),
        ([_answer(("a.yml", "jobs", True))], "a.yml did not arrive whole"),
        ([_answer(("a.yml", None, False))], "a.yml did not arrive whole"),
        ([_answer(("a.yml", "a: b: c", False))], "a.yml is no YAML"),
    ],
)
def test_what_cannot_be_read_fails_the_check(
    check: ModuleType,
    github: list[Any],
    capsys: pytest.CaptureFixture[str],
    answers: list[Any],
    says: str,
) -> None:
    """Nothing was compared, so nothing may pass."""
    github += answers
    assert_that(check.main()).is_equal_to(1)
    said = capsys.readouterr().out
    assert_that(said).contains("::error", "cannot compare with", says, "again")
    assert_that(said).does_not_contain("Correct `outside-test`")


def test_the_canary_runs_the_check_before_it_starts() -> None:
    """In its first job, which has every file that the check reads."""
    path = PROJECT_ROOT / ".github/workflows/external-consumer-canary.yml"
    jobs = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]
    steps = jobs["decide"]["steps"]
    runs = [step.get("run") for step in steps]
    assert_that(runs).contains("python3 -I scripts/ci/canary/outside_tests.py")
    (checkout,) = [step for step in steps if "checkout@" in step.get("uses", "")]
    folders = checkout["with"]["sparse-checkout"].split()
    assert_that(folders).contains("catalog", "scripts/ci")
    assert_that(folders).contains(".github/actions", ".github/workflows")
    assert_that(jobs["canary"]["needs"]).is_equal_to("decide")
