# SPDX-License-Identifier: MIT
"""``sync_workflow_presets.py`` keeps every embedded preset map current (#913, #1623).

Each marker workflow embeds exactly the presets its
``# lgtm-ci-egress-accepts:`` declaration names, rendered from
``scripts/ci/egress/presets.yml``. The declaration must equal the presets the
workflow selects or defaults to, and the preset input descriptions must name
it. These tests run the sync tool on the real workflows and on scratch
copies, and pin its parsing of inputs, selectors and declarations.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from assertpy import assert_that
from egress_preset_support import (
    BEGIN_MARK,
    END_MARK,
    HOOK_APPROVED_KEY,
    MAP_KEY,
    PRESETS_YML,
    ROOT,
    STORAGE_KEY,
    STORAGE_PRESETS_KEY,
    SYNC_PY,
    WORKFLOWS,
    embedded_block,
    input_default,
    marked_workflows,
    run_cli,
    sync,
    workflow_values,
)

PYTHON_WORKFLOW = "reusable-test-python.yml"
RERUN = "run: uv run python scripts/ci/egress/sync_workflow_presets.py"


def run_sync(
    workflows: Path, *args: str, **seams: str
) -> subprocess.CompletedProcess[str]:
    """Run the sync tool on one workflows directory of this repository."""
    completed: subprocess.CompletedProcess[str] = run_cli(
        SYNC_PY, *args, REPO_ROOT=str(ROOT), WORKFLOWS_DIR=str(workflows), **seams
    )
    return completed


def scratch_copy(tmp_path: Path, name: str, old: str = "", new: str = "") -> Path:
    """Copy one workflow into a scratch directory, replacing ``old`` once."""
    directory = tmp_path / "workflows"
    directory.mkdir(exist_ok=True)
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    if old:
        assert_that(text).contains(old)
        text = text.replace(old, new, 1)
    (directory / name).write_text(text, encoding="utf-8")
    return directory


def scratch_workflow(tmp_path: Path, accepts: str, default: str, body: str) -> Path:
    """Write one marker workflow whose egress-preset defaults to ``default``."""
    directory = tmp_path / "workflows"
    directory.mkdir(exist_ok=True)
    described = accepts.replace(",", ", ")
    (directory / "reusable-x.yml").write_text(
        "on:\n  workflow_call:\n    inputs:\n      egress-preset:\n"
        f"        description: Accepted presets: {described}.\n"
        f'        default: "{default}"\n'
        f"env:\n  # lgtm-ci-egress-accepts: {accepts}\n"
        f"  {BEGIN_MARK}\n  {END_MARK}\n{body}",
        encoding="utf-8",
    )
    return directory


def test_check_passes_on_the_repository() -> None:
    """Every marker workflow and presets.json are current."""
    checked = run_cli(SYNC_PY, "--check")
    assert_that(checked.returncode).described_as(checked.stderr).is_equal_to(0)
    assert_that(checked.stdout + checked.stderr).is_empty()


def test_check_detects_a_drifted_copy_and_write_restores_it(tmp_path: Path) -> None:
    """A dropped host fails --check by name; a plain run renders it back."""
    directory = scratch_copy(
        tmp_path, PYTHON_WORKFLOW, " files.pythonhosted.org:443", ""
    )
    before = (directory / PYTHON_WORKFLOW).read_text(encoding="utf-8")
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        "sync_workflow_presets.py: embedded preset map differs from"
        f" scripts/ci/egress/presets.yml in: {PYTHON_WORKFLOW}",
        RERUN,
    )
    assert_that((directory / PYTHON_WORKFLOW).read_text("utf-8")).is_equal_to(before)
    written = run_sync(directory)
    assert_that(written.returncode).described_as(written.stderr).is_equal_to(0)
    assert_that(written.stdout).is_equal_to(f"updated {PYTHON_WORKFLOW}\n")
    assert_that((directory / PYTHON_WORKFLOW).read_bytes()).is_equal_to(
        (WORKFLOWS / PYTHON_WORKFLOW).read_bytes(),
    )


def test_check_flags_a_reusable_without_the_markers(tmp_path: Path) -> None:
    """A reusable without the markers is named; another workflow is skipped."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    stub = "name: x\non:\n  workflow_call:\njobs: {}\n"
    (directory / "reusable-x.yml").write_text(stub, encoding="utf-8")
    (directory / "caller.yml").write_text(stub, encoding="utf-8")
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).is_equal_to(
        f"sync_workflow_presets.py: no {BEGIN_MARK} / {END_MARK} markers in:"
        " reusable-x.yml\n",
    )


