# SPDX-License-Identifier: MIT
"""Damage real result files and hold the readers to one law (#2123).

A file that says anywhere that something failed never comes out as complete and
green. ``damaged`` changes a real file: it deletes, doubles, swaps, indents or
re-words single lines or elements, removes or empties a single key, moves a comment
or a total to another level, changes numbers, or cuts the file off. ``scan``
then looks for failures without using the readers, and ``broken_law`` compares.

By hand, with 2,000 changes for each file::

    uv run python tests/helpers/report_damage.py 2000
"""

from __future__ import annotations

import json
import random
import re
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import report_samples as samples

SECONDS = 2.0
#: What a reader must never raise; for a bad file it returns a state.
CRASHES = (
    *(ArithmeticError, AssertionError, AttributeError, LookupError),
    *(RecursionError, StopIteration, TypeError, ValueError),
)
BAD = {"failed", "error", "unexpected", "timedOut", "interrupted"}
WORDS = [
    *("passed", "failed", "skipped", "error", "rerun", "xfailed", "xpassed", "todo"),
    *("expected", "unexpected", "flaky", "timedOut", "pending", "pass", "fail", "skip"),
    *("run", "start", "output", "build-fail", ""),
]
TAGS = [
    *("failure", "error", "skipped", "flakyFailure", "rerunFailure", "rerunError"),
    *("testcase", "testsuite", "system-out", "properties"),
]
FAILING = (
    "failure",
    "error",
    "rerunFailure",
    "rerunError",
    "flakyFailure",
    "flakyError",
)
POINT = re.compile(r"\s*(not )?ok\b")


@dataclass
class Signals:
    """What a file says about failures."""

    #: How many different tests or files it says failed.
    failed: int = 0
    #: Every other place that speaks of a failure.
    others: list[str] = field(default_factory=list)
    #: A tool says that it failed, which can have a reason without any test.
    tool: bool = False


def scan(form: str, raw: bytes) -> Signals | None:
    """Return the signals of a file, or None when it is not even well-formed."""
    text = raw.decode("utf-8")
    if form == "tap":
        return _scan_tap(text)
    try:
        if form == "junit":
            return _scan_junit(text)
        if form == "go-json":
            events = [json.loads(line) for line in text.split("\n") if line.strip()]
            return _scan_go(events)
        data = json.loads(text)
    except (ValueError, ElementTree.ParseError):
        return None
    scanners = {
        "pytest-json": _scan_pytest,
        "jest-json": _scan_jest,
        "playwright-json": _scan_playwright,
    }
    return scanners[form](data)


def _scan_tap(text: str) -> Signals:
    """Look for failures in TAP."""
    found, lines = Signals(), text.split("\n")
    quoted = 0  # the details of a failed test may quote such lines
    for index, line in enumerate(lines):
        if re.match(r"\s*Bail out!|# (fail|cancelled) 0*[1-9]", line):
            found.others.append(line)
        if not re.match(r"\s*not ok\b", line):
            continue
        found.others.append(line)
        details, mark = [], None
        for after in lines[index + 1 :]:
            if after.strip() == "---" and mark is None:
                mark = after.replace("---", "...")
            elif after == mark or (mark is None and POINT.match(after)):
                break
            details.append(after.strip())
        if index >= quoted:
            found.failed += "type: 'suite'" not in details
            quoted = index + len(details) + 1 if mark else index
    return found


def _scan_junit(text: str) -> Signals:
    """Look for failures in JUnit XML."""
    found, names = Signals(), set()
    root = ElementTree.fromstring(text)
    found.others += re.findall(r"<!-- (?:fail|cancelled) 0*[1-9]\d* -->", text)
    for output in [item for item in root.iter() if item.tag.startswith("system-")]:
        output.clear()  # what a test printed is no result
    suites = [item for item in root.iter() if item.tag in ("testsuite", "testsuites")]
    for number, suite in enumerate(suites):
        for name in ("failures", "errors", "flakes"):
            if re.fullmatch(r"\s*0*[1-9]\d*\s*", suite.get(name, "")):
                found.others.append(f"{name}={suite.get(name)}")
        for case in suite:
            bad = [item.tag for item in case.iter() if item.tag in FAILING]
            if case.tag == "testcase" and (bad or case.get("failure") is not None):
                key = ("classname", "name", "file", "line")
                names.add((number, *map(case.get, key)))
            found.others += bad
    found.failed = len(names)
    return found


