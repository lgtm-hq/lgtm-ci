# SPDX-License-Identifier: MIT
"""Report setup shared by the ``format-security-comment.py`` test files.

``tests/python/security/test_format_security_comment.py`` and
``test_format_security_comment_expiry.py`` both write a one-result lintro
report into the workspace; the code lives here once. ``pythonpath`` in
``pyproject.toml`` puts ``tests/helpers`` on ``sys.path``.
"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS = "osv-results.json"


def write_result(workspace: Path, result: dict[str, object]) -> Path:
    """Write a one-result lintro report into the workspace.

    Args:
        workspace: Directory to write ``osv-results.json`` into.
        result: The ``osv_scanner`` result object without its ``tool`` key.

    Returns:
        The report path.
    """
    json_path = workspace / RESULTS
    json_path.write_text(
        json.dumps({"results": [{"tool": "osv_scanner", **result}]}),
        encoding="utf-8",
    )
    return json_path
