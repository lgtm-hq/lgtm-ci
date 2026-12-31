# SPDX-License-Identifier: MIT
"""No artifact of a test workflow is taken by a download of another one (#2123).

Several workflows run in one workflow run and share its artifacts. Callers choose the
prefixes, and two calls may have the same. So every name that any workflow uploads is
compared with every pattern that any workflow downloads, all with one prefix.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import publisher_run as base
import pytest
from assertpy import assert_that
from workflow_run import matches

PREFIX = "same"
#: Downloads that are meant for another workflow, by its name.
MEANT = {
    "reusable-test-node-publish.yml": ("reusable-test-node",),
    "reusable-coverage.yml": ("reusable-",),  # every artifact called *-coverage
    # The release takes every artifact with its prefix but the records, as documented.
    "reusable-publish-rust-release.yml": ("reusable-",),
}
#: The caller itself names what these download.
CALLERS = (base.PUBLISHER, "reusable-required-check.yml")
UPLOADER = "actions/upload-test-record"
START, WRITE = "results_report.py start", "results_report.py write"


@dataclass(frozen=True)
class Artifact:
    """A name or a pattern, and the workflow it stands in."""

    workflow: str
    text: str
    #: The name of a test record.
    record: bool = False

    @property
    def family(self) -> str:
        """Return the workflow without the ending of its read-only variant."""
        return self.workflow.removesuffix(".yml").removesuffix("-run")


def _context(name: str, prefix: str | None = PREFIX) -> dict[str, Any]:
    """Return what the names of one workflow are made of."""
    matrix = '{"suite": ["smoke"], "browser": ["chromium"], "shard": ["1"]}'
    versions = {"python-version": "3.13", "node-version": "22"}
    versions["rust-toolchain"] = "stable"
    own = {} if prefix is None else {"inputs.artifact-prefix": prefix}
    context: dict[str, Any] = base.facade_context(name, {}) | {
        "needs.setup.outputs.matrix": matrix,
        "needs.prepare.outputs.matrix": json.dumps({"include": [versions]}),
        "needs.verify-tag.outputs.artifact_prefix": PREFIX,
        "matrix.suite": "smoke",
        "matrix.browser": "chromium",
        "matrix.shard": "1",
        "matrix.target": "x86_64-unknown-linux-gnu",
        "matrix.slug": "linux-amd64",
        "matrix.python-version": "3.13",
        "matrix.node-version": "22",
        "matrix.rust-toolchain": "stable",
        "strategy.job-index": 0.0,
        **own,
    }
    return context


def _every(action: str, key: str, prefix: str | None = PREFIX) -> Iterator[Artifact]:
    """Give each name or pattern of an artifact action in the reusable workflows."""
    for path in sorted(Path(base.WORKFLOWS).glob("reusable-*.yml")):
        document: Mapping[str, Any] = base.load(path.name)
        context = _context(path.name, prefix)
        for job in document["jobs"].values():
            for step in job.get("steps", []):
                options = dict(step.get("with") or {})
                if UPLOADER in str(step.get("uses")) and action.startswith("upload"):
                    text = base.string(
                        base.render(_result(job, options["name"]), context)
                    )
                    yield Artifact(path.name, text, record=True)
                waits = "wait-for-artifacts.sh" in str(step.get("run"))
                if waits and key == "pattern":  # the script downloads what it finds
                    options[key] = _collected(step["env"])
                if (waits or action in str(step.get("uses"))) and options.get(key):
                    text = base.string(base.render(options[key], context))
                    yield Artifact(path.name, text)


def _collected(given: Mapping[str, str]) -> str:
    """Return what the script takes: each * is a value of the matrix, if it has one."""
    text = given.get("RESULTS_PATTERN") or given.get("NAMES", "")
    keys = given.get("MATRIX_KEY", "")
    for one in keys.split(",") if keys and "inputs." not in keys else ():
        text = text.replace("*", f"${{{{ matrix.{one.strip()} }}}}", 1)
    return text


def _result(job: Mapping[str, Any], name: str) -> str:
    """Return the name a step gives its record, where another step uploads it."""
    step = re.fullmatch(r"\$\{\{ steps\.([a-z-]+)\.outputs\.result-name \}\}", name)
    if step is None:
        raise AssertionError(f"{name} is not the name that the record holds")
    found = next(one for one in job["steps"] if one.get("id") == step[1])
    return str(found["env"]["RESULT_NAME"])


def _meant(name: Artifact, pattern: Artifact) -> bool:
    """Tell whether a workflow may take this artifact."""
    if name.record:
        # The very same name twice is said by the list of the run.
        family = {one for one in EVERY_NAME if one.family == pattern.family}
        return name.text in {one.text for one in family}
    wanted = MEANT.get(pattern.workflow, ())
    return name.family == pattern.family or name.workflow.startswith(wanted or ("-",))


EVERY_NAME = set(_every("upload-artifact@", "name"))
PATTERNS = sorted(
    {
        one
        for one in _every("download-artifact@", "pattern")
        if one.workflow not in CALLERS and one.text.strip("*")
    },
    key=str,
)


@pytest.mark.parametrize("pattern", PATTERNS, ids=lambda one: one.workflow)
def test_a_pattern_takes_only_what_is_meant_for_it(pattern: Artifact) -> None:
    """With the same prefix everywhere, and also of a second call."""
    names = set(_every("upload-artifact@", "name"))
    wrong = [
        f"{pattern.workflow} takes {name.text} of {name.workflow}"
        for name in names
        if matches(pattern.text, name.text) and not _meant(name, pattern)
    ]
    assert_that(sorted(wrong)).is_empty()


#: The inputs that give the results of each workflow their name; see the page
#: ``results-v2-accepted.md``. Two calls with other values never meet.
NAMED_BY = {
    "coverage": "coverage-artifact-name",
    "test-e2e": "report-artifact-name",
    "test-e2e-playwright": "results-artifact-name",
}


def test_every_result_is_named_by_its_caller_and_its_job() -> None:
    """No id and no attempt: the same call gives the same names in every attempt."""
    found: dict[str, set[str]] = {}
    for path in sorted(Path(base.WORKFLOWS).glob("reusable-*.yml")):
        for job in base.load(path.name)["jobs"].values():
            for step in job.get("steps", []):
                if UPLOADER not in str(step.get("uses")):
                    continue
                given, name = step["with"], path.stem.removeprefix("reusable-")
                template = _result(job, given["name"])
                wanted = NAMED_BY.get(name, "artifact-prefix")
                assert_that(template).does_not_contain("github.")
                assert_that(template).does_not_contain("check_run_id")
                names = {
                    base.string(base.render(template, _context(path.name, None) | own))
                    for own in ({f"inputs.{wanted}": value} for value in ("one", "two"))
                }
                assert_that(names).described_as(path.name).is_length(2)
                found.setdefault(path.name, set()).update(names)
    assert_that(len(found)).is_greater_than_or_equal_to(12)


def test_every_name_is_looked_at_before_the_tests_run() -> None:
    """The step before the tests has the name that the writing step gives the result."""
    looked = 0
    for path in sorted(Path(base.WORKFLOWS).glob("reusable-*.yml")):
        for job in base.load(path.name)["jobs"].values():
            steps = job.get("steps", [])
            first = [one for one in steps if START in str(one.get("run"))]
            write = [one for one in steps if WRITE in str(one.get("run"))]
            assert_that(first).is_length(len(write))
            for one, other in zip(first, write, strict=True):
                name = other["env"]["RESULT_NAME"]
                assert_that(one["env"]).is_equal_to({"RESULT_NAME": name})
                assert_that(steps.index(one)).is_less_than(steps.index(other))
                looked += 1
    assert_that(looked).is_greater_than(12)


def test_every_job_that_judges_results_has_the_list_of_the_run() -> None:
    """One that forgot it would take one of two results without a word."""
    judged = 0
    for path in sorted(Path(base.WORKFLOWS).glob("reusable-*.yml")):
        for job in base.load(path.name)["jobs"].values():
            steps = [one for one in job.get("steps", []) if "run" in one]
            given = [one["env"] for one in steps if "RESULTS_DIR" in one.get("env", {})]
            if not given:
                continue
            script = "wait-for-artifacts.sh"
            wrote = [
                one["env"]["RESULTS_LIST"]
                for one in steps
                if script in one["run"] and "RESULTS_LIST" in one["env"]
            ]
            assert_that(wrote).described_as(path.name).is_length(1)
            assert_that([one.get("RESULTS_LIST") for one in given]).is_equal_to(wrote)
            assert_that(job["permissions"]).contains_entry({"actions": "read"})
            judged += 1
    assert_that(judged).is_greater_than_or_equal_to(10)


#: Every name a caller with the default prefix finds, by workflow.
DEFAULTS = {
    "reusable-test-python.yml": ("python-coverage", "python-results-3.13"),
    "reusable-test-node.yml": (
        *("node-build-22", "node-coverage-22", "node-results-22"),
    ),
    "reusable-test-node-custom.yml": (*("node_custom-results-22",),),
    "reusable-rust-test.yml": ("rust-results-stable",),
    "reusable-test-shell.yml": (
        "shell-bats-durations",
        "shell-coverage",
        "shell-coverage-shell-test-results-shard-1",
        "shell-results-tests",
        "shell-shard-record-1",
        "shell-test-results",
        "shell-test-results-shell-test-results-shard-1",
    ),
    "reusable-test-e2e-matrix.yml": (
        "playwright-merged-report",
        "playwright-report-smoke-chromium-1",
        "playwright-results-smoke-chromium-1",
    ),
}
#: Inputs of their own name the pages of coverage.
PAGES = ("coverage-html", "rust-coverage-html")


@pytest.mark.parametrize("workflow", DEFAULTS)
def test_the_names_a_caller_finds_with_the_default_prefix(workflow: str) -> None:
    """Callers download them by name, so a change here is one for them."""
    found = {
        name.text
        for name in _every("upload-artifact@", "name", None)
        if name.workflow == workflow and name.text not in PAGES
    }
    assert_that(tuple(sorted(found))).is_equal_to(DEFAULTS[workflow])


@pytest.mark.parametrize("workflow", DEFAULTS)
def test_two_prefixes_never_meet(workflow: str) -> None:
    """Each call takes its own artifacts and none of a call with another prefix."""
    for action, key in (
        ("upload-artifact@", "name"),
        ("download-artifact@", "pattern"),
    ):
        for one in _every(action, key, "sib_a"):
            if one.workflow == workflow and one.text not in PAGES:
                assert_that(one.text).starts_with("sib_a-")
    patterns = list(_every("download-artifact@", "pattern", "sib_a"))
    for name in _every("upload-artifact@", "name", "sib_b"):
        if name.workflow == workflow and name.text not in PAGES:
            taken = [
                one
                for one in patterns
                if one.workflow in DEFAULTS and matches(one.text, name.text)
            ]
            assert_that(taken).described_as(name.text).is_empty()


def _wanted(name: str) -> set[tuple[str, str]]:
    """Return every permission the jobs of a workflow ask for, also in nested calls."""
    found: set[tuple[str, str]] = set()
    for job in base.load(name)["jobs"].values():
        found |= set((job.get("permissions") or {}).items())
        if str(job.get("uses", "")).startswith("./.github/workflows/"):
            found |= _wanted(job["uses"].rpartition("/")[2])
    return found


def test_our_own_callers_grant_what_the_called_workflow_asks_for() -> None:
    """GitHub does not start a workflow whose nested job asks for more than it gets."""
    calls = 0
    for path in sorted(Path(base.WORKFLOWS).glob("*.yml")):
        document = base.load(path.name)
        for name, job in document["jobs"].items():
            if not str(job.get("uses", "")).startswith("./.github/workflows/"):
                continue
            given = job.get("permissions", document.get("permissions"))
            if given is None:  # what its own caller gives goes on to the called one
                continue
            rank = {"none": 0, "read": 1, "write": 2}
            missing = [
                f"{scope}: {level}"
                for scope, level in _wanted(job["uses"].rpartition("/")[2])
                if rank[level] > rank[given.get(scope, "none")]
            ]
            assert_that(sorted(missing)).described_as(f"{path.name}, {name}").is_empty()
            calls += 1
    assert_that(calls).is_greater_than(20)


def test_no_collecting_job_reads_a_folder_that_a_runner_keeps() -> None:
    """A self-hosted runner empties its temporary folder alone, for every job.

    The one folder in the workspace has a name that callers use. It is emptied first.
    """
    kept = []
    for path in sorted(base.WORKFLOWS.glob("reusable-*.yml")):
        jobs = base.load(path.name)["jobs"]
        for job in jobs.values():
            steps = job.get("steps", [])
            if not any("results_report.py report" in str(s.get("run")) for s in steps):
                continue
            for step in steps:
                if "/download-artifact@" in str(step.get("uses")):
                    kept.append((path.name, str(step["with"]["path"])))
    wrong = [one for one in kept if not one[1].startswith("${{ runner.temp }}/")]
    assert_that(kept).is_not_empty()
    assert_that(wrong).is_empty()
