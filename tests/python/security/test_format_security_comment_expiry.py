# SPDX-License-Identifier: MIT
"""Expiry the suppression check cannot decide never costs the comment (#1803).

``format-security-comment.py`` asks ``classify-suppressions.py --expired``
for the expiry of entries lintro's probe does not classify. Whatever stops
that answer (the classifier missing, failing, timing out, printing output
that is not UTF-8 JSON or not the expected shape, a malformed
``CHECK_NOW``, an ``IgnoredVulns`` it rejects), the comment keeps everything
it rendered before and lists the entries under a one-line notice naming a
fixed cause, and the formatter still succeeds; the detail goes to stderr.

Fixtures ``formatter`` and ``workspace`` come from
``tests/python/conftest.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import pytest
from assertpy import assert_that

RESULTS = "osv-results.json"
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
#: A well-shaped ``--expired`` output; each stand-in breaks one part of it.
GOOD: dict[str, object] = {"expired": [], "expired_until": {}, "not_understood": []}
#: Classifier stand-ins: what each prints to stdout and its exit status.
STUBS = {
    "non-zero-exit": (json.dumps(GOOD), 3),
    "not-json": ("not json at all", 0),
    "not-an-object": ("[]", 0),
    "expired-not-strings": (json.dumps({**GOOD, "expired": [[]]}), 0),
    "expired-missing": (json.dumps({"expired_until": {}, "not_understood": []}), 0),
    "until-not-object": (json.dumps({**GOOD, "expired_until": []}), 0),
    "until-missing-id": (json.dumps({**GOOD, "expired": ["X"]}), 0),
    "until-not-string": (
        json.dumps({**GOOD, "expired": ["X"], "expired_until": {"X": 1}}),
        0,
    ),
    "not-understood-missing": (json.dumps({"expired": [], "expired_until": {}}), 0),
    "not-understood-not-strings": (json.dumps({**GOOD, "not_understood": [1]}), 0),
}
#: The fixed cause the notice names for each kind of failure.
RAN_BADLY = "(its classifier failed)"
UNREADABLE = "(its classifier's output could not be read)"
UNRUNNABLE = "(its classifier could not be run or timed out)"
#: The stderr diagnostic each stand-in must produce.
CAUSES = {
    "non-zero-exit": "exit status 3",
    "not-json": "output is not UTF-8 JSON",
    "not-an-object": "the output is not an object",
    "expired-not-strings": "expired is not an array of strings",
    "expired-missing": "expired is not an array of strings",
    "until-not-object": "expired_until is not an object",
    "until-missing-id": "an expired ID has no string timebox",
    "until-not-string": "an expired ID has no string timebox",
    "not-understood-missing": "not_understood is not an array of strings",
    "not-understood-not-strings": "not_understood is not an array of strings",
}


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


def _stub_classifier(
    tmp_path: Path,
    stdout: str | bytes,
    status: int,
    stderr: bytes = b"",
) -> Path:
    """Write a classifier stand-in that prints ``stdout`` and exits ``status``.

    Args:
        tmp_path: Where to write it (outside the workspace).
        stdout: What it prints (bytes are written as they are).
        status: Its exit status.
        stderr: Bytes it writes to stderr.

    Returns:
        The script path.
    """
    out = stdout if isinstance(stdout, bytes) else stdout.encode("utf-8")
    stub = tmp_path / "stub-classifier.py"
    stub.write_text(
        "import sys\n"
        f"sys.stdout.buffer.write({out!r})\n"
        f"sys.stderr.buffer.write({stderr!r})\n"
        f"sys.exit({status})\n",
        encoding="utf-8",
    )
    return stub


class Scene(NamedTuple):
    """The formatter, the workspace and the means to stand in for the classifier."""

    formatter: ModuleType
    workspace: Path
    factory: pytest.TempPathFactory
    monkeypatch: pytest.MonkeyPatch

    def stub(self, stdout: str | bytes, status: int, stderr: bytes = b"") -> None:
        """Point the formatter at a classifier stand-in.

        Args:
            stdout: What the stand-in prints (bytes are written as they are).
            status: Its exit status.
            stderr: Bytes it writes to stderr.
        """
        path = _stub_classifier(self.factory.mktemp("stub"), stdout, status, stderr)
        self.monkeypatch.setattr(self.formatter, "_CLASSIFIER", path)

    def report(self, scan: str, toml: str = UNDATED) -> Path:
        """Write the scan report and the suppression file into the workspace.

        Args:
            scan: A key of ``SCANS``.
            toml: The content of ``.osv-scanner.toml``.

        Returns:
            The report path.
        """
        json_path = _write_result(self.workspace, SCANS[scan])
        (self.workspace / TOML).write_text(toml, encoding="utf-8")
        return json_path


@pytest.fixture(name="scene")
def _scene(
    formatter: ModuleType,
    workspace: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> Scene:
    """Bundle the fixtures every classifier-failure test needs."""
    return Scene(formatter, workspace, tmp_path_factory, monkeypatch)


def _assert_kept(output: str | None, scan: str) -> None:
    """Assert the comment kept the scan verdict and listed the entry undecided.

    Args:
        output: The formatter's markdown.
        scan: A key of ``SCANS``.
    """
    assert_that(output).is_not_none()
    comment = str(output)
    assert_that(comment).contains(UNDECIDED, UNDATED_ROW)
    assert_that(comment).does_not_contain(DECIDED, "Staleness unknown", "EXPIRED")
    if scan == "failed-scan":
        assert_that(comment).contains(SCANNER_ERROR, SCANNER_OUTPUT)
    else:
        assert_that(comment).contains(CLEAN)


@pytest.mark.parametrize("scan", list(SCANS))
@pytest.mark.parametrize("case", list(STUBS))
def test_unreadable_classifier_output_keeps_the_comment(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
    case: str,
    scan: str,
) -> None:
    """A failing or misshapen classifier only adds the notice; the cause is logged."""
    stdout, status = STUBS[case]
    scene.stub(stdout, status)
    json_path = scene.report(scan)

    output = scene.formatter.format_comment(str(json_path))

    _assert_kept(output, scan)
    assert_that(output).contains(RAN_BADLY if status else UNREADABLE)
    err = capsys.readouterr().err
    assert_that(err).contains("cannot decide expiry", CAUSES[case])
    assert_that(err).does_not_contain("exit status 0", "Traceback")


#: Valid output, wrapped by each case in bytes that are not UTF-8.
INVALID_UTF8 = {
    "stdout": (
        b'{"expired": [], "expired_until": {}, "not_understood": ["\xff"]}',
        b"",
    ),
    "stderr": (json.dumps(GOOD).encode(), b"warning \xff\xfe here\n"),
}


@pytest.mark.parametrize("scan", list(SCANS))
@pytest.mark.parametrize("stream", list(INVALID_UTF8))
def test_invalid_utf8_from_the_classifier_keeps_the_comment(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
    stream: str,
    scan: str,
) -> None:
    """Byte 0xff on stdout is unreadable output; on stderr it is replaced."""
    stdout, stderr = INVALID_UTF8[stream]
    scene.stub(stdout, 0, stderr)
    json_path = scene.report(scan)
    scene.monkeypatch.setattr(scene.formatter.sys, "argv", ["format", str(json_path)])

    scene.formatter.main()

    captured = capsys.readouterr()
    if stream == "stdout":
        _assert_kept(captured.out, scan)
        assert_that(captured.out).contains(UNREADABLE)
        assert_that(captured.err).contains("cannot decide expiry", "UnicodeDecodeError")
    else:
        assert_that(captured.out).contains(DECIDED, "| `GHSA-undated` | ? |")
        assert_that(captured.err).contains("warning \ufffd\ufffd here")
    verdict = SCANNER_OUTPUT if scan == "failed-scan" else CLEAN
    assert_that(captured.out).contains(verdict)


@pytest.mark.parametrize(
    "stdout",
    [
        pytest.param("[" * 100_000 + "]" * 100_000, id="deeply-nested"),
        pytest.param("1" * 100_000, id="number-too-long"),
    ],
)
def test_json_the_parser_cannot_hold_keeps_the_comment(
    formatter: ModuleType,
    workspace: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    stdout: str,
) -> None:
    """Nesting past the recursion limit or an endless number is unreadable."""
    stub = _stub_classifier(tmp_path_factory.mktemp("stub"), stdout, 0)
    monkeypatch.setattr(formatter, "_CLASSIFIER", stub)
    json_path = _write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")

    output = formatter.format_comment(str(json_path))

    _assert_kept(output, "clean-scan")
    assert_that(output).contains(UNREADABLE)


def test_a_nul_byte_in_the_environment_keeps_the_comment(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An environment ``subprocess`` refuses is a classifier that cannot run."""
    monkeypatch.setattr(formatter, "_check_now", lambda: "2026-06-15T12:00:00Z\0")
    json_path = _write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")

    output = formatter.format_comment(str(json_path))

    _assert_kept(output, "clean-scan")
    assert_that(output).contains(UNRUNNABLE)


