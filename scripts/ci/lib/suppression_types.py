# SPDX-License-Identifier: MIT
"""Result types and errors of the suppression rules (``suppression_rules.py``).

Kept apart so the rules module stays within the module-length limit; callers
import these names from ``suppression_rules``, which re-exports them.
Standard library only, loaded under ``python3 -I`` through a ``sys.path``
fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple


class SuppressionRulesError(Exception):
    """The rules cannot be applied; the message is one printable line."""


class SuppressionFileError(SuppressionRulesError):
    """The suppression file cannot be read or is not an array of tables."""


class CheckNowError(SuppressionRulesError):
    """``CHECK_NOW`` is not one instant as ``YYYY-MM-DDTHH:MM:SSZ``."""


@dataclass(frozen=True)
class SuppressionEntry:
    """A single understood [[IgnoredVulns]] entry from .osv-scanner.toml."""

    id: str
    ignore_until: date | None
    reason: str
    effective_until: date | None = None


@dataclass(frozen=True)
class Classification:
    """Result of classifying suppressions into their handling categories.

    Attributes:
        active: IDs whose vulnerability is still present and not expired.
        stale: IDs whose vulnerability is resolved (safe to auto-remove).
        expired: IDs past their timebox (flag for manual review).
        expired_until: Map of expired ID to its ISO timebox.
        not_understood: One printable description per entry left alone.
        scan_checked: Whether a probe run was checked (``PROBE_EXIT`` and
            ``PROBE_STDERR_FILE``); ``--stale-json`` refuses anything else.
        held_back: IDs never reported stale because an entry that might
            carry them is not understood.
    """

    active: list[str]
    stale: list[str]
    expired: list[str]
    expired_until: dict[str, str]
    not_understood: list[str] = field(default_factory=list)
    scan_checked: bool = False
    held_back: list[str] = field(default_factory=list)


class Suppressions(NamedTuple):
    """What the suppression file holds, as far as it is understood."""

    entries: list[SuppressionEntry]
    held_back: set[str]
    not_understood: list[str]
    #: 1-based positions in ``IgnoredVulns`` of the entries not understood.
    not_understood_entries: frozenset[int] = frozenset()


class Classified(NamedTuple):
    """A classification and the warnings its caller prints, in order."""

    classification: Classification
    warnings: list[str]
    #: 1-based positions in ``IgnoredVulns`` of the entries not understood.
    not_understood_entries: frozenset[int] = frozenset()
