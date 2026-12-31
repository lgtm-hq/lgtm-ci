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


@pytest.mark.parametrize("reason", [None, "completed", "not_planned"])
@pytest.mark.parametrize("subject", ["container image publishing", "shared CI logic"])
def test_public_title_edits(reason: str | None, subject: str) -> None:
    """Keep edits in scanner-shaped titles when every source is public."""
    members = [VISIBLE, workflow("another", False)]
    title, body = model.render((members, [], 1.0), 0.8)
    edited = title.replace(VISIBLE.job, subject)
    issue = {
        "number": 1,
        "state": "closed" if reason else "open",
        "state_reason": reason,
        "title": edited,
        "body": body,
    }
    api = FakeGitHub([issue])
    scan.reconcile(
        api,
        [(VISIBLE.fingerprint, title, body)],
        cap=5,
        dry_run=False,
        public_repositories={unit.repository for unit in members},
    )
    assert_that(api.issues[0]["title"]).is_equal_to(edited)
    updated = scan.refreshed_title(edited, title.replace("2 repos", "3 repos"))
    assert_that(updated).is_equal_to(edited.replace("2 repos", "3 repos"))


@pytest.mark.parametrize("prefix", ["- [x] ", "* ", "- ~~", "    - "])
@pytest.mark.parametrize("legacy", [False, True])
def test_edited_member_rows(prefix: str, legacy: bool) -> None:
    """Changing list markup cannot prevent privacy cleanup."""
    former = replace(HIDDEN, private=False)
    _, body = model.render(([former, VISIBLE], [], 1.0), 0.8)
    body = body.replace("- `org/hidden", prefix + "`org/hidden")
    body = body.replace("(job `hidden-job`)", "(job `hidden-job`) hidden-note")
    if legacy:
        body = body.replace(model.MEMBERS_BEGIN, "").replace(model.MEMBERS_END, "")
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain("hidden-")
    assert_that(cleaned).contains(COUNT, VISIBLE.repository)


def test_unexpected_error_chain(capsys: pytest.CaptureFixture[str]) -> None:
    """A secondary error cannot print a private source exception or traceback."""
    error = IndexError(HIDDEN.job)
    error.__cause__ = ValueError(HIDDEN.path)
    with (
        patch.object(scan, "main", side_effect=error),
        pytest.raises(SystemExit) as stopped,
    ):
        scan.cli()
    assert_that(stopped.value.code).is_equal_to(1)
    assert_that(stopped.value.__suppress_context__).is_true()
    output = capsys.readouterr()
    assert_that(output.err).contains("duplication scan failed")
    for private in ("hidden-", "Traceback"):
        assert_that(output.out + output.err).does_not_contain(private)