@pytest.mark.parametrize("scan", list(SCANS))
@pytest.mark.parametrize(
    "case",
    ["missing", "unrunnable", "timeout", "bad-check-now", "mixed-array"],
)
def test_undecidable_expiry_keeps_the_comment(
    scene: Scene,
    capsys: pytest.CaptureFixture[str],
    case: str,
    scan: str,
) -> None:
    """A classifier that cannot run or rejects its input only adds the notice."""
    formatter, monkeypatch = scene.formatter, scene.monkeypatch
    toml = UNDATED
    cause = {
        "missing": "exit status 2",
        "unrunnable": "FileNotFoundError",
        "timeout": "TimeoutExpired",
        "bad-check-now": "CHECK_NOW must be one instant",
        "mixed-array": "IgnoredVulns must be an array of tables",
    }[case]
    gone = scene.factory.mktemp("gone") / "classify.py"
    if case == "missing":
        monkeypatch.setattr(formatter, "_CLASSIFIER", gone)
    elif case == "unrunnable":
        monkeypatch.setattr(formatter.sys, "executable", str(gone))
    elif case == "timeout":
        stub = scene.factory.mktemp("stub") / "slow.py"
        stub.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        monkeypatch.setattr(formatter, "_CLASSIFIER", stub)
        monkeypatch.setattr(formatter, "_CLASSIFIER_TIMEOUT", 0.5)
    elif case == "bad-check-now":
        monkeypatch.setenv("CHECK_NOW", "yesterday")
    else:
        toml = 'IgnoredVulns = [ { id = "GHSA-undated", reason = "no fix" }, 1 ]\n'
    json_path = scene.report(scan, toml)

    output = formatter.format_comment(str(json_path))

    _assert_kept(output, scan)
    unrunnable = case in {"unrunnable", "timeout"}
    assert_that(output).contains(UNRUNNABLE if unrunnable else RAN_BADLY)
    assert_that(capsys.readouterr().err).contains("cannot decide expiry", cause)


