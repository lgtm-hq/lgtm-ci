# SPDX-License-Identifier: MIT
"""Supply a clean action environment without inheriting real webhook inputs."""

import os
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture(scope="session")
def cli(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the isolated-mode entry point and its sibling modules."""
    return load_script("scripts/ci/notify/cli.py")


@pytest.fixture(name="inputs")
def fixture_inputs() -> dict[str, str]:
    """Return a synthetic run with both short and full ref names."""
    return {
        "STATUS": "success",
        "TITLE": "Build",
        "GITHUB_REPOSITORY": "test-org/test-repo",
        "GITHUB_RUN_ID": "12345",
        "GITHUB_REF_NAME": "main",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_ACTOR": "test-user",
    }


@pytest.fixture
def output(
    inputs: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Install only the action inputs specified by this test."""
    for name in list(os.environ):
        if (
            name.lower().endswith("_proxy")
            or name.startswith(("NOTIFY_", "GITHUB_"))
            or name in ("WEBHOOK_URL", "MESSAGE", "DRY_RUN", "FIELDS")
        ):
            monkeypatch.delenv(name)
    for name, value in inputs.items():
        monkeypatch.setenv(name, value)
    path = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    return path
