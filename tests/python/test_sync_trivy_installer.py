# SPDX-License-Identifier: MIT
"""Central supplier pins generate a self-contained workflow-owned installer."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

BASH_UNDER_TEST = "scripts/ci/bootstrap/install-verified-trivy.sh.in"


@pytest.fixture(name="generator")
def installer_generator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the real inline generator without executing an installer."""
    return load_script("scripts/ci/bootstrap/sync_inline_blocks.py")


@pytest.fixture(name="root")
def scratch_root(generator: ModuleType, tmp_path: Path) -> Path:
    """Use synthetic central pins and the real template in an isolated tree."""
    bootstrap = tmp_path / "scripts/ci/bootstrap"
    bootstrap.mkdir(parents=True)
    template = BASH_UNDER_TEST
    (tmp_path / template).write_bytes((generator.ROOT / template).read_bytes())
    (tmp_path / "scripts/ci/versions.env").write_text(
        'DEFAULT_TRIVY_VERSION="9.8.7"\n'
        f'DEFAULT_TRIVY_SHA256_LINUX_AMD64="{"a" * 64}" # v9.8.7\n'
        f'DEFAULT_TRIVY_SHA256_LINUX_ARM64="{"b" * 64}" # v9.8.7\n',
        encoding="utf-8",
    )
    return tmp_path


def test_installer_embeds_central_pins_without_runtime_file_reads(
    generator: ModuleType, root: Path
) -> None:
    """Generation produces executable literals, with no runtime pin dependency."""
    assert_that(generator.sync_trivy_installer(root, check=False)).is_true()
    path = root / "scripts/ci/bootstrap/install-verified-trivy.sh"
    text = path.read_text(encoding="utf-8")
    assert_that(text).contains(
        "version=9.8.7",
        f'checksum={"a" * 64}',
        f'checksum={"b" * 64}',
    )
    (
        assert_that(text)
        .does_not_contain("@DEFAULT_TRIVY_")
        .does_not_contain("source ")
        .does_not_contain("DEFAULT_TRIVY_")
    )
    assert_that(path.stat().st_mode & 0o111).is_not_zero()


def test_central_pin_update_requires_regeneration(
    generator: ModuleType,
    root: Path,
) -> None:
    """Check mode preserves an old installer and write mode updates its pins."""
    generator.sync_trivy_installer(root, check=False)
    target = root / "scripts/ci/bootstrap/install-verified-trivy.sh"
    before = target.read_bytes()
    pins = root / "scripts/ci/versions.env"
    pins.write_text(pins.read_text().replace("9.8.7", "9.8.8"), encoding="utf-8")
    assert_that(generator.sync_trivy_installer(root, check=True)).is_false()
    assert_that(target.read_bytes()).is_equal_to(before)
    assert_that(generator.sync_trivy_installer(root, check=False)).is_true()
    assert_that(target.read_text()).contains("version=9.8.8", "# v9.8.8")
    assert_that(generator.sync_trivy_installer(root, check=True)).is_true()


@pytest.mark.parametrize(
    "mutation",
    ["missing", "duplicate", "version-code", "bad-digest"],
)
def test_invalid_pins_fail_before_writing_an_installer(
    generator: ModuleType, root: Path, mutation: str
) -> None:
    """Malformed, duplicated or executable pin text cannot enter generated code."""
    path = root / "scripts/ci/versions.env"
    text = path.read_text()
    if mutation == "missing":
        text = "\n".join(text.splitlines()[1:])
    elif mutation == "duplicate":
        text += 'DEFAULT_TRIVY_VERSION="9.8.7"\n'
    elif mutation == "version-code":
        text = text.replace("9.8.7", "$(touch unexpected)")
    else:
        text = text.replace("a" * 64, "not-a-sha256")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(generator.MarkerError, match="Trivy"):
        generator.sync_trivy_installer(root, check=False)
    target = root / "scripts/ci/bootstrap/install-verified-trivy.sh"
    assert_that(target.exists()).is_false()


INSTALLER_MESSAGE = "generated Trivy installer differs from central pins"
WORKFLOW_MESSAGE = "generated block differs from its source in"
DRIFTED_WORKFLOW = "reusable-docker-build.yml"


