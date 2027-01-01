# SPDX-License-Identifier: MIT
"""``require_success: false`` in a bundle manifest takes the report of a failed run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

BUNDLE = (
    Path(__file__).resolve().parents[2]
    / "scripts/ci/actions/bundle-workflow-artifacts.sh"
)
SHA = "c" * 40
OWN = {"id": 1, "full_name": "octo-org/site"}
#: GitHub: one run that failed and has uploaded its report all the same.
RUN = {
    "id": 5,
    "name": "Tests",
    "path": ".github/workflows/tests.yml",
    "event": "push",
    "conclusion": "failure",
    "head_branch": "main",
    "head_sha": SHA,
    "repository": OWN,
    "head_repository": OWN,
}
REPORT = {"id": 9, "name": "html", "expired": False}
GH = """#!{python}
import json, sys
from pathlib import Path

asked = next((word for word in sys.argv if word.startswith("repos/")), "")
if asked.endswith("/zip"):
    sys.stdout.buffer.write(Path(__file__).with_name("report.zip").read_bytes())
elif "/artifacts" in asked:
    print(json.dumps({{"artifacts": [{report}]}}))
else:
    runs = [] if "event=" in asked and "event=push" not in asked else [{run}]
    print(json.dumps({{"workflow_runs": runs, "workflows": []}}))
"""


@pytest.mark.parametrize(
    ("entry", "taken"),
    [
        ({"require_success": False}, True),
        ({"require_success": True}, False),
        ({"require_success": None}, False),
        ({}, False),
    ],
)
def test_a_failed_run_gives_its_report_only_when_the_manifest_says_so(
    tmp_path: Path, entry: dict[str, Any], taken: bool
) -> None:
    """Without the setting a run has to be successful, as documented."""
    program = tmp_path / "gh"
    program.write_text(GH.format(python=sys.executable, run=RUN, report=REPORT))
    program.chmod(0o755)
    with zipfile.ZipFile(tmp_path / "report.zip", "w") as archive:
        archive.writestr("index.html", "a report")
    bundle = {"workflow": "Tests", "artifact": "html", "dest": "coverage"} | entry
    site = tmp_path / "site"
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
        "COMMIT_SHA": SHA,
        "SITE_ROOT": str(site),
        "GITHUB_REPOSITORY": "octo-org/site",
        "GITHUB_REPOSITORY_ID": "1",
        "ARTIFACT_BUNDLE_MANIFEST": json.dumps({"bundles": [bundle]}),
    }
    done = subprocess.run(
        ["bash", str(BUNDLE)], env=env, check=False, capture_output=True, text=True
    )
    assert_that(done.returncode).described_as(done.stderr + done.stdout).is_zero()
    assert_that((site / "coverage/index.html").is_file()).is_equal_to(taken)
