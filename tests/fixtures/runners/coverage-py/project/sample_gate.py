"""A check that is always true in the tests, and says so to coverage.py."""


def opened(key: str) -> str:
    """Return what a key opens."""
    doors = ["the hall"]
    if key:  # pragma: no branch
        doors.append("the vault")
    return ", ".join(doors)


def unused() -> int:
    """Return nothing useful; no test calls this."""
    return 0
