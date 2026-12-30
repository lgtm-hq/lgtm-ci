#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""List where today's test report and the new record of one real run differ (#2123).

Usage:
  compare_test_reports.py --repo OWNER/NAME --run ID --marker MARKER [--call NAME]
  compare_test_reports.py --folder DIR [--comment FILE] [--call NAME]

The first form fetches everything with ``gh``, which must be signed in: the records
and ``results.json`` of the run, and the comment that was really posted. ``MARKER``
is the caller's ``comment-marker``. The second form reads files, such as those of
``gh run download``. Every difference is one line. Those that
docs/contract/results-v2-v1.md explains end in "(known)". The exit code is 0 when
the comparison was made, whatever it found, and 1 when there is nothing to compare.

This tool goes when the preview does: docs/contract/report-preview.md.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import replace
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

codec: Any = import_module("report.codec")
declare: Any = import_module("report.declare")
figures: Any = import_module("report.figures")
gate: Any = import_module("report.gate")
publish: Any = import_module("report.publish")
to_v1: Any = import_module("report.v1").to_v1

COMPARED = (
    "status",
    "counts",
    "coverage",
    "exit_code",
    "duration_ms",
    "incomplete",
    "tap_plan",
    "expected_failures",
    "unexpected_passes",
)
#: The rows of today's table and the outputs that hold the same number.
ROWS = {
    "Passed": "tests-passed",
    "Failed": "tests-failed",
    "Skipped": "tests-skipped",
    "Expected failures": "tests-xfailed",
    "Unexpected passes": "tests-xpassed",
    "Total": "tests-total",
}
ROW = re.compile(r"^\| \**([A-Za-z ]+?)\** \| \**([^|]+?)\** \|", re.MULTILINE)
STATUS = re.compile(r"^### \W*Status: \W*(.+)$", re.MULTILINE)
#: Today's words for a state of results.v1. Any other word is a state of its own.
STATES = {
    "PASSED": "passed",
    "RECORDED": "passed",
    "FAILED": "failed",
    "RUN FAILED": "failed",
    "BELOW TARGET": "failed",
    "NO TESTS": "no-tests",
    "NO COUNTS": "error",
    "UNREADABLE": "error",
}
WORST = ("error", "failed", "no-tests", "passed")
COMMIT = re.compile(r"/commit/([0-9a-f]{40})")
ARCHIVE = "<summary>🕘 Previous runs"


class NothingToCompare(Exception):
    """The run has no record, or the arguments do not say which one to use."""


def flat(value: Any, name: str = "") -> dict[str, Any]:
    """Return a nested value as one entry for each place, such as counts.passed."""
    if not isinstance(value, dict):
        return {name: value}
    found: dict[str, Any] = {}
    for key, inner in value.items():
        found |= flat(inner, f"{name}.{key}" if name else key)
    return found


def known(place: str, today: Any, new: Any) -> bool:
    """Tell whether docs/contract/results-v2-v1.md explains a difference."""
    if place == "duration_ms":
        return bool(today == 0)
    if place == "exit_code":
        return (today, new) == (1, None)
    return place in ("counts.xfailed", "counts.xpassed") and (today, new) == (0, None)


def with_results(record: Any, today: dict[str, Any]) -> Iterator[str]:
    """Yield where ``results.json`` differs from the one made of the record."""
    new = json.loads(to_v1(record), parse_float=str)
    old = flat({key: today[key] for key in COMPARED if key in today})
    made = flat({key: new[key] for key in COMPARED if key in new})
    for place in dict.fromkeys((*old, *made)):
        one, two = old.get(place), made.get(place)
        if str(one) != str(two):
            mark = " (known)" if known(place, one, two) else ""
            yield f"results.json, {place}: today {one}, new {two}{mark}"


