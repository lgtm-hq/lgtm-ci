#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The two commands between a test tool and its report (#2123).

Usage: python3 -I results_report.py start|write|report

``write`` runs in the test job right after the tests, also when they failed, and
writes the record of the job. ``report`` runs in the job that posts the comment and
writes its text. Both read environment variables only; the list is in
docs/contract/results-v2-commands.md. They exit 2 when the workflow called them
wrongly and 0 otherwise, whatever the tests did.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

codec: Any = import_module("report.codec")
evidence: Any = import_module("report.evidence")
gate: Any = import_module("report.gate")
given_values: Any = import_module("report.given")
github: Any = import_module("report.github")
publish: Any = import_module("report.publish")
renderer: Any = import_module("report.render")
to_v1: Any = import_module("report.v1").to_v1
view: Any = import_module("report.view")
write: Any = import_module("report.write")
escape: Any = import_module("workflow_command").escape_command_data
MOST_WARNINGS = 10
PREVIEW = (
    "**Preview of the new test report (#2123).** "
    "A comment on the pull request is still today's.\n\n"
)


def say(kind: str, title: str, message: str) -> None:
    """Show a message on the page of the run; none of it is a command."""
    print(f"::{kind} title={title}::{escape(message)}")


def put(given: Any, values: Mapping[str, str]) -> None:
    """Set the outputs of the step, each on one line."""
    target = given.text("GITHUB_OUTPUT")
    if target:
        with Path(target).open("a", encoding="utf-8") as file:
            file.writelines(f"{k}={' '.join(v.split())}\n" for k, v in values.items())


def append(path: Path, text: str) -> None:
    """Add to a file; its folder is made when it is not there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(text)


def write_record(given: Any) -> None:
    """Write the record, results.v1, the outputs and the job summary."""
    path = given.root / given.need("RESULTS_V2_OUTPUT", "where to write the record")
    record = write.record(given)
    write.save(path, codec.dumps(record))
    for name, raw in write.raw_coverage(given).items():
        beside = path.parent / publish.RAW / name
        beside.parent.mkdir(exist_ok=True)
        beside.write_bytes(raw)
    values = gate.outputs(record) | {"results-v2-json": str(path)}
    old = given.text("RESULTS_OUTPUT")
    if old:
        write.save(given.root / old, to_v1(record))
        values["results-json"] = old
    put(given, values)
    print(f"Record of this job: {given.shown(path)} (tests: {record.tests.state})")
    if advice := write.advice(given):
        print(advice)
    summary = given.text("SUMMARY_OUTPUT") or given.text("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            text = _summary(given, record)
        except evidence.UNFORESEEN as error:
            say("warning", "no job summary", f"{type(error).__name__} in the renderer")
            return
        note = PREVIEW if given.flag("REPORT_PREVIEW") else ""
        append(given.root / summary, f"{note}{text}")


def _summary(given: Any, record: Any) -> str:
    """Return the report of this one job for the page of the run."""
    options, leg = publish.options(given), record.leg
    if len(leg.members) > 1:
        kind = "shard " if str(leg.group) == "shards" else ""
        title = f"{options.title or 'Tests'} ({kind}{leg.leg_id})"
        options = view.Options(**{**options.__dict__, "title": title})
    # "success" is no news yet: the gate comes after this step.
    status = given.text("JOB_STATUS")
    ended = view.Job(status) if status in ("failure", "cancelled") else None
    entry = view.Entry(record, ended, leg.leg_id)
    return str(renderer.render([entry], options, None, github.address(given)))


def write_report(given: Any) -> None:
    """Write the text of the comment and its line for the history."""
    path = given.root / given.need("COMMENT_OUTPUT", "where to write the comment")
    entries, overall, refused = publish.entries(given)
    for number, why in enumerate(refused):
        # GitHub shows ten of a step's warnings; the log has every one.
        kind = "warning" if number < MOST_WARNINGS else "debug"
        say(kind, "test record not used", why)
    address = github.address(given)
    text = renderer.render(entries, publish.options(given), overall, address)
    write.save(path, text)
    if given.flag("REPORT_PREVIEW") and (summary := given.text("GITHUB_STEP_SUMMARY")):
        append(Path(summary), f"{PREVIEW}{text}")
    line = renderer.history_line(entries, overall)
    put(given, {"history-summary": line, "comment-file": str(path)})
    records = [entry.record for entry in entries if entry.record]
    used = sum(record.source != publish.STAND_IN for record in records)
    print(f"Report: {given.shown(path)} (jobs: {len(entries)}, with a record: {used})")


def note_start(given: Any) -> None:
    """Set the output ``started-at``, for ``STARTED_AT`` of ``write``."""
    put(given, {"started-at": str(int(time.time()))})


COMMANDS = {"start": note_start, "write": write_record, "report": write_report}


def main(arguments: list[str], env: Mapping[str, str]) -> int:
    """Run one command."""
    if len(arguments) != 1 or arguments[0] not in COMMANDS:
        say("error", "test report", f"name one command: {' or '.join(COMMANDS)}")
        return 2
    try:
        COMMANDS[arguments[0]](given_values.Given(env))
    except given_values.Misuse as error:
        say("error", f"test report ({arguments[0]})", str(error))
        return 2
    except OSError as error:
        why = f"a file of this command cannot be written: {error.strerror}"
        say("error", f"test report ({arguments[0]})", why)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], os.environ))
