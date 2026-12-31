"""Run the one function of this package and say how it went."""

from importlib import import_module

util = import_module("util")  # the util.py of this folder, as the package finds it
print("ok doubles" if util.double(2) == 4 else "not ok doubles")