def with_comment(records: Sequence[Any], comment: str) -> Iterator[str]:
    """Yield where the comment does not say what the records hold."""
    comment = comment.partition(ARCHIVE)[0]
    rows = {name.strip(): cell.strip() for name, cell in ROW.findall(comment)}
    outputs = [gate.outputs(record) for record in records]
    for label, name in ROWS.items():
        number = sum(int(one[name]) for one in outputs)
        if label in rows and rows[label] != str(number):
            yield f"comment, {label}: today {rows[label]}, new {number}"
        elif label not in rows and number:
            yield f"comment, {label}: not shown today, new {number}"
    said = STATUS.search(comment)
    word = said[1].strip() if said else "nothing"
    state = min((one["status"] for one in outputs), key=WORST.index)
    if STATES.get(word.partition(" (")[0].upper()) != state:
        yield f"comment, result: today {word}, new {state}"
    yield from _coverage(records, rows)
    heads = {record.run.head_commit for record in records if record.run}
    shown = set(COMMIT.findall(comment))
    if shown != heads - {None}:
        yield f"comment, commit: today {_words(shown)}, new {_words(heads)}"
    names = {
        test.id
        for record in records
        for kind in (record.tests.failed, record.tests.flaky, record.tests.errors)
        for test in (kind.tests if kind else ())
    }
    yield from (
        f"comment, test not named today: {name}"
        for name in sorted(names)
        if name not in comment
    )


def _coverage(records: Sequence[Any], rows: dict[str, str]) -> Iterator[str]:
    """Yield where the coverage table shows another figure than the record."""
    if len(records) > 1:
        return  # today has one average for all jobs, the new report none
    for name in declare.MetricName:
        label = str(name).replace("_", " ").capitalize()
        new = figures.percentage(records[0].coverage.figure(name))
        # One of today's two layouts calls the lines "Line Coverage".
        cell = rows.get(label) or (
            rows.get("Line Coverage") if label == "Lines" else ""
        )
        figure = re.search(r"[0-9.]+%|n/a", cell or "")
        today = figure[0] if figure else None
        if _figure(today) != _figure(new):
            yield f"comment, {label}: today {today or 'not shown'}, new {new}"


def _figure(shown: str | None) -> Decimal | None:
    """Return a percentage as a number: 60% and 60.00% are one figure."""
    return None if shown in (None, "n/a") else Decimal(str(shown).rstrip("%"))


def _words(commits: set[str | None]) -> str:
    """Return commits in their short form."""
    return ", ".join(sorted(commit[:7] for commit in commits if commit)) or "none"


def compare(
    folder: Path,
    call: str,
    comment: str | None,
    threshold: str = "",
    results: str = "",
) -> list[str]:
    """Return the comparison of one call as lines of Markdown."""
    calls, parts = _records(folder)
    chosen = [name for name in calls if call in ("", name, name.partition("#")[0])]
    if not chosen and not parts:
        raise NothingToCompare("no record; was LGTM_CI_REPORT_SHADOW true in this run?")
    if len(chosen) > 1 and comment is not None:
        raise NothingToCompare(f"choose one with --call: {', '.join(chosen)}")
    for name in chosen:
        records = list(calls[name].values())
        if str(records[0].leg.group) == "shards":
            records = [_together(calls[name], threshold)]
        for record in records:
            job = f"job {record.leg.leg_id}" if record.leg else "all shards"
            found = list(_beside(record, name.partition("#")[0], folder, results))
            parts[f"{name}, {job}"] = found
        if comment is not None:
            parts[f"{name}, comment"] = list(with_comment(records, comment))
    lines = []
    for title, found in parts.items():
        lines += [f"## {title}", "", *(f"- {one}" for one in found or ["equal"]), ""]
    return [*lines, f"{sum(map(len, parts.values()))} differences"]


def _records(folder: Path) -> tuple[dict[str, dict[Path, Any]], dict[str, list[str]]]:
    """Return the records of each call by folder, and what is wrong with others."""
    calls: dict[str, dict[Path, Any]] = {}
    wrong: dict[str, list[str]] = {}
    for path in sorted(folder.rglob("results.v2.json")):
        shown = f"{path.relative_to(folder).as_posix()}, not compared"
        try:
            record = codec.loads(path.read_bytes())
        except codec.RecordError as error:
            wrong[shown] = [f"the record cannot be read: {error}"]
            continue
        if record.leg is None or not record.leg.group_name:
            wrong[shown] = ["the record does not say which job and call it is from"]
            continue
        calls.setdefault(record.leg.group_name, {})[path.parent] = record
    return calls, wrong


