"""The test of the module with a class that coverage.py 6 measures."""

import unittest

from sample_cards import Card


class CardTest(unittest.TestCase):
    """One of the two methods is called."""

    def test_points_are_doubled(self) -> None:
        """Two points become four."""
        self.assertEqual(Card().doubled(), 4)
