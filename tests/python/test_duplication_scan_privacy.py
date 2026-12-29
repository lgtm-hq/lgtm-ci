# SPDX-License-Identifier: MIT
"""Only counts may identify private or unverified duplication scan members."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from assertpy import assert_that
from duplication_scan_support import FakeGitHub, model, offline_cli, scan


def workflow(label: str, private: bool) -> model.Unit:
    """Give each workflow distinct identifiers and the same underlying operation."""
    return model.Unit(
        f"org/{label}-repo",
        f".github/workflows/{label}-path.yml",
        f"{label}-job",
        private,
        "steps",
        ("same",),
        f"echo {label}-source",
        (f"{label}-input",),
        core=("action:build",),
    )


HIDDEN = workflow("hidden", True)
VISIBLE = workflow("visible", False)
CATALOG = replace(
    workflow("catalog", False),
    shape=("different",),
    reference="shared-build",
    main="action:build",
    main_index=0,
)
COUNT = "- 1 file in private repositories"


def test_private_files_count_once_in_both_sections() -> None:
    """Repeated jobs and catalog matches count once per repository and path."""
    members = [HIDDEN, replace(HIDDEN, job="hidden-other"), VISIBLE]
    title, body = model.render((members, [CATALOG], 1.0), 0.8)
    candidates = model.catalog_subsequences(members, [CATALOG])
    manual = "\n".join(model.render_subsequences(candidates))
    for section in (title + body, manual):
        assert_that(section).does_not_contain("hidden-")
        assert_that(section.count(COUNT)).is_equal_to(1)
        assert_that(section).contains(VISIBLE.repository, VISIBLE.path, VISIBLE.job)
        assert_that(section).contains(CATALOG.reference)
    assert_that(body).contains(VISIBLE.source, "visible-input")


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("mode", ["complete", "unknown", "partial"])
def test_report_sinks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], dry_run: bool, mode: str
) -> None:
    """Every report sink and live issue uses the same visibility decision."""
    hidden = replace(HIDDEN, private=mode != "unknown")
    repos = [
        {
            "full_name": unit.repository,
            "private": unit.private,
            "archived": False,
            "files": {},
        }
        for unit in (hidden, VISIBLE)
    ]
    api = FakeGitHub(repositories=repos)
    if mode == "partial":
        api.skipped["invalid source"] = 1
    summary, report = tmp_path / "summary", tmp_path / "report"
    with (
        offline_cli(dry_run, "--report", str(report)),
        patch.dict("os.environ", GH_TOKEN="fixture", GITHUB_STEP_SUMMARY=str(summary)),
        patch.object(scan, "GitHub", return_value=api),
        patch.object(scan, "units", side_effect=[[hidden], [VISIBLE]]),
        patch.object(scan, "references", return_value=[CATALOG]),
        patch.object(
            api,
            "public_repositories",
            return_value={VISIBLE.repository, CATALOG.repository},
        ),
    ):
        assert_that(scan.main()).is_equal_to(int(mode == "partial" and not dry_run))
    output = capsys.readouterr()
    assert_that(output.out + output.err + json.dumps(api.writes)).does_not_contain(
        "hidden-"
    )
    assert_that(report.read_text()).is_equal_to(output.out)
    assert_that(summary.read_text()).is_equal_to(output.out)
    assert_that(output.out.count(COUNT)).is_equal_to(2)
    assert_that(output.out).contains(VISIBLE.path, CATALOG.reference)
    assert_that(api.writes).is_length(int(not dry_run and mode != "partial"))


@pytest.mark.parametrize("legacy", [False, True])
def test_failure_cleans_history(legacy: bool) -> None:
    """Failed scans clean generated titles and member rows even on rejected issues."""
    former = replace(HIDDEN, private=False)
    title, body = model.render(([former, VISIBLE], [], 1.0), 0.8)
    if legacy:
        body = body.replace(model.MEMBERS_BEGIN, "").replace(model.MEMBERS_END, "")
    issue = {
        "number": 1,
        "state": "closed",
        "state_reason": "not_planned",
        "title": title,
        "body": (body + "Owner notes.\n").replace("\n", "\r\n"),
    }
    api = FakeGitHub([issue])
    scan.cleanup_failed_scan(
        api, [{"full_name": VISIBLE.repository, "private": False}], dry_run=False
    )
    assert_that(json.dumps(api.writes)).does_not_contain("hidden-")
    assert_that(api.issues[0]["body"]).contains(COUNT, VISIBLE.job, "Owner notes.")
    assert_that(api.issues[0]["state_reason"]).is_equal_to("not_planned")
    scan.cleanup_failed_scan(api, [], dry_run=False)
    assert_that(api.issues[0]["body"]).contains("- 2 files in private repositories")
    assert_that(json.dumps(api.issues)).does_not_contain("visible-")
    scan.cleanup_failed_scan(api, [], dry_run=False)
    assert_that(api.writes).is_length(2)


def test_all_private_membership_and_rejection() -> None:
    """Count updates preserve issue markers and remembered rejections."""
    members = [HIDDEN, workflow("hidden-second", True)]
    api = FakeGitHub()
    for action in ("created", "updated", "unchanged", "suppressed"):
        groups = model.clusters(members, [], 0.8)
        findings = scan.publication_findings(groups, set(), 0.8)
        counts = scan.reconcile(
            api, findings, dry_run=False, cap=5, public_repositories=set()
        )
        assert_that(counts[action]).is_equal_to(1)
        assert_that(json.dumps(api.writes)).does_not_contain("hidden-")
        assert_that(api.issues).is_length(1)
        assert_that(api.issues[0]["body"]).contains(
            HIDDEN.fingerprint, f"{len(members)} files in private repositories"
        )
        if action == "created":
            members.append(replace(HIDDEN, path="hidden-extra.yml"))
        if action == "unchanged":
            api.issues[0].update(state="closed", state_reason="not_planned")


@pytest.mark.parametrize("dry_run", [True, False])
def test_failed_source_read(capsys: pytest.CaptureFixture[str], dry_run: bool) -> None:
    """Transport diagnostics and failed-run cleanup never repeat private input."""
    title, body = model.render(([replace(HIDDEN, private=False)], [], 1.0), 0.8)
    api = FakeGitHub(
        [{"number": 1, "state": "open", "title": title, "body": body}],
        [{"full_name": HIDDEN.repository, "private": True, "archived": False}],
    )
    with (
        offline_cli(dry_run),
        patch.dict("os.environ", GH_TOKEN="fixture"),
        patch.object(scan, "GitHub", return_value=api),
        patch.object(api, "files", side_effect=ValueError(str(HIDDEN))),
    ):
        assert_that(scan.cli()).is_equal_to(1)
    output = capsys.readouterr()
    assert_that(output.out).is_empty()
    assert_that(output.err).contains("ERROR")
    assert_that(output.err + json.dumps(api.writes)).does_not_contain("hidden-")
    assert_that(api.writes).is_length(int(not dry_run))


def test_catalog_visibility() -> None:
    """Only verified catalog subjects may remain on a historical issue."""
    reference = replace(CATALOG, repository=scan.TARGET)
    title, body = model.render(([HIDDEN], [reference], 1.0), 0.8)
    api = FakeGitHub([{"number": 1, "state": "open", "title": title, "body": body}])
    scan.historical_issues(api, [], public_repositories={scan.TARGET}, dry_run=False)
    assert_that(api.writes).is_empty()
    scan.historical_issues(api, [], public_repositories=set(), dry_run=False)
    assert_that(json.dumps(api.issues)).does_not_contain(CATALOG.reference)
    assert_that(api.issues[0]["body"]).contains(COUNT)


def test_catalog_visibility_recovers_once() -> None:
    """A verified catalog entry can return without repeated edits to the same issue."""
    reference = replace(CATALOG, repository=scan.TARGET, shape=HIDDEN.shape)
    groups = model.clusters([HIDDEN], [reference], 0.8)
    api = FakeGitHub()
    for public in ({scan.TARGET}, set(), {scan.TARGET}):
        findings = scan.publication_findings(groups, public, 0.8)
        scan.reconcile(api, findings, dry_run=False, cap=5, public_repositories=public)
        for field in ("title", "body"):
            visible = CATALOG.reference in api.issues[0][field]
            assert_that(visible).is_equal_to(bool(public))
        api.writes.clear()
        scan.reconcile(api, findings, dry_run=False, cap=5, public_repositories=public)
        assert_that(api.writes).is_empty()
