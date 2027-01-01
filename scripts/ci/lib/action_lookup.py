#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Look up many pinned actions with few requests (#2231).

Usage: python3 -I action_lookup.py FOLDER < QUEUE

``validate-action-pinning.sh`` hands over its two queues: ``SHA|TAG|ACTION`` for a
version comment, ``SHA||ACTION`` for the manifest of an action. It gets one line
for each answer, with a tab between the two parts:

    OWNER/REPO@TAG             the commit of the tag, as the API would name it
    OWNER/REPO@SHA:SUBFOLDER   a file in FOLDER with the manifest at that commit
    ... !CODE SENTENCE         in place of an answer, why there is none (#2240)
    note                       a sentence of this library for the log

The script takes them only when this has ended with 0, and does not show its errors.

A tag is read with ``git ls-remote``, which is no request to the API: live, so a tag
that has moved shows its new commit, and an annotated tag counts as the commit it names.
What git does not say is asked alone (``action_answer.py``), the versions first, because
the check needs them more. The manifests come in combined queries. git and a query ask
only the run's server, with its token; git knows nothing but that (``closed_git.py``).
Standard library only.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parent
for _path in (str(LIB / "github"), str(LIB)):
    if _path not in sys.path:  # python3 -I leaves them off
        sys.path.insert(0, _path)
closed_git: Any = import_module("closed_git")
github_host: Any = import_module("github_host")
action_answer: Any = import_module("action_answer")
Unanswered = action_answer.Unanswered
RUN_GH: str = import_module("gh_launcher").RUN_GH

REPOSITORY = re.compile(r"(?!\.)[\w.-]+/(?!\.\.?$)[\w.-]+", re.ASCII)
TAG = re.compile(r"v[\w.-]+", re.ASCII)
SHA = re.compile(r"[0-9a-fA-F]{40}")
PATH = re.compile(r"[\w./ -]*", re.ASCII)
#: The runner takes the first one that is there.
MANIFESTS = ("action.yml", "action.yaml")
#: Actions in one query, and repositories asked at the same time.
ACTIONS, AT_ONCE = 40, 8
#: The repository, the commit and the folder of an action.
Action = tuple[str, str, str]


def queued(
    lines: Iterable[str],
) -> tuple[dict[str, set[str]], set[Action]]:
    """Return the tags of each repository, and (repository, commit, folder) of actions.

    The words come from workflow files, so anything unusual is left out, and the script
    says so for it.
    """
    tags: dict[str, set[str]] = {}
    actions: set[Action] = set()
    for line in lines:
        sha, tag, action = line.rstrip("\n").split("|", 2)
        name, folder = "/".join(action.split("/")[:2]), "/".join(action.split("/")[2:])
        if not REPOSITORY.fullmatch(name) or not SHA.fullmatch(sha):
            continue
        if TAG.fullmatch(tag):
            tags.setdefault(name, set()).add(tag)
        elif (
            not tag
            and PATH.fullmatch(folder)
            and not folder.endswith((".yml", ".yaml"))
        ):
            actions.add((name, sha, folder))
    return tags, actions


def commits(
    server: str, name: str, tags: set[str], seconds: float
) -> Iterator[tuple[str, str]]:
    """Yield the commit of each tag of a repository that the run's server names.

    No answer is no proof that a tag or a repository is not there.
    """
    wanted = [
        ref
        for tag in sorted(tags)
        for ref in (f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}", f"refs/heads/{tag}")
    ]
    try:
        done = subprocess.run(
            ["git", "ls-remote", f"{server}/{name}", *wanted],
            env=closed_git.environment(server),
            check=True,
            capture_output=True,
            timeout=seconds,
            cwd="/",  # the repository that is checked has no say here
        )
    except (OSError, subprocess.SubprocessError):
        return
    refs: dict[str, str] = {}
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        sha, _, ref = line.partition("\t")
        # Two answers for one name are none.
        refs[ref] = sha if refs.get(ref, sha) == sha else ""
    for tag in sorted(tags):
        kinds = (f"refs/tags/{tag}^{{}}", f"refs/tags/{tag}", f"refs/heads/{tag}")
        found = next((refs[kind] for kind in kinds if kind in refs), "")
        if SHA.fullmatch(found):
            yield f"{name}@{tag}", found.lower()


def _question(number: int, action: Action) -> str:
    """Return the part of the query for the manifest of one action."""
    name, sha, folder = action
    owner, repository = map(json.dumps, name.split("/"))
    files = [f"{folder}/{one}".lstrip("/") for one in MANIFESTS]
    blobs = [
        f"m{place}:object(expression:{json.dumps(f'{sha}:{file}')})"
        "{... on Blob{text isTruncated}}"
        for place, file in enumerate(files)
    ]
    where = f"repository(owner:{owner},name:{repository})"
    return f"a{number}:{where}{{{' '.join(blobs)}}}"


def _doubtful(said: dict[str, Any]) -> set[str]:
    """Return the names of the answers an error is about; "" when it can be any."""
    errors = said.get("errors") or []
    paths = [one.get("path") if isinstance(one, dict) else None for one in errors]
    return {str(path[0]) if path else "" for path in paths}


def manifests(api: Any, actions: list[Action]) -> Iterator[tuple[Action, str]]:
    """Yield the manifest of each action that the server has, from one query."""
    parts = " ".join(_question(*one) for one in enumerate(actions))
    # A repository that is not there makes gh fail, with the other answers printed. That
    # counts only when the request itself went well and says which answers are missing.
    command = [RUN_GH, "api", "graphql", "-f", f"query={{{parts}}}"]
    body, why = api.ask("graphql", command)
    try:
        said: Any = json.loads(body)
        doubtful = _doubtful(said)
        if why and not (why.code == "partial" and doubtful):
            return
        answers = [said["data"].get(f"a{number}") for number in range(len(actions))]
    except (ValueError, KeyError, TypeError, AttributeError):
        return
    for number, answer in enumerate(answers):
        # The first file counts. That it is not there must have been said: an answer
        # with an error, or without the word, is no reason to take the other one.
        if doubtful & {"", f"a{number}"} or not isinstance(answer, dict):
            continue
        if "m0" not in answer:
            continue
        first = answer.get("m1") if answer["m0"] is None else answer["m0"]
        # Anything but a whole text is no answer, and the file is asked for alone.
        if not isinstance(first, dict) or first.get("isTruncated") is not False:
            continue
        if isinstance(first.get("text"), str) and first["text"]:
            yield actions[number], first["text"]


def _say_commits(api: Any, tags: dict[str, set[str]], server: str) -> None:
    """Print the commit of every tag, or why nobody says it."""

    def asked(one: tuple[str, set[str]]) -> dict[str, str]:
        """Return what git says about one repository."""
        try:
            return dict(commits(server, *one, api.left()))
        except Unanswered:
            return {}

    with ThreadPoolExecutor(AT_ONCE) as pool:
        found = list(pool.map(asked, sorted(tags.items())))
    for (name, wanted), known in zip(sorted(tags.items()), found, strict=True):
        for tag in sorted(wanted):
            key = f"{name}@{tag}"
            try:
                print(key, known.get(key) or api.commit(name, tag), sep="\t")
            except Unanswered as why:
                print(key, f"!{why.code} {why}", sep="\t")


def _say_manifests(api: Any, actions: list[Action], folder: Path) -> None:
    """Write every manifest into a file and print its place, or why there is none."""
    found: dict[Action, str] = {}
    for start in range(0, len(actions), ACTIONS):
        try:
            found |= manifests(api, actions[start : start + ACTIONS])
        except Unanswered:
            break
    # After a refused query none is asked alone: these can be many, and only warn.
    refused = api.stopped.get("graphql")
    for number, (name, sha, sub) in enumerate(actions):
        key, file = f"{name}@{sha}:{sub}", folder / str(number)
        try:
            text = found.get((name, sha, sub))
            if text is None and refused:
                raise refused
            places = [f"{sub}/{one}".lstrip("/") for one in MANIFESTS]
            text = text or api.manifest(name, sha, places)
            file.write_text(text, encoding="utf-8", errors="replace")
            print(key, file, sep="\t")
        except Unanswered as why:
            print(key, f"!{why.code} {why}", sep="\t")


def main(argv: list[str]) -> int:
    """Print what was found."""
    tags, actions = queued(sys.stdin)
    try:
        server = github_host.url()
    except ValueError as error:
        print("note", error, sep="\t")
        return 0
    api = action_answer.Api()
    _say_commits(api, tags, server)
    _say_manifests(api, sorted(actions), Path(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
