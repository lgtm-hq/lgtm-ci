#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Look up many pinned actions with few requests (#2231).

Usage: python3 -I action_lookup.py FOLDER < QUEUE

``validate-action-pinning.sh`` hands over its two queues: ``FILE|LINE|ACTION|SHA|TAG``
for a version comment, ``ACTION|SHA`` for the manifest of an action. It gets one line
for each answer, with a tab between the two parts:

    OWNER/REPO@TAG             the commit of the tag, as the API would name it
    OWNER/REPO@SHA:SUBFOLDER   a file in FOLDER with the manifest at that commit
    limited                    GitHub has refused a query, its hourly limit is used up

What has no line is not answered, and the script asks the API for it alone. So nothing
is judged by this lookup that the API would not say as well.

A tag is read with ``git ls-remote``, which is no request to the API: live, so a tag
that has moved shows its new commit, and an annotated tag counts as the commit it names.
The manifests come in combined queries. Only the run's server is asked here, with its
token, and git knows nothing but that (``closed_git.py``). Standard library only.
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
gh_launcher: Any = import_module("gh_launcher")

REPOSITORY = re.compile(r"(?!\.)[\w.-]+/(?!\.\.?$)[\w.-]+", re.ASCII)
TAG = re.compile(r"v[\w.-]+", re.ASCII)
SHA = re.compile(r"[0-9a-fA-F]{40}")
PATH = re.compile(r"[\w./ -]*", re.ASCII)
#: The runner takes the first one that is there.
MANIFESTS = ("action.yml", "action.yaml")
#: What gh says when GitHub's hourly limit is used up.
REFUSED = re.compile(r"API rate limit (already )?exceeded")
#: Actions in one query, and repositories asked at the same time.
ACTIONS, AT_ONCE = 40, 8
SECONDS = 60
#: The repository, the commit and the folder of an action.
Action = tuple[str, str, str]


def queued(
    lines: Iterable[str],
) -> tuple[dict[str, set[str]], set[Action]]:
    """Return the tags of each repository, and (repository, commit, folder) of actions.

    The words come from workflow files, so anything unusual is left out.
    """
    tags: dict[str, set[str]] = {}
    actions: set[Action] = set()
    for line in lines:
        words = line.rstrip("\n").split("|")
        about = len(words) >= 5
        action, sha = words[-3:-1] if about else words[-2:]
        name, folder = "/".join(action.split("/")[:2]), "/".join(action.split("/")[2:])
        if not REPOSITORY.fullmatch(name) or not SHA.fullmatch(sha):
            continue
        if about and TAG.fullmatch(words[-1]):
            tags.setdefault(name, set()).add(words[-1])
        elif (
            not about
            and PATH.fullmatch(folder)
            and not folder.endswith((".yml", ".yaml"))
        ):
            actions.add((name, sha, folder))
    return tags, actions


def commits(server: str, name: str, tags: set[str]) -> Iterator[tuple[str, str]]:
    """Yield the commit of each tag of a repository that the run's server names.

    No answer is no proof that a tag or a repository is not there. Such a tag has no
    line, and the script asks for it alone: this server first, as a runner does.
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
            text=True,
            timeout=SECONDS,
            cwd="/",  # the repository that is checked has no say here
        )
    except (OSError, subprocess.SubprocessError):
        return
    refs = {}
    for line in done.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        refs[ref] = sha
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


class LimitedError(Exception):
    """GitHub's hourly limit is used up, so no other query is sent."""


def manifests(actions: list[Action]) -> Iterator[tuple[str, str]]:
    """Yield the manifest of each action that the server has, from one query.

    Raises:
        LimitedError: When GitHub has refused it for its hourly limit.
    """
    parts = " ".join(_question(*one) for one in enumerate(actions))
    command = [gh_launcher.launcher(), "api", "graphql", "-f", f"query={{{parts}}}"]
    # A repository that is not there makes gh fail, with the other answers printed.
    done = subprocess.run(command, check=False, capture_output=True)
    error = done.stderr.decode("utf-8", "replace")
    print(error, end="", file=sys.stderr)
    if done.returncode and REFUSED.search(error):
        raise LimitedError
    try:
        said: Any = json.loads(done.stdout)
        doubtful = _doubtful(said)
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
        first = answer["m0"] or answer.get("m1") or {}
        if first.get("text") and first.get("isTruncated") is False:
            name, sha, folder = actions[number]
            yield f"{name}@{sha}:{folder}", str(first["text"])


def _say_commits(tags: dict[str, set[str]], server: str) -> None:
    """Print the commit of every tag that was found."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        asked = pool.map(lambda one: list(commits(server, *one)), sorted(tags.items()))
        for key, sha in (found for answers in asked for found in answers):
            print(f"{key}\t{sha}")


def _say_manifests(actions: list[Action], folder: Path) -> None:
    """Write every manifest that was found into a file, and print its place."""
    for start in range(0, len(actions), ACTIONS):
        part = actions[start : start + ACTIONS]
        try:
            found = list(manifests(part))
        except LimitedError:
            print("limited\tyes")
            return
        for number, (key, text) in enumerate(found, start):
            (folder / str(number)).write_text(text, encoding="utf-8")
            print(f"{key}\t{folder / str(number)}")


def main(argv: list[str]) -> int:
    """Print what was found."""
    tags, actions = queued(sys.stdin)
    try:
        server = github_host.url()
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    _say_commits(tags, server)
    _say_manifests(sorted(actions), Path(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
