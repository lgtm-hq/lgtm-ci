# SPDX-License-Identifier: MIT
"""Suite of the Poetry consumer fixture's extra "ordering" (#2004).

It imports sortedcontainers through the fixture's package, so it passes only
in an environment installed with the extra.
"""

from poetry_consumer.ordering import ordered


def test_ordered() -> None:
    """The extra's package is importable and orders the values."""
    assert ordered([3, 1, 2]) == [1, 2, 3]
