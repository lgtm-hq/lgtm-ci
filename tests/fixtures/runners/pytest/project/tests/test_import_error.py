"""A module pytest cannot import."""

import importlib

importlib.import_module("module_that_does_not_exist")


def test_never_collected() -> None:
    """Never collected."""
