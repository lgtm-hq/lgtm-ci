# SPDX-License-Identifier: MIT
"""The canary's words for a fault of GitHub start it again, and nothing else does."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[3]
RERUN = yaml.safe_load(
    (ROOT / ".github/workflows/auto-rerun-on-infra-failure.yml").read_text("utf-8")
)
CANARY = yaml.safe_load(
    (ROOT / ".github/workflows/external-consumer-canary.yml").read_text("utf-8")
)
JOB = CANARY["jobs"]["canary"]
STEP = "Run external consumer canary"


def sentence() -> str:
    """Return the fixed sentence of the real script."""
    script = ROOT / "scripts/ci/actions/external-canary.sh"
    found = re.findall(r'(?m)^CANARY_NOT_STARTED="(.+)"$', script.read_text("utf-8"))
    assert_that(found).is_length(1)
    return str(found[0])


def matched(tmp_path: Path, line: str, failed: str) -> bool:
    """Ask the real matcher about a canary job that failed in this step."""
    names = ["Set up job", "Checkout canary scripts", STEP]
    steps = [
        {
            "name": name,
            "number": number,
            "status": "completed",
            "conclusion": "failure" if name == failed else "success",
        }
        for number, name in enumerate(names, 1)
    ]
    job = {"id": 7, "name": JOB["name"], "conclusion": "failure", "steps": steps}
    runner = tmp_path / "match.sh"
    library = ROOT / "scripts/ci/lib/infra-signatures.sh"
    runner.write_text(
        f'source "{library}"\ninfra_match_signature "$LOG" "$JOBS"\n', "utf-8"
    )
    ran = subprocess.run(
        ["bash", str(runner)],
        env=os.environ
        | {
            "INFRA_SIGNATURES": RERUN["jobs"]["canary"]["with"]["signatures"],
            "LOG": f"{JOB['name']}\t{STEP}\t{line}",
            "JOBS": json.dumps(job),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return ran.returncode == 0


@pytest.mark.parametrize(
    ("line", "failed", "again"),
    [
        ("##[error]{}, and no result so far", STEP, True),
        ("##[error]{}, and no result so far", "Checkout canary scripts", False),
        ("##[error]gate python.yml concluded 'refused'", STEP, False),
        ("##[error]result is inconclusive: a.yml concluded 'not_started'", STEP, False),
    ],
)
def test_only_the_fixed_sentence_starts_the_canary_again(
    tmp_path: Path, line: str, failed: str, again: bool
) -> None:
    """The sentence of the script, the name of the step and the rule fit together."""
    said = line.format(sentence())
    assert_that(matched(tmp_path, said, failed)).is_equal_to(again)


def test_the_step_and_the_workflow_have_these_names() -> None:
    """A new name would end the restart without a word."""
    names = [step.get("name") for step in JOB["steps"]]
    assert_that(names.count(STEP)).is_equal_to(1)
    assert_that(RERUN["on"]["workflow_run"]["workflows"]).contains(CANARY["name"])


def test_the_restart_is_for_pull_requests_and_ends_after_two() -> None:
    """A canary that somebody started by hand may create releases."""
    job = RERUN["jobs"]["canary"]
    condition = re.sub(r"\s+", " ", job["if"])
    assert_that(condition).contains(
        f"github.event.workflow_run.name == '{CANARY['name']}'",
        "&& github.event.workflow_run.event == 'pull_request'",
        "&& github.event.workflow_run.conclusion == 'failure'",
    )
    assert_that(job["with"]["max-reruns"]).is_equal_to("2")
    assert_that(job["permissions"]).is_equal_to(RERUN["jobs"]["rerun"]["permissions"])
    assert_that(RERUN["jobs"]["rerun"]["if"]).contains("workflow_run.name == 'CI'")
