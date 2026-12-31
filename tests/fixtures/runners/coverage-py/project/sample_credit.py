"""Three checks of one flag; the first is marked as never false."""


def total(flag: bool) -> int:
    """Return what the three checks add up to."""
    found = 0
    if flag:  # pragma: no branch
        found += 1
    if flag:
        found += 2
    if flag:
        found += 4
    return found
