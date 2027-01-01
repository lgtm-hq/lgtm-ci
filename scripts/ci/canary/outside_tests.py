#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Hold the catalog's ``outside-test`` names to the outside test project (#2206).

Reads the workflows on the default branch of the catalog's ``fixture-repository``
in one request, and fails when an entry names one that is missing, is meant to fail,
or does not use the entry. The rules are in ``scripts/ci/catalog/outside_test.py``.

An entry without a workflow that one of them calls is only a notice. When the test
project cannot be read the check fails: nothing was compared.

Environment variables:
    GH_TOKEN  a token that may read public repositories
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [
    str(REPO_ROOT / "scripts/ci" / name) for name in ("catalog", "lib", "lib/github")
]
catalog_lib = importlib.import_module("catalog_lib")
outside_test = importlib.import_module("outside_test")
commands = importlib.import_module("workflow_command")
launcher = importlib.import_module("gh_launcher").launcher

QUERY = """query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    object(expression: "HEAD:.github/workflows") {
      ... on Tree { entries { name object { ... on Blob { text isTruncated } } } }
    }
  }
}"""
ATTEMPTS = 3
WAIT_SECONDS = 5


def ask(repository: str) -> Any:
    """Return GitHub's answer about the workflows of a repository."""
    owner, name = repository.split("/")
    words = [launcher(), "api", "graphql", "-f", f"query={QUERY}"]
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [*words, "-f", f"owner={owner}", "-f", f"name={name}"],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return json.loads(result.stdout)


def workflows(repository: str) -> dict[str, str]:
    """Return the name and text of every workflow of a repository.

    Raises:
        ValueError: The answer holds no workflow, or one that is not whole.
    """
    for attempt in range(1, ATTEMPTS + 1):
        try:
            answer = ask(repository)
            break
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if attempt == ATTEMPTS:
                raise ValueError(commands.request_error(exc)) from exc
            time.sleep(WAIT_SECONDS)
    tree = ((answer.get("data") or {}).get("repository") or {}).get("object") or {}
    found = {}
    for entry in tree.get("entries", []):
        blob = entry.get("object") or {}
        if not entry["name"].endswith(".yml"):
            continue
        if blob.get("isTruncated") or not isinstance(blob.get("text"), str):
            raise ValueError(f"{entry['name']} did not arrive whole")
        try:
            catalog_lib.yaml.safe_load(blob["text"])
        except catalog_lib.yaml.YAMLError as exc:
            raise ValueError(f"{entry['name']} is no YAML ({exc})") from exc
        found[entry["name"]] = blob["text"]
    if not found:
        raise ValueError("it has no workflow")
    return found


def main() -> int:
    """Compare the catalog with the test project and print what differs."""
    report = catalog_lib.Report()
    advice = f"Correct `{outside_test.FIELD}` in {catalog_lib.CATALOG}."
    catalog = catalog_lib.load_catalog(path=REPO_ROOT / catalog_lib.CATALOG_RELPATH)
    fixture, entries = catalog["fixture-repository"], catalog["entries"]
    outside_test.check_field(report=report, entries=entries)
    if not report.errors:
        try:
            files = workflows(fixture)
            outside_test.against(report, entries, REPO_ROOT, files)
        except ValueError as exc:
            report.errors.append(f"cannot compare with {fixture}: {exc}")
            advice = (
                "Nothing was compared. Run the job again, and see whether the "
                "project can be read."
            )
    for level, found in (("error", report.errors), ("notice", report.notices)):
        for line in found:
            text = commands.escape_command_data(line)
            print(f"::{level} title=outside tests::{text}")
    if report.errors:
        print(advice)
        return 1
    print(f"{len(entries)} entries agree with {len(files)} workflows of {fixture}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
