# SPDX-License-Identifier: MIT
"""Check the copyable caller and generated stable component table in the README."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[3]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_quick_start_is_a_complete_pinned_caller() -> None:
    """The first example runs on pull requests and uses the lint starter's pin."""
    before, _, example = README.partition("```yaml\n")
    snippet = example.partition("```")[0]
    assert_that(len(before.splitlines())).is_less_than(40)
    workflow = yaml.load(snippet, Loader=yaml.BaseLoader)
    assert_that(workflow["on"]).contains("pull_request")
    starter = (ROOT / "examples/ci-quality-only.yml").read_text(encoding="utf-8")
    pin = workflow["jobs"]["quality"]["uses"]
    assert_that(pin).matches(r"^.+@[0-9a-f]{40}$")
    assert_that(starter).contains(f"uses: {pin} # v")


def test_renovate_finds_the_quick_start_pin() -> None:
    """Renovate can update both parts of the README pin with the other docs."""
    config = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))
    manager = next(
        item
        for item in config["customManagers"]
        if item.get("depNameTemplate") == "lgtm-hq/lgtm-ci"
    )
    paths = manager["managerFilePatterns"]
    assert_that(any(re.search(path[1:-1], "README.md") for path in paths)).is_true()
    # Translate Renovate's named captures to Python syntax.
    matches = [
        match.groupdict()
        for pattern in manager["matchStrings"]
        for match in re.finditer(pattern.replace("(?<", "(?P<"), README)
    ]
    assert_that(matches).is_length(1)
    assert_that(matches[0]).contains("currentDigest", "currentValue")


def test_index_groups_every_stable_entry_once_by_task() -> None:
    """The two-column table groups stable workflows and actions without omissions."""
    catalog = yaml.safe_load((ROOT / "catalog/catalog.yml").read_text(encoding="utf-8"))
    expected = [e["id"] for e in catalog["entries"] if e["tier"] == "stable"]
    block = README.partition("<!-- BEGIN catalog-index:")[2]
    index = block.partition("<!-- END catalog-index")[0]
    rows = [line for line in index.splitlines() if line.startswith("|")]
    for row in rows:
        assert_that(row.count("|")).is_equal_to(3)
    assert_that(index).does_not_contain("| Other |")
    links = re.findall(r"\[`([\w-]+)`\]\(docs/catalog\.md#\1\)", "\n".join(rows))
    assert_that(sorted(links)).is_equal_to(sorted(expected))
