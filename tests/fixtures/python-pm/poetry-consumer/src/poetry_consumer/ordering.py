# SPDX-License-Identifier: MIT
"""Code that needs the fixture's extra "ordering" (#2004).

sortedcontainers is installed only when the caller's extras input names
"ordering", so importing this module fails without it.
"""

# The extra's package is in the fixture's Poetry environment only, never in
# the one this repository is linted from.
from sortedcontainers import SortedList  # pylint: disable=import-error


def ordered(values: list[int]) -> list[int]:
    """Return the values in ascending order.

    Args:
        values: The integers to order.

    Returns:
        A new list, smallest first.
    """
    return list(SortedList(values))
