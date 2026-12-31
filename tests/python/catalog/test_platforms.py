# SPDX-License-Identifier: MIT
"""Tests for the catalog's ``platforms`` line and its server check (#2102).

Covers ``scripts/ci/catalog/platforms.py``. Every test builds its own tree
under ``tmp_path`` with the repository's real
``catalog/enterprise-server-gaps.yml`` copied in, so the tests also pin what
that list knows.
"""

# pytest injects fixtures by parameter name; the shadowing is the mechanism.
# pylint: disable=redefined-outer-name
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from assertpy import assert_that
from governance_helpers import PROJECT_ROOT  # pylint: disable=import-error

PIN = "0123456789abcdef0123456789abcdef01234567"
GAPS_FILE = "catalog/enterprise-server-gaps.yml"
REAL_GAPS = (PROJECT_ROOT / GAPS_FILE).read_text(encoding="utf-8")
STEPS = "    steps:\n      - run: echo ok\n"
ARTIFACT = f"actions/upload-artifact@{PIN}"
UPLOAD_V7 = f"      - uses: {ARTIFACT} # v7.0.2\n"
# Entries that name a script with `attestation verify` in it without running it.
NO_ATTESTATION_CALL = {
    "attest-build": "its script only prints the command in the summary",
    "build-python-package": "python-dist.sh without the verify-attestations step",
    "reusable-build-python-dist": "python-dist.sh, write-checksums step only",
}
ACTION_HEAD = "---\nname: Made up\ndescription: Made up\nruns:\n  using: composite\n"
# One made-up job body per gap of the list; each must keep an entry from "yes".
KNOWN_GAPS = {
    "artifact-v4": "    steps:\n      - uses: Actions/Download-Artifact@v8\n",
    "pages-upload": (
        f"    steps:\n      - uses: actions/upload-pages-artifact@{PIN} # v5.0.1\n"
    ),
    "pages-deploy": f"    steps:\n      - uses: actions/deploy-pages@{PIN} # v5.0.1\n",
    "attestations": (
        f"    steps:\n      - uses: actions/attest-build-provenance@{PIN} # v4.2.2\n"
    ),
    "self-reference": "    steps:\n      - uses: $/.github/actions/made-up\n",
    "attestations-permission": f"    permissions:\n      attestations: write\n{STEPS}",
    "concurrency-queue": f"    concurrency:\n      group: a\n      queue: max\n{STEPS}",
    "cache-mode": f"    cache-mode: read\n{STEPS}",
    "job-workflow-context": f"    if: job.workflow_sha != ''\n{STEPS}",
}


