# SPDX-License-Identifier: MIT
"""Share parsing work across workflow tests without sharing mutable fixtures."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from typing import Any

import yaml


@lru_cache(maxsize=512)
def _parse(source: str | bytes) -> Any:
    """Cache by content so edited workflows and rendered profiles stay distinct."""
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(source, Loader=loader)


def workflow_document(source: str | bytes) -> Any:
    """Give each test an independent tree, even when it edits nested steps."""
    return deepcopy(_parse(source))
