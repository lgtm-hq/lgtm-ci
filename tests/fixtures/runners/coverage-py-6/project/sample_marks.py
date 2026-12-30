"""The sample module the fixtures of coverage.py 6 measure."""


def mark(points: int) -> str:
    """Return the mark for a number of points."""
    if points >= 50:
        return "passed"
    return "failed"


def unused(points: int) -> int:
    """Return twice the points; no test calls this."""
    return points * 2
