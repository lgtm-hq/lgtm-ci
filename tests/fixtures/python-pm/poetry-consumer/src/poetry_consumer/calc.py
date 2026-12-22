# SPDX-License-Identifier: MIT
"""Code under test for the Poetry consumer fixture (#1982)."""


def add(left: int, right: int) -> int:
    """Return the sum of two integers.

    Args:
        left: First addend.
        right: Second addend.

    Returns:
        The sum.
    """
    return left + right
