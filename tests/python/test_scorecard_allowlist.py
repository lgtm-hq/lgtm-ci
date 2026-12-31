# SPDX-License-Identifier: MIT
"""The harden-runner validator judges the list the scan job really gets (#2173)."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from workflow_fixtures import workflow_document

ROOT = Path(__file__).resolve().parents[2]
VALIDATE = ROOT / "scripts/ci/actions/validate-harden-runner-action-ref.sh"
WORKFLOW = ROOT / ".github/workflows/reusable-scorecards.yml"
PUBLICATION = "scorecard-publication"
KEY = "ALLOWED_ENDPOINTS"


def _validate(folder: Path, text: str) -> subprocess.CompletedProcess[str]:
    """Run the validator over a folder that holds only this workflow text."""
    (folder / WORKFLOW.name).write_text(text, encoding="utf-8")
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"
    return subprocess.run(
        ["bash", str(VALIDATE)],
        env={**os.environ, "PATH": path, "WORKFLOWS_DIR": str(folder)},
        capture_output=True,
        text=True,
        check=False,
    )


def _composed(text: str) -> str:
    """Return the lines of the publication step's list, as the file has them."""
    start = text.index(f"          {KEY}: >-\n")
    return text[start : text.index("        run: |\n", start)]


def _steps(document: dict[Any, Any]) -> dict[str, dict[str, Any]]:
    """Return the steps of the egress-preset job that have an id, by id."""
    steps = document["jobs"]["egress-preset"]["steps"]
    return {step["id"]: step for step in steps if "id" in step}


def test_the_workflow_passes(tmp_path: Path) -> None:
    """The real wiring is accepted."""
    result = _validate(tmp_path, WORKFLOW.read_text(encoding="utf-8"))

    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)


def test_the_list_may_not_move_to_another_step(tmp_path: Path) -> None:
    """A valid expression in a step that does not write the output proves nothing."""
    text = WORKFLOW.read_text(encoding="utf-8")
    block = _composed(text)
    other = "          SERVER_URL: ${{ github.server_url }}\n"
    assert_that(text.count(other)).is_equal_to(1)
    moved = text.replace(block, "").replace(other, other + block)
    assert_that(
        _steps(workflow_document(moved))["repository-visibility"]["env"]
    ).contains(
        KEY,
    )

    result = _validate(tmp_path, moved)

    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(f"step {PUBLICATION} must set {KEY}")


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("evil.example.com:443", "literal host:port"),
        ("${{ inputs.allowed-endpoints }}", "must select a preset"),
    ],
    ids=["literal-host", "no-preset"],
)
def test_the_publication_steps_own_list_is_judged(
    tmp_path: Path,
    value: str,
    message: str,
) -> None:
    """A valid copy in another step does not cover for a bad list in this one."""
    text = WORKFLOW.read_text(encoding="utf-8")
    block = _composed(text)
    other = "          SERVER_URL: ${{ github.server_url }}\n"
    changed = text.replace(block, f"          {KEY}: {value}\n")

    result = _validate(tmp_path, changed.replace(other, other + block))

    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(message)


def _output_of_another_step(document: dict[Any, Any]) -> None:
    """Let a step that decides nothing write the job output."""
    document["jobs"]["egress-preset"]["outputs"][
        "allowed-endpoints"
    ] = "${{ steps.repository-visibility.outputs.allowed-endpoints }}"


def _composed_output(document: dict[Any, Any]) -> None:
    """Skip the decision: output the composed list itself."""
    env = _steps(document)[PUBLICATION]["env"]
    document["jobs"]["egress-preset"]["outputs"]["allowed-endpoints"] = env[KEY]


def _no_needs(document: dict[Any, Any]) -> None:
    """Drop the dependency that makes the output exist."""
    del document["jobs"]["scorecards"]["needs"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (_output_of_another_step, "must be the generated scorecard-publication block"),
        (_composed_output, "must output allowed-endpoints of one step"),
        (_no_needs, "must need the egress-preset job"),
    ],
    ids=["other-step", "no-step", "no-needs"],
)
def test_every_link_to_the_scan_job_is_required(
    tmp_path: Path,
    change: Any,
    message: str,
) -> None:
    """The scan job, the job output and the publication step must be connected."""
    document = workflow_document(WORKFLOW.read_bytes())
    change(document)

    # PyYAML reads the key `on` as true; the validator does not look at it.
    result = _validate(tmp_path, yaml.safe_dump(document, sort_keys=False, width=9999))

    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains(message)
