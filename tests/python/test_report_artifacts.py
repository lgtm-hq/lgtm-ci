# SPDX-License-Identifier: MIT
"""No artifact of a test workflow is taken by a download of another one (#2123).

Several workflows run in one workflow run and share its artifacts. Callers choose the
prefixes, and two calls may have the same. So every name that any workflow uploads is
compared with every pattern that any workflow downloads, all with one prefix.
"""

from __future__ import annotations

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
RECORD = re.compile(r"-(results|shard-record)-\d")


@dataclass(frozen=True)
class Artifact:
    """A name or a pattern, and the workflow it stands in."""

    workflow: str
    text: str

    @property
    def family(self) -> str:
        """Return the workflow without the ending of its read-only variant."""
        return self.workflow.removesuffix(".yml").removesuffix("-run")


def _context(name: str, number: int, prefix: str | None = PREFIX) -> dict[str, Any]:
    """Return what the names of one workflow are made of."""
    identity = float(4000 + number)
    matrix = '{"suite": ["smoke"], "browser": ["chromium"], "shard": ["1"]}'
    own = {} if prefix is None else {"inputs.artifact-prefix": prefix}
    context: dict[str, Any] = base.facade_context(name, {}) | {
        "job.check_run_id": identity,
        "github.run_attempt": 1.0,
        "needs.prepare.outputs.call-id": str(4000 + number),
        "needs.setup.outputs.call-id": str(4000 + number),
        "needs.shard-setup.outputs.call-id": str(4000 + number),
        "needs.setup.outputs.matrix": matrix,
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
    for number, path in enumerate(sorted(Path(base.WORKFLOWS).glob("reusable-*.yml"))):
        document: Mapping[str, Any] = base.load(path.name)
        context = _context(path.name, number, prefix)
        for job in document["jobs"].values():
            for step in job.get("steps", []):
                options = dict(step.get("with") or {})
                waits = "wait-for-artifacts.sh" in str(step.get("run"))
                if waits and key == "pattern":  # the script downloads what it finds
                    options[key] = step["env"].get("RESULTS_PATTERN", "")
                if (waits or action in str(step.get("uses"))) and options.get(key):
                    text = base.string(base.render(options[key], context))
                    yield Artifact(path.name, text)


def _meant(name: Artifact, pattern: Artifact) -> bool:
    """Tell whether a workflow may take this artifact."""
    if RECORD.search(name.text):
        return name.family == pattern.family
    wanted = MEANT.get(pattern.workflow, ())
    return name.family == pattern.family or name.workflow.startswith(wanted or ("-",))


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


def test_every_record_has_the_id_of_its_call_in_its_name() -> None:
    """Two calls with one prefix can never replace each other's record."""
    records = [
        name for name in _every("upload-artifact@", "name") if RECORD.search(name.text)
    ]
    assert_that(len(records)).is_greater_than_or_equal_to(12)
    for name in records:
        assert_that(name.text).described_as(name.workflow).matches(r"-40\d\d-")


#: Every name a caller with the default prefix finds, by workflow.
DEFAULTS = {
    "reusable-test-python.yml": ("python-coverage", "python-results-ID-3.13"),
    "reusable-test-node.yml": (
        *("node-build-22", "node-coverage-22", "node-results-ID-22"),
    ),
    "reusable-test-node-custom.yml": (*("node_custom-results-ID-22",),),
    "reusable-rust-test.yml": ("rust-results-ID-stable",),
    "reusable-test-shell.yml": (
        "shell-bats-durations",
        "shell-coverage",
        "shell-coverage-shell-test-results-shard-1",
        "shell-results-ID-tests",
        "shell-shard-record-ID-1",
        "shell-test-results",
        "shell-test-results-shell-test-results-shard-1",
    ),
    "reusable-test-e2e-matrix.yml": (
        "playwright-merged-report",
        "playwright-results-ID-0",
        "playwright-smoke-chromium-1",
    ),
}
#: Inputs of their own name the pages of coverage.
PAGES = ("coverage-html", "rust-coverage-html")


@pytest.mark.parametrize("workflow", DEFAULTS)
def test_the_names_a_caller_finds_with_the_default_prefix(workflow: str) -> None:
    """Callers download them by name, so a change here is one for them."""
    found = {
        re.sub(r"-(1-)?40\d\d-", "-ID-", name.text)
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
