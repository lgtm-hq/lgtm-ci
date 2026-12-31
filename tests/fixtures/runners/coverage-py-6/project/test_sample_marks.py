"""The tests the fixtures of coverage.py 6 run."""

import unittest

from sample_marks import mark


class MarkTest(unittest.TestCase):
    """Half of the marks are given."""

    def test_enough_points_pass(self) -> None:
        """Fifty points are enough."""
        self.assertEqual(mark(50), "passed")

    def test_more_points_pass(self) -> None:
        """Ninety points are enough too."""
        self.assertEqual(mark(90), "passed")