def _scan_go(events: list[dict[str, Any]]) -> Signals:
    """Look for failures in the events of Go."""
    found, tests = Signals(), set()
    for event in events:
        if "fail" in str(event.get("Action")):
            found.others.append(str(event))
            if event.get("Test"):
                tests.add((event.get("Package"), event["Test"]))
    found.failed = len(tests)
    return found


def _walk(value: Any) -> Iterator[dict[str, Any]]:
    """Give every object in a JSON value."""
    waiting = [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, dict):
            yield item
            waiting += item.values()
        elif isinstance(item, list):
            waiting += item


def _bad(items: Any, key: str) -> int:
    """Count the objects of a list that a word calls failed."""
    items = items if isinstance(items, list) else []
    return sum(isinstance(item, dict) and item.get(key) in BAD for item in items)


def _positive(data: Any, *names: str) -> list[str]:
    """Return the numbers above 0 that count failures."""
    data = data if isinstance(data, dict) else {}
    numbers = {name: data.get(name) for name in names}
    return [f"{k}={v}" for k, v in numbers.items() if isinstance(v, int) and v > 0]


def _scan_pytest(data: dict[str, Any]) -> Signals:
    """Look for failures in the report of pytest."""
    found = Signals(failed=_bad(data.get("tests"), "outcome"))
    found.failed += _bad(data.get("collectors"), "outcome")
    found.others = _positive(data.get("summary"), "failed", "error")
    found.others += [str(x) for x in _walk(data) if x.get("outcome") in BAD]
    return found


def _scan_jest(data: dict[str, Any]) -> Signals:
    """Look for failures in the report of Jest or Vitest."""
    files = data.get("testResults")
    files = [file for file in files or [] if isinstance(file, dict)]
    found = Signals(tool=data.get("success") is False)
    found.failed = sum(_bad(file.get("assertionResults"), "status") for file in files)
    found.others = _positive(
        data,
        *("numFailedTests", "numFailedTestSuites", "numRuntimeErrorTestSuites"),
    )
    found.others += [str(file) for file in files if file.get("status") in BAD]
    return found


def _scan_playwright(data: dict[str, Any]) -> Signals:
    """Look for failures in the report of Playwright."""
    tests = [test for item in _walk(data) for test in item.get("tests") or []]
    found = Signals(failed=_bad(tests, "status"))
    found.others = _positive(data.get("stats"), "unexpected")
    found.others += [str(x) for x in _walk(data) if x.get("ok") is False]
    found.others += [str(x) for x in _walk(data) if x.get("status") in BAD]
    errors = data.get("errors") or []
    if "No tests found" not in str(errors):
        found.others += map(str, errors)
    return found


def broken_law(form: str, raw: bytes, exit_code: int | None) -> str:
    """Return how a reader breaks the law with a file, or an empty text."""
    kind, files = samples.readers.Format(form), [("damaged", raw)]
    start = time.perf_counter()
    try:
        tests = samples.readers.read(kind, files, "/work", exit_code).tests
    except CRASHES as error:
        return f"{type(error).__name__}: {error}"
    if time.perf_counter() - start > SECONDS:
        return "it took too long"
    signals, state = scan(form, raw), str(tests.state)
    if signals is None:
        return "" if state == "unreadable" else f"not well-formed, and {state}"
    if state in ("partial", "unreadable"):
        return "" if tests.reason else f"{state} without a reason"
    # An exit code that is not 0 says in the record that the tool failed.
    signals.tool = signals.tool and not exit_code
    return _hidden(signals, tests)


def _hidden(signals: Signals, tests: Any) -> str:
    """Say which failure is missing in results that look complete."""
    counts, state = tests.counts, str(tests.state)
    shown = tests.errors.number if tests.errors else 0
    if counts:
        shown += counts.failed + (counts.flaky or 0) + (counts.expected_failures or 0)
    if shown < signals.failed:
        return f"{signals.failed} failed, {shown} shown, and {state}"
    if signals.others and not shown:
        return f"{state}, and it says {signals.others[0][:120]!r}"
    if signals.tool and state == "counted" and not shown:
        return "complete and green, and the tool says that it failed"
    return ""


