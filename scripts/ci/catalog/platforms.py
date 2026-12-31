# SPDX-License-Identifier: MIT
"""Where each catalog entry runs: github.com, Enterprise Cloud, Enterprise Server.

Every entry of ``catalog/catalog.yml`` has a ``platforms`` line with ``yes``,
``untested`` or ``no`` per platform (#2102). People state the values. For
GitHub Enterprise Server this module holds them to the entry's own file and to
``catalog/enterprise-server-gaps.yml``, the dated list of what a server lacks:

- an entry that uses a gap, or calls an entry that is not ``yes``, cannot say
  ``yes``;
- ``no`` needs a gap marked ``fails`` or a called entry marked ``no``, so its
  reason and source always come from the list;
- an entry whose every run reaches one of those must say ``no``.

``ACTIONS`` and ``KEYS`` say how each gap of the list shows in a file.
``validate.py`` runs ``check_platforms``; ``render.py`` prints ``page_parts``.
"""

from __future__ import annotations

import functools
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# catalog_lib lives next to this module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_lib  # noqa: E402  # pylint: disable=wrong-import-position
from catalog_lib import (  # noqa: E402  # pylint: disable=wrong-import-position
    FULL_SHA,
    Kind,
    Report,
)

Entry = dict[str, Any]
Facts = tuple[dict[str, bool], dict[str, bool]]
Parts = tuple[dict[str, list[str]], list[str]]
GAPS = "catalog/enterprise-server-gaps.yml"
SERVER = "enterprise-server"
PLATFORMS = {
    "github.com": "github.com",
    "enterprise-cloud": "Enterprise Cloud",
    SERVER: "Enterprise Server",
}
YES, UNTESTED, NO = "yes", "untested", "no"
VALUES = (YES, UNTESTED, NO)
SHAPE = "platforms: {" + ", ".join(f'{key}: "untested"' for key in PLATFORMS) + "}"
# `uses:` target in lower case (`$` for `$/...`) -> (gap id, first major that counts).
ACTIONS = {
    "actions/upload-artifact": ("artifact-v4", 4),
    "actions/download-artifact": ("artifact-v4", 4),
    "actions/upload-pages-artifact": ("pages-upload", 3),
    "actions/deploy-pages": ("pages-deploy", 4),
    "actions/attest": ("attestations", 0),
    "actions/attest-build-provenance": ("attestations", 0),
    "actions/attest-sbom": ("attestations", 0),
    "$": ("self-reference", 0),
}
# Workflow key, `*` for any job id -> gap id.
KEYS = {
    "concurrency.queue": "concurrency-queue",
    "jobs.*.concurrency.queue": "concurrency-queue",
    "cache-mode": "cache-mode",
    "jobs.*.cache-mode": "cache-mode",
    "permissions.attestations": "attestations-permission",
    "jobs.*.permissions.attestations": "attestations-permission",
}
JOB_CONTEXT = "job-workflow-context"  # `job.workflow_*` in an expression
GAP_IDS = {gap for gap, _ in ACTIONS.values()} | set(KEYS.values()) | {JOB_CONTEXT}
GAP_TEXTS = ("id", "name", "effect", "since", "source")
NAMED = ("entries", "some-runs")  # entries whose scripts use the gap: always, sometimes
GAP_RULE = (
    "needs the strings id, name, effect (fails or unproven), since (none or a quoted "
    'version such as "3.24"), source (an https link); optional lists entries, some-runs'
)
HEADER = {"checked": r"\d{4}-\d{2}-\d{2}", "server-version": r"\d+\.\d+"}
SINCE = re.compile(r"none|\d+\.\d+")
ALWAYS = ("always()", "!cancelled()")
# On an always() step: be silent after the stop of server_stop.py. Not a condition.
STOP_GUARD = " && steps.server-stop.outcome != 'failure'"
# A real `uses:` line whose comment is nothing but a version: v7, v7.0.2 or 7.0.2.
PIN = re.compile(
    r"(?m)^[ \t-]*uses:\s*['\"]?(?P<uses>[^\s'\"#]+)['\"]?\s+"
    r"#\s*(?=v|\d+\.)v?(?P<major>\d+)(?:\.\d+)*\s*$",
)
TAG_MAJOR = re.compile(r"v?(?P<major>\d+)(?:\.|$)")
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
JOB_WORKFLOW = re.compile(
    r"\bjob\s*(?:\.\s*workflow_\w+|\[\s*'workflow_\w+'\s*\])",
    re.IGNORECASE,
)
LOCAL_CALL = re.compile(
    r"(?:\./(?:\.lgtm-ci-tooling/)?|\$/)\.github/"
    r"(?:workflows/(?P<workflow>[\w.-]+)\.yml|actions/(?P<action>[\w.-]+)/?)",
)
LEGEND = """\
## Platforms

Each entry says on which GitHub setups it runs. Enterprise Cloud means an
Enterprise Cloud account on github.com or a tenant with data residency
(`*.ghe.com`). `yes`: built for the setup and uses nothing it lacks; the tier
says how well it is proven. `untested`: no run there is recorded; an entry
also stays here when it uses something Enterprise Server lacks only in some
runs, or when the effect on a server is not proven. `no`: it cannot do its
work there. On Enterprise Server it stops in its first step and says what is
missing ([what happens on a server](governance.md#platforms)). The **On
Enterprise Server** line of an entry names what it needs, with the source.
"""
GAPS_INTRO = f"""\
### What GitHub Enterprise Server lacks

Read on {{checked}} from the linked sources, when GitHub Enterprise Server
{{server-version}} was the newest version. Nothing here was tried on a server. The
list is [`{GAPS}`](../{GAPS}); the catalog validator holds every entry's
Enterprise Server value to it.

| A server lacks | A run that reaches it | First server version | Source |
| -------------- | --------------------- | -------------------- | ------ |"""


