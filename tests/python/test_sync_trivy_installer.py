# SPDX-License-Identifier: MIT
"""Central supplier pins generate a self-contained workflow-owned installer."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that


@pytest.fixture(name="generator")
def installer_generator(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the real inline generator without executing an installer."""
    return load_script("scripts/ci/bootstrap/sync_inline_blocks.py")


@pytest.fixture(name="root")
def scratch_root(generator: ModuleType, tmp_path: Path) -> Path:
    """Use synthetic central pins and the real template in an isolated tree."""
    bootstrap = tmp_path / "scripts/ci/bootstrap"
    bootstrap.mkdir(parents=True)
    template = "scripts/ci/bootstrap/install-verified-trivy.sh.in"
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
    assert_that(text).does_not_contain("@DEFAULT_TRIVY_", "source ", "DEFAULT_TRIVY_")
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


def test_workflow_check_rejects_drifted_installer_first(
    generator: ModuleType, root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The normal workflow check detects missing or stale installer generation."""
    assert_that(generator.sync([], check=True, root=root)).is_equal_to(1)
    assert_that(capsys.readouterr().err).contains("generated Trivy installer differs")
