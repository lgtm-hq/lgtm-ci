# SPDX-License-Identifier: MIT
"""The rules every rendered report keeps, as checks on its Markdown (#2123).

``faults`` reads a report as a reader does, without the renderer's own code, and
returns every broken rule. It works out percentages and bars again from the
covered and total numbers in the table.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from importlib import import_module
from typing import Any

import report_build as sample

codec: Any = import_module("report.codec")
figures: Any = sample.figures
declare: Any = sample.declare

SQUARES = {"🟦", "🟩", "🟥"}
ALERTS = {"CAUTION": "❌", "WARNING": "⚠️", "TIP": "✅", "NOTE": "ℹ️"}
FENCE = re.compile(r"^(`{3,})[a-z]*\n.*?^\1$", re.MULTILINE | re.DOTALL)
SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
LINK = re.compile(r"\[((?:`[^`]*`|[A-Za-z0-9.: ])+)\]\((https://[^\s()]+)\)")
TAG = re.compile(r"</?(?:details|summary|b|br|code|sub)(?: open)?>")
#: Where runners keep a job: hosted ones, containers and people's own machines.
RUNNER = re.compile(
    r"(?<![\w.])(?:/(?:home|Users|root|private|tmp|__w|var/folders|opt/hostedtoolcache)/"
    r"|[A-Za-z]:\\{1,2}a\\)[^\s\"'`<|]*"
)
#: What a tool may not tell: its count in the record and its column in a report.
GAPS = {
    "skipped": ("skipped", "⏭️ Skipped"),
    "flaky": ("flaky", "🔁 Passed on a retry"),
    "expected-failures": ("expected_failures", "☑️ Expected failures"),
    "unexpected-passes": ("unexpected_passes", "❗ Expected to fail, passed"),
    "load-errors": ("", "💥 Errors outside a test"),
    "uncaught-errors": ("", "💥 Errors outside a test"),
}
#: The columns of a list of tests; any other one names the jobs.
ABOUT = {"Test", "Test and place", "Where", "Reason", "Error", "Attempts"}
#: Where a list of tests begins.
LISTS = re.compile(r"^(?=### |<summary>(?:🔁|☑️|❗))", re.MULTILINE)
#: What a list says about one of its tests.
SAID = re.compile(
    r"^\*\*(\d+)\.\*\* (.*?)(?=^\*\*\d+\.\*\*|\Z)", re.MULTILINE | re.DOTALL
)
EMPTY = {"", "-", "–", "—", "n/a", "N/A", "None", "null"}


def prose(report: str) -> str:
    """Return the report without code, whose content cannot act."""
    return SPAN.sub("CODE", FENCE.sub("CODE", report))


def tables(report: str) -> Iterator[tuple[list[str], list[list[str]]]]:
    """Yield the heading and the rows of each table."""
    lines = FENCE.sub("CODE", report).split("\n")
    block: list[list[str]] = []
    for line in [*lines, ""]:
        if line.startswith("|"):
            block.append([cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]])
        elif block:
            yield block[0], block[2:]
            block = []


def faults(report: str, limit: int = 60_000) -> list[str]:
    """Return every rule the report breaks; an empty list when it is right."""
    text = prose(report)
    partial = "results are incomplete" in text.lower()
    return [
        *_shape(report, text, limit),
        *_box(text),
        *(
            fault
            for head, rows in tables(report)
            for fault in _table(head, rows, partial=partial)
        ),
        *_sources(report),
        *_inert(text),
        *(f"a folder of the runner: {found}" for found in folders(report)),
    ]


def _sources(report: str) -> list[str]:
    """Check that a message shown for several jobs names the job it is from.

    What was compared is not the whole message, so it is nobody else's for certain.
    """
    whole = FENCE.sub("CODE", report)
    jobs = next((rows for head, rows in tables(whole) if head[1:2] == ["Result"]), [])
    found = []
    for section in LISTS.split(whole):
        head, rows = next(tables(section), ([], []))
        if len(jobs) < 2 or not head or not head[0].startswith("Test"):
            continue
        said = dict(SAID.findall(section))
        for number, row in enumerate(rows, 1):
            cells = dict(zip(head, row, strict=True))
            on = next((cells[name] for name in head if name not in ABOUT), "every")
            message = said.get(str(number), "") if said else cells.get("Error", "")
            shared = "every" in on or ", " in on
            shows = "CODE" in message or ("Error" in cells and "`" in message)
            if shared and shows and "Message from " not in message:
                found.append(f"nobody says which job this message is from: {row}")
    return found


def folders(text: str) -> list[str]:
    """Return every folder of a runner in a record or a report, code included."""
    return RUNNER.findall(text)


def _shape(report: str, text: str, limit: int) -> list[str]:
    """Check the title, the headings, the folds and the size."""
    found = []
    headings = re.findall(r"^#+ .*$", text, re.MULTILINE)
    if not report.startswith("## ") or sum(h.startswith("## ") for h in headings) != 1:
        found.append(f"not exactly one title: {headings}")
    if len(set(headings)) < len(headings):
        found.append(f"a heading appears twice: {headings}")
    if re.search(r"^### .*\n+(?:###? |\Z)", text, re.MULTILINE):
        found.append("an empty section")
    if len(re.findall("<details", text)) != text.count("</details>"):
        found.append("a fold is not closed")
    if re.search(r"</summary>\s*</details>", text):
        found.append("an empty fold")
    if "\n\n\n" in text or not report.endswith("\n") or report.endswith("\n\n"):
        found.append("stray blank lines")
    if len(report.encode()) > limit:
        found.append(f"{len(report.encode())} bytes")
    for word in ("n/a", "N/A", "None", "{", "}"):
        if word in text:
            found.append(f"the text holds {word!r}")
    return found


def _box(text: str) -> list[str]:
    """Check that there is one box and its icon fits its colour."""
    boxes = re.findall(r"^> \[!(\w+)\]\n> \*\*(\S+) (.+?)\*\*", text, re.MULTILINE)
    if len(boxes) != 1 or len(re.findall("^>", text, re.MULTILINE)) != 2:
        return [f"not exactly one box: {boxes}"]
    colour, icon, _ = boxes[0]
    return [] if ALERTS[colour] == icon else [f"{colour} with {icon}"]


def _table(head: list[str], rows: list[list[str]], *, partial: bool) -> list[str]:
    """Check that a table is whole and its numbers fit each other."""
    found = [] if rows else [f"a table without a row: {head}"]
    for row in rows:
        if len(row) != len(head):
            found.append(f"{len(row)} cells under {len(head)} headings: {row}")
            continue
        # In a table of several jobs a job may have nothing for a column.
        free = {""} if head[1:2] in (["Result"], ["Metric"]) and all(row[:2]) else set()
        found += [f"an empty cell in {row}" for cell in row if cell in EMPTY - free]
        cells = dict(zip(head, row, strict=True))
        if cells.get("Covered"):
            found += _coverage(cells)
        for sign in ("🧮 Total", "🧮 Counted"):
            if sign not in cells:
                continue
            names = list(cells)
            parts = names[: names.index(sign)]
            values = [cells[name].strip("*") for name in parts]
            total = sum(int(value.removeprefix("at least ")) for value in values)
            if total != int(cells[sign]):
                found.append(f"the counts do not add up: {row}")
            bound = any(value.startswith("at least ") for value in values)
            incomplete = partial or bound or "⏭️ Skipped" not in parts
            if (sign == "🧮 Counted") != incomplete:
                found.append(f"{sign} disagrees with the reported counts: {parts}")
    return found


def _coverage(cells: dict[str, str]) -> list[str]:
    """Work out percentage, bar and colour again."""
    covered, total = map(int, cells["Covered"].split(" / "))
    line = cells[""].replace("&#8288;", "")
    whole = covered * 10_000 // total
    found = []
    if cells["Coverage"] != f"**{whole // 100}.{whole % 100:02d}%**":
        found.append(f"{covered} of {total} is not {cells['Coverage']}")
    full = [square for square in line if square in SQUARES]
    if len(line) != 10 or len(full) * total > covered * 10:
        found.append(f"the bar says more than {covered} of {total}")
    if (len(full) + 1) * total <= covered * 10:
        found.append(f"the bar says less than {covered} of {total}")
    said = cells.get("Threshold", "not set")[:1]
    colour = {"✅": "🟩", "❌": "🟥", "n": "🟦"}[said]
    if set(full) - {colour}:
        found.append(f"{full[0]} beside {cells.get('Threshold')}")
    return found


def _inert(text: str) -> list[str]:
    """Check that no text of the run can act: only the report's own links do."""
    # GitHub reads no Markdown in a <summary>, so brackets make no link there.
    quiet = re.sub(
        r"^<summary>.*$",
        lambda line: line.group().replace("](", "] (").replace("![", "! ["),
        text,
        flags=re.MULTILINE,
    )
    # The sanitiser writes a dollar sign so, else GitHub draws a formula.
    quiet = quiet.replace("<span>$</span>", "")
    left = TAG.sub("", LINK.sub("LINK", quiet))
    acting = {
        "a tag": r"<[A-Za-z/!?]",
        "a mention": r"@[A-Za-z0-9_]",
        "a reference": r"(?<![\\&])#[0-9]|\bGH-[0-9]",
        "a link": r"(?<!\\)\]\(|(?<!&#8203;)://|\bwww\.",
        "a formula": r"\$",
        "an image": r"(?<!\\)!\[(?!CAUTION|WARNING|TIP|NOTE)",
        "a hidden character": "[\u200b-\u200f\u202a-\u202e\u2066-\u2069\x1b]",
    }
    return [f"{name} can act" for name, form in acting.items() if re.search(form, left)]


