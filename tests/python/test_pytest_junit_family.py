# SPDX-License-Identifier: MIT
"""JUnit report family, warnings and plugin option order in run-pytest (#1833).

run-pytest adds ``--junitxml=<file> -o junit_family=xunit1`` (see
``test_run_pytest.bats``). These tests run this environment's real pytest on
``tests/fixtures/pytest-junit-family`` three ways: as the run was before
(no report), with the report in pytest's default family (xunit2), and with
the options run-pytest adds. ``record_property`` warns under xunit2 once a
report is on, which changes the JSON report's warnings and fails a run under
``-W error``; under xunit1 it does not. The JUnit reader and the reason
lookup read the xunit1 report as they read xunit2.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUITE = PROJECT_ROOT / "tests/fixtures/pytest-junit-family"
#: What run-pytest.sh adds for its own report, after --junitxml=<file>.
ADDED_FAMILY = ("-o", "junit_family=xunit1")
WARNING = "record_property is incompatible with junit_family"
#: The suite's record_property tests: they pass, or fail as expected.
RECORD_PROPERTY = ("-k", "test_passes or test_marker")


def _pytest(
    *args: str,
    extra_env: dict[str, str] | None = None,
    leading: tuple[str, ...] = (),
) -> subprocess.CompletedProcess[str]:
    """Run pytest on the fixture suite with ``args``, isolated from the repo.

    ``leading`` goes first on the command line, where run-pytest puts its own
    JUnit options; ``args`` come after the suite path, as a caller's do.
    """
    return _run_pytest(
        *leading,
        "--rootdir",
        str(SUITE),
        "-c",
        os.devnull,
        "-rw",
        "pkg",
        *args,
        cwd=SUITE,
        extra_env=extra_env,
    )


def _run_pytest(
    *args: str,
    cwd: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run pytest in the selected project without inherited addopts."""
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    env.update(extra_env or {})
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _ways(tmp_path: Path) -> dict[str, tuple[str, ...]]:
    """Return the arguments of each way to run the suite."""
    return {
        "before": (),
        "xunit2": (f"--junitxml={tmp_path / 'x2.xml'}",),
        "added": (f"--junitxml={tmp_path / 'x1.xml'}", *ADDED_FAMILY),
    }


@pytest.mark.parametrize("strict", [False, True], ids=["warnings", "W-error"])
def test_added_report_keeps_the_exit_status_and_warnings(
    tmp_path: Path,
    strict: bool,
) -> None:
    """With the added options the run matches the run without a report."""
    extra = (*RECORD_PROPERTY, "-W", "error") if strict else RECORD_PROPERTY
    results = {}
    for way, args in _ways(tmp_path).items():
        results[way] = _pytest(*args, *extra)
    before, xunit2, added = results["before"], results["xunit2"], results["added"]
    assert_that(before.returncode).is_equal_to(0)
    assert_that(added.returncode).is_equal_to(before.returncode)
    assert_that(WARNING in added.stdout).is_equal_to(WARNING in before.stdout)
    assert_that(before.stdout).does_not_contain(WARNING)
    # The default family is what the options avoid.
    if strict:
        assert_that(xunit2.returncode).is_not_equal_to(before.returncode)
    else:
        assert_that(xunit2.stdout).contains(WARNING)


def _bash(function: str, *args: str) -> str:
    """Run a parse.sh function and return its standard output."""
    script = f'source scripts/ci/lib/testing/parse.sh && {function} "$@"'
    completed = subprocess.run(
        ["bash", "-c", script, "bash", *args],
        cwd=PROJECT_ROOT,
        env={**os.environ, "RESULTS_SOURCE_VERSION": "t"},
        capture_output=True,
        text=True,
        check=True,
    )
    return completed.stdout


def _reports(tmp_path: Path) -> dict[str, Path]:
    """Write the suite's JUnit report in both families and return them."""
    reports = {}
    for family in ("xunit1", "xunit2"):
        path = tmp_path / f"{family}.xml"
        _pytest(f"--junitxml={path}", "-o", f"junit_family={family}")
        reports[family] = path
    return reports


def test_reasons_are_the_same_in_both_families(tmp_path: Path) -> None:
    """The reason lookup reads every expected-failure shape from xunit1."""
    reports = _reports(tmp_path)
    reasons = {
        family: json.loads(_bash("junit_xfail_reasons", str(path)))
        for family, path in reports.items()
    }
    assert_that(reasons["xunit1"]).is_equal_to(reasons["xunit2"])
    # Whether the failed call's teardown entry is listed depends on the
    # pytest version; it is the same in both families either way.
    assert_that(reasons["xunit1"]).contains_entry(
        {"pkg.test_family::test_marker": "marker reason"},
        {"pkg.test_family::test_not_run": "[NOTRUN] not run"},
        {"pkg.test_family::test_imperative": "imperative reason"},
        {"pkg.test_family::test_teardown": "teardown reason"},
        {"pkg.test_family.TestClass::test_param[1]": "param reason"},
        {"pkg.test_family.TestClass::test_param[2]": "param reason"},
    )


def test_counts_are_the_same_in_both_families(tmp_path: Path) -> None:
    """The JUnit reader accepts the xunit1 report, teardown shapes included."""
    documents: dict[str, Any] = {
        family: json.loads(_bash("junit_results_v1", str(path)))
        for family, path in _reports(tmp_path).items()
    }
    assert_that(documents["xunit1"]["counts"]).is_equal_to(
        documents["xunit2"]["counts"],
    )
    assert_that(documents["xunit1"]["counts"]).is_equal_to(
        {"passed": 3, "failed": 1, "skipped": 0, "total": 11, "xfailed": 7},
    )


