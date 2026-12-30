# SPDX-License-Identifier: MIT
"""Every reader against real files and the truth about them (#2123).

The truth of ``tests/fixtures/runners`` is its ``expected.json``; that of the
other samples is in ``report_samples.py``. Both are written by hand from what the
tool printed. A file that says less than the terminal is listed with the reason.
"""

from __future__ import annotations

import json
import posixpath
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
import report_build
import report_samples as samples
from assertpy import assert_that
from report import codec, declare

FILES = samples.result_files()
IDS = [path.relative_to(samples.RUNNERS).as_posix() for path in FILES]
NAMES = [name for name in samples.SAMPLES if samples.form(name)]


def _truth(path: Path) -> dict[str, Any]:
    """Return the truth beside a file of the collection."""
    truth: dict[str, Any] = json.loads(
        (path.parent / "expected.json").read_text("utf-8")
    )
    return truth


def _read(path: Path) -> Any:
    """Read a file of the collection with the exit code of its run."""
    return samples.read(path, exit_code=_truth(path)["exit_code"])


def _counts(tests: Any) -> dict[str, int]:
    """Return every count, 0 where the record has none; errors as counted."""
    counts = asdict(tests.counts) if tests.counts else {}
    known = {name: value for name, value in counts.items() if value}
    if tests.errors and tests.errors.counted:
        known["errors"] = tests.errors.counted
    return known


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_counts_are_the_truth(path: Path) -> None:
    """A file gives the counts of the run, or a difference that is listed."""
    truth = dict(_truth(path)["tests"])
    truth.pop("total")
    # A test still to be written did not run: it is one of the skipped.
    truth["skipped"] = truth.get("skipped", 0) + truth.pop("todo", 0)
    name = path.relative_to(samples.RUNNERS).as_posix()
    changes, reason = samples.DIFFERENCES.get(name, ({}, ""))
    expected = {key: value for key, value in (truth | changes).items() if value}
    tests = _read(path).tests
    if "outside" in _truth(path):
        assert_that(tests.errors.number).is_equal_to(len(_truth(path)["outside"]))
        expected["errors"] = tests.errors.counted
        expected = {key: value for key, value in expected.items() if value}
    assert_that(_counts(tests)).described_as(reason or name).is_equal_to(expected)


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_named_tests_are_the_truth(path: Path) -> None:
    """Each failed, flaky or broken test has its name, its file and its line."""
    truth, tests = _truth(path), _read(path).tests
    name = path.relative_to(samples.RUNNERS).as_posix()
    listed = [
        item
        for kind in ("failed", "flaky", "errors")
        for item in (getattr(tests, kind).tests if getattr(tests, kind) else ())
    ]
    wanted = [
        item for kind in ("failed", "flaky", "errors") for item in truth.get(kind, [])
    ]
    changes = samples.DIFFERENCES.get(name, ({}, ""))[0]
    if changes.get("flaky") == 0:
        wanted = [item for item in wanted if item not in truth["flaky"]]
    wanted += truth.get("outside", [])
    lines = samples.LINES.get(name) or [item.get("line") for item in wanted]
    for item, line in zip(wanted, lines, strict=True):
        title = item["id"].replace("::", " ").split()[-1].rpartition(".")[2]
        found = [test for test in listed if test.id.rstrip().endswith(title)]
        if name.startswith("pytest/import-error"):
            found = listed
        assert_that(found).described_as(item["id"]).is_length(1)
        assert_that(found[0].line).described_as(item["id"]).is_equal_to(line)
        if line is not None:
            own = posixpath.basename(item["file"])
            assert_that(posixpath.basename(found[0].file)).is_equal_to(own)


