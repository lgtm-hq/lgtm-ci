# SPDX-License-Identifier: MIT
"""Expiry the suppression check cannot decide never costs the comment (#1803).

``format-security-comment.py`` decides the expiry of entries lintro's probe
does not classify by calling the suppression check's rules
(``scripts/ci/lib/suppression_rules.py``) in-process. Whatever stops that
decision (the module cannot be loaded, the rules cannot read the suppression
file, a malformed ``CHECK_NOW``, the rules failing), the comment keeps
everything it rendered before and lists the entries under a one-line notice
naming a fixed cause, and the formatter still succeeds; the detail goes to
stderr. An ``IgnoredVulns`` that is not an array of tables never reaches the
rules: the formatter rejects the whole file first and lists no entry of it.

Fixtures ``formatter`` and ``workspace`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import NamedTuple

import pytest
from assertpy import assert_that
from security_comment_support import write_result

TOML = ".osv-scanner.toml"
CHECK_NOW = "2026-06-15T12:00:00Z"
UNDATED = '[[IgnoredVulns]]\nid = "GHSA-undated"\nreason = "no fix"\n'
UNDATED_ROW = "| `GHSA-undated` | ? | Expiry unknown | no fix |"
UNDECIDED = "_Expiry not decided: the suppression check's rules could not be applied"
DECIDED = "_Staleness unknown: lintro's probe classifies only entries"
SCANNER_ERROR = "### ⚠️ Scanner Error:"
SCANNER_OUTPUT = "osv-scanner exploded"
CLEAN = "No security vulnerabilities found in dependencies."
SCANS: dict[str, dict[str, object]] = {
    "clean-scan": {"issues_count": 0, "success": True},
    "failed-scan": {"issues_count": 0, "success": False, "output": SCANNER_OUTPUT},
}
#: The fixed cause the notice names for each kind of failure.
UNLOADABLE = "(its rules could not be loaded)"
FILE = "(the suppression file could not be read or is malformed)"
BAD_CHECK_NOW = "(`CHECK_NOW` is not one instant)"
FAILED = "(its rules failed)"


def _refuse_read(_file: object) -> dict[str, object]:
    """Fail the way reading an unreadable suppression file does."""
    raise PermissionError(13, "Permission denied")


#: A ``tomllib`` stand-in whose reads fail like an unreadable file.
_NO_TOML = SimpleNamespace(load=_refuse_read)


def _raise_type_error(*_args: object) -> object:
    """Fail the way a defect in the rules would."""
    raise TypeError("unexpected")


class Scene(NamedTuple):
    """The formatter, the workspace and the means to break the rules."""

    formatter: ModuleType
    workspace: Path
    monkeypatch: pytest.MonkeyPatch

    def rules(self) -> ModuleType:
        """Return the ``suppression_rules`` module the formatter loads.

        Loading the formatter put ``scripts/ci/lib`` on ``sys.path``.
        """
        return importlib.import_module("suppression_rules")

    def report(self, scan: str, toml: str = UNDATED) -> Path:
        """Write the scan report and the suppression file into the workspace.

        Args:
            scan: A key of ``SCANS``.
            toml: The content of ``.osv-scanner.toml``.

        Returns:
            The report path.
        """
        json_path: Path = write_result(self.workspace, SCANS[scan])
        (self.workspace / TOML).write_text(toml, encoding="utf-8")
        return json_path


@pytest.fixture(name="scene")
def _scene(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Scene:
    """Bundle the fixtures every undecided-expiry test needs."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    return Scene(formatter, workspace, monkeypatch)


def _assert_kept(output: str | None, scan: str) -> None:
    """Assert the comment kept the scan verdict and listed the entry undecided.

    Args:
        output: The formatter's markdown.
        scan: A key of ``SCANS``.
    """
    assert_that(output).is_not_none()
    comment = str(output)
    assert_that(comment).contains(UNDECIDED, UNDATED_ROW)
    (
        assert_that(comment)
        .does_not_contain(DECIDED)
        .does_not_contain("Staleness unknown")
        .does_not_contain("EXPIRED")
    )
    if scan == "failed-scan":
        assert_that(comment).contains(SCANNER_ERROR, SCANNER_OUTPUT)
    else:
        assert_that(comment).contains(CLEAN)


