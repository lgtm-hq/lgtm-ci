"""The tests of the second shard of the coverage.py fixtures."""

from sample_words import first, shout


def test_shout() -> None:
    """A word is shouted in capitals with a mark."""
    assert shout("hi") == "HI!"


def test_first() -> None:
    """The first word that is not empty is returned."""
    assert first(["", "a"]) == "a"
