# SPDX-License-Identifier: MIT
"""The formatter's own read of ``.osv-scanner.toml`` never contradicts itself (#1820).

``format-security-comment.py`` reads the suppression file to list entries
lintro's probe does not classify. An ``IgnoredVulns`` of the wrong type (a
scalar, a string, a table) is a malformed file like one that does not parse:
the comment carries the could-not-be-read notice and the formatter succeeds,
never a ``TypeError``. "No suppressions configured." appears only when the
file was read (or is absent); when it could not be read the comment says so
and never claims there are none.

Fixtures ``formatter`` and ``workspace`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from assertpy import assert_that
from security_comment_support import write_result

TOML = ".osv-scanner.toml"
NO_SUPPRESSIONS = "No suppressions configured."
NOTICE = (
    "_Expiry not decided: the suppression check's rules could not be applied "
    "(the suppression file could not be read or is malformed), so no entry of "
    "`.osv-scanner.toml` is listed here._"
)
SCAN: dict[str, object] = {"issues_count": 0, "success": True}
PROBE_ROW = "| `GHSA-probe` | 2099-12-31 | Active | r |"
PROBE = {
    "id": "GHSA-probe",
    "ignore_until": "2099-12-31",
    "reason": "r",
    "status": "active",
}

#: ``IgnoredVulns`` values of the wrong type, each a whole file.
WRONG_TYPE: dict[str, str] = {
    "integer": "IgnoredVulns = 1\n",
    "boolean": "IgnoredVulns = true\n",
    "string": 'IgnoredVulns = "GHSA-x"\n',
    "date": "IgnoredVulns = 2026-01-01\n",
    "table": '[IgnoredVulns]\nid = "GHSA-x"\n',
}
#: ``IgnoredVulns`` arrays holding an item that is not a table (R1 on #1902):
#: the shared rules reject them, so the formatter must too.
NOT_TABLES: dict[str, str] = {
    "string-array": 'IgnoredVulns = ["GHSA-1"]\n',
    "mixed-array": (
        'IgnoredVulns = [{ id = "GHSA-1", ignoreUntil = 2099-12-31 }, 1]\n'
    ),
}
#: The probe row lintro would write for the dated ``GHSA-1`` entry.
MATCHING_PROBE = {
    "id": "GHSA-1",
    "ignore_until": "2099-12-31",
    "reason": "r",
    "status": "active",
}
MATCHING_ROW = "| `GHSA-1` | 2099-12-31 | Active | r |"
#: Probe metadata on a successful zero-finding scan: absent, empty, matching.
PROBE_METADATA: dict[str, dict[str, object]] = {
    "absent-probe": SCAN,
    "empty-probe": {**SCAN, "metadata": {"suppressions": []}},
    "matching-probe": {**SCAN, "metadata": {"suppressions": [MATCHING_PROBE]}},
}
#: Files that do not parse, each a whole file.
NOT_TOML: dict[str, str | bytes] = {
    "not-toml": "IgnoredVulns = [\n",
    "not-utf-8": b'[[IgnoredVulns]]\nid = "GHSA-\xff"\n',
}


def _refuse_read(_file: object) -> dict[str, object]:
    """Fail the way reading an unreadable suppression file does."""
    raise PermissionError(13, "Permission denied")


def _comment(
    formatter: ModuleType,
    workspace: Path,
    toml: str | bytes | None,
    result: dict[str, object] | None = None,
) -> str:
    """Write the report and the suppression file, then format the comment.

    Args:
        formatter: The formatter module.
        workspace: The working directory.
        toml: The suppression file's content; ``None`` writes no file.
        result: The ``osv_scanner`` result; a clean scan when omitted.

    Returns:
        The comment, which must not be ``None``.
    """
    json_path = write_result(workspace, result or SCAN)
    if toml is not None:
        raw = toml if isinstance(toml, bytes) else toml.encode("utf-8")
        (workspace / TOML).write_bytes(raw)
    output = formatter.format_comment(str(json_path))
    assert_that(output).is_not_none()
    return str(output)


@pytest.mark.parametrize("toml", list(WRONG_TYPE))
def test_a_wrongly_typed_ignored_vulns_is_a_malformed_file(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    toml: str,
) -> None:
    """A scalar, string or table IgnoredVulns gets the notice, not a TypeError."""
    output = _comment(formatter, workspace, WRONG_TYPE[toml])

    assert_that(output).contains(NOTICE).does_not_contain(NO_SUPPRESSIONS)
    err = capsys.readouterr().err
    assert_that(err).contains("IgnoredVulns must be an array")
    assert_that(err).does_not_contain("Traceback")


@pytest.mark.parametrize("toml", list(WRONG_TYPE))
def test_main_succeeds_on_a_wrongly_typed_ignored_vulns(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    toml: str,
) -> None:
    """main prints the comment and exits 0 where it used to raise TypeError."""
    json_path = write_result(workspace, SCAN)
    (workspace / TOML).write_text(WRONG_TYPE[toml], encoding="utf-8")
    monkeypatch.setattr(formatter.sys, "argv", ["f", str(json_path)])

    formatter.main()

    assert_that(capsys.readouterr().out).contains(NOTICE)


@pytest.mark.parametrize("probe", list(PROBE_METADATA))
@pytest.mark.parametrize("toml", list(NOT_TABLES))
def test_an_array_with_an_item_that_is_not_a_table_is_a_malformed_file(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    toml: str,
    probe: str,
) -> None:
    """A non-table item makes the whole file malformed: notice, no TOML rows.

    Never "No suppressions configured.", never a row read from the file, and
    never a failed formatter; a probe row lintro classified on its own stays.
    """
    output = _comment(formatter, workspace, NOT_TABLES[toml], PROBE_METADATA[probe])

    assert_that(output).contains(NOTICE).does_not_contain(NO_SUPPRESSIONS)
    (
        assert_that(output)
        .does_not_contain("Staleness unknown")
        .does_not_contain("Expiry unknown")
    )
    if probe == "matching-probe":
        assert_that(output).contains(MATCHING_ROW)
        assert_that(output.index(MATCHING_ROW)).is_less_than(output.index(NOTICE))
    else:
        assert_that(output).does_not_contain("`GHSA-1`")
    err = capsys.readouterr().err
    assert_that(err).contains("IgnoredVulns must be an array of tables")
    (
        assert_that(err)
        .does_not_contain("Traceback")
        .does_not_contain("Suppression status unavailable")
    )


@pytest.mark.parametrize("toml", list(NOT_TOML))
def test_a_file_that_does_not_parse_never_claims_no_suppressions(
    formatter: ModuleType,
    workspace: Path,
    toml: str,
) -> None:
    """A malformed file gets the notice and never 'No suppressions configured.'"""
    output = _comment(formatter, workspace, NOT_TOML[toml])

    assert_that(output).contains(NOTICE).does_not_contain(NO_SUPPRESSIONS)


def test_an_unreadable_file_never_claims_no_suppressions(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A file the formatter cannot open gets the notice, not the empty claim."""
    monkeypatch.setattr(formatter, "tomllib", SimpleNamespace(load=_refuse_read))

    output = _comment(formatter, workspace, '[[IgnoredVulns]]\nid = "GHSA-x"\n')

    assert_that(output).contains(NOTICE).does_not_contain(NO_SUPPRESSIONS)
    assert_that(capsys.readouterr().err).contains("PermissionError")


