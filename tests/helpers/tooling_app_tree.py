# SPDX-License-Identifier: MIT
"""A scratch ``.github`` tree for the tooling App credential tests (#1622).

Shared by ``tests/python/test_tooling_app_*.py``. The tree holds copies of the
real ``checkout-and-harden`` composite and the real pilot reusable, so every
case starts from the generated blocks that ship.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = "scripts/ci/quality/validate_tooling_token.py"
PILOT = "reusable-semantic-pr-title.yml"
BOOTSTRAP = ROOT / "scripts" / "ci" / "bootstrap"
MINT_SOURCE = BOOTSTRAP / "tooling-app-mint.yml"
FLAGS_SOURCE = BOOTSTRAP / "tooling-app-flags.yml"
# The pilot's consumer values, as folded in the file.
REQUESTED_LINE = (
    "            ${{ (secrets.LGTM_CI_TOOLING_APP_CLIENT_ID != '' "
    "|| secrets.LGTM_CI_TOOLING_APP_PRIVATE_KEY != '')\n"
    "            && (steps.tooling-app-token.outputs.token || 'no-tooling-app-token')\n"
)
TOKEN_BLOCK = (
    "          token: >-\n"
    + REQUESTED_LINE
    + "            || secrets.LGTM_CI_TOOLING_TOKEN || github.token }}\n"
)
FORWARD_BLOCK = (
    "          tooling-token: >-\n"
    + REQUESTED_LINE
    + "            || secrets.LGTM_CI_TOOLING_TOKEN }}\n"
)


def workflow_files(directory: Path) -> list[Path]:
    """Return every workflow file GitHub reads in a directory."""
    return sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])


def is_mint(step: dict[str, Any]) -> bool:
    """Tell whether a step runs the minting action, as the runner resolves it.

    The runner splits the name on slashes and backslashes, drops empty
    segments, ignores letter case and reads what follows as a path.
    """
    name = str(step.get("uses", "")).partition("@")[0].replace("\\", "/").lower()
    segments = [part.strip() for part in name.split("/") if part.strip()]
    return segments[:2] == ["actions", "create-github-app-token"]


def source_uses_line() -> str:
    """Return the mint's ``uses:`` line, pin and version comment, from the source.

    Tests read pins from the files Renovate updates, never from a copy of
    their own, so a bump needs no test edit.
    """
    for line in MINT_SOURCE.read_text(encoding="utf-8").splitlines():
        if "uses: actions/create-github-app-token@" in line:
            return line.strip()
    raise AssertionError(f"no mint uses: line in {MINT_SOURCE}")


def scratch_tooling(root: Path, sync: ModuleType) -> None:
    """Copy every block source and pin source the validator reads (#1829).

    Args:
        root: The scratch tooling checkout to fill.
        sync: The loaded ``sync_inline_blocks`` module.
    """
    sources = {block.script for block in sync.BLOCKS.values()}
    sources |= set(sync.PROFILE_BLOCKS.values())
    sources |= {
        "scripts/ci/actions/validate-harden-runner-action-ref.sh",
        ".github/actions/checkout-and-harden/action.yml",
    }
    for source in sorted(sources):
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / source)


def accepted(action: str) -> str:
    """Return the commit the real tooling pins ``action`` at (#1829)."""
    commit = pinned(action).partition("@")[2]
    return commit


def pinned(action: str) -> str:
    """Return ``action@<sha>`` as the real pilot pins it."""
    pilot = (ROOT / ".github" / "workflows" / PILOT).read_text(encoding="utf-8")
    match = re.search(rf"uses: ({re.escape(action)}@[0-9a-f]{{40}})", pilot)
    if match is None:
        raise AssertionError(f"{action} is not pinned in {PILOT}")
    return match.group(1)


class Tree:
    """Scratch copies of the real composite and pilot, edited per case.

    Args:
        github: The scratch ``.github`` directory.
        validator: The loaded validator module.
    """

    def __init__(self, github: Path, validator: ModuleType) -> None:
        self.validator = validator
        self.github = github
        shutil.copytree(
            ROOT / ".github" / "actions" / "checkout-and-harden",
            github / "actions" / "checkout-and-harden",
        )
        (github / "workflows").mkdir()
        self.pilot = (ROOT / ".github" / "workflows" / PILOT).read_text(
            encoding="utf-8",
        )
        self.write(PILOT, self.pilot)

    def write(self, name: str, text: str) -> None:
        """Write one workflow under ``.github/workflows``."""
        (self.github / "workflows" / name).write_text(text, encoding="utf-8")

    def edit(self, old: str, new: str, count: int = 1) -> None:
        """Rewrite the pilot copy, failing when ``old`` is not in it."""
        assert_that(self.pilot).contains(old)
        self.pilot = self.pilot.replace(old, new, count)
        self.write(PILOT, self.pilot)

    def run(self) -> list[str]:
        """Return the rendered violations of the scratch tree."""
        directories = {
            "workflows_dir": self.github / "workflows",
            "actions_dir": self.github / "actions",
        }
        return [item.render() for item in self.validator.validate(**directories)[0]]

    def validated(self, scope: str = "tooling") -> tuple[list[str], list[Any]]:
        """Return the violations and noted pin differences in ``scope`` (#1829)."""
        notes: list[Any] = []
        found, _ = self.validator.validate(
            workflows_dir=self.github / "workflows",
            actions_dir=self.github / "actions",
            notes=notes,
            scope=scope,
        )
        return [item.render() for item in found], notes

    def findings(self) -> str:
        """Return the rendered violations as one text, for ``contains``."""
        return "\n".join(self.run())
