#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Keep ``docs/internal/bash-audit.md``: one decision per shell script (#1427).

Usage: render_bash_audit.py (--write | --check) [--repo-root DIR]

The page has one row per ``*.sh`` file under ``scripts/``. This script writes
the lines, the test files and their recorded seconds. People write the last two
cells, the decision and the reason, in the page itself; ``--write`` keeps them.
A script in the register of untested Bash is ``glue`` with the reason given
there, so there is no second list.

``--check`` fails when a script has no row or no decision, when a row's script
is gone, when a row and the register disagree, and when the page does not match
its own rows. Changed lines or seconds alone do not fail: otherwise every edit
of a shell script would need this page too.

A test counts as in ``validate_bash_register.py``: a BATS file that names the
script, or a pytest module that declares it. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# pylint: disable=wrong-import-position
import validate_bash_register as register  # noqa: E402
from standard_ratchet import read  # noqa: E402

SOURCE = "scripts"
PAGE = "docs/internal/bash-audit.md"
DURATIONS = ".github/shell-bats-durations.json"
COMMAND = "uv run python scripts/ci/quality/render_bash_audit.py --write"
DECISIONS = {
    "port": "Port to Python",
    "merge": "Merge into another script, or inline",
    "keep": "Keep in Bash, with tests",
    "glue": "Untested glue, listed in the register",
}
UNDECIDED = "undecided"
PATH_STAYS = "Its path has to stay."
STARTER_LINES = 10
SHOWN_TESTS = 5
HEADER = ("Script", "Lines", "Seconds", "Tests", "Decision", "Reason")

_ROW = re.compile(r"\| \[[^]]+\]\(\.\./\.\./(?P<path>[^)]+)\) +\|(?P<cells>.*)\|")
_COMMIT = re.compile(r"recorded at commit `(\w+)`")


@dataclass(frozen=True)
class Row:
    """One script's row.

    Attributes:
        path: The script's repository path.
        lines: Its number of lines, comments and blank lines included.
        seconds: The recorded seconds of its test files, as shown.
        tests: Its test files, as shown.
        decision: A key of ``DECISIONS``, written by hand.
        reason: The reason in a few words, written by hand.
    """

    path: str
    lines: int
    seconds: str
    tests: str
    decision: str = UNDECIDED
    reason: str = ""


