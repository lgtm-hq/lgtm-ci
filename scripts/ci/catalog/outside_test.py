# SPDX-License-Identifier: MIT
"""Which workflow of the outside test project tries each catalog entry (#2206).

Every entry of ``catalog/catalog.yml`` has an ``outside-test`` line: the workflow of
the ``fixture-repository`` that runs it, ``not-yet``, or why it is left out,
with a sentence that says what covers it instead. So a new workflow or action
cannot arrive without somebody saying whether it was ever tried on real GitHub.

``validate.py`` runs ``check_field``, which needs no network. ``against`` holds the
names to the workflows of the test project; ``scripts/ci/canary/outside_tests.py``
loads those and runs it. ``render.py`` prints ``page_parts``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

# catalog_lib and platforms live next to this module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_lib  # noqa: E402  # pylint: disable=wrong-import-position
import platforms  # noqa: E402  # pylint: disable=wrong-import-position
from catalog_lib import (  # noqa: E402  # pylint: disable=wrong-import-position
    Kind,
    Report,
    Tier,
)

Entry = dict[str, Any]
FIELD = "outside-test"
NOT_YET = "not-yet"
# Why an entry is left out of the test project.
WORDS = {
    "publishes": "it publishes to a public place",
    "public-log": "each run leaves an entry in a public log that nobody can delete",
    "pull-request-only": "it works only in a pull request",
    "changes-the-project": "it changes the project it runs in",
}
SHAPE = (
    f"add `{FIELD}: <file>.yml` (the workflow of the test project that runs it), "
    f'`{FIELD}: {NOT_YET}`, or `{FIELD}: {{<word>: "what covers it instead"}}` with '
    f"one of {', '.join(WORDS)} (docs/governance.md#outside-tests)"
)
KIND_ROWS = {
    Kind.REUSABLE_WORKFLOW: "Reusable workflows",
    Kind.COMPOSITE_ACTION: "Composite actions",
}
WORKFLOW = re.compile(r"[\w-][\w.-]*\.yml")
# In the name of a workflow that has to end red, with or without a probe.
MEANT_TO_FAIL = ("negative", "tamper")
# A call from the test project, at any pin.
CALL = re.compile(
    r"lgtm-hq/lgtm-ci/\.github/"
    r"(?:workflows/(?P<workflow>[\w.-]+)\.yml|actions/(?P<action>[\w.-]+)/?)@\S+",
)
LEGEND = """\
## Outside tests

