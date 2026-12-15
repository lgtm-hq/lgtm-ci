# SPDX-License-Identifier: MIT
"""Check Lintro provenance wiring across reusable workflows and run-quality."""

from pathlib import Path

import pytest
import yaml
from assertpy import assert_that

GITHUB = Path(__file__).resolve().parents[2] / ".github"
OUTPUTS = ("lintro-version", "lintro-source")
IMAGE_SOURCE = "${{ inputs.lintro-image && 'caller override' || 'workflow default' }}"
IMAGE_FALLBACK = (
    r"^\$\{\{ inputs\.lintro-image \|\| "
    r"'ghcr\.io/lgtm-hq/py-lintro@sha256:[0-9a-f]{64}' }}$"
)


@pytest.mark.parametrize(
    ("workflow", "job_name", "step_id"),
    [
        ("ai-review", "ai-review", "install-lintro"),
        ("quality-lint", "quality", "quality"),
        ("security-audit", "security-audit", "audit"),
    ],
)
def test_workflow_provenance(workflow: str, job_name: str, step_id: str) -> None:
    """Expose the install or pull step's outputs even when a later step fails."""
    path = GITHUB / "workflows" / f"reusable-{workflow}.yml"
    spec = yaml.safe_load(path.read_text())
    call = spec.get("on", spec.get(True))["workflow_call"]
    job = spec["jobs"][job_name]
    step = next(item for item in job["steps"] if item.get("id") == step_id)
    for name in OUTPUTS:
        assert_that(job["outputs"][name]).is_equal_to(
            f"${{{{ steps.{step_id}.outputs.{name} }}}}"
        )
        assert_that(call["outputs"][name]["value"]).is_equal_to(
            f"${{{{ jobs.{job_name}.outputs.{name} }}}}"
        )
    if workflow == "ai-review":
        assert_that(call["inputs"]["lintro-version"]["default"]).is_empty()
        assert_that(step["env"]["LINTRO_VERSION"]).is_equal_to(
            "${{ inputs.lintro-version }}"
        )
    else:
        assert_that(call["inputs"]["lintro-image"]["default"]).is_empty()
        assert_that(job["env"]["LINTRO_IMAGE"]).matches(IMAGE_FALLBACK)
        assert_that(step["env"]["LINTRO_SOURCE"]).is_equal_to(IMAGE_SOURCE)


def test_run_quality_provenance() -> None:
    """Preserve explicit overrides and return both outputs from the lint step."""
    spec = yaml.safe_load((GITHUB / "actions/run-quality/action.yml").read_text())
    step = next(item for item in spec["runs"]["steps"] if item.get("id") == "lint")
    assert_that(spec["inputs"]["lintro-image"]["default"]).is_empty()
    assert_that(step["env"]["LINTRO_IMAGE"]).matches(IMAGE_FALLBACK)
    assert_that(step["env"]["LINTRO_SOURCE"]).is_equal_to(IMAGE_SOURCE)
    for name in OUTPUTS:
        assert_that(spec["outputs"][name]["value"]).is_equal_to(
            f"${{{{ steps.lint.outputs.{name} }}}}"
        )
