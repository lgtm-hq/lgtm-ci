"""A module with a class: both docstrings ran, and neither is a statement."""


class Card:
    """A card that is worth some points."""

    points = 2

    def doubled(self) -> int:
        """Return twice the points."""
        return self.points * 2

    def unused(self) -> int:
        """Return the points; no test calls this."""
        return self.points
