# SPDX-License-Identifier: MIT
"""Contracts for ``validate-callee-concurrency.py`` (#1352).

The Callee Concurrency job in ``ci.yml`` runs ``main`` over every
``.github/workflows/reusable-*.yml``. A workflow-level ``concurrency:`` fails
outside the ``reusable-deploy-*`` / ``reusable-*-publish*`` allowlist; a
job-level group never does. The repository tests pin the live state: the two
reusables #1352 cleaned up stay clean, and the documented inventory names
every allowlisted group that remains.
"""

# pytest injects fixtures by parameter name; the shadowing is the mechanism.
# pylint: disable=redefined-outer-name
from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = PROJECT_ROOT / ".github/workflows"
TESTING_DOC = PROJECT_ROOT / "docs/workflows/testing.md"

HEADER = 'name: Demo\n"on":\n  workflow_call:\n'
JOBS = "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n"
WORKFLOW_GROUP = "\n".join(
    [
        "concurrency:",
        "  group: demo-${{ github.ref }}",
        "  cancel-in-progress: true",
        "",
    ],
)
JOB_GROUP = (
    "jobs:\n"
    "  build:\n"
    "    runs-on: ubuntu-latest\n"
    "    concurrency:\n"
    "      group: demo-${{ github.ref }}\n"
    "      cancel-in-progress: false\n"
    "    steps:\n"
    "      - run: true\n"
)


@pytest.fixture(scope="module")
def validator(
    load_script: Callable[[str], ModuleType],
) -> ModuleType:
    """Load ``validate-callee-concurrency.py`` once per module."""
    return load_script("scripts/ci/docs/validate-callee-concurrency.py")