def covering_tests(repo: Path, scripts: Sequence[str]) -> dict[str, set[str]]:
    """Return for each test file the scripts it names or declares."""
    owner = {name: path for path, name in register.short_names(scripts).items()}
    tests = repo / "tests"
    found: dict[str, set[str]] = {}
    for path in (*tests.glob("bats/**/*.bats"), *tests.glob("python/**/test_*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if path.suffix == ".bats":
            named = {owner[name] for name in register.names_in(text) & owner.keys()}
        else:
            named = register.declared_in(text) & set(scripts)
        found[path.relative_to(repo).as_posix()] = named
    return found


def seconds_cell(alone: Sequence[float | None], shared: Sequence[float | None]) -> str:
    """Return the recorded seconds, those of shared test files apart.

    Args:
        alone: Seconds of the test files that name this script only.
        shared: Seconds of the test files that name other scripts too.
    """
    parts = []
    for values, suffix in ((alone, ""), (shared, " shared")):
        known = [value for value in values if value is not None]
        if known:
            parts.append(f"{sum(known):.1f}{suffix}")
    if None in (*alone, *shared):
        parts.append("some not recorded" if parts else "not recorded")
    return ", ".join(parts) or "-"


def tests_cell(tests: Sequence[tuple[str, int]]) -> str:
    """Return the test files as shown.

    Args:
        tests: The name of each test file, and how many scripts it covers.
    """
    shown = [
        f"`{name}` ({scripts} scripts)" if scripts > 1 else f"`{name}`"
        for name, scripts in tests[:SHOWN_TESTS]
    ]
    if len(tests) > SHOWN_TESTS:
        shown.append(f"{len(tests) - SHOWN_TESTS} more")
    return ", ".join(shown) or "none"


def measure(repo: Path) -> tuple[dict[str, Row], str]:
    """Read lines, tests and seconds from the repository.

    Args:
        repo: The repository root.

    Returns:
        An undecided row per script, and the commit the seconds are from.
    """
    paths = sorted(p for p in (repo / SOURCE).rglob("*.sh") if p.is_file())
    scripts = {path.relative_to(repo).as_posix(): path for path in paths}
    recorded = json.loads(read(repo / DURATIONS, "durations"))
    durations = recorded["durations"]
    covers = covering_tests(repo, list(scripts))
    label = register.short_names(covers)
    tests_of = defaultdict(list)
    for test in sorted(covers, key=lambda name: (-durations.get(name, 0), name)):
        for script in covers[test]:
            tests_of[script].append(test)
    rows = {}
    for script, path in scripts.items():
        tests = sorted(tests_of[script], key=lambda name: len(covers[name]) > 1)
        alone = [durations.get(name) for name in tests if len(covers[name]) == 1]
        shared = [durations.get(name) for name in tests if len(covers[name]) > 1]
        rows[script] = Row(
            path=script,
            lines=len(path.read_text(encoding="utf-8").splitlines()),
            seconds=seconds_cell(alone=alone, shared=shared),
            tests=tests_cell([(label[name], len(covers[name])) for name in tests]),
        )
    return rows, recorded["sha"][:8]


def parse(page: str) -> list[Row]:
    """Read the rows of a page.

    Raises:
        ValueError: A line that links to a script cannot be read as a row. Writing
            the page then would lose what somebody wrote there.
    """
    rows = []
    for line in page.splitlines():
        match = _ROW.fullmatch(line.strip())
        if not match:
            if line.lstrip().startswith("|") and f"](../../{SOURCE}/" in line:
                raise ValueError(f"{PAGE}: unreadable row: {line.strip()[:80]}")
            continue
        cells = [cell.strip() for cell in match["cells"].split("|")]
        if len(cells) != len(HEADER) - 1 or not cells[0].isdecimal():
            raise ValueError(f"{PAGE}: unreadable row for {match['path']}")
        rows.append(Row(match["path"], int(cells[0]), *cells[1:]))
    return rows


def table(header: Sequence[str], body: Sequence[Sequence[str]]) -> list[str]:
    """Return a Markdown table padded the way Prettier pads it."""
    widths = [max(map(len, column)) for column in zip(header, *body, strict=True)]
    lines = [header, ["-" * width for width in widths], *body]
    return [
        "| "
        + " | ".join(
            cell.ljust(width) for cell, width in zip(cells, widths, strict=True)
        )
        + " |"
        for cells in lines
    ]


def folder(path: str) -> str:
    """Return the heading of a script: its folder, two levels under scripts/ci."""
    return "/".join(path.split("/")[:3][: path.count("/")])


def remaining(rows: Sequence[Row]) -> tuple[int, int]:
    """Return the lines of the scripts that stay, and the number of starters."""
    stay = sum(row.lines for row in rows if row.decision in ("keep", "glue"))
    gone = [row for row in rows if row.decision in ("port", "merge")]
    return stay, sum(row.reason.endswith(PATH_STAYS) for row in gone)


def render(rows: Sequence[Row], commit: str) -> str:
    """Return the page.

    Args:
        rows: Every script's row.
        commit: The commit the seconds were recorded at.
    """
    total = sum(row.lines for row in rows)
    stay, starters = remaining(rows)
    left = stay + starters * STARTER_LINES
    counts = []
    for decision, meaning in DECISIONS.items():
        lines = [row.lines for row in rows if row.decision == decision]
        counts.append([f"`{decision}`", meaning, str(len(lines)), f"{sum(lines):,}"])
    page = f"""\
# Bash audit: what happens to each shell script

One row per `.sh` file under `scripts/` (#1427), by the
[language rule](../source-standard.md#which-language-new-logic-belongs-in). Write the
**Decision** and **Reason** cells by hand, here. The other cells and this text are
generated; after adding, removing or deciding a script, run:

```bash
{COMMAND}
```

## Expected result

**About {left:,} of {total:,} lines of Bash are expected to remain:**
{stay:,} lines in the scripts that stay, and {STARTER_LINES} for each of the
{starters} ported or merged scripts whose path has to stay, because documents,
workflows or scripts that stay name it. The old path then starts the new version.
This is an estimate: a library that callers source needs more than that until it is
retired by the [deprecation steps](../governance.md#deprecation-lifecycle).

{chr(10).join(table(("Decision", "Meaning", "Scripts", "Lines"), counts))}

## How to read the tables

- **Lines** counts every line, comments included.
- **Seconds** are from `{DURATIONS}`, recorded at commit `{commit}`.
  `shared` marks the time of test files that name other scripts too, so it shows in
  several rows. Do not add it up.
- **Tests** are the BATS files that name the script and the pytest modules that declare
  it. A script that runs only inside another one's tests can show too few.
- **`glue`** and its reason come from the
  [register](../../{register.REGISTER}).
"""
    parts = [page]
    for heading in sorted({folder(row.path) for row in rows}):
        body = [
            [
                f"[{row.path.removeprefix(f'{heading}/')}](../../{row.path})",
                str(row.lines),
                row.seconds,
                row.tests,
                row.decision,
                row.reason,
            ]
            for row in sorted(rows, key=lambda row: row.path)
            if folder(row.path) == heading
        ]
        parts.append("\n".join([f"## `{heading}`", "", *table(HEADER, body), ""]))
    return "\n".join(parts)


def glue_reasons(repo: Path) -> dict[str, str]:
    """Return the reason of each script in the register."""
    text = read(repo / register.REGISTER, "register")
    listed, _ = register.parse_register(text, register.REGISTER)
    lines = text.splitlines()
    reasons = {
        f"{register.SOURCE}/{path}": lines[number - 1].partition("#")[2].strip()
        for path, number in listed.items()
    }
    for path, reason in reasons.items():
        if "|" in reason:
            raise ValueError(f"{register.REGISTER}: no | in the reason of {path}")
    return reasons


def decide(rows: dict[str, Row], old: Sequence[Row], glue: dict[str, str]) -> list[Row]:
    """Return the measured rows with the decisions of the page and the register."""
    kept = {row.path: (row.decision, row.reason) for row in old}
    if len(kept) < len(old):
        raise ValueError(f"{PAGE}: a script has two rows; keep one of them")
    kept |= {path: ("glue", reason) for path, reason in glue.items()}
    decided = []
    for path, row in rows.items():
        decision, reason = kept.get(path, (row.decision, row.reason))
        decided.append(replace(row, decision=decision, reason=reason))
    return decided


def problems(page: str, scripts: set[str], glue: dict[str, str]) -> list[str]:
    """Return what is wrong with a page.

    Args:
        page: The page's text.
        scripts: The scripts in the repository.
        glue: The register's reasons by path.
    """
    rows = parse(page)
    paths = [row.path for row in rows]
    found = [f"{path}: no row" for path in sorted(scripts - set(paths))]
    found += [f"{path}: the script is gone" for path in sorted(set(paths) - scripts)]
    twice = sorted({path for path in paths if paths.count(path) > 1})
    found += [f"{path}: two rows" for path in twice]
    for row in rows:
        if row.decision not in DECISIONS or not row.reason:
            known = ", ".join(DECISIONS)
            found.append(f"{row.path}: needs a decision ({known}) and a reason")
        elif (row.decision == "glue") != (row.path in glue):
            found.append(f"{row.path}: glue and {register.REGISTER} disagree")
        elif row.path in glue and row.reason != glue[row.path]:
            found.append(f"{row.path}: the reason differs from the register")
    commit = _COMMIT.search(page)
    if not found and (commit is None or render(rows, commit[1]) != page):
        found.append(f"{PAGE}: the text or the totals do not match the rows")
    return found


def main(argv: Sequence[str] | None = None) -> int:
    """Write or check the page; return 1 when something needs a person."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=HERE.parents[2])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    page = args.repo_root / PAGE
    try:
        rows, commit = measure(args.repo_root)
        glue = glue_reasons(args.repo_root)
        if args.write:
            old = parse(read(page, "page")) if page.exists() else []
            text = render(decide(rows=rows, old=old, glue=glue), commit)
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(text, encoding="utf-8")
        found = problems(page=read(page, "page"), scripts=set(rows), glue=glue)
    except (KeyError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    if found:
        print("\n".join(found))
        print(f"Decide in {PAGE}, then run: {COMMAND}")
        return 1
    print(f"OK: {len(rows)} shell scripts have a decision")
    return 0


if __name__ == "__main__":
    sys.exit(main())