#: Each way the decision can fail: the notice's cause and the logged detail.
CASES = {
    "unloadable": (UNLOADABLE, "ModuleNotFoundError"),
    "unreadable-file": (FILE, "cannot read suppression file"),
    "bad-check-now": (BAD_CHECK_NOW, "CHECK_NOW must be one instant"),
    "rules-fail": (FAILED, "TypeError: unexpected"),
}


@pytest.mark.parametrize("scan", list(SCANS))
@pytest.mark.parametrize("case", list(CASES))
def test_undecidable_expiry_keeps_the_comment(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
    case: str,
    scan: str,
) -> None:
    """Rules that cannot load or reject their input only add the notice."""
    formatter, monkeypatch = scene.formatter, scene.monkeypatch
    cause, detail = CASES[case]
    toml = UNDATED
    if case == "unloadable":
        monkeypatch.setattr(formatter, "_RULES", "suppression_rules_gone")
    elif case == "unreadable-file":
        monkeypatch.setattr(scene.rules(), "tomllib", _NO_TOML)
    elif case == "bad-check-now":
        monkeypatch.setenv("CHECK_NOW", "yesterday")
    else:
        monkeypatch.setattr(scene.rules(), "expiry_only", _raise_type_error)
    json_path = scene.report(scan, toml)

    output = formatter.format_comment(str(json_path))

    _assert_kept(output, scan)
    assert_that(output).contains(cause)
    err = capsys.readouterr().err
    assert_that(err).contains("cannot decide expiry", detail)
    assert_that(err).does_not_contain("Traceback")


@pytest.mark.parametrize("scan", list(SCANS))
def test_a_mixed_array_lists_no_entry_of_the_file(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
    scan: str,
) -> None:
    """An IgnoredVulns array with a non-table item is malformed as a whole.

    The formatter rejects it as the rules do (#1820, R1 on #1902), so no
    partial row from the file and no claim that there are no suppressions.
    """
    toml = 'IgnoredVulns = [ { id = "GHSA-undated", reason = "no fix" }, 1 ]\n'
    json_path = scene.report(scan, toml)

    output = scene.formatter.format_comment(str(json_path))

    assert_that(output).is_not_none()
    comment = str(output)
    assert_that(comment).contains(FILE, "so no entry of `.osv-scanner.toml` is listed")
    (
        assert_that(comment)
        .does_not_contain(UNDATED_ROW)
        .does_not_contain("No suppressions configured.")
    )
    assert_that(comment).contains(SCANNER_ERROR if scan == "failed-scan" else CLEAN)
    assert_that(capsys.readouterr().err).contains(
        "IgnoredVulns must be an array of tables"
    )