def test_check_flags_a_workflow_that_selects_no_preset(tmp_path: Path) -> None:
    """Markers without any selector or default fail as selecting nothing."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    (directory / "reusable-x.yml").write_text(
        f"on:\n  workflow_call:\nenv:\n  {BEGIN_MARK}\n  {END_MARK}\njobs: {{}}\n",
        encoding="utf-8",
    )
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        "no egress preset selected or defaulted in: reusable-x.yml"
    )


@pytest.mark.parametrize("path", marked_workflows(), ids=lambda path: path.name)
def test_every_marker_workflow_embeds_its_declared_presets(path: Path) -> None:
    """One map per workflow, keyed by exactly the declared presets (#1623)."""
    text = path.read_text(encoding="utf-8")
    assert_that(text.count(BEGIN_MARK)).is_equal_to(1)
    assert_that(text.count(f"{MAP_KEY}: >-")).is_equal_to(1)
    accepted = sync.declared_presets(path)
    assert_that(accepted).is_equal_to(sync.derived_presets(path))
    keys = sorted(json.loads(workflow_values(path)[MAP_KEY]))
    assert_that(",".join(keys)).is_equal_to(accepted)
    presets = sync.egress_presets.load(PRESETS_YML)
    assert_that(embedded_block(path)).is_equal_to(
        sync.rendered_block(path, presets, accepted),
    )


@pytest.mark.parametrize(
    ("name", "accepted"),
    [
        ("reusable-ai-review.yml", "ai-review"),
        ("reusable-deploy-site-with-reports.yml", "github-pages,playwright"),
        ("reusable-site-quality.yml", "github-tooling"),
        ("reusable-release-recover.yml", "release-recover"),
        ("reusable-release-version-pr.yml", "github-minimal,release-version-pr"),
        ("reusable-test-rust-build.yml", "quality"),
    ],
)
def test_accepted_prints_the_declaration(name: str, accepted: str) -> None:
    """--accepted prints the one declaration, matching the documented defaults."""
    shown = run_cli(SYNC_PY, "--accepted", str(WORKFLOWS / name))
    assert_that(shown.returncode).is_equal_to(0)
    assert_that(shown.stdout).is_equal_to(f"{accepted}\n")


DERIVED_FIXTURE = """\
on:
  workflow_call:
    inputs:
      egress-preset:
        type: string
        default: "pypi"
      build-preset:
        type: string
        default: "docker"
      unused-preset:
        type: string
        default: "quality"
      empty-preset:
        type: string
        default: ""
      split-preset:
        type: string
        default: ""
jobs:
  a:
    steps:
      - with:
          allowed-endpoints: ${{ MAP[inputs.build-preset || 'docker'] }}
      - with:
          allowed-endpoints: ${{ MAP[inputs.empty-preset || 'sbom'] }}
      - with:
          allowed-endpoints: ${{ MAP['github-minimal'] }}
      - if: >-
          MAP[inputs.split-preset
          || 'rubygems'] == null
""".replace("MAP", "fromJSON(env.LGTM_CI_EGRESS_PRESETS)")


def test_derived_reads_selectors_their_inputs_and_egress_preset(tmp_path: Path) -> None:
    """Selector literals (also split), the inputs they read and egress-preset count."""
    workflow = tmp_path / "reusable-x.yml"
    workflow.write_text(DERIVED_FIXTURE, encoding="utf-8")
    shown = run_cli(SYNC_PY, "--derived", str(workflow))
    assert_that(shown.returncode).is_equal_to(0)
    assert_that(shown.stdout).is_equal_to("docker,github-minimal,pypi,rubygems,sbom\n")
    workflow.write_text("on: {}\n", encoding="utf-8")
    assert_that(run_cli(SYNC_PY, "--derived", str(workflow)).stdout).is_empty()


def test_edited_declaration_fails_both_modes_and_writes_nothing(tmp_path: Path) -> None:
    """A declaration that disagrees with the workflow is never rendered."""
    directory = scratch_copy(
        tmp_path,
        PYTHON_WORKFLOW,
        "# lgtm-ci-egress-accepts: pypi",
        "# lgtm-ci-egress-accepts: github-tooling,pypi",
    )
    before = (directory / PYTHON_WORKFLOW).read_bytes()
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        "declares github-tooling,pypi, selects or defaults to pypi"
    )
    assert_that(run_sync(directory).returncode).is_equal_to(1)
    assert_that((directory / PYTHON_WORKFLOW).read_bytes()).is_equal_to(before)