def damaged(form: str, raw: bytes, dice: random.Random) -> tuple[str, bytes]:
    """Return a real file with one or two changes, and what was changed."""
    if dice.random() < 0.08:
        end = dice.randrange(1, max(2, len(raw)))
        cut = raw[:end].decode("utf-8", "ignore").encode("utf-8")
        return f"cut at {end}", cut
    change: Callable[[str, random.Random], tuple[str, str]] = {
        "tap": _damage_lines,
        "go-json": _damage_lines,
        "junit": _damage_xml,
    }.get(form, _damage_json)
    text, said = raw.decode("utf-8"), []
    for _ in range(1 if dice.random() < 0.7 else 2):
        what, text = change(text, dice)
        said.append(what)
    return ", ".join(said), text.encode("utf-8")


def _damage_list(items: list[Any], dice: random.Random) -> str:
    """Delete, double, swap or move one item of a list."""
    if not items:
        return "nothing"
    index, what = dice.randrange(len(items)), dice.choice(["del", "double", "swap"])
    other = dice.randrange(len(items))
    if what == "del":
        del items[index]
    elif what == "double":
        items.insert(other, items[index])
    else:
        items[index], items[other] = items[other], items[index]
    return f"{what} {index} {other}"


def _damage_key(item: dict[str, Any], key: str, dice: random.Random) -> str:
    """Remove or empty one key of an object, whatever it holds."""
    empty = {str: "", list: [], dict: {}, int: 0, float: 0.0}.get(type(item[key]))
    if dice.random() < 0.5:
        del item[key]
        return f"no {key}"
    item[key] = dice.choice([empty, None])
    return f"{key} is {item[key]!r}"


def _reword(line: str, dice: random.Random) -> str:
    """Change how one line says that something ended, or its numbers or indent."""
    what = dice.randrange(5)
    if what == 0:
        indent = " " * dice.choice([1, 2, 4, 8])
        return indent + line if dice.random() < 0.6 else line.removeprefix(indent)
    if what == 1 and POINT.match(line):
        return re.sub(r"not ok", "ok", line) if "not ok" in line else f"not {line}"
    if what == 2:
        number = str(dice.choice([0, 1, 2, 9, 10**13]))
        return re.sub(r"\d+", number, line, count=1)
    if what == 3:
        extra = [
            "  ---",
            "  ...",
            "Bail out!",
            "not ok 9 - x",
            "    1..2",
            "    ok 1 - s",
        ]
        return f"{line}\n{dice.choice(extra)}"
    return re.sub(
        r'"Action":"[\w-]+"', lambda _: f'"Action":"{dice.choice(WORDS)}"', line
    )