def write_workflow(root: Path, name: str, text: str) -> Path:
    """Write ``text`` as ``.github/workflows/<name>`` under ``root``."""
    path = root / ".github/workflows" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_repository_passes(
    validator: ModuleType,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The live reusables keep workflow-level groups only where allowed."""
    code = validator.main(argv=["--repo-root", str(PROJECT_ROOT)])
    out = capsys.readouterr().out
    assert_that(code).is_equal_to(0)
    assert_that(out).contains(".github/workflows/reusable-deploy-pages.yml")
    assert_that(out).does_not_contain("reusable-ai-review")
    assert_that(out).does_not_contain("reusable-build-rust-binaries")


def test_rejects_workflow_level_group_with_file_and_line(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A workflow-level group in a non-deploy reusable fails, naming the line."""
    write_workflow(
        root=tmp_path,
        name="reusable-demo.yml",
        text=HEADER + WORKFLOW_GROUP + JOBS,
    )
    code = validator.main(argv=["--repo-root", str(tmp_path)])
    err = capsys.readouterr().err
    assert_that(code).is_equal_to(1)
    assert_that(err).contains(".github/workflows/reusable-demo.yml:4:")
    assert_that(err).contains("supersession is the caller's job")
    assert_that(err).contains("ERROR: 1 callee concurrency problem(s)")


@pytest.mark.parametrize(
    "key",
    ['"concurrency":', "'concurrency':", "concurrency :"],
    ids=["double-quoted", "single-quoted", "space-before-colon"],
)
def test_rejects_quoted_and_spaced_keys(
    validator: ModuleType,
    key: str,
) -> None:
    """Every spelling of the top-level key counts."""
    text = HEADER + f"{key} demo-${{{{ github.ref }}}}\n" + JOBS
    assert_that(validator.workflow_level_lines(text=text)).is_equal_to([4])


def test_accepts_the_real_deploy_pages_reusable(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """``reusable-deploy-pages.yml`` keeps its Pages mutex and passes."""
    source = WORKFLOWS / "reusable-deploy-pages.yml"
    copy = tmp_path / ".github/workflows/reusable-deploy-pages.yml"
    copy.parent.mkdir(parents=True)
    shutil.copyfile(source, copy)
    assert_that(validator.workflow_level_lines(text=copy.read_text())).is_not_empty()
    errors, allowed = validator.check(paths=[copy], repo_root=tmp_path)
    assert_that(errors).is_empty()
    assert_that(allowed).is_equal_to([".github/workflows/reusable-deploy-pages.yml"])


def test_accepts_job_level_group(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """A job-level mutex in any reusable is out of scope."""
    path = write_workflow(
        root=tmp_path, name="reusable-demo.yml", text=HEADER + JOB_GROUP
    )
    errors, allowed = validator.check(paths=[path], repo_root=tmp_path)
    assert_that(errors).is_empty()
    assert_that(allowed).is_empty()


def test_ignores_indented_and_block_scalar_mentions(
    validator: ModuleType,
) -> None:
    """Only a root-mapping key is workflow-level; prose and nested keys are not."""
    text = (
        HEADER
        + "    inputs:\n"
        + "      concurrency:\n"
        + "        description: >-\n"
        + "          concurrency: is the caller's\n"
        + "# concurrency: lives on the caller\n"
        + JOB_GROUP
    )
    assert_that(validator.workflow_level_lines(text=text)).is_empty()


# Root forms a column-0 scan missed (R1 on #1904): each is valid YAML that
# GitHub reads with `concurrency` on the root mapping.
FLOW_ROOT = (
    '{"on": workflow_call, concurrency: demo, '
    'jobs: {build: {runs-on: ubuntu-latest, steps: [{run: "echo ok"}]}}}\n'
)
INDENTED_ROOT = "".join(
    f"  {line}\n" for line in (HEADER + WORKFLOW_GROUP + JOBS).splitlines()
)
MERGED_ROOT = (
    "x-defaults: &defaults\n"
    "  concurrency: demo\n"
    '"on":\n'
    "  workflow_call:\n"
    "<<: *defaults\n" + JOBS
)


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        (FLOW_ROOT, [1]),
        (INDENTED_ROOT, [4]),
        (MERGED_ROOT, [5]),
    ],
    ids=["flow-mapping", "indented-root", "merge-key"],
)
def test_rejects_every_root_mapping_form(
    validator: ModuleType,
    tmp_path: Path,
    text: str,
    lines: list[int],
) -> None:
    """A root ``concurrency`` fails however the root mapping is written."""
    assert_that(validator.workflow_level_lines(text=text)).is_equal_to(lines)
    path = write_workflow(root=tmp_path, name="reusable-demo.yml", text=text)
    errors, _ = validator.check(paths=[path], repo_root=tmp_path)
    assert_that(errors).is_length(1)
    assert_that(errors[0]).starts_with(
        f".github/workflows/reusable-demo.yml:{lines[0]}: workflow-level",
    )


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        (
            "x-a: &a {name: a}\nx-b: &b {concurrency: b}\n<<: [*a, *a, *b]\n" + JOBS,
            [3],
        ),
        ("x-a: &a {name: a}\n<<: [*a, plain]\n" + JOBS, []),
        ("? [concurrency]\n: demo\n" + JOBS, []),
    ],
    ids=["merge-list-repeats-an-alias", "merge-list-without-group", "non-scalar-key"],
)
def test_merge_lists_and_complex_keys(
    validator: ModuleType,
    text: str,
    lines: list[int],
) -> None:
    """Merge lists count once per ``<<``; a non-scalar key is never the group."""
    assert_that(validator.workflow_level_lines(text=text)).is_equal_to(lines)