def test_layout_change_that_hides_a_selector_fails(tmp_path: Path) -> None:
    """Respaced selectors drop out of the derivation and the declaration disagrees."""
    name = "reusable-registry-health-check.yml"
    directory = tmp_path / "workflows"
    directory.mkdir()
    text = (
        (WORKFLOWS / name)
        .read_text(encoding="utf-8")
        .replace(
            "fromJSON(env.LGTM_CI_EGRESS_PRESETS)[",
            "fromJSON( env.LGTM_CI_EGRESS_PRESETS )[",
        )
    )
    (directory / name).write_text(text, encoding="utf-8")
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        f"{name} (declares docker,github-minimal, selects or defaults to docker)"
    )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("env:\n  # lgtm-ci-egress-accepts: pypi,docker\n", "not sorted"),
        (
            "  # lgtm-ci-egress-accepts: pypi\n  # lgtm-ci-egress-accepts: pypi\n",
            "more than one",
        ),
        ("  # lgtm-ci-egress-accepts: a,a\n", "not sorted and duplicate-free"),
        ("# lgtm-ci-egress-accepts:  a\n", "not a comma-separated list"),
        ("# lgtm-ci-egress-accepts: a \n", "not a comma-separated list"),
        ("env: {}\n", "no '# lgtm-ci-egress-accepts:' line"),
    ],
)
def test_invalid_declaration_fails_accepted(
    tmp_path: Path, text: str, reason: str
) -> None:
    """A missing, unsorted, repeated or malformed declaration exits 1 with a reason."""
    workflow = tmp_path / "x.yml"
    workflow.write_text(text, encoding="utf-8")
    shown = run_cli(SYNC_PY, "--accepted", str(workflow))
    assert_that(shown.returncode).is_equal_to(1)
    assert_that(shown.stdout).is_empty()
    assert_that(shown.stderr).contains(reason)


def test_missing_declaration_fails_check(tmp_path: Path) -> None:
    """A marker workflow without a declaration is reported and not rendered."""
    directory = scratch_copy(
        tmp_path, PYTHON_WORKFLOW, "# lgtm-ci-egress-accepts: pypi\n", ""
    )
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        "no valid '# lgtm-ci-egress-accepts:' declaration:\n"
        f"  {PYTHON_WORKFLOW} (no '# lgtm-ci-egress-accepts:' line)",
    )


