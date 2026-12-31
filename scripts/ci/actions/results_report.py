#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The commands between a test tool, its report and its gate (#2123).

Usage: python3 -I results_report.py start|write|again|report|coverage|gate|require|page

``write`` runs in the test job right after the tests, also when they failed: it
writes the record of the job and its report on the page of the run. ``report`` reads
the records of all jobs and writes one report, for the comment or for that page. Both
give the counts and the verdict as outputs, and ``gate`` fails the job by them.
``coverage`` judges a coverage file or a percentage alone, ``require`` every record in
a folder, and ``page`` makes a web page of them. All
read environment variables only; the list is in docs/contract/results-v2-commands.md.
They exit 2 when the workflow called them wrongly and ``gate`` 1 for a red run.
"""

from __future__ import annotations

import io
import os
import secrets
import signal
import sys
import traceback
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parents[1] / "lib"
if str(LIB) not in sys.path:  # python3 -I leaves it off
    sys.path.insert(0, str(LIB))

again: Any = import_module("report.again")
codec: Any = import_module("report.codec")
details: Any = import_module("report.details")
evidence: Any = import_module("report.evidence")
search: Any = import_module("report.search")
fresh: Any = import_module("report.fresh")
gate: Any = import_module("report.gate")
given_values: Any = import_module("report.given")
github: Any = import_module("report.github")
page: Any = import_module("report.page")
publish: Any = import_module("report.publish")
renderer: Any = import_module("report.render")
require: Any = import_module("report.require")
strict: Any = import_module("report.strict")
view: Any = import_module("report.view")
write: Any = import_module("report.write")
escape: Any = import_module("workflow_command").escape_command_data
MOST_WARNINGS = 10
LATE = (
    "\n> [!CAUTION]\n> **❌ This job failed after its report was written.** "
    "What the report says stands, but a later step failed. The log has the reason.\n"
)
# A step of a composite action cannot have a time limit, so the command has one.
MOST_SECONDS = 240


class Red(Exception):
    """The run is red, and the command has said why."""


def say(kind: str, title: str, message: str) -> None:
    """Show a message on the page of the run; none of it is a command."""
    print(f"::{kind} title={title}::{escape(message)}")


def put(given: Any, values: Mapping[str, str]) -> None:
    """Set the outputs of the step, each on one line."""
    target = given.text("GITHUB_OUTPUT")
    if target:
        with Path(target).open("a", encoding="utf-8") as file:
            file.writelines(f"{k}={' '.join(v.split())}\n" for k, v in values.items())


def put_text(given: Any, name: str, text: str) -> None:
    """Set an output of several lines; its end mark is in no text of a report."""
    target = given.text("GITHUB_OUTPUT")
    if target:
        end = f"end-{secrets.token_hex(16)}"
        append(Path(target), f"{name}<<{end}\n{text}\n{end}\n")


def append(path: Path, text: str) -> None:
    """Add to a file; its folder is made when it is not there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(text)


def shown(given: Any, path: Path | None, title: str, result: str, draw: Any) -> None:
    """Write a report into a file, or on the page of the run without one.

    A mistake in the renderer never hides the result: the reader gets its headline.
    """
    try:
        text = str(draw())
    except evidence.UNFORESEEN as error:
        why = f"{type(error).__name__} in the renderer"
        say("warning", "the report could not be written", why)
        text = str(renderer.plain(title, result, why))
    if path:
        write.save(path, text)
        if given.flag("BODY_OUTPUT"):
            put_text(given, "comment-body", text)
    elif (own := given.text("GITHUB_STEP_SUMMARY")) and given.text("PAGE") != "false":
        append(Path(own), text)


def _save_record(given: Any, path: Path) -> Any:
    """Write the record and the raw coverage beside it; return the record.

    The coverage file is chosen once: record, copy and output are of the same one.
    """
    covered = write.raw_files(given)
    record = write.record(given, covered)
    write.save(path, codec.dumps(details.reduced(given, record)))
    chosen = search.output(given, covered)
    if chosen is not None:
        put_text(given, "coverage-file", chosen)
    for why in write.left_out(given, covered)[:MOST_WARNINGS]:
        say("warning", "file not used", why)
    for name, raw in write.raw_coverage(given, covered).items():
        beside = path.parent / publish.RAW / name
        beside.parent.mkdir(exist_ok=True)
        beside.write_bytes(raw)
    return record


