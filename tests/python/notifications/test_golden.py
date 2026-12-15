# SPDX-License-Identifier: MIT
"""Replay the notification migration against checked-in Bash payloads.

For a fresh comparison from the repository root, export the pre-port scripts:

    old=$(mktemp -d)
    git archive b7a9ee406e01a0f768f25510eefe117e15003570 scripts/ci | tar -x -C "$old"
    NOTIFY_BASH_ROOT="$old" uv run pytest tests/python/notifications/test_golden.py

The harness runs the original actions and the actual Python CLI with identical
inputs. Both run in dry-run mode without a webhook. No differences are allowed.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from assertpy import assert_that
from port_parity import Port, assert_port_parity  # pylint: disable=import-error

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "scripts/ci/notify/cli.py"
CASES = sorted((ROOT / "tests/fixtures/notify").glob("*.json"))


@pytest.mark.parametrize("case", CASES, ids=lambda path: path.stem)
@pytest.mark.parametrize("platform", ["slack", "discord"])
def test_golden_payload(case: Path, platform: str, tmp_path: Path) -> None:
    """Compare every dry run to the golden payload and optionally to Bash."""
    sample = json.loads(case.read_text(encoding="utf-8"))
    env = {**sample["inputs"], "DRY_RUN": "true"}
    args = ["--platform", platform]
    if old := os.environ.get("NOTIFY_BASH_ROOT"):
        action = Path(old) / f"scripts/ci/actions/notify-{platform}.sh"
        baseline = assert_port_parity(
            port=Port(bash=action, python=CLI), fixture_dir=tmp_path, env=env, args=args
        )
        assert_that(baseline["exit_code"]).is_zero()
        assert_that(baseline["calls"]).is_empty()
        assert_that(baseline["GITHUB_OUTPUT"]).is_equal_to(b"delivered=false\n")
        assert_that(json.loads(cast(bytes, baseline["stdout"]))).is_equal_to(
            sample[platform]
        )
    output = tmp_path / "output"
    result = subprocess.run(
        [sys.executable, "-I", str(CLI), *args],
        env={**env, "GITHUB_OUTPUT": str(output)},
        capture_output=True,
        check=True,
    )
    assert_that(json.loads(result.stdout)).is_equal_to(sample[platform])
    assert_that(result.stderr).contains(b"dry-run enabled")
    assert_that(output.read_bytes()).is_equal_to(b"delivered=false\n")