def _start_up_plugin(directory: Path, method: str, report: Path) -> dict[str, str]:
    """Write a plugin that adds ``--junitxml=report`` while pytest starts.

    Args:
        directory: Where the plugin module is written.
        method: "append" or "prepend": where the plugin puts its option.
        report: The plugin's report path.

    Returns:
        The environment that loads the plugin.
    """
    option = repr(f"--junitxml={report}")
    calls = {"append": f"args.append({option})", "prepend": f"args.insert(0, {option})"}
    hook = "def pytest_load_initial_conftests(early_config, parser, args):"
    plugin = f"{hook}\n    {calls[method]}\n"
    (directory / "start_up_plugin.py").write_text(plugin, encoding="utf-8")
    return {"PYTHONPATH": str(directory), "PYTEST_PLUGINS": "start_up_plugin"}


@pytest.mark.parametrize(
    ("method", "written"),
    [("append", "theirs"), ("prepend", "ours")],
    ids=["plugin-appends", "plugin-prepends"],
)
def test_plugin_adding_junitxml_at_start_up(
    tmp_path: Path,
    method: str,
    written: str,
) -> None:
    """Only one report is written; which one depends on where the plugin adds it.

    The text check cannot see an option a plugin adds in
    ``pytest_load_initial_conftests``. pytest keeps the last ``--junitxml``:
    a plugin that appends its option comes after run-pytest's options, which
    lead the command line, and wins (the project's report is written,
    run-pytest logs that its own is missing). One that prepends loses.
    Both inherit the added family. Putting run-pytest's option at
    the front of ``PYTEST_ADDOPTS`` instead gives the same result in both
    cases.
    """
    theirs, ours = tmp_path / "theirs.xml", tmp_path / "ours.xml"
    env = _start_up_plugin(tmp_path, method, theirs)
    ours_args = (f"--junitxml={ours}", *ADDED_FAMILY)
    placements = {
        "command line": (ours_args, env),
        "PYTEST_ADDOPTS": ((), {**env, "PYTEST_ADDOPTS": " ".join(ours_args)}),
    }
    for place, (leading, run_env) in placements.items():
        theirs.unlink(missing_ok=True)
        ours.unlink(missing_ok=True)
        completed = _pytest(
            "-k",
            "test_passes",
            extra_env=run_env,
            leading=leading,
        )
        assert_that(completed.returncode).described_as(place).is_equal_to(0)
        files = {"theirs": theirs.exists(), "ours": ours.exists()}
        assert_that(files).described_as(place).is_equal_to(
            {"theirs": written == "theirs", "ours": written == "ours"},
        )


def test_appending_plugin_inherits_the_added_family(tmp_path: Path) -> None:
    """An appended path keeps xunit1, suppressing the warning and its failure."""
    report = tmp_path / "plugin.xml"
    env = _start_up_plugin(directory=tmp_path, method="append", report=report)
    added = (f"--junitxml={tmp_path / 'ours.xml'}", *ADDED_FAMILY)
    for leading in ((), added):
        args = ("-k", "test_passes")
        result = _pytest(*args, extra_env=env, leading=leading)
        assert_that(result.returncode).is_equal_to(0)
        xml = report.read_text(encoding="utf-8")
        assert_that(' file="' in xml and ' line="' in xml).is_equal_to(bool(leading))
        assert_that(WARNING in result.stdout).is_equal_to(not leading)
        strict = _pytest(*args, "-W", "error", extra_env=env, leading=leading)
        assert_that(strict.returncode).is_equal_to(0 if leading else 1)


def test_added_options_lead_so_a_callers_double_dash_cannot_swallow_them(
    tmp_path: Path,
) -> None:
    """After a caller's ``--`` pytest reads options as paths; first, they parse."""
    ours = tmp_path / "ours.xml"
    ours_args = (f"--junitxml={ours}", *ADDED_FAMILY)
    caller = ("-c", os.devnull, "-k", "test_passes", "--", "pkg/test_family.py")
    first = _run_pytest(*ours_args, *caller, cwd=SUITE)
    assert_that(first.returncode).is_equal_to(0)
    assert_that(ours.exists()).is_true()
    ours.unlink()
    last = _run_pytest(*caller, *ours_args, cwd=SUITE)
    # Python 3.11's argparse still reads options after the ``--``.
    read = sys.version_info < (3, 12)
    assert_that(last.returncode).is_equal_to(0 if read else 4)
    assert_that(ours.exists()).is_equal_to(read)


@pytest.mark.parametrize("form", [("--rootdir=sub",), ("--rootdir", "sub")])
def test_rootdir_alone_does_not_read_the_ini_file_there(
    tmp_path: Path,
    form: tuple[str, ...],
) -> None:
    """pytest finds its configuration from the arguments, not from --rootdir.

    So the text check does not search the --rootdir directory: a
    ``sub/pytest.ini`` there is never read, and its ``--junitxml`` is never
    the caller's.
    """
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("def test_a():\n    pass\n", "utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub/pytest.ini").write_text(
        "[pytest]\naddopts = --junitxml=from-sub.xml\n",
        encoding="utf-8",
    )
    completed = _run_pytest(*form, "tests", cwd=tmp_path)
    assert_that(completed.returncode).is_equal_to(0)
    assert_that(list(tmp_path.rglob("from-sub.xml"))).is_empty()