def test_description_must_name_the_declared_presets(tmp_path: Path) -> None:
    """A preset input description without the accepted sentence fails."""
    directory = scratch_copy(tmp_path, PYTHON_WORKFLOW, "Accepted presets: pypi. ", "")
    checked = run_sync(directory, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains(
        f"{PYTHON_WORKFLOW}: egress-preset (want 'Accepted presets: pypi.')"
    )


def test_unknown_declared_preset_fails_and_writes_nothing(tmp_path: Path) -> None:
    """A declared name presets.yml lacks is reported by file, never rendered empty."""
    directory = scratch_workflow(tmp_path, "typo", "typo", "jobs: {}\n")
    before = (directory / "reusable-x.yml").read_bytes()
    for args in (("--check",), ()):
        checked = run_sync(directory, *args)
        assert_that(checked.returncode).is_equal_to(1)
        assert_that(checked.stderr).contains(
            "sync_workflow_presets.py: declared presets missing from"
            " scripts/ci/egress/presets.yml:\n  reusable-x.yml (unknown preset 'typo')",
        )
    assert_that((directory / "reusable-x.yml").read_bytes()).is_equal_to(before)


@pytest.mark.parametrize(
    ("body", "present", "absent"),
    [
        ("jobs: {}\n", [MAP_KEY], [STORAGE_KEY, HOOK_APPROVED_KEY]),
        (
            "jobs:\n  a:\n    x: ${{ fromJSON(env.LGTM_CI_EGRESS_PRESETS)"
            "[inputs.egress-preset] }}\n",
            [MAP_KEY, STORAGE_PRESETS_KEY, STORAGE_KEY],
            [HOOK_APPROVED_KEY],
        ),
        (
            "jobs:\n  a:\n    x: ${{ env.LGTM_CI_EGRESS_HOOK_APPROVED }}\n",
            [MAP_KEY, HOOK_APPROVED_KEY],
            [STORAGE_KEY],
        ),
    ],
    ids=["forwarding wrapper", "selector", "hook reader"],
)
def test_storage_and_hook_keys_follow_what_the_workflow_reads(
    tmp_path: Path, body: str, present: list[str], absent: list[str]
) -> None:
    """Storage keys need a selector (#1623); the hook key needs a reader (#1753)."""
    directory = scratch_workflow(tmp_path, "github-results", "github-results", body)
    written = run_sync(directory)
    assert_that(written.returncode).described_as(written.stderr).is_equal_to(0)
    values = workflow_values(directory / "reusable-x.yml")
    assert_that(values).contains_key(*present)
    for key in absent:
        assert_that(values).does_not_contain_key(key)
    assert_that(run_sync(directory, "--check").returncode).is_equal_to(0)


def test_snapshot_is_checked_and_refreshed_with_the_workflows(tmp_path: Path) -> None:
    """--check fails on a stale presets.json; a plain run rewrites it."""
    source = tmp_path / "presets.yml"
    shutil.copyfile(PRESETS_YML, source)
    seam = {"EGRESS_PRESETS_FILE": str(source)}
    directory = scratch_copy(tmp_path, PYTHON_WORKFLOW)
    checked = run_sync(directory, "--check", **seam)
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).is_equal_to(
        f"sync_workflow_presets.py: presets.json differs from presets.yml\n{RERUN}\n",
    )
    written = run_sync(directory, **seam)
    assert_that(written.returncode).is_equal_to(0)
    assert_that(written.stdout).is_equal_to("updated presets.json\n")
    assert_that(json.loads(source.with_suffix(".json").read_text("utf-8"))).is_equal_to(
        json.loads((PRESETS_YML.with_suffix(".json")).read_text("utf-8")),
    )
    assert_that(run_sync(directory, "--check", **seam).returncode).is_equal_to(0)


def test_invalid_presets_file_fails_before_any_write(tmp_path: Path) -> None:
    """An unreadable presets file exits 1 with its error and leaves workflows alone."""
    source = tmp_path / "presets.yml"
    source.write_text("presets: {}\n", encoding="utf-8")
    directory = scratch_copy(tmp_path, PYTHON_WORKFLOW, " files.pythonhosted.org:443")
    checked = run_sync(directory, EGRESS_PRESETS_FILE=str(source))
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).starts_with(f"sync_workflow_presets.py: {source}: ")
    assert_that(checked.stdout).is_empty()


