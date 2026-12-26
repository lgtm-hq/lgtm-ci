# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/actions/sbom_output.py`` (#2048)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SBOM = '{"sbom": true}\n'
LINK = "goes through a symbolic link"


@pytest.fixture(name="script")
def fixture_script(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the script."""
    return load_script("scripts/ci/actions/sbom_output.py")


@pytest.fixture(name="workspace")
def fixture_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a workspace, reached through a link as on macOS, with a staged SBOM."""
    real = tmp_path.resolve() / "real"
    for name in ("workspace", "temp/stage", "outside"):
        (real / name).mkdir(parents=True)
    root = tmp_path.resolve() / "root"
    root.symlink_to(real)
    (real / "temp/stage/sbom.out").write_text(SBOM, encoding="utf-8")
    monkeypatch.setenv("GITHUB_WORKSPACE", str(root / "workspace"))
    monkeypatch.setenv("RUNNER_TEMP", str(root / "temp"))
    monkeypatch.setenv("SBOM_TOOLING_STAGE", str(root / "temp/stage"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(real / "output"))
    monkeypatch.setenv("TARGET", ".")
    monkeypatch.setenv("TARGET_TYPE", "dir")
    monkeypatch.chdir(root / "workspace")
    return root / "workspace"


@pytest.fixture(name="relative_open", params=[True, False], ids=["dir-fd", "paths"])
def fixture_relative_open(
    request: pytest.FixtureRequest,
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run a test with relative opens, and with the Windows fallback."""
    monkeypatch.setattr(script, "RELATIVE_OPEN", request.param)


def outputs(workspace: Path) -> dict[str, str]:
    """Return the step outputs the check wrote."""
    text = (workspace.parent / "output").read_text(encoding="utf-8")
    return dict(line.split("=", 1) for line in text.splitlines())


@pytest.mark.usefixtures("relative_open")
@pytest.mark.parametrize(
    "output_file",
    [
        "sbom.json",
        "./sbom.json",
        "out/sbom.json",
        "out/../sbom.json",
        "../outside/sbom.json",
        "-sbom.json",
        "{workspace}/out/sbom.json",
        "{temp}/sbom.json",
        "{physical}/outside/sbom.json",
    ],
)
def test_publishes_a_plain_path(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_file: str,
) -> None:
    """A path without links is checked and written, relative or absolute."""
    (workspace / "out").mkdir()
    path = output_file.format(
        workspace=workspace,
        temp=workspace.parent / "temp",
        physical=workspace.parent.resolve(),
    )
    monkeypatch.setenv("OUTPUT_FILE", path)

    assert_that(script.main(["check"])).is_equal_to(0)
    assert_that((workspace / path).exists()).is_false()
    assert_that(script.main(["publish"])).is_equal_to(0)
    assert_that((workspace / path).read_text(encoding="utf-8")).is_equal_to(SBOM)


@pytest.mark.usefixtures("relative_open")
def test_replaces_a_longer_file(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing of an existing file is left after the new content."""
    (workspace / "sbom.json").write_text("x" * 500, encoding="utf-8")
    monkeypatch.setenv("OUTPUT_FILE", "sbom.json")

    assert_that(script.main(["publish"])).is_equal_to(0)
    assert_that((workspace / "sbom.json").read_text("utf-8")).is_equal_to(SBOM)


@pytest.mark.usefixtures("relative_open")
@pytest.mark.parametrize(
    "output_file",
    [
        "leaf.json",
        "./leaf.json",
        "dangling.json",
        "link/victim",
        "link/new.json",
        "sub/link/victim",
        "link/../sbom.json",
        "{workspace}/link/victim",
        "{workspace}/leaf.json",
        "\u00a0leaf.json\n",
    ],
)
def test_refuses_a_link_at_any_level(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_file: str,
) -> None:
    """A link as the file or as any directory stops both commands."""
    outside = workspace.parent / "outside"
    victim = outside / "victim"
    victim.write_text("untouched", encoding="utf-8")
    (workspace / "sub").mkdir()
    (workspace / "leaf.json").symlink_to(victim)
    (workspace / "dangling.json").symlink_to(outside / "missing")
    (workspace / "link").symlink_to(outside)
    (workspace / "sub/link").symlink_to(outside)
    monkeypatch.setenv("OUTPUT_FILE", output_file.format(workspace=workspace))

    for command in ("check", "publish"):
        assert_that(script.main([command])).is_equal_to(1)
        assert_that(capsys.readouterr().err).starts_with("::error::").contains(LINK)
    assert_that(victim.read_text(encoding="utf-8")).is_equal_to("untouched")
    assert_that(os.listdir(outside)).is_equal_to(["victim"])


@pytest.mark.parametrize("swapped", ["out", "sbom.json"])
def test_a_link_made_between_the_look_and_the_open_is_not_followed(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    swapped: str,
) -> None:
    """The open itself refuses a link, whatever the look before it saw."""
    outside = workspace.parent / "outside"
    (outside / "sbom.json").write_text("untouched", encoding="utf-8")
    (workspace / "out").mkdir()
    monkeypatch.setenv("OUTPUT_FILE", "out/sbom.json")
    look = script.Folder.mode

    def look_then_swap(folder: object, name: str) -> int | None:
        """Replace the entry with a link right after it was looked at."""
        mode: int | None = look(folder, name)
        if name == swapped == "out":
            (workspace / "out").rmdir()
            (workspace / "out").symlink_to(outside)
        elif name == swapped:
            (workspace / "out/sbom.json").symlink_to(outside / "sbom.json")
        return mode

    monkeypatch.setattr(script.Folder, "mode", look_then_swap)
    assert_that(script.main(["publish"])).is_equal_to(1)
    assert_that((workspace / "out/sbom.json").exists()).is_true()
    assert_that((outside / "sbom.json").read_text("utf-8")).is_equal_to("untouched")


@pytest.mark.usefixtures("relative_open")
@pytest.mark.parametrize("output_file", ["fifo", "out", "out/", "..", "missing/x", "/"])
def test_refuses_what_is_not_a_file(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_file: str,
) -> None:
    """A FIFO, a directory and a missing directory are errors, not a hang."""
    os.mkfifo(workspace / "fifo")
    (workspace / "out").mkdir()
    monkeypatch.setenv("OUTPUT_FILE", output_file)

    assert_that(script.main(["check"])).is_equal_to(1)
    assert_that(script.main(["publish"])).is_equal_to(1)


@pytest.mark.usefixtures("relative_open")
@pytest.mark.parametrize(
    "output_file",
    [
        ".",
        "report.json/",
        "report.json/.",
        "report.json/./",
        "report.json\\",
        "report.json\\.",
        "report.json/. ",
        "missing/.",
        "{workspace}/report.json/.",
    ],
)
def test_refuses_a_directory_style_path(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    output_file: str,
) -> None:
    """A trailing separator or "." never names the file before it."""
    report = workspace / "report.json"
    report.write_text("untouched", encoding="utf-8")
    monkeypatch.setenv("OUTPUT_FILE", output_file.format(workspace=workspace))

    for command in ("check", "publish"):
        assert_that(script.main([command])).is_equal_to(1)
        assert_that(capsys.readouterr().err).contains("is a directory")
    assert_that(report.read_text(encoding="utf-8")).is_equal_to("untouched")
    assert_that(os.listdir(workspace)).is_equal_to(["report.json"])


@pytest.mark.usefixtures("relative_open")
def test_a_missing_staged_sbom_creates_no_file(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publishing without a staged SBOM fails and leaves no empty output."""
    (workspace.parent / "temp/stage/sbom.out").unlink()
    monkeypatch.setenv("OUTPUT_FILE", "sbom.json")

    assert_that(script.main(["publish"])).is_equal_to(1)
    assert_that((workspace / "sbom.json").exists()).is_false()


@pytest.mark.parametrize("pad", [" ", "\t\r\n", "\v\f", "\u00a0", "\u2003", "\ufeff"])
def test_outputs_are_trimmed_as_the_toolkit_trims(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    pad: str,
) -> None:
    """Padding JavaScript trims is removed; the type also ignores case."""
    monkeypatch.setenv("TARGET", f"{pad}my dir{pad}")
    monkeypatch.setenv("TARGET_TYPE", f"{pad}DIR{pad}")
    monkeypatch.setenv("OUTPUT_FILE", f"{pad}sbom.json{pad}")

    assert_that(script.main(["check"])).is_equal_to(0)
    assert_that(outputs(workspace)).is_equal_to(
        {"target": "my dir", "target-type": "dir", "output-file": "sbom.json"},
    )


def test_a_blank_output_file_means_none(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only whitespace is an empty output, which no later step writes."""
    monkeypatch.setenv("OUTPUT_FILE", "   ")

    assert_that(script.main(["check"])).is_equal_to(0)
    assert_that(outputs(workspace)["output-file"]).is_empty()
    assert_that(script.main(["publish"])).is_equal_to(1)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        pytest.param("TARGET", "a\nstage=/tmp", id="output-injection"),
        # Python's strip() would remove these two; JavaScript's trim() does not.
        pytest.param("TARGET", "\x1c.", id="file-separator"),
        pytest.param("TARGET", ".\x85", id="next-line"),
        pytest.param("TARGET", " ", id="blank-target"),
        pytest.param("TARGET_TYPE", "sbom", id="unknown-type"),
        pytest.param("OUTPUT_FILE", "a\rb", id="carriage-return"),
        pytest.param("OUTPUT_FILE", "a\u2028b", id="line-separator"),
    ],
)
def test_refuses_a_value_it_cannot_pass_on(
    script: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
) -> None:
    """A control character, an empty target or an unknown type writes no output."""
    monkeypatch.setenv(name, value)

    assert_that(script.main(["check"])).is_equal_to(1)
    assert_that((workspace.parent / "output").exists()).is_false()


@pytest.mark.parametrize("arguments", [[], ["other"], ["check", "extra"]])
def test_a_wrong_command_is_a_usage_error(
    script: ModuleType,
    arguments: list[str],
) -> None:
    """Anything but one known command exits 2."""
    assert_that(script.main(arguments)).is_equal_to(2)
