# SPDX-License-Identifier: MIT
"""Contract for comparing observable Bash and Python behavior offline."""

from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from assertpy import assert_that
from port_parity import Difference, Port, assert_port_parity

Compare = Callable[..., dict[str, object]]


@pytest.fixture(name="compare")
def fixture_compare(fixtures_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Compare:
    """Supply one synthetic port with optional changes on the Python side."""
    sample = fixtures_dir / "port-parity"
    monkeypatch.setenv("GH_TOKEN", "inherited")
    monkeypatch.setenv("GITHUB_TOKEN", "inherited")

    def compare(
        *changes: str, differences: Sequence[Difference] = ()
    ) -> dict[str, object]:
        port = Port(sample / "original.sh", sample / "port.py", differences)
        baseline: dict[str, object] = assert_port_parity(
            port,
            sample / "input",
            args=["two words", *changes],
            env={"LABEL": "ready"},
        )
        return baseline

    return compare


def test_identical_port(compare: Compare, fixtures_dir: Path) -> None:
    """Both runs start clean, preserve argument boundaries and leave inputs alone."""
    baseline = compare()
    assert_that(baseline["exit_code"]).is_equal_to(0)
    assert_that(baseline["stdout"]).is_equal_to(b"hello two words\n")
    assert_that(baseline["workspace/message.txt"]).is_equal_to(b"hello\nready\n")
    assert_that(baseline["GITHUB_OUTPUT"]).is_equal_to(b"result=ready\n")
    assert_that(baseline["GITHUB_STEP_SUMMARY"]).is_equal_to(b"two words\n")
    assert_that(baseline["calls"]).is_equal_to(
        [(["gh", "api", "two words"], b""), (["curl", "-K", "-"], b"ready\n")]
    )
    source = fixtures_dir / "port-parity/input/message.txt"
    assert_that(source.read_bytes()).is_equal_to(b"hello\n")


@pytest.mark.parametrize(
    ("change", "channel"),
    [
        ("exit_code", "exit_code"),
        ("stdout", "stdout"),
        ("stderr", "stderr"),
        ("file", "workspace/message.txt"),
        ("delete", "workspace/message.txt"),
        ("extra", "workspace/extra.bin"),
        ("GITHUB_OUTPUT", "GITHUB_OUTPUT"),
        ("GITHUB_STEP_SUMMARY", "GITHUB_STEP_SUMMARY"),
        ("gh", "calls"),
        ("curl", "calls"),
        ("order", "calls"),
    ],
)
def test_undeclared_change(compare: Compare, change: str, channel: str) -> None:
    """Each independent regression identifies the channel and both observed values."""
    with pytest.raises(AssertionError) as error:
        compare(change)
    assert_that(str(error.value)).contains(f"{channel}: Bash=", "Python=")


def test_declared_changes(compare: Compare) -> None:
    """The port may document more than one exact transition."""
    compare(
        "stdout",
        "exit_code",
        differences=[
            Difference(
                "stdout", b"hello two words\n", b"hello two words!", "New greeting"
            ),
            Difference("exit_code", 0, 1, "Report missing data"),
        ],
    )


def test_remaining_drift(compare: Compare) -> None:
    """A declaration covers neither other values nor unrelated changes."""
    with pytest.raises(AssertionError) as error:
        compare(
            "exit_code",
            "delete",
            differences=[Difference("exit_code", 0, 2, "Use CLI usage status")],
        )
    assert_that(str(error.value)).contains(
        "exit_code: Bash=0, Python=1", "workspace/message.txt:", "Python=None"
    )


@pytest.mark.parametrize("reason", [(), ("",), (" \t\n",)])
def test_reason_required(reason: tuple[str, ...]) -> None:
    """Missing, empty and whitespace-only reasons are invalid."""
    with pytest.raises(ValueError, match="exit_code requires a nonblank reason"):
        Difference("exit_code", 0, 1, *reason)


def test_fixture_symlinks_preserved(fixtures_dir: Path, tmp_path: Path) -> None:
    """Intact and dangling symlinks in the fixture tree survive preparation."""
    sample = fixtures_dir / "port-parity"
    fixture_copy = tmp_path / "input"
    fixture_copy.mkdir()
    (fixture_copy / "message.txt").write_bytes(
        (sample / "input/message.txt").read_bytes()
    )
    (fixture_copy / "alias.txt").symlink_to("message.txt")
    (fixture_copy / "broken.txt").symlink_to("missing.txt")

    baseline = assert_port_parity(
        Port(sample / "original.sh", sample / "port.py"),
        fixture_copy,
        args=["two words"],
        env={"LABEL": "ready"},
    )
    assert_that(baseline["workspace/alias.txt"]).is_equal_to(("symlink", "message.txt"))
    assert_that(baseline["workspace/broken.txt"]).is_equal_to(
        ("symlink", "missing.txt")
    )