def load_gaps(repo_root: Path) -> Entry:
    """Read ``catalog/enterprise-server-gaps.yml``; ValueError when it is malformed."""
    data = catalog_lib.yaml.safe_load((repo_root / GAPS).read_text(encoding="utf-8"))
    rows = data.get("gaps") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("needs a `gaps` list of mappings")
    for key, pattern in HEADER.items():
        if not isinstance(data.get(key), str) or not re.fullmatch(pattern, data[key]):
            raise ValueError(f"`{key}` must be a quoted string matching {pattern}")
    for row in rows:
        lists = [row.setdefault(key, []) for key in NAMED]
        good = set(row) == {*GAP_TEXTS, *NAMED} and all(
            isinstance(names, list) and all(map(catalog_lib.is_one_line, names))
            for names in lists
        )
        good = good and all(catalog_lib.is_one_line(row[key]) for key in GAP_TEXTS)
        good = good and row["effect"] in ("fails", "unproven")
        good = good and SINCE.fullmatch(row["since"]) is not None
        if not good or not row["source"].startswith("https://"):
            raise ValueError(f"gap `{row.get('id')}` {GAP_RULE}")
    if sorted(row["id"] for row in rows) != sorted(GAP_IDS):
        known = ", ".join(sorted(GAP_IDS))
        raise ValueError(f"gap ids must be exactly those platforms.py finds: {known}")
    return dict(data)


def expressions(node: Any, key: str = "") -> Iterator[str]:
    """Yield each ``${{ }}`` body and ``if:`` value of a YAML tree, bar descriptions."""
    if isinstance(node, dict):
        for name, child in node.items():
            yield from expressions(node=child, key=str(name))
    elif isinstance(node, list):
        for child in node:
            yield from expressions(node=child, key=key)
    elif isinstance(node, str) and key != "description":
        yield from [node] if key == "if" else EXPRESSION.findall(node)


def has_key(node: Any, path: list[str]) -> bool:
    """Return whether a key path (``*`` for any key) exists in a YAML tree."""
    if not path:
        return True
    if not isinstance(node, dict):
        return False
    keys = list(node) if path[0] == "*" else [key for key in path[:1] if key in node]
    return any(has_key(node=node[key], path=path[1:]) for key in keys)


