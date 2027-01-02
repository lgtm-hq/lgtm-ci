#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that every lgtm-ci reference in examples/*.yml resolves at its pin.

Usage: validate_example_pins.py [--repo-root DIR]

``validate-doc-pins.py`` only checks the form of a ref. This check reads, with
``git cat-file`` and without the network, what each job-level
``lgtm-hq/lgtm-ci/.github/workflows/<file>@<ref>`` and step-level
``.../.github/actions/<name>@<ref>`` in ``examples/*.yml`` points at (#2277):

- a full SHA must be a local commit and the workflow, or the action's
  ``action.yml``, must exist at it; a ``<sha>`` placeholder is read at HEAD;
- every ``with:`` key must be an input the workflow or action declares there,
  and every ``secrets:`` key a secret the workflow declares, unless the job
  passes ``secrets: inherit``;
- a ``# vX.Y.Z`` comment must name a tag on the same commit, when the tag is in
  the checkout (CI fetches the tags; a literal ``# vX.Y.Z`` is not checked).
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts/ci/catalog"))
# pylint: disable-next=wrong-import-position,import-error
from catalog_lib import git, read_at, workflow_call_inputs, yaml  # noqa: E402

PREFIX = "lgtm-hq/lgtm-ci/"
REFERENCE = re.compile(
    r"^\s*-?\s*uses:\s*(?P<uses>lgtm-hq/lgtm-ci/\.github/"
    r"(?P<kind>workflows|actions)/(?P<path>[\w./-]+)@(?P<ref>\S+))"
    r"(?:\s+#\s*(?P<tag>\S+))?",
)
SHA = re.compile(r"^[0-9a-f]{40}$")
PLACEHOLDER = re.compile(r"^<[\w-]*sha>$")
RELEASE_TAG = re.compile(r"^v\d+\.\d+\.\d+$")


@dataclass(frozen=True)
class Reference:
    """One lgtm-ci ``uses:`` in an example, with what it passes.

    Attributes:
        where: ``examples/<file>:<line>`` for messages.
        kind: ``workflows`` or ``actions``.
        path: The workflow file name or the action directory.
        ref: The pinned ref (a SHA or a placeholder).
        tag: The version comment, or None.
        given: The ``with:`` keys.
        secrets: The ``secrets:`` keys, or None for ``inherit`` or none.
    """

    where: str
    kind: str
    path: str
    ref: str
    tag: str | None
    given: tuple[str, ...]
    secrets: tuple[str, ...] | None


def keys(value: Any) -> tuple[str, ...]:
    """Return a mapping's keys as strings, or none for anything else."""
    return tuple(str(key) for key in value) if isinstance(value, dict) else ()


def uses_blocks(document: Any) -> list[dict[str, Any]]:
    """Return every job and step mapping that has ``uses:``, in file order.

    Args:
        document: The parsed example workflow.

    Returns:
        Job-level calls and step-level action uses, in the order they appear.
    """
    blocks: list[dict[str, Any]] = []
    jobs = document.get("jobs") if isinstance(document, dict) else None
    for job in (jobs or {}).values():
        if not isinstance(job, dict):
            continue
        if isinstance(job.get("uses"), str):
            blocks.append(job)
        steps = job.get("steps") or []
        blocks += [s for s in steps if isinstance(s, dict) and "uses" in s]
    return blocks


def references(example: Path, relative: str) -> tuple[list[Reference], list[str]]:
    """Return the lgtm-ci references of one example and any unreadable ones.

    Args:
        example: The example file.
        relative: Its repository path, for messages.

    Returns:
        The references, and one message per reference the text and the
        parsed YAML do not agree on.
    """
    text = example.read_text(encoding="utf-8")
    lines: dict[str, deque[tuple[int, re.Match[str]]]] = defaultdict(deque)
    for number, line in enumerate(text.splitlines(), start=1):
        if match := REFERENCE.match(line):
            lines[match["uses"]].append((number, match))
    found: list[Reference] = []
    problems: list[str] = []
    for block in uses_blocks(yaml.safe_load(text)):
        uses = str(block["uses"]).strip()
        if not uses.startswith(PREFIX):
            continue
        if not lines[uses]:
            problems.append(f"{relative}: cannot find the line of `uses: {uses}`")
            continue
        number, match = lines[uses].popleft()
        secrets = block.get("secrets")
        found.append(
            Reference(
                where=f"{relative}:{number}",
                kind=match["kind"],
                path=match["path"],
                ref=match["ref"],
                tag=match["tag"],
                given=keys(block.get("with")),
                secrets=None if secrets == "inherit" else keys(secrets),
            ),
        )
    return found, problems


def read_target(repo: Path, ref: str, relpath: Path) -> dict[Any, Any] | str:
    """Read and parse a workflow or action file at a commit or ``HEAD``.

    Args:
        repo: The repository root.
        ref: A full commit SHA or ``HEAD``.
        relpath: The repository-relative file path.

    Returns:
        The parsed YAML mapping, or an error message.
    """
    short = ref if ref == "HEAD" else ref[:12]
    if ref != "HEAD":
        kind = git(repo, "cat-file", "-t", ref)
        if kind.returncode != 0 or kind.stdout.strip() != "commit":
            return f"{short} is not a local commit"
    try:
        text = read_at(repo, ref, relpath)
    except RuntimeError as error:
        return str(error)
    if text is None:
        return f"{relpath} does not exist at {short}"
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        return f"{relpath} at {short} is not a mapping"
    return document


def declared_at(
    repo: Path,
    ref: str,
    reference: Reference,
) -> tuple[set[str], set[str]] | str:
    """Return the inputs and secrets a reference's target declares at a commit.

    Args:
        repo: The repository root.
        ref: The commit to read (a SHA or ``HEAD``).
        reference: The reference.

    Returns:
        ``(inputs, secrets)``, or a message saying why the target is missing.
    """
    short = ref if ref == "HEAD" else ref[:12]
    if reference.kind == "workflows":
        relpath = Path(".github/workflows") / reference.path
    else:
        relpath = Path(".github/actions") / reference.path / "action.yml"
    document = read_target(repo, ref, relpath)
    if isinstance(document, str):
        return document
    if reference.kind == "actions":
        return set(keys(document.get("inputs"))), set()
    triggers = document.get("on", document.get(True))
    if not isinstance(triggers, dict) or "workflow_call" not in triggers:
        return f"{relpath} at {short} is not a reusable workflow"
    call = triggers["workflow_call"]
    secrets = call.get("secrets") if isinstance(call, dict) else None
    return set(workflow_call_inputs(document)), set(keys(secrets))


def tag_problem(repo: Path, reference: Reference) -> str | None:
    """Return why a version comment disagrees with the pinned SHA, if it does.

    Args:
        repo: The repository root.
        reference: A reference pinned to a full SHA.

    Returns:
        A message, or None when the comment agrees, is not a release tag, or
        names a tag that is not in the checkout.
    """
    tag = reference.tag
    if tag is None or not RELEASE_TAG.match(tag):
        return None
    shown = git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    if shown.returncode != 0:
        return None
    commit = shown.stdout.strip()
    if commit == reference.ref:
        return None
    return f"`# {tag}` is {commit[:12]}, not the pinned {reference.ref[:12]}"


def check(repo: Path, reference: Reference) -> list[str]:
    """Return what is wrong with one reference.

    Args:
        repo: The repository root.
        reference: The reference.

    Returns:
        Messages without the location prefix.
    """
    if PLACEHOLDER.match(reference.ref):
        ref = "HEAD"
    elif SHA.match(reference.ref):
        ref = reference.ref
    else:
        return [f"`@{reference.ref}` is neither a full commit SHA nor `<sha>`"]
    declared = declared_at(repo, ref, reference)
    if isinstance(declared, str):
        return [declared]
    inputs, secrets = declared
    target = f"{reference.path}@{ref if ref == 'HEAD' else ref[:12]}"
    problems = [
        f"`with: {key}` is not an input of {target}"
        for key in reference.given
        if key not in inputs
    ]
    if reference.kind == "workflows" and reference.secrets is not None:
        problems += [
            f"`secrets: {key}` is not a secret of {target}"
            for key in reference.secrets
            if key not in secrets
        ]
    if ref != "HEAD" and (problem := tag_problem(repo, reference)):
        problems.append(problem)
    return problems


def main(argv: list[str] | None = None) -> int:
    """Run the check.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        0 when every reference resolves, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    repo = parser.parse_args(argv).repo_root
    problems: list[str] = []
    count = 0
    for example in sorted((repo / "examples").glob("*.yml")):
        relative = example.relative_to(repo).as_posix()
        try:
            found, unreadable = references(example, relative)
        except (OSError, yaml.YAMLError) as error:
            problems.append(f"{relative}: cannot parse: {error}")
            continue
        problems += unreadable
        count += len(found)
        for reference in found:
            problems += [f"{reference.where}: {p}" for p in check(repo, reference)]
    for problem in problems:
        print(problem)
    if problems:
        print(f"ERROR: {len(problems)} example pin problem(s)")
        return 1
    print(f"OK: {count} lgtm-ci reference(s) in examples/*.yml resolve at their pins")
    return 0


if __name__ == "__main__":
    sys.exit(main())
