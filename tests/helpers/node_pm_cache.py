# SPDX-License-Identifier: MIT
"""Shared checks on the npm and pnpm dependency cache steps (#1982).

``tests/python/test_setup_node_package_manager.py`` reads the setup-node
action and ``tests/python/test_node_pm_cache_workflows.py`` the Node
reusables. Both restore the cache by its exact key and never prune the pnpm
store; this module holds that check so the suites do not carry copies of it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from assertpy import assert_that

EXACT_KEY_RESTORE = {
    "path": "${{ steps.pm-cache.outputs.path }}",
    "key": "${{ steps.pm-cache.outputs.key }}",
}


def assert_exact_key_restore_without_prune(
    restore: Mapping[str, Any],
    steps: Iterable[Mapping[str, Any]],
) -> None:
    """Check the restore reads the exact key only and no step prunes.

    A restore-keys prefix would bring back an entry for another lockfile, and
    with exact keys there is nothing for ``pnpm store prune`` to remove.

    Args:
        restore: The cache restore step.
        steps: Every step of the action or job.
    """
    assert_that(dict(restore["with"])).is_equal_to(EXACT_KEY_RESTORE)
    for step in steps:
        assert_that(step.get("env", {}).get("STEP")).is_not_equal_to("pnpm-prune")
        assert_that(step.get("run", "")).does_not_contain("prune")