def write_record(given: Any) -> None:
    """Write the record, the outputs and the report of this job."""
    place = given.need("RESULTS_V2_OUTPUT", "where to write the record")
    path = given.root / place
    record = _save_record(given, path)
    # "success" is no news yet: the gate comes after this step.
    status = given.text("JOB_STATUS")
    ended = view.Job(status) if status in ("failure", "cancelled") else None
    entry = view.Entry(record, ended, record.leg.leg_id)
    verdict = gate.judge([entry])
    more = {"results-json": place, "result-name": given.text("RESULT_NAME")}
    if given.flag("STRICT") and strict.usable(record.tests, record.coverage):
        # A run that broke off is a red result, and none that cannot be used.
        verdict = replace(verdict, status=verdict.status.replace("error", "failed"))
    if base := given.text("EACH_FILE"):
        more["job-counts"] = gate.file_counts(write.each_file(given, base))
    put(given, gate.outputs([record], verdict) | more)
    print(f"Record of this job: {given.shown(path)} (tests: {record.tests.state})")
    options = _options(given, record.leg)
    where = github.address(given)
    shown(
        given,
        None,
        options.title,
        verdict.result,
        lambda: renderer.render([entry], options, None, where),
    )


def _options(given: Any, leg: Any) -> Any:
    """Return what to show of one job; its name among several is in the title."""
    options = publish.options(given)
    if len(leg.members) < 2:
        return options
    kind = "shard " if str(leg.group) == "shards" else ""
    title = f"{options.title or 'Tests'} ({kind}{leg.leg_id})"
    return view.Options(**{**options.__dict__, "title": title})


def _warn_refused(refused: list[str]) -> None:
    """Say which records are not used, and why."""
    for number, why in enumerate(refused):
        # GitHub shows ten of a step's warnings; the log has every one.
        kind = "warning" if number < MOST_WARNINGS else "debug"
        say(kind, "test record not used", why)


def _put_results(given: Any, found: Any, used: list[Any], verdict: Any) -> None:
    """Set the outputs of a call: its verdict, counts, coverage and history line."""
    entries = found.entries
    line = renderer.history_line(entries, found.overall, found.miscount)
    # A figure of the jobs that arrived would hide the one that did not.
    whole = len(used) == len(entries)
    if whole and len(used) == 1:
        put(given, gate.figures(used[0]))
    more = {
        "history-summary": line,
        "job-counts": gate.job_counts(publish.alone(given)),
    }
    if not whole:
        more["coverage-percent"] = ""
    put(given, gate.outputs(used, verdict) | more)


def write_report(given: Any) -> None:
    """Write the report of all jobs, its line for the history and the verdict."""
    wanted = given.text("COMMENT_OUTPUT")
    path = given.root / wanted if wanted else None
    try:
        found = publish.entries(given)
    except given_values.Misuse:
        raise
    except evidence.UNFORESEEN as error:
        _write_failure(given, path, type(error).__name__)
        return
    _warn_refused(found.refused)
    entries, overall = found.entries, found.overall
    records = [entry.record for entry in entries if entry.record]
    used = [record for record in records if record.source != publish.STAND_IN]
    verdict = gate.judge(entries, overall, found.miscount)
    _put_results(given, found, used, verdict)
    if place := given.text("RESULTS_V2_OUTPUT"):
        _keep_whole(given, place, records)
    options = replace(publish.options(given), miscount=found.miscount)
    own = given.text("REPORT_CALL")
    if not path and own and _on_page(given, used, entries, verdict):
        print("The report of its only job is on the page of the run already")
        return
    shown(
        given,
        path,
        options.title,
        verdict.result,
        lambda: renderer.render(entries, options, overall, github.address(given)),
    )
    if path:
        put(given, {"comment-file": str(path)})
    print(f"Report: {len(entries)} jobs, {len(used)} with a record: {verdict.result}")


def _write_failure(given: Any, path: Path | None, kind: str) -> None:
    """Say that no result can be shown; an old comment must not stay as if it were."""
    result = "The results of this run could not be put together"
    values = {"passed": "false", "status": "error", "result": result}
    put(given, values | {"history-summary": result})
    title = publish.options(given).title
    shown(given, path, title, result, lambda: renderer.plain(title, result, kind))
    if path:
        put(given, {"comment-file": str(path)})


def judge_coverage(given: Any) -> None:
    """Judge a coverage file or a percentage, without tests and without a report."""
    record = publish.adopt.coverage_alone(given)
    verdict = gate.judge([view.Entry(record)])
    told = {"message": verdict.result, "coverage-state": record.coverage.state.value}
    put(given, gate.outputs([record], verdict) | gate.figures(record) | told)
    kind = "notice" if verdict.passed else "error"
    why = record.coverage.reason
    say(kind, "coverage", f"{verdict.result}: {why}" if why else verdict.result)
    broken = verdict.status == "error"
    if broken or (not verdict.passed and given.text("FAIL_ON_ERROR") != "false"):
        raise Red


