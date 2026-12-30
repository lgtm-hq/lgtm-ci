"""Load the module of this package without calling its function."""

from importlib import import_module

util = import_module("util")  # the util.py of this folder, as the package finds it
print("ok loads" if callable(util.half) else "not ok loads")
