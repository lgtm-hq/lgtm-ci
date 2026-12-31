"""A module that fails to load with one error after another."""

try:
    raise KeyError("no such setting")
except KeyError as error:
    raise RuntimeError("the settings are broken") from error