def _together(records: dict[Path, Any], threshold: str) -> Any:
    """Return one record of all shards, as ``report`` makes it."""
    first = next(iter(records.values()))
    env = {"COVERAGE": "true", "COVERAGE_THRESHOLD": threshold}
    if str(first.coverage.state) == "not-requested":
        env = {}
    arrived = publish.Arrived(
        records={record.leg.leg_id: record for record in records.values()},
        folders={record.leg.leg_id: place for place, record in records.items()},
    )
    return replace(publish.whole(publish.Given(env), arrived, first), leg=None)


def _beside(record: Any, prefix: str, folder: Path, results: str) -> Iterator[str]:
    """Yield the differences from the ``results.json`` of the same job."""
    artifact = f"{prefix}-results"  # of a call with a single job, or of all shards
    if record.leg and record.leg.group:
        artifact = f"{artifact}-{record.leg.leg_id}"
    artifact = results or artifact
    path = next(folder.glob(f"{artifact}/**/results.json"), None)
    if path is None:
        yield f"results.json: there is no artifact {artifact}"
        return
    yield from with_results(record, json.loads(path.read_text("utf-8")))


def gh(*arguments: str) -> str:
    """Return what ``gh`` prints; its error is ours."""
    done = subprocess.run(
        ["gh", *arguments], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise NothingToCompare(f"gh: {done.stderr.strip()}")
    return done.stdout


def fetch(repository: str, run: str, marker: str, folder: Path) -> str:
    """Download the files of a run and return the comment posted for it."""
    patterns = [
        f"--pattern={one}" for one in ("*-results", "*-results-*", "*-report-*")
    ]
    gh("run", "download", run, "--repo", repository, "--dir", str(folder), *patterns)
    path = f"repos/{repository}"
    about = json.loads(gh("api", f"{path}/actions/runs/{run}"))
    if not about["pull_requests"]:
        raise NothingToCompare("the run belongs to no open pull request")
    number = about["pull_requests"][0]["number"]
    pages = json.loads(
        gh("api", "--paginate", "--slurp", f"{path}/issues/{number}/comments")
    )
    tag = f"<!-- lgtm-ci:{marker} -->"
    bodies = [one["body"] for page in pages for one in page if tag in one["body"]]
    if not bodies:
        raise NothingToCompare(f"pull request {number} has no comment {marker!r}")
    latest: str = bodies[-1]
    if not re.search(rf"/actions/runs/{run}\b", latest.partition(ARCHIVE)[0]):
        raise NothingToCompare("the comment is of another run; compare the latest run")
    return latest


def main(argv: Sequence[str] | None = None) -> int:
    """Compare one run and print every difference."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--repo", help="owner and name")
    parser.add_argument("--run", help="the run's id")
    parser.add_argument("--marker", help="the caller's comment-marker")
    parser.add_argument("--folder", type=Path, help="downloaded artifacts")
    parser.add_argument("--comment", type=Path, help="the text of the comment")
    parser.add_argument("--call", default="", help="artifact-prefix of the call")
    parser.add_argument("--results", default="", help="artifact of results.json")
    parser.add_argument("--threshold", default="", help="coverage-threshold of shards")
    given = parser.parse_args(argv)
    if not given.folder and not (given.repo and given.run and given.marker):
        parser.error("give --folder, or --repo, --run and --marker")
    try:
        with tempfile.TemporaryDirectory() as work:
            folder = given.folder or Path(work)
            comment = given.comment.read_text("utf-8") if given.comment else None
            if not given.folder:
                comment = fetch(given.repo, given.run, given.marker, folder)
            print(
                "\n".join(
                    compare(folder, given.call, comment, given.threshold, given.results)
                )
            )
    except NothingToCompare as error:
        print(f"nothing to compare: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