@pytest.mark.parametrize(
    "args",
    [("--bogus",), ("--accepted",), ("--derived", "a", "b"), ("--check", "x")],
)
def test_usage_errors_exit_2(args: tuple[str, ...]) -> None:
    """Unknown flags and wrong argument counts print the usage and exit 2."""
    shown = run_cli(SYNC_PY, *args)
    assert_that(shown.returncode).is_equal_to(2)
    assert_that(shown.stderr).starts_with("usage: sync_workflow_presets.py")


INPUTS = """\
on:
  workflow_call:
    inputs:
      egress-preset:
        description: >-
          Named baseline.
          Accepted presets:
            a,   b.

        default: "pypi"
      other:
        description: "plain"
        default: |
          one
          two
jobs: {}
"""


@pytest.mark.parametrize(
    ("want", "field", "value"),
    [
        ("egress-preset", "description", "Named baseline. Accepted presets: a, b."),
        ("egress-preset", "default", "pypi"),
        ("other", "description", "plain"),
        ("other", "default", "one two"),
        ("other", "type", None),
        ("missing", "default", None),
    ],
)
def test_input_field_folds_plain_quoted_and_block_values(
    want: str, field: str, value: str | None
) -> None:
    """Inputs are found at any indent; block scalars fold to one spaced line."""
    lines = sync.split_lines(INPUTS)
    assert_that(sync.input_field(lines, want, field)).is_equal_to(value)


def test_splice_keeps_the_marker_indent_and_the_rest_of_the_file() -> None:
    """The body lands at the begin marker's indent; lines outside stay unchanged."""
    lines = ["a:", f"      {BEGIN_MARK}", "      OLD: x", f"      {END_MARK}", "b"]
    spliced = sync.splice(lines, "K: >-\n  v\n")
    assert_that(spliced).is_equal_to(
        f"a:\n      {BEGIN_MARK}\n      K: >-\n        v\n      {END_MARK}\nb\n",
    )
    assert_that(
        sync.selectors("x fromJSON(env.LGTM_CI_EGRESS_PRESETS)[\n  'a']")
    ).is_equal_to(
        ["fromJSON(env.LGTM_CI_EGRESS_PRESETS)[ 'a']"],
    )


def test_line_endings_are_compared_byte_for_byte(tmp_path: Path) -> None:
    """A CRLF copy or a missing final newline is drift; a rewrite normalises it."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    original = (WORKFLOWS / PYTHON_WORKFLOW).read_text(encoding="utf-8")
    target = directory / PYTHON_WORKFLOW
    target.write_text(original.removesuffix("\n"), encoding="utf-8")
    assert_that(run_sync(directory, "--check").returncode).is_equal_to(1)
    assert_that(run_sync(directory).returncode).is_equal_to(0)
    assert_that(target.read_text(encoding="utf-8")).is_equal_to(original)
    target.write_bytes(original.replace("\n", "\r\n").encode("utf-8"))
    assert_that(run_sync(directory, "--check").returncode).is_equal_to(1)
    assert_that(run_sync(directory).returncode).is_equal_to(0)
    assert_that(target.read_bytes()).is_equal_to(original.encode("utf-8"))


@pytest.mark.parametrize(
    "transform",
    [
        lambda text: text.replace(BEGIN_MARK, "__E__", 1)
        .replace(END_MARK, BEGIN_MARK, 1)
        .replace("__E__", END_MARK, 1),
        lambda text: text.replace("jobs:\n", f"  {BEGIN_MARK}\njobs:\n", 1),
        lambda text: text.replace(END_MARK, f"{END_MARK}\n  {END_MARK}", 1),
        lambda text: text.replace(BEGIN_MARK, f"{BEGIN_MARK} {BEGIN_MARK}", 1),
        lambda text: text.replace(END_MARK, f"{END_MARK} {END_MARK}", 1),
    ],
    ids=[
        "reversed-markers",
        "duplicate-begin",
        "duplicate-end",
        "same-line-begin",
        "same-line-end",
    ],
)
def test_malformed_marker_pairs_fail_closed_without_truncating(
    tmp_path: Path,
    transform: Callable[[str], str],
) -> None:
    """Reversed or duplicated markers fail both modes and leave the file intact."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    original = (WORKFLOWS / PYTHON_WORKFLOW).read_text(encoding="utf-8")
    broken = transform(original)
    target = directory / PYTHON_WORKFLOW
    target.write_text(broken, encoding="utf-8")
    assert_that(run_sync(directory, "--check").returncode).is_equal_to(1)
    assert_that(run_sync(directory).returncode).is_equal_to(1)
    assert_that(target.read_text(encoding="utf-8")).is_equal_to(broken)


