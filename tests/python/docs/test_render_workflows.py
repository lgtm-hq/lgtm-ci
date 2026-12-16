# SPDX-License-Identifier: MIT
"""Workflow reference generation and the Doc Pins drift gate."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from assertpy import assert_that

SCRIPT = "scripts/ci/docs/render_workflows.py"
ROOT = Path(__file__).resolve().parents[3]
SOURCE = ".github/workflows/reusable-example.yml"
OUTPUT = "docs/reference/reusable-example.md"
TOPIC = "docs/guides/example.md"
WORKFLOW = """\
on:
  workflow_call:
    inputs:
      message:
        type: string
        required: true
        description: |-
          A <value> and [link](bad)
          on two lines
      enabled: {type: boolean, default: false}
      attempts: {type: number, default: 0}
      label: {type: string, default: ""}
      flag: {type: string, default: "yes"}
    secrets:
      ACCESS: {required: true}
    outputs:
      status:
        description: Final verdict
        value: ${{ jobs.private.outputs.hidden }}
"""


@pytest.fixture(name="renderer", scope="module")
def fixture_renderer(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the CLI with the repository script fixture."""
    return load_script(SCRIPT)


@pytest.fixture(name="repo")
def fixture_repo(tmp_path: Path, renderer: ModuleType) -> Path:
    """Build a minimal source tree with an independently editable guide."""
    for name in (".github/workflows", "docs/guides", "scripts/ci/lib"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / SOURCE).write_text(WORKFLOW)
    (tmp_path / ".github/workflows/reusable-validate.yml").write_text(
        "on: {workflow_call: {}}\njobs:\n  example:\n    steps:\n"
        "      - name: Harden runner\n        uses: step-security/harden-runner@abc\n",
    )
    (tmp_path / "scripts/ci/lib/standard-runner.sh").write_text(
        'STANDARD_RUNNER="ubuntu-26.04"\n',
    )
    (tmp_path / TOPIC).write_text(
        "# Caller\n\nUse `reusable-example.yml`.\n\n## Details (#12)\n\n"
        "```yaml\n# Ignore me\n```\n",
    )
    assert_that(renderer.main(["--repo-root", str(tmp_path), "--write"])).is_zero()
    return tmp_path


def test_workflow_interface_and_navigation(repo: Path) -> None:
    """Keep scalar types, empty defaults, descriptions and public names distinct."""
    text = (repo / OUTPUT).read_text()
    assert_that(text).contains(
        "`message` (string, required)",
        r"A &lt;value&gt; and \[link\](bad) on two lines",
        "boolean, optional, default `false`",
        "number, optional, default `0`",
        'string, optional, default `""`',
        'string, optional, default `"yes"`',
        "`ACCESS` (required)",
        "`status` — Final verdict",
        "[Caller](../guides/example.md)",
    ).does_not_contain("jobs.private")
    assert_that((repo / TOPIC).read_text()).contains("../reference/reusable-example.md")
    index = (repo / "docs/reusable-workflows.md").read_text()
    assert_that(index).contains("guides/example.md#details-12").does_not_contain(
        "Ignore me",
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("type: number", "type: string"),
        ("default: false", "default: true"),
        ("required: true", "required: false"),
        ("ACCESS:", "OTHER:"),
        ("Final verdict", "Changed verdict"),
    ],
)
def test_call_drift_is_read_only_until_write(
    renderer: ModuleType, repo: Path, before: str, after: str
) -> None:
    """Changing any caller-facing section fails check until regeneration."""
    args = ["--repo-root", str(repo)]
    page = repo / OUTPUT
    original = page.read_bytes()
    assert_that(renderer.main([*args, "--check"])).is_zero()
    (repo / SOURCE).write_text(WORKFLOW.replace(before, after))
    assert_that(renderer.main([*args, "--check"])).is_equal_to(1)
    assert_that(page.read_bytes()).is_equal_to(original)
    assert_that(renderer.main([*args, "--write"])).is_zero()
    assert_that(page.read_bytes()).is_not_equal_to(original)
    assert_that(renderer.main([*args, "--check"])).is_zero()


