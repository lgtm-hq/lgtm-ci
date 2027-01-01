# SPDX-License-Identifier: MIT
"""The repository's name reaches a registry only through the one helper (#2223)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted(ROOT.glob(".github/workflows/reusable-docker*.yml"))
SCRIPT = (ROOT / "scripts/ci/actions/build-docker.sh").read_text("utf-8")
HELPED = re.findall(r"(?m)^(image-name \\|[^)]*)\)\n\tIMAGE_NAME=", SCRIPT)[0]
RAW = "${{ inputs.image-name || github.repository }}"


def steps(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield every step of a workflow with its job."""
    jobs = yaml.safe_load(path.read_text("utf-8"))["jobs"]
    for name, job in jobs.items():
        for step in job.get("steps", []):
            yield name, step


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.stem)
def test_the_raw_name_goes_only_to_the_helper(path: Path) -> None:
    """No action of others gets it."""
    helped = set(re.findall(r"[\w-]+", HELPED))
    for job, step in steps(path):
        env = dict(step.get("env") or {})
        if env.get("IMAGE_NAME") == RAW:
            assert_that(helped).described_as(job).contains(env.pop("STEP"))
            assert_that(step["run"]).ends_with("/build-docker.sh")
            env.pop("IMAGE_NAME")
        rest = str(step.get("with", "")) + str(env)
        assert_that(rest).described_as(f"{job}: {step.get('name')}").does_not_match(
            r"(?s).*inputs\.image-name"
        )


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.stem)
def test_a_prepared_name_is_there_before_it_is_used(path: Path) -> None:
    """By an earlier step of the same job.

    Never from another job: GitHub drops an output of a job when a masked secret is in
    it, such as the account name of a registry, and the next job gets an empty text.
    """
    jobs = yaml.safe_load(path.read_text("utf-8"))["jobs"]
    for name, job in jobs.items():
        ready = False
        for step in job.get("steps", []):
            used = "steps.image.outputs.name" in str(step)
            assert_that(used and not ready).described_as(name).is_false()
            ready = ready or step.get("id") == "image"
        assert_that(str(job.get("outputs"))).does_not_contain("steps.image.")
        scans = [
            one
            for one in job.get("steps", [])
            if "trivy-action@" in str(one.get("uses"))
        ]
        for scan in scans:
            reference = scan["with"]["image-ref"]
            if "local-scan-image" not in reference:
                assert_that(reference).contains("/${{ steps.image.outputs.name }}")