def test_reports_unreadable_characters_as_errors(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """A reader error (no problem mark) still names the file, at line 1."""
    path = write_workflow(
        root=tmp_path,
        name="reusable-demo.yml",
        text=HEADER + "name: \x07\n",
    )
    errors, _ = validator.check(paths=[path], repo_root=tmp_path)
    assert_that(errors).is_length(1)
    assert_that(errors[0]).starts_with(".github/workflows/reusable-demo.yml:")
    assert_that(errors[0]).contains("invalid YAML")


def test_accepts_job_level_group_in_a_flow_mapping(
    validator: ModuleType,
) -> None:
    """A flow-style job-level group is still job-level."""
    text = '{"on": workflow_call, jobs: {build: {concurrency: demo, runs-on: x}}}\n'
    assert_that(validator.workflow_level_lines(text=text)).is_empty()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (HEADER + "concurrency: [demo\n" + JOBS, "5: invalid YAML"),
        (HEADER + "jobs:\n  build: {runs-on: x\n", "6: invalid YAML"),
        ("- concurrency: demo\n", "1: the root is not a mapping"),
        ("", "1: the root is not a mapping"),
        (HEADER + "---\n" + JOBS, "4: invalid YAML"),
    ],
    ids=[
        "unclosed-sequence",
        "unclosed-flow-mapping",
        "sequence-root",
        "empty",
        "two-documents",
    ],
)
def test_reports_unparsable_reusables_as_errors(
    validator: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    text: str,
    expected: str,
) -> None:
    """A file the check cannot read fails with its line, never passes silently."""
    write_workflow(root=tmp_path, name="reusable-demo.yml", text=text)
    code = validator.main(argv=["--repo-root", str(tmp_path)])
    err = capsys.readouterr().err
    assert_that(code).is_equal_to(1)
    assert_that(err).contains(f".github/workflows/reusable-demo.yml:{expected}")
    assert_that(err).contains("cannot check it")