def test_catalog_cleanup_ignores_quoted_phrase() -> None:
    """A prose reference to the example heading cannot mask the catalog block."""
    _, body = model.render(([VISIBLE], [CATALOG], 1.0), 0.8)
    note = "I saw Public example from `somewhere` in the report.\n"
    cleaned = scan.redact_historical_body(note + body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain(CATALOG.reference)
    assert_that(cleaned).contains(note, VISIBLE.source)


def test_unattributed_input_at_end() -> None:
    """Even a truncated last line must lose unverifiable input names."""
    body = "Owner note.\nAction input names: `hidden-input`."
    cleaned = scan.redact_historical_body(body, set(), "")
    assert_that(cleaned).is_equal_to("Owner note.\n")


def test_coverage_os_error() -> None:
    """Coverage I/O failures still trigger historical cleanup."""
    title, body = model.render(([replace(HIDDEN, private=False)], [], 1.0), 0.8)
    api = FakeGitHub([{"number": 1, "state": "open", "title": title, "body": body}], [])
    with (
        offline_cli(False),
        patch.dict("os.environ", GH_TOKEN="fixture"),
        patch.object(scan, "GitHub", return_value=api),
        patch.object(api, "verify_source_coverage", side_effect=OSError(HIDDEN.path)),
        pytest.raises(OSError),
    ):
        scan.main()
    assert_that(api.writes).is_length(1)
    assert_that(json.dumps(api.issues)).does_not_contain("hidden-")


def test_human_catalog_list() -> None:
    """A maintainer's list under a familiar heading is outside scanner ownership."""
    _, body = model.render(([HIDDEN], [], 1.0), 0.8)
    note = "\nExisting catalog implementation(s):\n\n- `example` for context\n- More.\n"
    assert_that(scan.redact_historical_body(body + note, set(), "")).ends_with(note)


def test_missing_allowlist_message(capsys: pytest.CaptureFixture[str]) -> None:
    """Explain a missing allowlist without revealing the argument path."""
    with patch("sys.argv", ["scan", "--exceptions", HIDDEN.path]):
        assert_that(scan.cli()).is_equal_to(1)
    error = capsys.readouterr().err
    assert_that(error).contains("required allowlist missing")
    assert_that(error).does_not_contain("hidden-")


def test_readiness_permission_message(capsys: pytest.CaptureFixture[str]) -> None:
    """Readiness reports a fixed diagnostic for an incorrect grant."""
    with (
        patch("sys.argv", ["scan", "--check-readiness"]),
        patch.dict(
            "os.environ",
            DUPLICATION_SCAN_APP_ID="1",
            DUPLICATION_SCAN_APP_PRIVATE_KEY="fixture",
        ),
        patch.object(
            scan,
            "app_api",
            return_value={
                "id": 1,
                "account": {"id": 2, "login": "lgtm-hq", "type": "Organization"},
                "repository_selection": "all",
                "permissions": {"contents": "write"},
            },
        ),
    ):
        assert_that(scan.cli()).is_equal_to(1)
    error = capsys.readouterr().err
    assert_that(error).contains("permissions must be a read-only mapping")


def test_generated_title_tracks_departing_member() -> None:
    """A former member can turn private after its last row has disappeared."""
    alpha, beta, gamma = (workflow(name, False) for name in ("alpha", "beta", "gamma"))
    public = {alpha.repository, beta.repository, gamma.repository}
    api = FakeGitHub()
    for members, verified in (
        ([HIDDEN, workflow("another", True)], public),
        ([HIDDEN, alpha], public),
        ([beta, gamma], public),
        ([beta, gamma], public - {alpha.repository}),
    ):
        groups = model.clusters(members, [], 0.8)
        findings = scan.publication_findings(groups, verified, 0.8)
        scan.reconcile(
            api, findings, dry_run=False, cap=5, public_repositories=verified
        )
        assert_that(api.issues).is_length(1)
        if alpha in members:
            assert_that(api.issues[0]["title"]).contains(alpha.job)
            assert_that(api.issues[0]["body"]).does_not_contain("Public example from")
    assert_that(json.dumps(api.issues)).does_not_contain("alpha")
    assert_that(api.issues[0]["title"]).contains(beta.job)


def test_public_member_annotation() -> None:
    """A note with a key and value is not a second repository."""
    _, body = model.render(([VISIBLE], [], 1.0), 0.8)
    body = body.replace("visible-job`)", "visible-job`) sets `shell`: `bash`")
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).is_equal_to(body)


def test_input_note_after_public_example() -> None:
    """Keep a trailing note while its example is verified public."""
    _, body = model.render(([VISIBLE], [], 1.0), 0.8)
    body += "\nAction input names: owner note"
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).is_equal_to(body)
    hidden = scan.redact_historical_body(body, set(), "")
    assert_that(hidden).does_not_contain("owner note")


@pytest.mark.parametrize(
    "name",
    [
        "**org/hidden-repo**",
        "~~org/hidden-repo~~",
        "[org/hidden-repo](#note)",
        "org/hidden-repo",
        "`org/hidden-repo`",
    ],
)
def test_rewritten_member(name: str) -> None:
    """A rewritten repository name still counts even without the original markup."""
    _, body = model.render(([VISIBLE], [], 1.0), 0.8)
    row = f"- {name} → hidden-path\n"
    body = body.replace(model.MEMBERS_END, row + model.MEMBERS_END)
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain("hidden-")
    assert_that(cleaned).contains(COUNT, VISIBLE.repository)


