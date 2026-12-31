"""A check with two arms; each shard of a run takes one of them."""


def pick(first: bool) -> int:
    """Return 1 for the first arm and 2 for the other."""
    if first:
        return 1
    return 2