Each entry says whether the test project outside the org runs it, and in which
workflow. The external consumer canary holds these names to the test project's
own files. `not yet`: no run there is recorded. The others are left out on
purpose, and the entry says why and what covers it instead. `gate.yml` and
`starter-python.yml` run in the pull requests and merges of the test project, so
they try the released version and not the one under test.
`release-version-pr.yml` runs only on request.
"""


def stated(entry: Entry) -> tuple[str, str]:
    """Return an entry's value and its sentence; ValueError names the shape.

    Returns:
        The workflow file, ``not-yet`` or the word, and what covers it instead
        (empty unless it is a word).
    """
    value: Any = entry.get(FIELD)
    if isinstance(value, str) and (value == NOT_YET or WORKFLOW.fullmatch(value)):
        return value, ""
    if isinstance(value, dict) and len(value) == 1:
        word, sentence = next(iter(value.items()))
        if word in WORDS and catalog_lib.is_one_line(sentence):
            return str(word), str(sentence)
    raise ValueError(
        f"{entry.get('id')}: `{FIELD}` is missing or malformed in "
        f"{catalog_lib.CATALOG}; {SHAPE}",
    )


def check_field(report: Report, entries: list[Entry]) -> None:
    """Check that every entry has the field, and a stable one a workflow."""
    for entry in entries:
        try:
            value, _ = stated(entry=entry)
        except ValueError as exc:
            report.errors.append(str(exc))
            continue
        if entry.get("tier") == Tier.STABLE and not WORKFLOW.fullmatch(value):
            report.error(
                str(entry["id"]),
                f"`{FIELD}` must name a workflow: a stable entry has run outside",
            )


def called(text: str) -> set[str]:
    """Return the entries that a workflow of the test project calls itself."""
    document = catalog_lib.yaml.safe_load(text)
    jobs = document.get("jobs") if isinstance(document, dict) else None
    found = set()
    for job in jobs.values() if isinstance(jobs, dict) else ():
        steps = job.get("steps") if isinstance(job, dict) else None
        for unit in (job, *(steps if isinstance(steps, list) else ())):
            uses = unit.get("uses") if isinstance(unit, dict) else None
            call = CALL.fullmatch(str(uses))
            if call:
                found.add(call["workflow"] or call["action"])
    return found


def fails_by_design(name: str, names: set[str]) -> bool:
    """Tell whether a workflow is meant to fail, or only watches one that is."""
    stem = name.removesuffix(".yml")
    told = any(part in stem for part in MEANT_TO_FAIL) or stem.endswith("-probe")
    return told or f"{stem}-probe.yml" in names


def against(
    report: Report,
    entries: list[Entry],
    repo_root: Path,
    workflows: dict[str, str],
) -> None:
    """Hold every named workflow to the files of the test project.

    An entry that a workflow calls itself, or through a workflow or action of the
    catalog, is used there. Whether a run reaches that call is not visible in a file:
    a step or job with an ``if:`` may be skipped in every run.

    Args:
        report: Findings sink. An entry that is used and says ``not-yet`` is a notice.
        entries: Catalog entries, checked by ``check_field``.
        repo_root: Repository root.
        workflows: The name and text of every workflow of the test project.
    """
    inside: dict[str, dict[str, bool]] = {}
    for entry in entries:
        kind = Kind(entry["kind"])
        path = repo_root / catalog_lib.entry_path(kind=kind, entry_id=entry["id"])
        text = path.read_text(encoding="utf-8")
        inside[entry["id"]] = platforms.scan(kind is Kind.COMPOSITE_ACTION, text)[1]
    direct = {name: called(text) for name, text in workflows.items()}
    for entry in entries:
        name = entry["id"]
        value, _ = stated(entry=entry)
        if WORKFLOW.fullmatch(value):
            if value not in workflows:
                report.error(name, f"`{FIELD}`: the test project has no {value}")
            elif fails_by_design(value, set(workflows)):
                report.error(name, f"`{FIELD}`: {value} is meant to fail")
            elif name not in reached(direct[value], inside):
                report.error(name, f"`{FIELD}`: {value} does not use it")
            continue
        users = [
            file
            for file, calls in sorted(direct.items())
            if name in calls and not fails_by_design(file, set(workflows))
        ]
        if users:
            report.notices.append(f"{name}: {', '.join(users)} uses it; name it")


def reached(calls: set[str], inside: dict[str, dict[str, bool]]) -> set[str]:
    """Return what these entries are and call, and what those call in turn."""
    found: set[str] = set()
    todo = list(calls)
    while todo:
        name = todo.pop()
        if name not in found:
            found.add(name)
            todo += inside.get(name, {})
    return found


def page_parts(entries: list[Entry], fixture: str) -> platforms.Parts:
    """Render each entry's bullet (by id) and the ``## Outside tests`` section."""
    bullets = {}
    for entry in entries:
        value, sentence = stated(entry=entry)
        if WORKFLOW.fullmatch(value):
            url = f"https://github.com/{fixture}/blob/main/.github/workflows/{value}"
            text = f"[`{value}`]({url})"
        elif value == NOT_YET:
            text = "not yet"
        else:
            text = f"left out, because {WORDS[value]}. {sentence}"
        bullets[entry["id"]] = [f"- **Outside test:** {text}"]
    return bullets, section(entries=entries)


def section(entries: list[Entry]) -> list[str]:
    """Render the ``## Outside tests`` section: legend, counts and what is open."""
    rows = [*LEGEND.split("\n"), "| Kind | Runs outside | Not yet | Left out |"]
    rows.append("| ---- | ------------ | ------- | -------- |")
    untried = []
    for kind, title in KIND_ROWS.items():
        found = {e["id"]: stated(entry=e)[0] for e in entries if e["kind"] == kind}
        names = [f"[`{n}`](#{n})" for n, value in found.items() if value == NOT_YET]
        never = sum(value in WORDS for value in found.values())
        ran = len(found) - len(names) - never
        rows.append(f"| {title} | {ran} | {len(names)} | {never} |")
        untried.append(f"- {title}, not yet: {', '.join(names) or 'none'}")
    return [*rows, "", *untried, ""]