@pytest.fixture(scope="session")
def platforms(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load ``platforms.py`` once per session."""
    return load_script("scripts/ci/catalog/platforms.py")


def workflow(job: str, description: str = "Made up") -> str:
    """Return a made-up reusable workflow with one job and one input."""
    head = (
        "---\nname: Made up\non:\n  workflow_call:\n    inputs:\n      cache-mode:\n"
        f'        description: "{description}"\n        type: string\n'
    )
    return f"{head}jobs:\n  only:\n    runs-on: ubuntu-24.04\n{job}"


def entry(entry_id: str, server: Any) -> dict[str, Any]:
    """Return a catalog entry whose ``platforms`` line has the server value."""
    kind = (
        "reusable-workflow" if entry_id.startswith("reusable-") else "composite-action"
    )
    line = {
        "github.com": "yes",
        "enterprise-cloud": "untested",
        "enterprise-server": server,
    }
    return {"id": entry_id, "kind": kind, "platforms": line}


def build(root: Path, files: dict[str, str], gaps: str = REAL_GAPS) -> Path:
    """Write a made-up repository: entry id to file content, and the gap list."""
    for entry_id, content in files.items():
        relative = (
            f".github/workflows/{entry_id}.yml"
            if entry_id.startswith("reusable-")
            else f".github/actions/{entry_id}/action.yml"
        )
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(content, encoding="utf-8")
    (root / "catalog").mkdir(parents=True, exist_ok=True)
    (root / GAPS_FILE).write_text(gaps, encoding="utf-8")
    return root


def errors_for(
    platforms: ModuleType, root: Path, entries: list[dict[str, Any]]
) -> list[str]:
    """Run the platform check on a built repository and return its errors."""
    report = platforms.catalog_lib.Report()
    platforms.check_platforms(report=report, entries=entries, repo_root=root)
    errors: list[str] = report.errors
    return errors


def accepted(
    platforms: ModuleType,
    root: Path,
    files: dict[str, str],
    others: list[dict[str, Any]],
) -> list[str]:
    """Return the server values the check accepts for ``reusable-demo``."""
    build(root, files)
    return [
        value
        for value in ("no", "untested", "yes")
        if not errors_for(platforms, root, [entry("reusable-demo", value), *others])
    ]


def test_the_schema_accepts_a_platforms_line(validate: ModuleType) -> None:
    """``platforms`` is a known key of an entry."""
    report = validate.catalog_lib.Report()
    full = entry("made-up", "untested") | {
        "tier": "preview",
        "reason": "Made up",
        "permissions": {},
        "runners": [],
        "package-managers": [],
        "prerequisites": [],
        "limitations": [],
    }
    assert_that(
        validate.check_schema(report=report, entry=full, ids={"made-up"})
    ).is_true()


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(None, id="missing"),
        pytest.param({"github.com": "yes"}, id="platform-missing"),
        pytest.param(
            {
                "github.com": True,
                "enterprise-cloud": "untested",
                "enterprise-server": False,
            },
            id="bare-yaml-booleans",
        ),
    ],
)
def test_a_missing_or_malformed_line_names_the_entry_and_the_shape(
    platforms: ModuleType,
    tmp_path: Path,
    line: Any,
) -> None:
    """A copy with entries of its own reads what to add, from both scripts."""
    bad = entry("reusable-demo", "untested") | {"platforms": line}
    if line is None:
        del bad["platforms"]
    build(tmp_path, {"reusable-demo": workflow(STEPS)})
    expected = (
        "reusable-demo: `platforms` is missing or malformed",
        'platforms: {github.com: "untested", enterprise-cloud: "untested", '
        'enterprise-server: "untested"}',
        '"yes", "untested" or "no" in quotes',
        "docs/governance.md#platforms",
    )
    errors = errors_for(platforms, tmp_path, [bad])
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains(*expected)
    with pytest.raises(
        ValueError, match="reusable-demo: `platforms` is missing"
    ) as raised:
        platforms.page_parts(repo_root=tmp_path, entries=[bad])
    assert_that(str(raised.value)).contains(*expected)


@pytest.mark.parametrize("gap", sorted(KNOWN_GAPS))
def test_yes_is_refused_for_each_gap_the_list_knows(
    platforms: ModuleType,
    tmp_path: Path,
    gap: str,
) -> None:
    """An entry that uses a listed gap, in any spelling, cannot say ``yes``."""
    build(tmp_path, {"reusable-demo": workflow(KNOWN_GAPS[gap])})
    errors = errors_for(platforms, tmp_path, [entry("reusable-demo", "yes")])
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains("reusable-demo", gap, GAPS_FILE)
    assert_that(sorted(platforms.GAP_IDS)).is_equal_to(sorted(KNOWN_GAPS))


def test_yes_is_accepted_where_no_gap_is_used(
    platforms: ModuleType, tmp_path: Path
) -> None:
    """Old actions, prose in a description and calls outside the catalog are no gaps."""
    job = (
        "    steps:\n"
        f"      - uses: actions/upload-artifact@{PIN} # v3.2.2\n"
        "      - uses: actions/upload-pages-artifact@v2\n"
        "      - uses: ./.github/actions/not-in-the-catalog\n"
        '      - run: echo "cache-mode and job.workflow_sha as words"\n'
        "        env:\n          MODE: ${{ inputs.cache-mode }}\n"
    )
    described = workflow(job, description="Unset tracks ${{ job.workflow_sha }}")
    assert_that(
        accepted(platforms, tmp_path, {"reusable-demo": described}, [])
    ).is_equal_to(
        ["untested", "yes"],
    )


@pytest.mark.parametrize(
    ("job", "allowed"),
    [
        pytest.param(f"    steps:\n{UPLOAD_V7}", ["no"], id="every-run"),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}        if: always()\n", ["no"], id="always"
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}        if: inputs.upload\n",
            ["no", "untested"],
            id="conditional-step",
        ),
        pytest.param(
            f"    if: inputs.publish\n    steps:\n{UPLOAD_V7}",
            ["no", "untested"],
            id="conditional-job",
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}        continue-on-error: true\n",
            ["no", "untested"],
            id="failure-forgiven",
        ),
        pytest.param(
            f"    steps:\n      - uses: actions/upload-artifact@{PIN}\n",
            ["no", "untested"],
            id="version-not-readable",
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}        if: ${{{{ always() }}}}\n",
            ["no"],
            id="always-in-braces",
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}        if: always()"
            " && steps.server-stop.outcome != 'failure'\n",
            ["no"],
            id="always-but-silent-after-the-stop",
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}      # Before: uses: {ARTIFACT} # v3.2.2\n",
            ["no"],
            id="stale-version-in-a-comment",
        ),
        pytest.param(
            f"    steps:\n      - uses: actions/upload-artifact@{PIN} # 1st upload\n",
            ["no", "untested"],
            id="comment-is-no-version",
        ),
        pytest.param(
            f"    steps:\n{UPLOAD_V7}      - run: |\n          uses: {ARTIFACT} # v3\n",
            ["no", "untested"],
            id="two-versions-for-one-pin",
        ),
        pytest.param(KNOWN_GAPS["cache-mode"], ["untested"], id="unproven-gap"),
        pytest.param(STEPS, ["untested", "yes"], id="no-gap"),
    ],
)
def test_no_is_required_only_where_every_run_reaches_a_failing_gap(
    platforms: ModuleType,
    tmp_path: Path,
    job: str,
    allowed: list[str],
) -> None:
    """A sure use proves ``no``; ``no`` without a failing gap is refused."""
    files = {"reusable-demo": workflow(job)}
    assert_that(accepted(platforms, tmp_path, files, [])).is_equal_to(allowed)


@pytest.mark.parametrize(
    ("tail", "callee", "allowed"),
    [
        pytest.param("", "no", ["no"], id="always-calls-no"),
        pytest.param("/", "no", ["no"], id="trailing-slash"),
        pytest.param(
            "\n        if: inputs.sign", "no", ["no", "untested"], id="may-call-no"
        ),
        pytest.param("", "untested", ["untested"], id="calls-untested"),
    ],
)
def test_a_called_entry_counts(
    platforms: ModuleType,
    tmp_path: Path,
    tail: str,
    callee: str,
    allowed: list[str],
) -> None:
    """A workflow is ``no`` when an action it always calls is ``no``."""
    step = "- uses: actions/attest@v4\n      if: inputs.attest\n"
    files = {
        "reusable-demo": workflow(
            "    steps:\n"
            f"      - uses: ./.lgtm-ci-tooling/.github/actions/made-up{tail}\n",
        ),
        "made-up": f"{ACTION_HEAD}  steps:\n    {step}",
    }
    others = [entry("made-up", callee)]
    assert_that(accepted(platforms, tmp_path, files, others)).is_equal_to(allowed)


def test_a_nested_workflow_call_names_the_called_entry(
    platforms: ModuleType,
    tmp_path: Path,
) -> None:
    """A job that calls a workflow marked ``no`` makes its caller ``no``."""
    caller = (
        "---\nname: Made up\non:\n  workflow_call:\njobs:\n  nested:\n"
        "    uses: ./.github/workflows/reusable-inner.yml\n"
    )
    inner = workflow(f"    steps:\n{UPLOAD_V7}")
    build(tmp_path, {"reusable-outer": caller, "reusable-inner": inner})
    entries = [entry("reusable-inner", "no"), entry("reusable-outer", "untested")]
    errors = errors_for(platforms, tmp_path, entries)
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains(
        "reusable-outer", 'must be "no"', "`reusable-inner`"
    )


@pytest.mark.parametrize(
    ("old", "allowed"),
    [
        pytest.param("verify-attestation", ["no"], id="every-run"),
        pytest.param("prepare-pypi-upload", ["no", "untested"], id="some-runs"),
    ],
)
def test_the_list_names_entries_whose_scripts_use_a_gap(
    platforms: ModuleType,
    tmp_path: Path,
    old: str,
    allowed: list[str],
) -> None:
    """A need the scan cannot read is stated in the list: every run, or some."""
    gaps = REAL_GAPS.replace(old, "reusable-demo")
    build(tmp_path, {"reusable-demo": workflow(STEPS)}, gaps=gaps)
    accepted_values = [
        value
        for value in ("no", "untested", "yes")
        if not errors_for(platforms, tmp_path, [entry("reusable-demo", value)])
    ]
    assert_that(gaps).is_not_equal_to(REAL_GAPS)
    assert_that(accepted_values).is_equal_to(allowed)


def test_every_entry_that_runs_gh_attestation_is_named_in_the_list(
    platforms: ModuleType,
) -> None:
    """Scripts are not scanned, so the list (or a reason here) covers each caller."""
    scripts = [
        f"/{path.name}"
        for path in (PROJECT_ROOT / "scripts/ci").rglob("*.sh")
        if re.search(r"^[^#\n]*attestation verify", path.read_text("utf-8"), re.M)
    ]
    files = [
        *(PROJECT_ROOT / ".github/workflows").glob("reusable-*.yml"),
        *(PROJECT_ROOT / ".github/actions").glob("*/action.yml"),
    ]
    callers = {
        file.parent.name if file.name == "action.yml" else file.stem
        for file in files
        if any(script in file.read_text("utf-8") for script in scripts)
    }
    rows = platforms.load_gaps(repo_root=PROJECT_ROOT)["gaps"]
    row = next(row for row in rows if row["id"] == "attestations")
    covered = {*row["entries"], *row["some-runs"], *NO_ATTESTATION_CALL}
    assert_that(scripts).contains("/verify-attestation.sh", "/python-dist.sh")
    assert_that(sorted(callers - covered)).is_empty()
    assert_that(sorted(covered - callers)).is_empty()


def test_the_list_names_only_entries_of_the_catalog(platforms: ModuleType) -> None:
    """A typing error in the list would silently drop what it states."""
    catalog = yaml.safe_load((PROJECT_ROOT / "catalog/catalog.yml").read_text("utf-8"))
    known = {item["id"] for item in catalog["entries"]}
    for row in platforms.load_gaps(repo_root=PROJECT_ROOT)["gaps"]:
        named = [*row["entries"], *row["some-runs"]]
        assert_that(sorted(set(named) - known)).is_empty()
        assert_that(named).described_as(row["id"]).does_not_contain_duplicates()


@pytest.mark.parametrize(
    "expression",
    [
        "job.workflow_sha",
        "job['workflow_sha']",
        "job[ 'workflow_ref' ]",
        "JOB.WORKFLOW_SHA",
    ],
)
def test_job_workflow_in_an_action_output_is_a_gap(
    expression: str,
    platforms: ModuleType,
    tmp_path: Path,
) -> None:
    """A composite action's ``outputs:`` can read the context too."""
    action = (
        f"{ACTION_HEAD}  steps: []\noutputs:\n  pin:\n"
        f"    description: Made up\n    value: ${{{{ {expression} }}}}\n"
    )
    build(tmp_path, {"made-up": action})
    errors = errors_for(platforms, tmp_path, [entry("made-up", "yes")])
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains('cannot be "yes"', "job-workflow-context")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        pytest.param(
            'checked: "2026', "checked: 2026", "`checked` must be a quoted", id="date"
        ),
        pytest.param(
            "since: none", "since: 3.20", "gap `artifact-v4` needs", id="version"
        ),
        pytest.param(
            "effect: fails", "effect: stops", "gap `artifact-v4` needs", id="effect"
        ),
        pytest.param(
            "source: https://", "source: http://", "gap `artifact-v4`", id="source"
        ),
        pytest.param(
            "id: cache-mode", "id: made-up", "gap ids must be exactly", id="unknown-id"
        ),
        pytest.param(
            "- prepare-pypi-upload", "- 3.5", "gap `attestations` needs", id="name"
        ),
    ],
)
def test_a_broken_gap_list_is_reported(
    platforms: ModuleType,
    tmp_path: Path,
    old: str,
    new: str,
    message: str,
) -> None:
    """Values must be strings (an unquoted 3.20 is the number 3.2) and ids known."""
    build(tmp_path, {}, gaps=REAL_GAPS.replace(old, new, 1))
    errors = errors_for(platforms, tmp_path, [])
    assert_that(REAL_GAPS).contains(old)
    assert_that(errors).is_length(1)
    assert_that(errors[0]).contains(GAPS_FILE, "unusable", message)


