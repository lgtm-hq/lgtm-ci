# SPDX-License-Identifier: MIT
"""Check Lintro provenance wiring across reusable workflows and run-quality."""

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from assertpy import assert_that

GITHUB = Path(__file__).resolve().parents[2] / ".github"
OUTPUTS = ("lintro-version", "lintro-source")
IMAGE_FILES = (
    ".github/workflows/reusable-quality-lint.yml",
    ".github/workflows/reusable-security-audit.yml",
    ".github/actions/run-quality/action.yml",
)


def test_image_pins_match_renovate(load_script: Callable[[str], ModuleType]) -> None:
    """Renovate must see both copies of the same digest in all three files."""
    matcher = load_script("scripts/ci/maintenance/match-renovate-pins.py")
    config = matcher.load_renovate_config(GITHUB.parent / "renovate.json")
    manager = next(
        item
        for item in matcher.regex_managers(config)
        if item.get("depNameTemplate") == "ghcr.io/lgtm-hq/py-lintro"
    )
    pins: set[str] = set()
    for path in IMAGE_FILES:
        assert_that(matcher.file_matches_manager(path, manager)).is_true()
        text = (GITHUB.parent / path).read_text()
        matches = list(matcher.iter_matches(text, manager["matchStrings"]))
        assert_that(matches).is_length(2)
        pins.update(match.group("currentDigest") for match in matches)
    assert_that(pins).is_length(1)
    assert_that(pins.pop()).matches(r"^sha256:[0-9a-f]{64}$")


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
        default = call["inputs"]["lintro-image"]["default"]
        assert_that(job["env"]["LINTRO_IMAGE"]).is_equal_to(
            "${{ inputs.lintro-image }}"
        )
        assert_that(step["env"]["LINTRO_DEFAULT_IMAGE"]).is_equal_to(default)


def test_run_quality_provenance() -> None:
    """Compare with the action default and return both outputs from the lint step."""
    spec = yaml.safe_load((GITHUB / "actions/run-quality/action.yml").read_text())
    step = next(item for item in spec["runs"]["steps"] if item.get("id") == "lint")
    default = spec["inputs"]["lintro-image"]["default"]
    assert_that(step["env"]["LINTRO_IMAGE"]).is_equal_to("${{ inputs.lintro-image }}")
    assert_that(step["env"]["LINTRO_DEFAULT_IMAGE"]).is_equal_to(default)
    for name in OUTPUTS:
        assert_that(spec["outputs"][name]["value"]).is_equal_to(
            f"${{{{ steps.lint.outputs.{name} }}}}"
        )
