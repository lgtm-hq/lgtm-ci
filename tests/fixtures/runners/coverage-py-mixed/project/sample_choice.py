"""One function with a check; two versions of coverage.py measure it."""


def choose(first: bool) -> int:
    """Return 1 for the first way and 2 for the other."""
    if first:
        return 1
    return 2
