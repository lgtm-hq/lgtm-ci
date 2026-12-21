# SPDX-License-Identifier: MIT
"""Keep the mypy cache trust boundary identical in both quality entry points."""

from pathlib import Path

import pytest
from assertpy import assert_that
from workflow_yaml import MISSING, Workflow

GITHUB = Path(__file__).resolve().parents[2] / ".github"
RESTORE = "Restore mypy cache"
SAVE = "Save mypy cache"
DECIDE = "Check for a default-branch push"
CACHE_PATH = "${{ runner.temp }}/lintro-mypy-cache"


@pytest.mark.parametrize(
    ("path", "job", "lint", "enabled"),
    [
        (
            "workflows/reusable-quality-lint.yml",
            "quality",
            "quality",
            "inputs.mypy-cache",
        ),
        (
            "actions/run-quality/action.yml",
            None,
            "lint",
            "inputs.mypy-cache == 'true' && inputs.mode == 'check'",
        ),
    ],
)
def test_mypy_cache_save(path: str, job: str | None, lint: str, enabled: str) -> None:
    """PRs may restore. Only successful default-branch pushes may save a miss."""
    spec = Workflow(GITHUB / path)
    assert_that(spec.step_if(RESTORE, job=job)).is_equal_to(enabled)
    assert_that(spec.step_field(RESTORE, "id", job=job)).is_equal_to("mypy-cache")
    assert_that(spec.step_field(DECIDE, "id", job=job)).is_equal_to(
        "default-branch-push"
    )
    assert_that(spec.step_if(DECIDE, job=job)).is_equal_to(enabled)
    assert_that(spec.step_field(DECIDE, "env", job=job)).is_equal_to(
        {"DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}"}
    )
    script = "scripts/ci/actions/default-branch-push.sh"
    expected = (
        f"bash .lgtm-ci-tooling/{script}"
        if job
        else f'bash "$GITHUB_ACTION_PATH/../../../{script}"'
    )
    assert_that(spec.step_field(DECIDE, "run", job=job)).is_equal_to(expected)
    assert_that(
        spec.step_field("Run lintro quality checks", "id", job=job)
    ).is_equal_to(lint)
    assert_that(spec.step_if(SAVE, job=job)).is_equal_to(
        f"success() && !cancelled() && {enabled}"
        " && github.event_name == 'push'"
        " && steps.default-branch-push.outputs.default-branch-push == 'true'"
        f" && steps.{lint}.outputs.status == 'passed'"
        " && steps.mypy-cache.outcome == 'success'"
        " && steps.mypy-cache.outputs.cache-hit != 'true'"
        " && steps.mypy-cache.outputs.cache-primary-key != ''"
    )


@pytest.mark.parametrize(
    ("path", "job"),
    [
        ("workflows/reusable-quality-lint.yml", "quality"),
        ("actions/run-quality/action.yml", None),
    ],
)
def test_mypy_cache_operations(path: str, job: str | None) -> None:
    """Cache outages are nonfatal and keys never fall back across images."""
    spec = Workflow(GITHUB / path)
    for step in (RESTORE, SAVE):
        assert_that(spec.step_field(step, "continue-on-error", job=job)).is_true()
        timeout = spec.step_field(step, "timeout-minutes", job=job)
        if job:
            assert_that(timeout).is_equal_to(5)
        else:
            assert_that(timeout).is_same_as(MISSING)

    assert_that(spec.step_field(RESTORE, "with", job=job)).is_equal_to(
        {
            "path": CACHE_PATH,
            "key": (
                "lintro-mypy-v2-${{ runner.os }}-${{ runner.arch }}-"
                "${{ inputs.working-directory }}-${{ inputs.lintro-image }}-"
                "${{ hashFiles( format('{0}/mypy.ini', inputs.working-directory), "
                "format('{0}/.mypy.ini', inputs.working-directory), "
                "format('{0}/pyproject.toml', inputs.working-directory), "
                "format('{0}/setup.cfg', inputs.working-directory), "
                "format('{0}/.lintro-config.yaml', inputs.working-directory)) }}"
            ),
        }
    )
    assert_that(spec.step_field(SAVE, "with", job=job)).is_equal_to(
        {
            "path": CACHE_PATH,
            "key": "${{ steps.mypy-cache.outputs.cache-primary-key }}",
        }
    )
