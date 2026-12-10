# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/security/format-security-comment.py``.

Covers the lintro result schemas the script consumes: the current
``metadata.suppressions`` key, the legacy ``ai_metadata`` key (py-lintro
< 0.95.0), neither key present, and suppressions present or absent.

Fixtures ``formatter``, ``workspace`` and ``install_fixture`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

RESULTS = "osv-results.json"
TOML = ".osv-scanner.toml"
METADATA_FIXTURE = "security/osv-results-metadata-suppressions.json"
NO_META_FIXTURE = "security/osv-results-no-suppressions-meta.json"
DATED_TOML_FIXTURE = "security/osv-scanner-active-stale-expired.toml"

STALE_ROW = "| `GHSA-stale-2222` | 2099-12-31 | :warning: **Stale — safe to remove** |"
EXPIRED_ROW = "| :warning: `GHSA-expired-3333` | **EXPIRED** 2020-01-01 |"
ACTIVE_ROW = "| `GHSA-active-1111` | 2099-12-31 | Active | still present |"
NO_SUPPRESSIONS = "No suppressions configured."
STALENESS_UNKNOWN = "_Staleness unknown: lintro's probe classifies only entries"
UNKNOWN = "Staleness unknown"
EXPIRED = ":warning: Expired | r"
CHECK_NOW = "2026-06-15T12:00:00Z"

Installer = Callable[[str, str], Path]


def _write_result(workspace: Path, result: dict[str, object]) -> Path:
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


@pytest.mark.parametrize(
    ("fixture", "expect_warning"),
    [
        (METADATA_FIXTURE, False),
        ("security/osv-results-legacy-ai-metadata.json", True),
    ],
    ids=["schema=metadata", "schema=legacy-ai_metadata"],
)
def test_probe_suppressions_render_status_table(
    formatter: ModuleType,
    install_fixture: Installer,
    capsys: pytest.CaptureFixture[str],
    fixture: str,
    expect_warning: bool,
) -> None:
    """Both schemas render the classified table; only legacy warns."""
    json_path = install_fixture(fixture, RESULTS)

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_not_none()
    assert_that(output).contains(ACTIVE_ROW, STALE_ROW, EXPIRED_ROW)
    assert_that(output).does_not_contain(NO_SUPPRESSIONS)
    stderr = capsys.readouterr().err
    if expect_warning:
        assert_that(stderr).contains("legacy 'ai_metadata'", "lgtm-hq/lgtm-ci#825")
    else:
        assert_that(stderr).is_empty()


def test_metadata_key_wins_over_legacy_key(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When both keys are present the current key is read and legacy ignored."""
    json_path = _write_result(
        workspace=workspace,
        result={
            "issues_count": 0,
            "success": True,
            "metadata": {"suppressions": [{"id": "GHSA-new", "status": "stale"}]},
            "ai_metadata": {
                "suppressions": [{"id": "GHSA-old", "status": "active"}],
            },
        },
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains("`GHSA-new`").does_not_contain("GHSA-old")
    assert_that(capsys.readouterr().err).is_empty()


def test_unusable_metadata_falls_back_to_legacy_with_warning(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A metadata object without a suppression list still honours legacy."""
    json_path = _write_result(
        workspace=workspace,
        result={
            "issues_count": 0,
            "success": True,
            "metadata": {"fixed_count": 0},
            "ai_metadata": {
                "suppressions": [{"id": "GHSA-old", "status": "active"}],
            },
        },
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains("| `GHSA-old` | ? | Active |  |")
    assert_that(capsys.readouterr().err).contains("legacy 'ai_metadata'")


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"metadata": {"fixed_count": 0}},
        {"metadata": {"suppressions": "nope"}},
        {"metadata": None, "ai_metadata": []},
    ],
    ids=["no-key", "metadata-without-suppressions", "non-list", "non-object"],
)
def test_absent_probe_list_without_toml_reports_no_suppressions(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    result: dict[str, object],
) -> None:
    """Absent or unusable probe metadata reads as 'probe did not run'."""
    json_path = _write_result(
        workspace=workspace,
        result={"issues_count": 0, "success": True, **result},
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(NO_SUPPRESSIONS)
    assert_that(capsys.readouterr().err).is_empty()


def test_empty_probe_list_reports_no_suppressions(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """Defensive: an empty list renders the empty message.

    lintro never emits an empty list (the key is omitted instead), so this
    only pins the behaviour for hand-written or future producers.
    """
    json_path = _write_result(
        workspace=workspace,
        result={"issues_count": 0, "success": True, "metadata": {"suppressions": []}},
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(NO_SUPPRESSIONS)


def test_clean_scan_without_probe_reports_no_suppressions(
    formatter: ModuleType,
    install_fixture: Installer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No probe metadata and no TOML is the legitimate nothing-to-classify case."""
    json_path = install_fixture("security/osv-results-clean.json", RESULTS)

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        "No security vulnerabilities found in dependencies.",
        NO_SUPPRESSIONS,
    )
    assert_that(capsys.readouterr().err).is_empty()


def test_neither_key_with_probe_eligible_toml_fails_loudly(
    formatter: ModuleType,
    install_fixture: Installer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing probe metadata with classifiable TOML entries is an error."""
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    install_fixture(DATED_TOML_FIXTURE, TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_none()
    stderr = capsys.readouterr().err
    assert_that(stderr).contains(
        "Suppression status unavailable",
        "'metadata.suppressions'",
        "'ai_metadata.suppressions'",
        "3 probe-eligible",
        "GHSA-active-1111",
        "GHSA-expired-3333",
        "Next steps",
    )


def test_scanner_error_keeps_diagnostic_when_probe_is_missing(
    formatter: ModuleType,
    workspace: Path,
    install_fixture: Installer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A failed scan has no probe data; the scanner error must stay visible."""
    json_path = _write_result(
        workspace=workspace,
        result={
            "issues_count": 0,
            "success": False,
            "output": "OSV-Scanner timed out after 300s",
        },
    )
    install_fixture(DATED_TOML_FIXTURE, TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        "### ⚠️ Scanner Error:",
        "OSV-Scanner timed out after 300s",
        "_Suppression status unavailable: the scan failed",
    )
    assert_that(capsys.readouterr().err).is_empty()


def test_neither_key_with_unclassifiable_toml_lists_entries_as_static(
    formatter: ModuleType,
    install_fixture: Installer,
) -> None:
    """Entries without ``ignoreUntil`` never reach the probe, so list them."""
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    install_fixture("security/osv-scanner-no-ignore-until.toml", TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        STALENESS_UNKNOWN,
        f"| `GHSA-xxxx-yyyy-zzzz` | ? | {UNKNOWN} | No fix available |",
    )
    assert_that(output).does_not_contain(NO_SUPPRESSIONS, "Active", "Stale")


def test_mixed_toml_lists_undated_entries_next_to_probe_table(
    formatter: ModuleType,
    install_fixture: Installer,
) -> None:
    """Undated entries the probe never saw are kept when probe data exists."""
    json_path = install_fixture(METADATA_FIXTURE, RESULTS)
    install_fixture("security/osv-scanner-mixed-dated-undated.toml", TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        STALE_ROW,
        STALENESS_UNKNOWN,
        f"| `GHSA-undated-4444` | ? | {UNKNOWN} | no expiry date |",
    )


def test_datetime_ignore_until_is_not_probe_eligible(
    formatter: ModuleType,
    workspace: Path,
    install_fixture: Installer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """lintro rejects TOML datetimes, so they must not trigger the failure."""
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    (workspace / TOML).write_text(
        '[[IgnoredVulns]]\nid = "GHSA-datetime-5555"\n'
        'ignoreUntil = 2099-12-31T00:00:00Z\nreason = "timestamp"\n',
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        STALENESS_UNKNOWN,
        f"| `GHSA-datetime-5555` | 2099-12-31T00:00:00+00:00 | {UNKNOWN} | timestamp |",
    )
    assert_that(capsys.readouterr().err).is_empty()


@pytest.mark.parametrize(
    ("entry", "row"),
    [
        (
            "ignoreUntil = 2026-06-15T11:59:59Z",
            "| :warning: `GHSA-dt-1` | **EXPIRED** 2026-06-15T11:59:59+00:00 "
            "| :warning: Expired | r |",
        ),
        (
            "ignoreUntil = 2026-06-15T12:00:00",
            "| :warning: `GHSA-dt-1` | **EXPIRED** 2026-06-15T12:00:00 "
            "| :warning: Expired | r |",
        ),
        (
            "ignoreUntil = 2026-06-15T12:00:01+00:00",
            f"| `GHSA-dt-1` | 2026-06-15T12:00:01+00:00 | {UNKNOWN} | r |",
        ),
        (
            "ignoreUntil = 2099-01-01T00:00:00Z\neffectiveUntil = 2026-06-01",
            f"| :warning: `GHSA-dt-1` | **EXPIRED** 2026-06-01 | {EXPIRED} |",
        ),
        (
            "ignoreUntil = 2020-01-01T00:00:00Z\neffectiveUntil = 2099-01-01T00:00:00Z",
            f"| `GHSA-dt-1` | 2099-01-01T00:00:00+00:00 | {UNKNOWN} | r |",
        ),
        (
            "effectiveUntil = 2026-06-14",
            f"| :warning: `GHSA-dt-1` | **EXPIRED** 2026-06-14 | {EXPIRED} |",
        ),
    ],
    ids=[
        "offset-past",
        "naive-now",
        "offset-future",
        "effective-past",
        "effective-future",
        "effective-only-date",
    ],
)
def test_unclassified_entry_expiry_follows_the_suppression_check(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    entry: str,
    row: str,
) -> None:
    """An entry the probe skips is expired exactly when the classifier says so."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    monkeypatch.setenv("TZ", "UTC")
    json_path = _write_result(workspace, {"issues_count": 0, "success": True})
    (workspace / TOML).write_text(
        f'[[IgnoredVulns]]\nid = "GHSA-dt-1"\n{entry}\nreason = "r"\n',
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(STALENESS_UNKNOWN, row)
    assert_that(output).does_not_contain("| Active |", "Stale —")


def test_duplicate_unclassified_id_is_expired_under_its_strictest_copy(
    formatter: ModuleType,
    workspace: Path,
    install_fixture: Installer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every copy of an ID shows the earliest lapse when any copy expired."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    (workspace / TOML).write_text(
        '[[IgnoredVulns]]\nid = "GHSA-dup"\nignoreUntil = 2099-01-01T00:00:00Z\n'
        '[[IgnoredVulns]]\nid = "GHSA-dup"\nignoreUntil = 2026-01-01T00:00:00Z\n',
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    expired = "| :warning: `GHSA-dup` | **EXPIRED** 2026-01-01T00:00:00+00:00 |"
    assert_that(output).is_not_none()
    assert_that(str(output).count(expired)).is_equal_to(2)


def test_undecidable_expiry_fails_instead_of_listing_entries(
    formatter: ModuleType,
    install_fixture: Installer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the classifier cannot run, the entries are not listed without expiry."""
    monkeypatch.setattr(formatter, "_CLASSIFIER", Path("/nonexistent/classify.py"))
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    install_fixture("security/osv-scanner-no-ignore-until.toml", TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_none()
    assert_that(capsys.readouterr().err).contains(
        "Suppression status unavailable: cannot decide expiry",
    )


def test_invalid_check_now_fails_instead_of_listing_entries(
    formatter: ModuleType,
    install_fixture: Installer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A malformed instant is the classifier's error, never a guessed expiry."""
    monkeypatch.setenv("CHECK_NOW", "yesterday")
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    install_fixture("security/osv-scanner-no-ignore-until.toml", TOML)

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_none()
    assert_that(capsys.readouterr().err).contains("CHECK_NOW must be one instant")


@pytest.mark.parametrize(
    ("entries", "fragment"),
    [
        ([None], "entry 0 is not an object"),
        ([{"id": "GHSA-x", "status": "active"}, {"status": "stale"}], "no string 'id'"),
        ([{"id": "GHSA-x"}], "status None"),
        ([{"id": "GHSA-x", "status": "ignored"}], "status 'ignored'"),
    ],
    ids=["non-object", "missing-id", "missing-status", "unknown-status"],
)
def test_malformed_probe_entries_fail_loudly(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    entries: list[object],
    fragment: str,
) -> None:
    """Probe lists that do not match lintro's entry shape are rejected."""
    json_path = _write_result(
        workspace=workspace,
        result={
            "issues_count": 0,
            "success": True,
            "metadata": {"suppressions": entries},
        },
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).is_none()
    assert_that(capsys.readouterr().err).contains(
        "malformed probe metadata",
        fragment,
    )


def test_vulnerability_table_renders_issue_rows(
    formatter: ModuleType,
    install_fixture: Installer,
) -> None:
    """Reported issues render as table rows with the lockfile path."""
    json_path = install_fixture("security/osv-results-with-vuln.json", RESULTS)

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        "### 🚨 Vulnerability Report:",
        "| GHSA-xxxx-yyyy-zzzz in example-crate | `Cargo.lock` |",
    )


def test_main_prints_markdown_on_success(
    formatter: ModuleType,
    install_fixture: Installer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI writes the comment body to stdout and returns normally."""
    json_path = install_fixture(METADATA_FIXTURE, RESULTS)
    monkeypatch.setattr("sys.argv", ["format-security-comment.py", str(json_path)])

    formatter.main()

    captured = capsys.readouterr()
    assert_that(captured.out).contains("### 🔍 Checks Performed:", STALE_ROW)
    assert_that(captured.err).is_empty()


def test_main_exits_nonzero_when_status_unavailable(
    formatter: ModuleType,
    install_fixture: Installer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The CLI exit code surfaces the loud failure to run-lintro-audit.sh."""
    json_path = install_fixture(NO_META_FIXTURE, RESULTS)
    install_fixture(DATED_TOML_FIXTURE, TOML)
    monkeypatch.setattr("sys.argv", ["format-security-comment.py", str(json_path)])

    with pytest.raises(SystemExit) as excinfo:
        formatter.main()

    assert_that(excinfo.value.code).is_equal_to(1)
    captured = capsys.readouterr()
    assert_that(captured.out).is_empty()
    assert_that(captured.err).contains("Suppression status unavailable")


@pytest.mark.parametrize(
    "count",
    ["3 | @org/team", -2, 1.5, True, 10**12],
    ids=["string", "negative", "fraction", "bool", "huge"],
)
def test_unreadable_issues_count_is_never_clean(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    count: object,
) -> None:
    """An unreadable issues_count says so and never reads as clean (#1676)."""
    json_path = _write_result(workspace, {"issues_count": count, "success": True})
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains(
        "⚠️ The report's `issues_count` value is not a number; see the job log.",
    )
    assert_that(output).does_not_contain("No security vulnerabilities", "@org/team")
    assert_that(capsys.readouterr().err).contains("issues_count is not a whole number")


@pytest.mark.parametrize(
    ("issues", "count"),
    [("oops", 0), ({}, 0), (None, 0), (3, 0), ("x", 2)],
    ids=["string", "object", "null", "number", "with-a-count"],
)
def test_issues_that_are_not_a_list_are_never_clean(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    issues: object,
    count: int,
) -> None:
    """A present ``issues`` that is not a list is unreadable (#1692)."""
    json_path = _write_result(
        workspace,
        {"issues_count": count, "success": True, "issues": issues},
    )
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains(
        "⚠️ The report's `issues` value is not a list; see the job log.",
    )
    assert_that(output).does_not_contain("No security vulnerabilities")
    if count:
        row = f"| {count} vulnerabilities found (details unavailable) |"
        assert_that(output).contains(row)
    assert_that(capsys.readouterr().err).contains("issues is not a list")


def test_absent_issues_beside_a_zero_count_stays_clean(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """lintro may leave ``issues`` out: with a count of 0 that is clean (#1692)."""
    json_path = _write_result(workspace, {"issues_count": 0, "success": True})
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains("No security vulnerabilities found").does_not_contain(
        "not a list",
    )


def test_unreadable_issues_count_falls_back_to_the_issues_list(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """With an issues list, an unreadable count still lists every issue (#1676)."""
    issues = [{"message": "GHSA-a in x", "file": "Cargo.lock"}, {"message": "GHSA-b"}]
    json_path = _write_result(
        workspace,
        {"issues_count": "many", "success": True, "issues": issues},
    )
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains("not a number", "| GHSA-a in x |", "| GHSA-b |")


def test_integral_float_issues_count_is_read(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """An issues_count of 2.0 reads as 2 (#1676)."""
    issues = [{"message": "GHSA-a", "file": "a"}, {"message": "GHSA-b", "file": "b"}]
    json_path = _write_result(
        workspace,
        {"issues_count": 2.0, "success": True, "issues": issues},
    )
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains("| GHSA-a |").does_not_contain("not a number")


@pytest.mark.parametrize(
    ("extra", "notice"),
    [
        ({"issues_count": 0}, "is below the issues it lists"),
        ({}, "value is not a number"),
    ],
    ids=["zero-count", "missing-count"],
)
def test_listed_issues_win_over_a_zero_or_missing_count(
    formatter: ModuleType,
    workspace: Path,
    extra: dict[str, object],
    notice: str,
) -> None:
    """Listed issues are never reported as clean, whatever issues_count says."""
    issues = [{"message": "GHSA-a", "file": "uv.lock"}]
    json_path = _write_result(workspace, {"success": True, "issues": issues, **extra})
    output = formatter.format_comment(str(json_path))
    assert_that(output).contains(notice, "| GHSA-a |")
    assert_that(output).does_not_contain("No security vulnerabilities")