def require_green(given: Any) -> None:
    """Fail unless every record in a folder belongs to a green call."""
    names, wrong = require.judged(given)
    for why in wrong:
        say("error", "required results", why)
    if wrong:
        raise Red
    print(f"{len(names)} results passed: {', '.join(sorted(names))}")


def write_page(given: Any) -> None:
    """Write a web page of the run, and nothing else into its folder.

    The records name tests, files and messages, and the folder can be published.
    """
    folder = given.root / given.need("OUTPUT_DIR", "the folder of the page")
    entries, overall, _, miscount = publish.entries(given)
    title = given.text("TITLE") or "Test Results"
    text = page.html(title, entries, overall, miscount)
    write.save(folder / "index.html", text)
    print(f"Page: {given.shown(folder / 'index.html')} (jobs: {len(entries)})")


def _on_page(given: Any, used: list[Any], entries: Any, verdict: Any) -> bool:
    """Tell whether the only job of a call wrote the same report itself.

    A job can fail after that. Its page then says something else than the result, and
    this report corrects it.
    """
    shards = given.flag("SHARDS") or given.text("SHARD_TOTAL")
    # Of a matrix with shards one entry can be several jobs, whose reports are parts.
    joined = given.text("SHARD_KEY") and len(given.jobs().members) > 1
    single = len(used) == len(entries) == 1 and not (shards or joined)
    return single and gate.passes(used[0]) == verdict.passed


def _keep_whole(given: Any, place: str, records: list[Any]) -> None:
    """Write the one record of all shards, for whoever posts or checks it."""
    if len(records) != 1:
        raise given_values.Misuse("RESULTS_V2_OUTPUT is for the shards of one run")
    write.save(given.root / place, codec.dumps(records[0]))
    put(given, {"results-json": place, "result-name": given.text("RESULT_NAME")})


def stop_red(given: Any) -> None:
    """Fail the job unless the step that judged the run said that it passed.

    ``PASSED`` and ``RESULT`` are the outputs of ``write`` or ``report``. Without
    them there is no usable record, which is never a pass.
    """
    if given.flag("PASSED"):
        print(f"The gate lets this run through: {given.text('RESULT')}")
        page_of = given.text("GITHUB_STEP_SUMMARY")
        if page_of and given.text("JOB_STATUS") in ("failure", "cancelled"):
            append(Path(page_of), LATE)
        return
    lost = (
        "There is no usable record of this run; the step that writes it has the reason"
    )
    say("error", "tests", given.text("RESULT") or lost)
    raise Red


def note_start(given: Any) -> None:
    """Set the output ``started-at``, for ``STARTED_AT`` of ``write``.

    A name that GitHub would refuse for the result stops the job here, before its tests.
    """
    given.artifact()
    put(given, {"started-at": fresh.tick(given.root)})


def look_again(given: Any) -> None:
    """Say what the upload of a job that runs again may replace."""
    put(given, found := again.outputs(given))
    print(*(f"{name}: {value}" for name, value in found.items()))


COMMANDS = {
    "start": note_start,
    "write": write_record,
    "again": look_again,
    "report": write_report,
    "coverage": judge_coverage,
    "gate": stop_red,
    "require": require_green,
    "page": write_page,
}


@contextmanager
def limited(seconds: int) -> Iterator[None]:
    """Stop a command that hangs, so that it cannot hold the job for hours.

    Windows has no such signal; only the time limit of the job holds there.
    """
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def stop(*_: object) -> None:
        """End what hangs; a reader that is stopped gets a little time to say so."""
        signal.alarm(max(1, seconds // 8))
        raise TimeoutError(None, f"it took longer than {seconds} seconds")

    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def main(arguments: list[str], env: Mapping[str, str]) -> int:
    """Run one command."""
    if len(arguments) != 1 or arguments[0] not in COMMANDS:
        say("error", "test report", f"name one command: {' or '.join(COMMANDS)}")
        return 2
    try:
        with limited(MOST_SECONDS):
            COMMANDS[arguments[0]](given_values.Given(env))
        return 0
    except Red:
        return 1
    except given_values.Misuse as error:
        why = str(error)
    except TimeoutError as error:
        why = str(error.strerror)
    except OSError as error:
        why = f"a file of this command cannot be written: {error.strerror}"
    except evidence.UNFORESEEN as error:
        last = traceback.extract_tb(error.__traceback__)[-1]
        place = f"{Path(last.filename).name}, line {last.lineno}"
        why = f"a mistake in this command: {type(error).__name__} in {place}"
    say("error", f"test report ({arguments[0]})", why)
    return 2


if __name__ == "__main__":
    # A console of Windows may know few letters, and -I ignores the variables for it.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:], os.environ))
