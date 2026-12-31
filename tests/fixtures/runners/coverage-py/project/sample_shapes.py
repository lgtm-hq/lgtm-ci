"""The first sample module the coverage.py fixtures measure."""


def area(width: int, height: int) -> int:
    """Return the area of a rectangle; a negative side makes it zero."""
    if width < 0 or height < 0:
        return 0
    return width * height


def scale(value: int, factor: int) -> int:
    """Return the value scaled; the guard is left out of the measurement."""
    if factor == 0:  # pragma: no cover
        raise ValueError("factor is zero")
    return value * factor


def unused(value: int) -> int:
    """Return twice the value; no test calls this."""
    return value * 2