@pytest.mark.parametrize("path", FILES, ids=IDS)
def test_no_time_is_made_up(path: Path) -> None:
    """A run without a duration has none, and every other one is above 0."""
    timing = _read(path).timing
    known = timing is not None and timing.duration_ms is not None
    if known and not _truth(path)["tests"]["total"]:
        # Some tools time a run without tests; the terminal shows it or not.
        assert_that(timing.duration_ms).is_greater_than_or_equal_to(0)
        return
    ran = _truth(path)["duration"] and _truth(path)["tests"]["total"]
    assert_that(known).is_equal_to(bool(ran) and "no-tests" not in str(path))


def test_every_listed_difference_is_still_one() -> None:
    """A difference that is gone leaves the list."""
    assert_that(samples.DIFFERENCES).is_not_empty()
    for name, difference in samples.DIFFERENCES.items():
        assert_that((samples.RUNNERS / name).is_file()).described_as(name).is_true()
        truth = _truth(samples.RUNNERS / name)["tests"]
        changes = difference[0]
        same = [key for key, value in changes.items() if truth.get(key, 0) == value]
        assert_that(same).described_as(name).is_empty()


@pytest.mark.parametrize("name", NAMES)
def test_sample_is_read_as_its_tool_said(name: str) -> None:
    """Counts, errors outside a test and failed tests are what the tool printed."""
    truth = samples.SAMPLES[name]
    tests = samples.read(samples.FOLDER / name).tests
    counts = asdict(tests.counts) if tests.counts else {}
    assert_that(
        {kind: number for kind, number in counts.items() if number}
    ).is_equal_to(truth.counts)
    errors = tests.errors
    outside = (errors.number, errors.counted) if errors else (0, 0)
    assert_that(outside).is_equal_to(truth.outside)
    named = tests.failed.tests if tests.failed else ()
    assert_that([(test.name, test.line) for test in named]).is_equal_to(
        list(truth.named)
    )


@pytest.mark.parametrize("name", NAMES)
def test_every_sample_fits_in_a_record(name: str) -> None:
    """What a reader finds can be written and read back unchanged."""
    got = samples.read(samples.FOLDER / name)
    record = report_build.record(
        got.tests, timing=got.timing, exit_code=got.exit_code, runtime=got.runtime
    )
    assert_that(codec.loads(codec.dumps(record))).is_equal_to(record)


def test_every_sample_has_its_truth() -> None:
    """No sample is left unchecked."""
    files = {path.name for path in samples.FOLDER.iterdir()}
    assert_that(files).is_equal_to(set(samples.SAMPLES))


def test_no_sample_holds_a_private_name() -> None:
    """No path of the machine that made the samples is left in them."""
    for path in samples.FOLDER.iterdir():
        text = path.read_text("utf-8")
        assert_that(text).does_not_contain("/Users/")
        assert_that(text).does_not_contain(".t3/")


def test_no_file_is_missing_and_a_bad_one_is_named() -> None:
    """Without a file the state is missing; a broken one is refused by name."""
    form = next(iter(samples.readers.Format))
    missing = samples.readers.read(form, []).tests
    assert_that(missing.state).is_equal_to(declare.TestsState.MISSING)
    good = next(path for path in FILES if samples.form(path.name) is form)
    files = [("good", good.read_bytes()), ("dir/bad", b"\xff")]
    bad = samples.readers.read(form, files).tests
    assert_that(bad.state).is_equal_to(declare.TestsState.UNREADABLE)
    assert_that(bad.reason).starts_with("dir/bad: not UTF-8")
    assert_that(bad.counts).is_none()


@pytest.mark.parametrize("python", report_build.pythons())
def test_readers_run_isolated_on_every_supported_python(python: str) -> None:
    """``python3 -I`` finds every module, Python 3.10 included."""
    path = next(path for path in FILES if path.stat().st_size > 1000)
    script = (
        "from pathlib import Path; from report import readers;"
        "form = readers.Format(sys.argv[2]); path = Path(sys.argv[3]);"
        "print(readers.read(form, [(path.name, path.read_bytes())]).tests.state)"
    )
    form = str(samples.form(path.name))
    printed = report_build.isolated(python, script, form, str(path))
    assert_that(printed.strip()).is_equal_to("counted")
