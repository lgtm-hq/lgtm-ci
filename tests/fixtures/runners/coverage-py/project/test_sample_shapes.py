"""The tests of the first shard of the coverage.py fixtures."""

from sample_shapes import area, scale


def test_area() -> None:
    """The area of a rectangle is width times height."""
    assert area(2, 3) == 6


def test_scale() -> None:
    """A value is scaled by its factor."""
    assert scale(2, 3) == 6
