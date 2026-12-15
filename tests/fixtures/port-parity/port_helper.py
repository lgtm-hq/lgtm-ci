# SPDX-License-Identifier: MIT
"""Sibling helper verifying Python ports can import beside their entry point."""

from pathlib import Path


def read_greeting(path: Path) -> str:
    """Return the trimmed greeting text from a fixture file."""
    return path.read_text(encoding="utf-8").strip()