def test_undecided_rows_show_the_effective_timebox_in_iso_form(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The notice says which timebox each row shows; the rows match it."""
    monkeypatch.setenv("CHECK_NOW", "yesterday")
    json_path = _write_result(workspace, SCANS["clean-scan"])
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
    assert_that(output).does_not_contain("listed as written", "job log")


def test_undecidable_expiry_keeps_the_exit_status(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``main`` prints the comment and exits 0 as it would without the entry."""
    monkeypatch.setenv("CHECK_NOW", "yesterday")
    json_path = _write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")
    monkeypatch.setattr(formatter.sys, "argv", ["format", str(json_path)])

    formatter.main()

    assert_that(capsys.readouterr().out).contains(CLEAN, UNDECIDED, UNDATED_ROW)


def test_the_logged_cause_is_one_quoted_line(
    formatter: ModuleType,
    workspace: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A cause carrying a line break cannot start a log line of its own."""
    missing = tmp_path_factory.mktemp("gone") / "x\n::error::forged.py"
    monkeypatch.setattr(formatter, "_CLASSIFIER", missing)
    monkeypatch.setattr(formatter.sys, "executable", str(missing))
    json_path = _write_result(workspace, SCANS["clean-scan"])
    (workspace / TOML).write_text(UNDATED, encoding="utf-8")

    formatter.format_comment(str(json_path))

    lines = capsys.readouterr().err.splitlines()
    assert_that([line for line in lines if line.startswith("::")]).is_empty()


def test_entry_the_suppression_check_does_not_understand_is_labelled(
    formatter: ModuleType,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An entry with an unknown key and a past date never reads as a plain row."""
    monkeypatch.setenv("CHECK_NOW", CHECK_NOW)
    json_path = _write_result(workspace, SCANS["clean-scan"])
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
    json_path = _write_result(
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
    json_path = _write_result(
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