def test_the_catalog_page_names_the_reason_and_its_source(
    platforms: ModuleType,
    tmp_path: Path,
) -> None:
    """A ``no`` entry shows what it needs with the link; the section is dated."""
    entries = [entry("reusable-demo", "no")]
    build(
        tmp_path,
        {"reusable-demo": workflow(f"    cache-mode: read\n    steps:\n{UPLOAD_V7}")},
    )
    bullets, section = platforms.page_parts(repo_root=tmp_path, entries=entries)
    assert_that(bullets["reusable-demo"][0]).is_equal_to(
        "- **Platforms:** github.com `yes`, Enterprise Cloud `untested`, "
        "Enterprise Server `no`",
    )
    assert_that(bullets["reusable-demo"][1]).contains(
        "- **On Enterprise Server:** needs `actions/upload-artifact`",
        "([source](https://github.com/actions/upload-artifact#ghes-support))",
        "; uses `cache-mode` on a workflow or a job",
    )
    assert_that("\n".join(section)).contains(
        "Read on 2026-12-29 from the linked sources",
        "3.23 was the newest version",
        "| Enterprise Server | 0 | 0 | 1 |",
        "| artifact attestations | stops | none yet |",
    )


def test_the_real_catalog_agrees_with_the_real_files(platforms: ModuleType) -> None:
    """Every entry of this repository has a line the files allow."""
    catalog = platforms.catalog_lib.load_catalog(
        path=PROJECT_ROOT / platforms.catalog_lib.CATALOG_RELPATH,
    )
    assert_that(errors_for(platforms, PROJECT_ROOT, catalog["entries"])).is_empty()