def note_use(uses: str, sure: bool, pins: dict[str, int], facts: Facts) -> None:
    """Record what one ``uses:`` value means: a call, a gap, both or neither."""
    gaps, calls = facts
    call = LOCAL_CALL.fullmatch(uses)
    if call:
        callee = call["workflow"] or call["action"]
        calls[callee] = calls.get(callee, False) or sure
    target, ref = uses.lower().partition("@")[::2]
    name = "$" if target.startswith("$/") else "/".join(target.split("/")[:2])
    gap, first = ACTIONS.get(name, ("", 0))
    tag = None if FULL_SHA.fullmatch(ref) else TAG_MAJOR.match(ref)
    major = int(tag["major"]) if tag else pins.get(uses.lower())
    # A version that cannot be read keeps `yes` away without proving `no`.
    if gap and (not first or major is None or major >= first):
        gaps[gap] = gaps.get(gap, False) or (sure and (not first or major is not None))


@functools.cache
def scan(is_action: bool, text: str) -> Facts:
    """Find the gaps a workflow or action file uses and the local files it calls.

    Returns ``(gaps, calls)``: gap ids, and called workflow stems or action
    names, each mapped to True when every run reaches it. A step counts when
    neither it nor its job has ``continue-on-error`` or an ``if:`` other than
    ``always()`` or ``!cancelled()``. The result is cached: do not change it.
    """
    document = catalog_lib.yaml.safe_load(text)
    if not isinstance(document, dict):
        raise ValueError("top level must be a mapping")
    # Two versions for one pin (a `uses:` line in a script, say) make it unreadable.
    seen = {(m["uses"].lower(), int(m["major"])) for m in PIN.finditer(text)}
    pins = dict(pin for pin in seen if sum(pin[0] == other for other, _ in seen) == 1)
    gaps = {gap: True for key, gap in KEYS.items() if has_key(document, key.split("."))}
    calls: dict[str, bool] = {}
    jobs = [document.get("runs")] if is_action else document.get("jobs")
    jobs = list(jobs.values()) if isinstance(jobs, dict) else jobs or []
    if any(map(JOB_WORKFLOW.search, expressions(node=document))):
        gaps[JOB_CONTEXT] = True
    for job in (job for job in jobs if isinstance(job, dict)):
        steps = job["steps"] if isinstance(job.get("steps"), list) else []
        for unit in (unit for unit in (job, *steps) if isinstance(unit, dict)):
            uses = unit.get("uses")
            if not isinstance(uses, str):
                continue
            sure = all(
                EXPRESSION.sub(r"\1", str(part.get("if", ALWAYS[0])))
                .replace(STOP_GUARD, "")
                .strip()
                in ALWAYS
                and not part.get("continue-on-error")
                for part in (job, unit)
            )
            note_use(uses, sure, pins, (gaps, calls))
    return gaps, calls


def entry_facts(repo_root: Path, entry: Entry, gap_list: Entry) -> Facts:
    """Scan an entry's file and add the gaps the list names the entry for."""
    kind = Kind(entry["kind"])
    path = repo_root / catalog_lib.entry_path(kind=kind, entry_id=entry["id"])
    gaps, calls = scan(kind is Kind.COMPOSITE_ACTION, path.read_text(encoding="utf-8"))
    name, rows = entry["id"], gap_list["gaps"]
    some = dict.fromkeys((row["id"] for row in rows if name in row["some-runs"]), False)
    sure = dict.fromkeys((row["id"] for row in rows if name in row["entries"]), True)
    return some | gaps | sure, calls


def stated(entry: Entry) -> dict[str, str]:
    """Return an entry's ``platforms`` line; ValueError names the expected shape."""
    line: Any = entry.get("platforms")
    good = isinstance(line, dict) and set(line) == set(PLATFORMS)
    if not good or any(value not in VALUES for value in line.values()):
        raise ValueError(
            f"{entry.get('id')}: `platforms` is missing or malformed in "
            f'{catalog_lib.CATALOG}; add `{SHAPE}`, each value "yes", "untested" '
            'or "no" in quotes (docs/governance.md#platforms)',
        )
    return dict(line)