def test_an_empty_probe_list_with_a_malformed_file_never_claims_none(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """An empty probe list beside an unreadable file shows only the notice."""
    result = {**SCAN, "metadata": {"suppressions": []}}

    output = _comment(formatter, workspace, "IgnoredVulns = 1\n", result)

    assert_that(output).contains(NOTICE).does_not_contain(NO_SUPPRESSIONS)


def test_probe_rows_stay_beside_the_notice_for_a_malformed_file(
    formatter: ModuleType,
    workspace: Path,
) -> None:
    """Classified probe rows are still listed above the could-not-be-read notice."""
    result = {**SCAN, "metadata": {"suppressions": [PROBE]}}

    output = _comment(formatter, workspace, "IgnoredVulns = 1\n", result)

    assert_that(output).contains(PROBE_ROW, NOTICE).does_not_contain(NO_SUPPRESSIONS)
    assert_that(output.index(PROBE_ROW)).is_less_than(output.index(NOTICE))


@pytest.mark.parametrize(
    "toml",
    [None, "", "# no suppressions\n", "IgnoredVulns = []\n"],
    ids=["absent", "empty", "comment-only", "empty-array"],
)
@pytest.mark.parametrize(
    "result",
    [SCAN, {**SCAN, "metadata": {"suppressions": []}}],
    ids=["no-probe", "empty-probe"],
)
def test_a_file_read_with_no_entries_reports_no_suppressions(
    formatter: ModuleType,
    workspace: Path,
    capsys: pytest.CaptureFixture[str],
    toml: str | None,
    result: dict[str, object],
) -> None:
    """A file that was read and holds no entry still says there are none."""
    output = _comment(formatter, workspace, toml, result)

    assert_that(output).contains(NO_SUPPRESSIONS).does_not_contain(NOTICE)
    assert_that(capsys.readouterr().err).is_empty()