def test_skips_caller_workflows_given_explicitly(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """A caller owns its group, so an explicit non-reusable path is skipped."""
    path = write_workflow(
        root=tmp_path, name="ci.yml", text=HEADER + WORKFLOW_GROUP + JOBS
    )
    errors, allowed = validator.check(paths=[path], repo_root=tmp_path)
    assert_that(errors).is_empty()
    assert_that(allowed).is_empty()


@pytest.mark.parametrize(
    ("name", "allowed"),
    [
        ("reusable-deploy-pages.yml", True),
        ("reusable-deploy-site-with-reports.yml", True),
        ("reusable-test-node-publish.yml", True),
        ("reusable-docker-multiplatform-publish.yml", True),
        ("reusable-ai-review.yml", False),
        ("reusable-build-rust-binaries.yml", False),
        ("reusable-publish-rust-release.yml", False),
        ("reusable-vuln-suppression-check.yml", False),
    ],
)
def test_allowlist(
    validator: ModuleType,
    name: str,
    allowed: bool,
) -> None:
    """Only Pages deploy and ``*-publish*`` reusables may keep a workflow group."""
    assert_that(validator.is_allowlisted(name=name)).is_equal_to(allowed)


def test_scans_yml_and_yaml_reusables_only(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """Both suffixes are scanned; callers and other files are not."""
    for name in ("reusable-a.yml", "reusable-b.yaml", "ci.yml", "reusable-c.txt"):
        write_workflow(root=tmp_path, name=name, text=HEADER + JOBS)
    found = [path.name for path in validator.reusable_files(repo_root=tmp_path)]
    assert_that(found).is_equal_to(["reusable-a.yml", "reusable-b.yaml"])


@pytest.mark.parametrize(
    "name",
    ["reusable-ai-review.yml", "reusable-build-rust-binaries.yml"],
)
def test_cleaned_reusables_keep_concurrency_scope_as_a_deprecated_no_op(
    name: str,
) -> None:
    """#1352: no group, and ``concurrency-scope`` still parses but does nothing."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    workflow: dict[Any, Any] = yaml.safe_load(text)
    assert_that(list(workflow)).does_not_contain("concurrency")
    jobs: dict[str, dict[str, Any]] = workflow["jobs"]
    for job in jobs.values():
        assert_that(list(job)).does_not_contain("concurrency")
    scope = workflow[True]["workflow_call"]["inputs"]["concurrency-scope"]
    assert_that(scope["default"]).is_equal_to("")
    assert_that(scope["required"]).is_false()
    assert_that(scope["description"]).starts_with("DEPRECATED (#1352)")
    assert_that(text).contains("Supersession is the caller's job")
    assert_that(text.count("inputs.concurrency-scope")).is_equal_to(2)


def test_documented_inventory_names_every_allowlisted_group(
    validator: ModuleType,
) -> None:
    """``testing.md`` lists each reusable that keeps a workflow-level group."""
    _, allowed = validator.check(
        paths=validator.reusable_files(repo_root=PROJECT_ROOT),
        repo_root=PROJECT_ROOT,
    )
    doc = TESTING_DOC.read_text(encoding="utf-8")
    assert_that(allowed).is_not_empty()
    for relative in allowed:
        assert_that(doc).contains(f"`{Path(relative).stem}`")


def test_proof_python_skip_uses_the_ci_reference_block() -> None:
    """``proof-python-skip.yml`` copies ``ci.yml``'s caller block (#1352)."""
    ci = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    proof = yaml.safe_load(
        (WORKFLOWS / "proof-python-skip.yml").read_text(encoding="utf-8")
    )
    expected = ci["concurrency"]["group"].replace(
        "ci-caller-", "proof-python-skip-caller-", 1
    )
    assert_that(proof["concurrency"]["group"]).is_equal_to(expected)
    assert_that(proof["concurrency"]["cancel-in-progress"]).is_equal_to(
        ci["concurrency"]["cancel-in-progress"],
    )


def test_reports_a_path_outside_the_root_as_given(
    validator: ModuleType,
    tmp_path: Path,
) -> None:
    """An explicit file outside ``--repo-root`` is still checked and named."""
    path = write_workflow(
        root=tmp_path / "elsewhere",
        name="reusable-demo.yml",
        text=HEADER + WORKFLOW_GROUP + JOBS,
    )
    errors, _ = validator.check(paths=[path], repo_root=tmp_path / "root")
    assert_that(errors).is_length(1)
    assert_that(errors[0]).starts_with(f"{path.as_posix()}:4:")


HASH_FILES = re.compile(r"hashFiles\('(?P<path>[^']+)'\)")


@pytest.mark.parametrize(
    "name",
    ["reusable-ai-review.yml", "reusable-build-rust-binaries.yml"],
)
@pytest.mark.parametrize(
    ("scope", "script_present", "runs"),
    [
        ("my-scope", True, True),
        ("my-scope", False, False),
        ("", True, False),
        ("", False, False),
    ],
    ids=["set-present", "set-missing", "unset-present", "unset-missing"],
)
def test_concurrency_scope_warning_skips_when_the_script_is_missing(
    load_script: Callable[[str], ModuleType],
    name: str,
    scope: str,
    script_present: bool,
    runs: bool,
) -> None:
    """An older tooling-ref lacking the warning script skips the step (no exit 127)."""
    evaluator = load_script("tests/helpers/gha_expr.py")
    workflow: dict[Any, Any] = yaml.safe_load(
        (WORKFLOWS / name).read_text(encoding="utf-8"),
    )
    steps: list[dict[str, Any]] = [
        step for job in workflow["jobs"].values() for step in job["steps"]
    ]
    step = next(
        s for s in steps if s.get("name") == "Warn on deprecated concurrency-scope"
    )
    guarded = HASH_FILES.search(step["if"])
    if guarded is None:
        pytest.fail(f"{name}: the warning step has no hashFiles guard")
    # The guard hashes exactly the script the step runs.
    assert_that(step["run"]).is_equal_to(f"bash {guarded['path']}")
    digest = "'0123abcd'" if script_present else "''"
    condition = HASH_FILES.sub(digest, step["if"])
    result = evaluator.evaluate(
        expression=condition,
        context={"inputs.concurrency-scope": scope},
    )
    assert_that(bool(result)).is_equal_to(runs)
