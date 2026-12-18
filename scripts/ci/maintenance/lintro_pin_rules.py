# SPDX-License-Identifier: MIT
"""What counts as a lintro pin, and which ones need no Renovate manager (#1943).

Data for ``check-lintro-pins.py``: the pin shapes it searches for, the paths it
skips, the pyproject.toml tables Renovate's pep621 manager reads, and the
allowlist of pins nobody bumps. Standard library only.
"""

from __future__ import annotations

import re
from enum import StrEnum, auto


class PinKind(StrEnum):
    """Shape of a lintro pin."""

    PYPI = auto()
    ASSIGNMENT = auto()
    INPUT = auto()
    FLAG = auto()
    IMAGE = auto()


# X.Y or X.Y.Z, optionally v-prefixed, not followed by more version text.
VERSION = r"v?\d+\.\d+(?:\.\d+)?(?!\.?\w)"
# A pin value: a quoted or bare version literal, optionally behind shell
# defaults (${A:-X}, ${A:=X}, nested ${A:-${B:-X}}) or an Actions expression
# fallback (${{ a || 'X' }}). Anything else, such as ${{ matrix.python-3.14 }},
# is not a pin.
VALUE = r"[\"']?(?:(?:\$\{\w+:?[-=])+|\$\{\{[^}\n]*?\|\|[ \t]*[\"'])?" + VERSION
DIGEST_REF = r"@sha256:[0-9a-f]{64}"
IMAGE_TAG = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
PIN_PATTERNS: tuple[tuple[PinKind, re.Pattern[str]], ...] = (
    # lintro==X.Y.Z, lintro[ai]>=X.Y, lintro~=X.Y, lintro@X.Y.Z (uvx, uv tool)
    (
        PinKind.PYPI,
        re.compile(
            rf"(?<![\w-])lintro(?:\[[^\]\n]*\])?\s*(?:===?|~=|!=|>=|<=|>|<|@)\s*{VERSION}",
        ),
    ),
    # DEFAULT_LINTRO_VERSION="X", lintro_version=X, "lintro_version": "X",
    # LINTRO_VERSION="${LINTRO_VERSION:-X}", ${LINTRO_VERSION:=X},
    # LINTRO_VERSION: ${{ a || 'X' }}
    (
        PinKind.ASSIGNMENT,
        re.compile(
            rf"(?<![\w-])[\"']?\w*lintro_version[\"']?[ \t]*(?::?[-=]|:)[ \t]*{VALUE}",
            re.IGNORECASE,
        ),
    ),
    # lintro-version: "X" or ${{ inputs.lintro-version || 'X' }} (with: value or
    # an inline input default)
    (PinKind.INPUT, re.compile(rf"(?<![\w-])lintro-version:[ \t]*{VALUE}")),
    # lintro-version: input block whose own default: "X" sits a few lines below.
    # Only a default: at the input's direct child indent counts; a default:
    # inside a description block or a deeper mapping does not.
    (
        PinKind.INPUT,
        re.compile(
            r"^(?P<ind>[ \t]*)lintro-version:[ \t]*(?:#[^\n]*)?\n"
            r"(?:[ \t]*\n)*"
            r"(?=(?P<child>(?P=ind)[ \t]+)\S)"
            r"(?:(?P=child)(?!default:)\S[^\n]*\n|(?P=child)[ \t]+[^\n]*\n|[ \t]*\n)*?"
            rf"(?P=child)default:[ \t]*{VALUE}",
            re.MULTILINE,
        ),
    ),
    # --lintro-version X / --lintro-version=X (a CLI flag in a script)
    (PinKind.FLAG, re.compile(rf"--lintro-version(?:=|[ \t]+){VALUE}")),
    # ghcr.io/lgtm-hq/py-lintro@sha256:<hex>, py-lintro:<any tag>, or tag@digest
    (
        PinKind.IMAGE,
        re.compile(rf"py-lintro(?::{IMAGE_TAG}(?:{DIGEST_REF})?|{DIGEST_REF})"),
    ),
)
DIGEST = re.compile(r"py-lintro(?::[^@\s]+)?@(sha256:[0-9a-f]{64})")

# Paths Renovate never scans (tests/ is in renovate.json ignorePaths), that
# record history rather than pin anything, or that hold this check's own
# allowlist text.
EXCLUDED_PREFIXES: tuple[str, ...] = ("tests/", ".git/")
EXCLUDED_FILES: frozenset[str] = frozenset(
    {
        "uv.lock",
        "CHANGELOG.md",
        "scripts/ci/maintenance/check-lintro-pins.py",
        "scripts/ci/maintenance/lintro_pin_rules.py",
    },
)
SKIPPED_DIRS: frozenset[str] = frozenset(
    {".git", "node_modules", ".venv", "dist", ".astro", "__pycache__"},
)

# pyproject.toml tables whose requirement strings Renovate's pep621 manager
# updates. A lintro pin anywhere else in the file (a comment, [tool.*]) is not.
PEP621_FILE = "pyproject.toml"
PEP621_TABLES: frozenset[str] = frozenset(
    {"project", "project.optional-dependencies", "dependency-groups"},
)
TABLE_HEADER = re.compile(r"^[ \t]*\[\[?[ \t]*([^\]\n]+?)[ \t]*\]\]?", re.MULTILINE)

# (path, kind, exact pin text) -> reason. Keep this short; every entry is a
# pin nobody bumps. Keyed on the text so a new pin in the same file still fails.
ILLUSTRATIVE = "illustrative validate-lintro-version output; no workflow reads it"
FEATURE_FLOOR = "docstring naming the lintro release a parsed field first appeared in"
ALLOWLIST: dict[tuple[str, PinKind, str], str] = {
    ("docs/workflows/testing.md", PinKind.PYPI, "lintro==0.184.1"): ILLUSTRATIVE,
    ("docs/workflows/testing.md", PinKind.PYPI, "lintro==0.184.2"): ILLUSTRATIVE,
    (
        "scripts/ci/actions/classify-lint-timeout.py",
        PinKind.PYPI,
        "lintro >= 0.93.0",
    ): FEATURE_FLOOR,
    (
        "scripts/ci/security/format-security-comment.py",
        PinKind.PYPI,
        "lintro >= 0.94",
    ): FEATURE_FLOOR,
}