def test_the_rules_warnings_reach_stderr(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Each warning the rules return is one WARNING line, as the check prints it."""
    json_path = scene.report(
        "clean-scan",
        UNDATED * 2 + '[[IgnoredVulns]]\nid = "GHSA-odd"\nextra = 1\n',
    )

    output = scene.formatter.format_comment(str(json_path))

    assert_that(output).contains(DECIDED)
    odd = "entry 3, id 'GHSA-odd': unknown key 'extra'"
    twice = "'GHSA-undated' is listed more than once"
    assert_that(capsys.readouterr().err.splitlines()).is_equal_to(
        [
            f"WARNING: left alone, not understood: {odd}",
            f"WARNING: {twice}; reporting it once under its strictest reading",
        ],
    )


def test_undecided_rows_show_the_effective_timebox_in_iso_form(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The notice says which timebox each row shows; the rows match it."""
    monkeypatch.setenv("CHECK_NOW", "yesterday")
    json_path = write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(
        '[[IgnoredVulns]]\nid = "GHSA-eff"\nignoreUntil = 2027-01-01T00:00:00Z\n'
        'effectiveUntil = 2026-07-01\nreason = "r"\n'
        '[[IgnoredVulns]]\nid = "GHSA-dt"\nignoreUntil = 2027-01-01 00:00:00\n'
        'reason = "s"\n' + UNDATED,
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        "so each shows its `effectiveUntil` if that is a date, else its "
        "`ignoreUntil`, in ISO form (`?` if neither is)._",
        "| `GHSA-eff` | 2026-07-01 | Expiry unknown | r |",
        "| `GHSA-dt` | 2027-01-01T00:00:00 | Expiry unknown | s |",
        UNDATED_ROW,
    )
    (
        assert_that(output)
        .does_not_contain("listed as written")
        .does_not_contain("job log")
    )


def test_undecidable_expiry_keeps_the_exit_status(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``main`` prints the comment and exits 0 as it would without the entry."""
    monkeypatch.setenv("CHECK_NOW", "yesterday")
    json_path = write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")
    monkeypatch.setattr(formatter.sys, "argv", ["format", str(json_path)])

    formatter.main()

    assert_that(capsys.readouterr().out).contains(CLEAN, UNDECIDED, UNDATED_ROW)


def test_the_logged_cause_is_one_quoted_line(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A cause carrying a line break cannot start a log line of its own."""
    monkeypatch.setenv("CHECK_NOW", "x\n::error::forged")
    monkeypatch.setattr(formatter, "_RULES", "gone\n::error::forged")
    json_path = write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")

    formatter.format_comment(str(json_path))

    lines = capsys.readouterr().err.splitlines()
    assert_that(lines).is_length(1)
    assert_that([line for line in lines if line.startswith("::")]).is_empty()


def test_entry_the_suppression_check_does_not_understand_is_labelled(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An entry with an unknown key and a past date never reads as a plain row."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    json_path = write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(
        '[[IgnoredVulns]]\nid = "GHSA-odd"\nignoreUntil = 2020-01-01T00:00:00Z\n'
        'extra = "x"\nreason = "r"\n' + UNDATED,
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        DECIDED,
        "| `GHSA-odd` | 2020-01-01T00:00:00+00:00 "
        "| :warning: Not understood by the suppression check | r |",
        "| `GHSA-undated` | ? | Staleness unknown | no fix |",
    )
    assert_that(output).does_not_contain("EXPIRED")


def test_id_in_both_tables_says_which_copy_each_status_covers(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A probe-classified copy and an expired fallback copy are explained once."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    probe = [
        {
            "id": "GHSA-mix",
            "ignore_until": "2099-12-31",
            "status": "active",
            "reason": "a",
        },
    ]
    json_path = write_result(
        workspace,
        {**SCANS["clean-scan"], "metadata": {"suppressions": probe}},
    )
    (workspace / TOML).write_text(
        '[[IgnoredVulns]]\nid = "GHSA-mix"\nignoreUntil = 2099-12-31\nreason = "a"\n'
        '[[IgnoredVulns]]\nid = "GHSA-mix"\nignoreUntil = 2026-01-01T00:00:00Z\n'
        'reason = "b"\n',
        encoding="utf-8",
    )

    output = formatter.format_comment(str(json_path))

    assert_that(output).contains(
        "| `GHSA-mix` | 2099-12-31 | Active | a |",
        "| :warning: `GHSA-mix` | **EXPIRED** 2026-01-01T00:00:00+00:00 "
        "| :warning: Expired | b |",
        "- _`GHSA-mix` is listed more than once; the status above covers only its "
        "plain-date copy. The suppression check reads all copies together and "
        "treats it as expired (timebox 2026-01-01T00:00:00+00:00)._",
    )


def test_notes_for_two_shared_ids_are_separate_list_items(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each shared-ID note is its own list item, so GitHub never joins them."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    probe = [
        {"id": vuln_id, "ignore_until": "2099-12-31", "status": "active", "reason": "a"}
        for vuln_id in ("GHSA-one", "GHSA-two")
    ]
    json_path = write_result(
        workspace,
        {**SCANS["clean-scan"], "metadata": {"suppressions": probe}},
    )
    (workspace / TOML).write_text(
        "".join(
            f'[[IgnoredVulns]]\nid = "{vuln_id}"\nignoreUntil = 2099-12-31\n'
            f'reason = "a"\n[[IgnoredVulns]]\nid = "{vuln_id}"\nreason = "b"\n'
            for vuln_id in ("GHSA-one", "GHSA-two")
        ),
        encoding="utf-8",
    )

    output = str(formatter.format_comment(str(json_path)))

    lines = output.splitlines()
    notes = [i for i, line in enumerate(lines) if "is listed more than once" in line]
    assert_that(notes).is_length(2)
    assert_that(lines[notes[0] - 1]).is_empty()
    assert_that([lines[i][:12] for i in notes]).is_equal_to(
        ["- _`GHSA-one", "- _`GHSA-two"],
    )