def test_missing_stale_and_extra_pages(renderer: ModuleType, repo: Path) -> None:
    """Repair output drift and prune obsolete generated pages only."""
    args = ["--repo-root", str(repo)]
    page = repo / OUTPUT
    snapshot = page.read_bytes()
    page.unlink()
    assert_that(renderer.main([*args, "--check"])).is_equal_to(1)
    assert_that(page.exists()).is_false()
    page.write_text("manual edit")
    assert_that(renderer.main([*args, "--check"])).is_equal_to(1)
    assert_that(renderer.main([*args, "--write"])).is_zero()
    assert_that(page.read_bytes()).is_equal_to(snapshot)
    note = page.with_name("notes.md")
    note.write_text("Unrelated")
    (repo / SOURCE).unlink()
    assert_that(renderer.main([*args, "--check"])).is_equal_to(1)
    assert_that(page.exists()).is_true()
    assert_that(renderer.main([*args, "--write"])).is_zero()
    assert_that(page.exists()).is_false()
    assert_that(note.read_text()).is_equal_to("Unrelated")
    assert_that((repo / TOPIC).read_text()).does_not_contain("../reference/")


def test_refuse_oversize_or_damaged_topic(renderer: ModuleType, repo: Path) -> None:
    """Fail before overwriting a damaged source or publishing a long topic."""
    guide = repo / TOPIC
    original = guide.read_text()
    guide.write_text(original.replace(renderer.END, ""))
    with pytest.raises(ValueError, match="markers"):
        renderer.render(repo)
    guide.write_text(original.replace("Use ", "line\n" * 400))
    with pytest.raises(ValueError, match="400 lines"):
        renderer.render(repo)


def test_ci_runs_workflow_doc_check() -> None:
    """Keep the drift check in the existing validation job."""
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = ci["jobs"]["doc-pins"]["with"]
    assert_that(job["setup-commands"]).is_equal_to(f"python3 {SCRIPT} --check")
    assert_that(job["script"]).is_equal_to("scripts/ci/docs/validate-doc-pins.py")


def test_legacy_deep_links_reach_topics(renderer: ModuleType) -> None:
    """Retain the fragments used by callers, the README and release instructions."""
    docs = ROOT / "docs"
    sources = [ROOT / "README.md", ROOT / "AGENTS.md", *docs.rglob("*.md")]
    links = re.compile(r"(workflow-contract|reusable-workflows)\.md#([\w-]+)")
    referenced = {
        match
        for source in sources
        for match in links.findall(source.read_text(encoding="utf-8"))
    }
    # Workflow annotations and upgrade notes also point at these URLs.
    referenced.update(
        {
            ("workflow-contract", "reserved-tooling-path"),
            ("workflow-contract", "egress-opt-out-variable"),
            ("workflow-contract", "egress-presets"),
            ("workflow-contract", "version-pr-live-state"),
            ("reusable-workflows", "release-window"),
        },
    )
    destinations = set()
    for name in ("workflow-contract", "reusable-workflows"):
        index = (docs / f"{name}.md").read_text(encoding="utf-8")
        for heading in renderer.HEADING.findall(index):
            link = re.fullmatch(r"\[(.+?)\]\((.+?)\)", heading)
            if not link:
                destinations.add((name, renderer.slug(heading)))
                continue
            heading, target = link.groups()
            path, _, fragment = target.partition("#")
            topic = (docs / path).read_text(encoding="utf-8")
            if fragment:
                titles = renderer.HEADING.findall(topic)
                assert_that([renderer.slug(title) for title in titles]).contains(
                    fragment,
                )
            destinations.add((name, renderer.slug(heading)))
    assert_that(sorted(referenced - destinations)).is_empty()