def test_catalog_after_earlier_example() -> None:
    """Only an example below the members can end the generated catalog search."""
    _, body = model.render(([VISIBLE], [CATALOG], 1.0), 0.8)
    example = f"Public example from `{VISIBLE.repository}`:\n\n```\nfirst\n```\n"
    cleaned = scan.redact_historical_body(example + body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain(CATALOG.reference)
    assert_that(cleaned).contains(example, VISIBLE.source)


@pytest.mark.parametrize(
    "fence", ["```yaml", "~~~yaml", "    ```", "```unfinished", "```longer"]
)
def test_edited_example_preserves_notes(fence: str) -> None:
    """Remove only unverified source, even with an unclosed fence."""
    title, body = model.render(
        ([replace(HIDDEN, private=False), VISIBLE], [], 1.0), 0.8
    )
    note = "Public example of a fix:\n```sh\necho keep\n```\n"
    body = body.replace("Public example from", note + "Public example from")
    body = body.replace("\n```\necho hidden", f"\n{fence}\necho hidden")
    if fence.endswith("unfinished"):
        body = body.rstrip().removesuffix("```")
    else:
        body = body.rstrip().removesuffix("```") + fence.lstrip()[:3]
        body += "``\nAfter" if fence.endswith("longer") else "\nAfter"
    api = FakeGitHub([{"title": title, "body": body, "state": "closed", "number": 1}])
    scan.historical_issues(
        api, [], public_repositories={VISIBLE.repository}, dry_run=False
    )
    cleaned = api.issues[0]["body"]
    assert_that(cleaned).contains(note, VISIBLE.repository, COUNT)
    assert_that(json.dumps(api.issues + api.writes)).does_not_contain("hidden-")
    if not fence.endswith("unfinished"):
        assert_that(cleaned).contains("After")


@pytest.mark.parametrize("gap", ["\n", "\n \n", "\n\n\n", "  \n\n", "\r\n\r\n"])
def test_blank_lines_do_not_keep_an_unverified_example(gap: str) -> None:
    """Markdown shows the example with any number of blank lines before it."""
    _, body = model.render(([replace(HIDDEN, private=False), VISIBLE], [], 1.0), 0.8)
    head = f"Public example from `{HIDDEN.repository}`:"
    assert_that(body).contains(f"{head}\n\n")
    body = body.replace(f"{head}\n\n", head + gap)
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain("echo hidden")
    assert_that(cleaned).does_not_contain(HIDDEN.repository)


def test_longer_fence_inside_an_example_does_not_end_it() -> None:
    """Code after a longer fence line still belongs to the unverified example."""
    _, body = model.render(([replace(HIDDEN, private=False), VISIBLE], [], 1.0), 0.8)
    body = body.replace("echo hidden", "````\necho hidden")
    cleaned = scan.redact_historical_body(body, {VISIBLE.repository}, "")
    assert_that(cleaned).does_not_contain("echo hidden")


def test_keep_triage_notes() -> None:
    """A person's notes, including fenced code, never become a private count."""
    _, body = model.render(([VISIBLE, workflow("other", False)], [], 1.0), 0.8)
    body = body.replace("Members:", "Members:\n- [ ] migrate first\n(a note)")
    body += "\nSee the example from `docs/README.md`.\n~~~\ncode\n~~~\n"
    public = {VISIBLE.repository, "org/other-repo"}
    assert_that(scan.privacy_changes({"body": body}, public, {})).is_empty()


@pytest.mark.parametrize(
    "name",
    [
        "org/hidden-repo",
        "org/hidden-repo/.github/workflows/hidden-path.yml",
        "https://github.com/org/hidden-repo",
        "x/org/hidden-repo",
        "ghcr.io/org/hidden-repo:latest",
    ],
)
def test_mixed_member_line(name: str) -> None:
    """A public row must not publish a second, private repository."""
    line = f"- `org/visible-repo`: `a.yml` copied from {name}"
    assert_that(scan.redact_members(line, {VISIBLE.repository})).is_equal_to(COUNT)