def check_platforms(report: Report, entries: list[Entry], repo_root: Path) -> None:
    """Check every entry's ``platforms`` line and its Enterprise Server value."""
    try:
        gap_list = load_gaps(repo_root=repo_root)
    except (OSError, ValueError, catalog_lib.yaml.YAMLError) as exc:
        report.error(GAPS, f"unusable ({exc})")
        return
    server: dict[str, str] = {}
    for entry in entries:
        try:
            server[str(entry.get("id"))] = stated(entry=entry)[SERVER]
        except ValueError as exc:
            report.errors.append(str(exc))
    fails = {row["id"] for row in gap_list["gaps"] if row["effect"] == "fails"}
    for entry in entries:
        value = server.get(str(entry.get("id")))
        try:
            gaps, calls = entry_facts(repo_root, entry, gap_list)
        except (OSError, ValueError, KeyError, catalog_lib.yaml.YAMLError):
            continue  # No readable file: the coverage and schema checks report it.
        stops = {gap: sure for gap, sure in gaps.items() if gap in fails}
        stops |= {f"`{c}`": sure for c, sure in calls.items() if server.get(c) == NO}
        always = ", ".join(sorted(name for name, sure in stops.items() if sure))
        # A call to something outside the catalog says nothing about a server.
        used = [*sorted(gaps), *(f"`{c}`" for c in calls if server.get(c, YES) != YES)]
        if always and value in (YES, UNTESTED):
            message = f'must be "no": every run reaches {always}, which a server lacks'
        elif value == NO and not stops:
            message = '"no" needs a gap marked fails or a called entry marked "no"'
        elif value == YES and used:
            message = f"cannot be \"yes\": it uses {', '.join(used)}"
        else:
            continue
        report.error(str(entry["id"]), f"`platforms.{SERVER}` {message} ({GAPS})")


def entry_notes(facts: Facts, gap_list: Entry, server: dict[str, str]) -> list[str]:
    """Say, in Markdown, what stands between one entry and a server."""
    notes = []
    for row in gap_list["gaps"]:
        if row["id"] in facts[0]:
            verb = "needs" if row["effect"] == "fails" else "uses"
            some = (
                ""
                if facts[0][row["id"]]
                else " in steps that a run can skip or that may fail"
            )
            notes.append(f"{verb} {row['name']}{some} ([source]({row['source']}))")
    for callee, sure in sorted(facts[1].items()):
        if server.get(callee) == NO:
            how = "calls" if sure else "may call"
            notes.append(f"{how} [`{callee}`](#{callee}), which is `no` there")
    return notes


def page_parts(repo_root: Path, entries: list[Entry]) -> Parts:
    """Render each entry's bullets (by id) and the ``## Platforms`` section.

    A malformed gap list or ``platforms`` line raises ValueError; the message
    names the entry and the expected shape.
    """
    gap_list = load_gaps(repo_root=repo_root)
    lines = {entry["id"]: stated(entry=entry) for entry in entries}
    server = {name: line[SERVER] for name, line in lines.items()}
    bullets = {}
    for entry in entries:
        line = lines[entry["id"]]
        values = ", ".join(f"{title} `{line[key]}`" for key, title in PLATFORMS.items())
        bullets[entry["id"]] = [f"- **Platforms:** {values}"]
        facts = entry_facts(repo_root, entry, gap_list)
        notes = "; ".join(entry_notes(facts=facts, gap_list=gap_list, server=server))
        if notes:
            bullets[entry["id"]].append(f"- **On Enterprise Server:** {notes}")
    return bullets, section(lines=list(lines.values()), gap_list=gap_list)


def section(lines: list[dict[str, str]], gap_list: Entry) -> list[str]:
    """Render the ``## Platforms`` section: legend, counts and the gap list."""
    rows = [*LEGEND.split("\n"), "| Platform | `yes` | `untested` | `no` |"]
    rows.append("| -------- | ----- | ---------- | ---- |")
    for key, title in PLATFORMS.items():
        cells = [sum(line[key] == value for line in lines) for value in VALUES]
        rows.append(f"| {title} | " + " | ".join(map(str, cells)) + " |")
    rows += ["", *GAPS_INTRO.format_map(gap_list).split("\n")]
    for row in gap_list["gaps"]:
        effect = "stops" if row["effect"] == "fails" else "is not proven to work"
        since = "none yet" if row["since"] == "none" else row["since"]
        columns = (row["name"], effect, since, f"[source]({row['source']})")
        rows.append("| " + " | ".join(columns) + " |")
    return rows + [""]
