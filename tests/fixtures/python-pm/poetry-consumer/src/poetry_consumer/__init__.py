# SPDX-License-Identifier: MIT
"""Installable package of the Poetry consumer fixture (#1982).

poetry sync installs it into the Poetry environment; the suite imports it
from there, with no pythonpath pointing at the checkout.
"""