def test_rewrite_replaces_symlinks_without_modifying_targets(tmp_path: Path) -> None:
    """Both workflow rewrite and snapshot write replace symlinks atomically."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    outside = tmp_path / "outside.yml"
    original = (WORKFLOWS / PYTHON_WORKFLOW).read_text(encoding="utf-8")
    drifted = original.replace(" files.pythonhosted.org:443", "", 1)
    outside.write_text(drifted, encoding="utf-8")
    link = directory / PYTHON_WORKFLOW
    link.symlink_to(outside)
    written = run_sync(directory)
    assert_that(written.returncode).described_as(written.stderr).is_equal_to(0)
    assert_that(link.is_symlink()).is_false()
    assert_that(outside.read_text(encoding="utf-8")).is_equal_to(drifted)
    presets_copy = tmp_path / "presets.yml"
    shutil.copyfile(PRESETS_YML, presets_copy)
    snap_outside = tmp_path / "outside.json"
    snap_outside.write_text('{"stale": true}\n', encoding="utf-8")
    snap_link = tmp_path / "presets.json"
    snap_link.symlink_to(snap_outside)
    refreshed = run_sync(directory, EGRESS_PRESETS_FILE=str(presets_copy))
    assert_that(refreshed.returncode).described_as(refreshed.stderr).is_equal_to(0)
    assert_that(snap_link.is_symlink()).is_false()
    assert_that(snap_outside.read_text(encoding="utf-8")).is_equal_to(
        '{"stale": true}\n',
    )


def test_missing_workflows_dir_fails_and_redirect_keeps_canonical_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing dir fails; empty EGRESS_PRESETS_FILE keeps canonical snapshot."""
    missing = tmp_path / "does-not-exist"
    checked = run_sync(missing, "--check")
    assert_that(checked.returncode).is_equal_to(1)
    assert_that(checked.stderr).contains("workflows directory not found")
    directory = scratch_copy(tmp_path, PYTHON_WORKFLOW)
    called: list[Path] = []

    def record(_presets: object, source: Path, _check: bool) -> int:
        called.append(source)
        return 0

    monkeypatch.setattr(sync, "sync_snapshot", record)
    monkeypatch.setenv("WORKFLOWS_DIR", str(directory))
    monkeypatch.setenv("EGRESS_PRESETS_FILE", "")
    assert_that(sync.sync_all(check=False)).is_equal_to(0)
    assert_that(called).is_empty()


def test_input_default_reads_multiline_yaml_scalar(tmp_path: Path) -> None:
    """Multiline YAML defaults cannot bypass the empty allowed-endpoints check."""
    workflow = tmp_path / "reusable-bad.yml"
    workflow.write_text(
        "on:\n  workflow_call:\n    inputs:\n      allowed-endpoints:\n"
        '        default:\n          "example.com:443"\n',
        encoding="utf-8",
    )
    assert_that(input_default(workflow, "allowed-endpoints")).is_equal_to(
        "example.com:443",
    )
