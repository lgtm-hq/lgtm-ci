# SPDX-License-Identifier: MIT
"""Tests for the order in which the canary sends its fixture workflows (#2080)."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/ci/canary/dispatch_order.py"


@pytest.fixture(name="order")
def _order() -> ModuleType:
    """Load the script as a module of its own."""
    spec = importlib.util.spec_from_file_location("dispatch_order_under_test", SCRIPT)
    assert_that(spec).is_not_none()
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_unknown_goes_first_then_the_longest(order: ModuleType) -> None:
    """A new workflow may be the longest one, so it must not start last."""
    names = ["a.yml", "b.yml", "new.yml", "c.yml"]
    seconds = {"a.yml": 10, "b.yml": 300, "c.yml": 10, "gone.yml": 999}

    assert_that(order.longest_first(names, seconds)).is_equal_to(
        ["new.yml", "b.yml", "a.yml", "c.yml"]
    )


def test_every_name_goes_out_and_into_the_plan(
    order: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A dropped name would be a check that silently never ran."""
    names = [*order.read_durations(), "new.yml", " two words.yml"]
    plan = tmp_path / "plan.json"

    code = order.main([str(plan), "canary/x"], [f"{name}\n" for name in names])

    printed = capsys.readouterr().out.splitlines()
    written = json.loads(plan.read_text(encoding="utf-8"))
    assert_that(code).is_equal_to(0)
    assert_that(sorted(printed)).is_equal_to(sorted(names))
    assert_that(written).is_equal_to({"branch": "canary/x", "workflows": printed})


@pytest.mark.parametrize(
    "text",
    ["", "[]", '{"a.yml": "9"}', '{"a.yml": 0}', '{"a.yml": true}'],
    ids=["empty", "list", "text", "zero", "boolean"],
)
def test_malformed_record_is_refused(
    order: ModuleType, tmp_path: Path, text: str
) -> None:
    """The canary stops on it instead of guessing."""
    path = tmp_path / "durations.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError):
        order.read_durations(path)


def test_release_workflows_stay_in_front_in_their_order(
    order: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """They share one lane, and the plan has to name them too."""
    plan = tmp_path / "plan.json"

    order.main([str(plan), "canary/x", "z-release.yml", "a-release.yml"], ["new.yml"])

    expected = ["z-release.yml", "a-release.yml", "new.yml"]
    assert_that(capsys.readouterr().out.splitlines()).is_equal_to(expected)
    written = json.loads(plan.read_text(encoding="utf-8"))
    assert_that(written["workflows"]).is_equal_to(expected)


def test_unwritable_plan_fails(order: ModuleType, tmp_path: Path) -> None:
    """The exit status is what stops the canary."""
    plan = str(tmp_path / "missing" / "plan.json")

    assert_that(order.main([plan, "canary/x"], ["a.yml"])).is_equal_to(1)
