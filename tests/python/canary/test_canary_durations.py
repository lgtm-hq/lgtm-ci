# SPDX-License-Identifier: MIT
"""Test for the recorded seconds that order the canary's workflows (#2080)."""

import json
from pathlib import Path

from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[3]


def test_every_record_is_a_workflow_with_whole_seconds() -> None:
    """A text or a 0 would stop the canary or send a long workflow last."""
    path = ROOT / "scripts/ci/canary/durations.json"
    seconds = json.loads(path.read_text("utf-8"))

    assert_that(seconds).is_not_empty()
    for name, value in seconds.items():
        assert_that(name).ends_with(".yml")
        assert_that(type(value)).is_equal_to(int)
        assert_that(value).is_positive()