def _damage_lines(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one line of a stream."""
    lines = text.split("\n")
    events = [index for index, line in enumerate(lines) if line.startswith("{")]
    if events and dice.random() < 0.3:
        index = dice.choice(events)
        event = json.loads(lines[index])
        said = f"line {index}: {_damage_key(event, dice.choice(list(event)), dice)}"
        lines[index] = json.dumps(event)
    elif dice.random() < 0.5:
        said = _damage_list(lines, dice)
    else:
        index = dice.randrange(len(lines))
        lines[index] = _reword(lines[index], dice)
        said = f"line {index} is {lines[index][:60]!r}"
    return said, "\n".join(lines)


def _damage_xml(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one element of an XML file."""
    builder = ElementTree.TreeBuilder(insert_comments=True)
    root = ElementTree.fromstring(text, ElementTree.XMLParser(target=builder))
    nodes = [node for node in root.iter() if isinstance(node.tag, str)]
    node, what = dice.choice(nodes), dice.randrange(7)
    if what == 5:
        said = _move_node(root, nodes, dice)
    elif what == 6:
        said = _move_total(nodes, dice)
    elif what == 0 and len(node):
        said = _damage_list(items := list(node), dice)
        node[:] = items
    elif what == 1 and node is not root:
        node.tag = dice.choice(TAGS)
        said = f"tag {node.tag}"
    elif what == 2 and node.attrib:
        said = _damage_key(node.attrib, dice.choice(list(node.attrib)), dice)
        node.attrib.update({k: "" for k, v in node.attrib.items() if v is None})
    elif what == 3:
        name = dice.choice(
            ["tests", "failures", "errors", "skipped", "flakes", "status"]
        )
        node.set(name, dice.choice(["0", "1", "2", "7", "failed", "passed"]))
        said = f"{node.tag} {name}={node.get(name)}"
    else:
        added = ElementTree.SubElement(node, dice.choice(TAGS))
        said = f"{added.tag} in {node.tag}"
    return said, ElementTree.tostring(root, encoding="unicode")


def _move_node(root: Any, nodes: list[Any], dice: random.Random) -> str:
    """Move a comment, or any other element, to another level."""
    parents = {child: node for node in root.iter() for child in node}
    comments = [node for node in parents if not isinstance(node.tag, str)]
    if not parents:
        return "nothing"
    moved = dice.choice(comments if comments and dice.random() < 0.8 else list(parents))
    targets = [node for node in nodes if node not in set(moved.iter())]
    target = dice.choice(targets)
    if moved in comments and dice.random() < 0.5:
        moved.text = re.sub(r"\d+", dice.choice("0127"), moved.text, count=1)
    parents[moved].remove(moved)
    target.insert(dice.randrange(len(target) + 1), moved)
    return f"{moved.text if moved in comments else moved.tag} into {target.tag}"


def _move_total(nodes: list[Any], dice: random.Random) -> str:
    """Move one of the totals of a suite to another suite."""
    suites = [node for node in nodes if node.tag in ("testsuite", "testsuites")]
    totals = ("tests", "failures", "errors", "skipped", "flakes")
    held = [(node, name) for node in suites for name in totals if name in node.attrib]
    if not held:
        return "nothing"
    suite, name = dice.choice(held)
    target = dice.choice(suites)
    target.set(name, suite.attrib.pop(name))
    return f"{name} from {suite.tag} to {target.tag}"


def _damage_json(text: str, dice: random.Random) -> tuple[str, str]:
    """Change one value of a JSON file."""
    data = json.loads(text)
    places: list[tuple[Any, Any]] = [
        (item, key) for item in _walk(data) for key in item if key != "config"
    ]
    item, key = dice.choice(places)
    value, said = item[key], str(key)
    if dice.random() < 0.3:
        return _damage_key(item, key, dice), json.dumps(data)
    if dice.random() < 0.1:
        dice.choice(places)[0].setdefault(key, item.pop(key))
        return f"{key} to another object", json.dumps(data)
    if isinstance(value, list) and value:
        said += f": {_damage_list(value, dice)}"
    elif isinstance(value, bool):
        item[key] = not value
    elif isinstance(value, int):
        item[key] = dice.choice([0, 1, 2, 7, -1, value + 1])
    elif value in WORDS and dice.random() < 0.8:
        item[key] = dice.choice(WORDS)
    else:
        del item[key]
    return f"{said} -> {str(item.get(key, 'gone'))[:40]}", json.dumps(data)


def real_files() -> list[tuple[str, Path]]:
    """Return every real file with its format."""
    folder = samples.FIXTURES / "playwright" / "reports"
    files = [*samples.result_files(), *sorted(samples.FOLDER.iterdir())]
    known = [(str(samples.form(p.name)), p) for p in files if samples.form(p.name)]
    if "playwright-json" in map(str, samples.readers.Format):
        names = ("json-mixed.json", "json-expected-failures.json", "json-merged.json")
        known += [("playwright-json", folder / name) for name in names]
    return known


def violations(form: str, path: Path, number: int, seed: int = 0) -> list[str]:
    """Damage one file many times and return every way the law was broken."""
    dice, raw = random.Random(f"{path.name} {seed}"), path.read_bytes()
    found = [broken_law(form, raw, code) for code in (None, 0, 1)]
    for _ in range(number):
        said, changed = damaged(form, raw, dice)
        why = broken_law(form, changed, dice.choice((None, 0, 1)))
        if why:
            found.append(f"{path.parent.name}/{path.name}: {said}: {why}")
    return [why for why in found if why]


def main(arguments: list[str]) -> int:
    """Damage every real file as often as asked and print what broke the law."""
    number, seed = int(arguments[0]), int(arguments[1]) if arguments[1:] else 0
    files = real_files()
    with ProcessPoolExecutor(4) as pool:
        jobs = [
            pool.submit(violations, form, path, number, seed) for form, path in files
        ]
        found = [why for job in jobs for why in job.result()]
    print("\n".join(found[:200]))
    print(f"{len(files)} files, {number} changes each: {len(found)} broke the law")
    return bool(found)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
