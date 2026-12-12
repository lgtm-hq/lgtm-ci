# SPDX-License-Identifier: MIT
"""The Python line length is the same in every place that sets it (#1845).

lintro passes ``enforce.line_length`` to black and ruff for both ``fmt`` and
``chk``; pyproject.toml carries the same number for a direct run of either
tool, for example in an editor. If one is edited alone, the formatter and the
checkers disagree again.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

REPO_ROOT = Path(__file__).resolve().parents[2]


def _settings() -> dict[str, Any]:
    """Return every Python line-length setting, keyed by where it is set."""
    with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
        tool = tomllib.load(handle)["tool"]
    lintro = yaml.safe_load(
        (REPO_ROOT / ".lintro-config.yaml").read_text(encoding="utf-8"),
    )
    return {
        ".lintro-config.yaml enforce.line_length": lintro["enforce"]["line_length"],
        "pyproject.toml [tool.ruff] line-length": tool["ruff"]["line-length"],
        "pyproject.toml [tool.black] line-length": tool["black"]["line-length"],
    }


def test_every_python_line_length_setting_is_the_same() -> None:
    """The three settings hold one value, so fmt and chk cannot disagree."""
    settings = _settings()

    assert_that(set(settings.values())).described_as(str(settings)).is_length(1)