def numbers(record: Any) -> set[str]:
    """Return every number a report about this record may show."""
    raw = codec.dumps(record)
    known = set(re.findall(r"\d+", raw))
    counts = record.tests.counts
    if counts:
        known.add(str(counts.total))
    for name in declare.MetricName:
        metric = record.coverage.figure(name)
        value = figures.percentage(metric)
        known |= set(re.findall(r"\d+", value or ""))
    timing = record.timing
    if timing and timing.duration_ms is not None:
        known |= set(re.findall(r"\d+", figures.duration(timing.duration_ms)))
    lists = ("errors", "failed", "skipped", "flaky", "expected_failures")
    for kind in lists:
        named = getattr(record.tests, kind)
        known |= {str(named.number), str(named.omitted)} if named else set()
    skipped = record.tests.skipped
    reasons = Counter(test.reason for test in skipped.tests) if skipped else {}
    known |= {str(number) for number in reasons.values()}
    return known


def untold_zeros(report: str, record: Any) -> list[str]:
    """Return every 0 for something the record says its tool does not tell."""
    counts = record.tests.counts
    found = []
    for gap in record.tests.unreported:
        name, label = GAPS.get(str(gap), ("", ""))
        if name and getattr(counts, name, None) == 0:
            found.append(f"the record counts 0 for {gap}")
        for head, rows in tables(report):
            place = head.index(label) if label in head else None
            if place is not None and any(row[place].strip("*") == "0" for row in rows):
                found.append(f"the report shows 0 under {label}")
    return found


def strange_numbers(report: str, records: Sequence[Any], jobs: int) -> list[str]:
    """Return every number a reader sees outside code that is in no record."""
    known = {str(number) for number in range(1, jobs + 1)}
    for record in records:
        known |= numbers(record)
    seen = prose(report).replace("&#8288;", "").replace("&#8203;", "")
    body = re.sub(r"\]\([^)]*\)", "]", seen).partition("\n")[2]
    return [number for number in re.findall(r"\d+", body) if number not in known]