@pytest.fixture(name="tree")
def checkout_tree(generator: ModuleType, tmp_path: Path) -> tuple[Path, list[Path]]:
    """Copy the pins, every block source and the marked workflows to a scratch tree.

    The scratch tree is in sync, so each test breaks exactly the parts it names.

    Returns:
        The scratch repository root and the workflow directories to scan.
    """
    root = tmp_path / "repo"
    sources = [
        "scripts/ci/versions.env",
        "scripts/ci/bootstrap/install-verified-trivy.sh.in",
        *(block.script for block in generator.BLOCKS.values()),
    ]
    for relative in sources:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(generator.ROOT / relative, target)
    workflow_dirs = []
    for name, source in (
        ("workflows", generator.DEFAULT_WORKFLOWS_DIR),
        ("examples", generator.DEFAULT_EXAMPLES_DIR),
    ):
        target_dir = root / name
        target_dir.mkdir()
        for path in source.glob("*.y*ml"):
            if "# lgtm-ci-inline:begin " in path.read_text(encoding="utf-8"):
                shutil.copy(path, target_dir / path.name)
        workflow_dirs.append(target_dir)
    assert_that(generator.sync(workflow_dirs, check=False, root=root)).is_equal_to(0)
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(0)
    return root, workflow_dirs


def _stale_installer(root: Path) -> None:
    """Move the central Trivy version so the generated installer is behind it."""
    pins = root / "scripts/ci/versions.env"
    text = pins.read_text(encoding="utf-8")
    stale = re.sub(
        r'^(\s*DEFAULT_TRIVY_VERSION=")[0-9.]+(")',
        r"\g<1>9.8.7\g<2>",
        text,
        flags=re.MULTILINE,
    )
    assert_that(stale).is_not_equal_to(text)
    pins.write_text(stale, encoding="utf-8")


def _drift_workflow(workflow_dirs: list[Path]) -> None:
    """Hand-edit one generated copy in a scanned workflow."""
    path = workflow_dirs[0] / DRIFTED_WORKFLOW
    text = path.read_text(encoding="utf-8")
    assert_that(text).contains("set -euo pipefail")
    path.write_text(text.replace("set -euo pipefail", "set -eu", 1), encoding="utf-8")


def test_check_reports_installer_and_workflow_drift_together(
    generator: ModuleType,
    tree: tuple[Path, list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One check run names a stale installer and a drifted workflow copy."""
    root, workflow_dirs = tree
    _stale_installer(root)
    _drift_workflow(workflow_dirs)
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err).contains(INSTALLER_MESSAGE, WORKFLOW_MESSAGE, DRIFTED_WORKFLOW)
    assert_that(err.count(INSTALLER_MESSAGE)).is_equal_to(1)
    assert_that(err.index(INSTALLER_MESSAGE)).is_less_than(err.index(WORKFLOW_MESSAGE))


def test_check_reports_a_missing_installer_without_a_traceback(
    generator: ModuleType,
    tree: tuple[Path, list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An absent installer is named in one line, although its block has no source."""
    root, workflow_dirs = tree
    (root / "scripts/ci/bootstrap/install-verified-trivy.sh").unlink()
    _drift_workflow(workflow_dirs)
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err.splitlines()).is_equal_to(
        [f"sync-inline-blocks: {INSTALLER_MESSAGE}"],
    )


def test_check_reports_a_stale_installer_alone(
    generator: ModuleType,
    tree: tuple[Path, list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A stale installer with in-sync workflows prints only the installer message."""
    root, workflow_dirs = tree
    _stale_installer(root)
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err.splitlines()).is_equal_to(
        [f"sync-inline-blocks: {INSTALLER_MESSAGE}"],
    )


def test_check_reports_a_drifted_workflow_alone(
    generator: ModuleType,
    tree: tuple[Path, list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A drifted workflow with a current installer never mentions the installer."""
    root, workflow_dirs = tree
    _drift_workflow(workflow_dirs)
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(1)
    err = capsys.readouterr().err
    assert_that(err).contains(WORKFLOW_MESSAGE, DRIFTED_WORKFLOW)
    assert_that(err).does_not_contain("Trivy installer")


def test_write_mode_regenerates_installer_and_workflows_silently(
    generator: ModuleType,
    tree: tuple[Path, list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Write mode fixes both kinds of drift and reports no problem."""
    root, workflow_dirs = tree
    _stale_installer(root)
    _drift_workflow(workflow_dirs)
    assert_that(generator.sync(workflow_dirs, check=False, root=root)).is_equal_to(0)
    captured = capsys.readouterr()
    assert_that(captured.err).is_empty()
    # The new installer also reaches every other copy of the Trivy block.
    lines = captured.out.splitlines()
    assert_that(lines).contains(f"updated {DRIFTED_WORKFLOW}")
    assert_that(all(line.startswith("updated ") for line in lines)).is_true()
    installer = root / "scripts/ci/bootstrap/install-verified-trivy.sh"
    assert_that(installer.read_text(encoding="utf-8")).contains("version=9.8.7")
    assert_that(generator.sync(workflow_dirs, check=True, root=root)).is_equal_to(0)
