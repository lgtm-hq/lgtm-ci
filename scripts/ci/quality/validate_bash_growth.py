#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fail on a pull request that adds net Bash under ``scripts/`` (#1424).

Usage: validate_bash_growth.py [--repo-root DIR] [--base-ref REV]

Counts the lines of Bash code in the commit under test and in the commit it is
built on. More than before fails, unless the pull request has the label
``bash-growth-approved`` now. The rule is in ``docs/source-standard.md``.

A file is Bash by its name or its first lines (``bash_files.py``). Comments and
blank lines do not count. Of a template ``x.sh.in`` and the ``x.sh`` beside it
the longer one counts. A moved file changes no total.

In a ``pull_request`` run the base is ``HEAD^1``, which needs a checkout of the
merge commit with ``fetch-depth: 2``. Every other event shows the total and
judges nothing. Locally, ``--base-ref origin/main`` compares the last commit
with the merge base; uncommitted changes are not seen.

Environment variables (in a ``pull_request`` run with growth):
    GH_TOKEN             token with contents: read, to read the labels
    GITHUB_REPOSITORY    owner/name
    PR_NUMBER            pull request number

``GITHUB_SERVER_URL`` and ``GITHUB_REPOSITORY`` make the link to the rule.

Standard library only.
"""

from __future__ import annotations

import argparse
import codecs
import importlib
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "release"), str(HERE.parent / "lib")]

# pylint: disable=wrong-import-position
from bash_files import is_bash  # noqa: E402
from standard_ratchet import git, has_commit  # noqa: E402

gh_api = importlib.import_module("tool_pin_api").gh_api
escape_command_data = importlib.import_module("workflow_command").escape_command_data

SOURCE = "scripts"
LABEL = "bash-growth-approved"
RULE = "docs/source-standard.md#the-amount-of-bash-does-not-grow"
SHOWN = 10

_UNSAFE = re.compile(r"[^\w ./+@-]")

Api = Callable[[str], Any]
Lines = dict[str, int]


def checked_git(repo: Path, *args: str) -> str:
    """Return what a git command prints; raise ``ValueError`` when it fails."""
    done = git(repo, *args)
    if done.returncode:
        raise ValueError(f"git {args[0]} failed: {done.stderr.strip()}")
    return str(done.stdout)


def read_blobs(repo: Path, names: Sequence[str]) -> dict[str, bytes]:
    """Return the content of git objects, read in one process."""
    done = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(repo), "cat-file", "--batch"],  # noqa: S607 - as in CI
        input="".join(f"{name}\n" for name in names).encode(),
        capture_output=True,
        check=False,
    )
    blobs, rest = {}, done.stdout
    for name in names:
        header, _, rest = rest.partition(b"\n")
        fields = header.split()
        if done.returncode or len(fields) != 3:
            raise ValueError(f"git cannot read object {name}")
        size = int(fields[2])
        blobs[name], rest = rest[:size], rest[size + 1 :]
    return blobs


def code_lines(text: bytes) -> int:
    """Return the number of lines that are neither blank nor a comment."""
    text = text.removeprefix(codecs.BOM_UTF8)
    lines = (line.strip() for line in text.splitlines())
    return sum(1 for line in lines if line and not line.startswith(b"#"))


def bash_lines(repo: Path, commit: str) -> Lines:
    """Return the lines of code per Bash file under ``scripts/`` in a commit."""
    listing = checked_git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, SOURCE)
    files = {}
    for entry in filter(None, listing.split("\0")):
        details, _, path = entry.partition("\t")
        mode, _, name = details.split()
        if mode.startswith("100"):  # Neither a symbolic link nor a submodule.
            files[path] = name
    blobs = read_blobs(repo, sorted(set(files.values())))
    lines = {
        path: code_lines(blobs[name])
        for path, name in files.items()
        if is_bash(path, blobs[name])
    }
    for template in [path for path in lines if path.endswith(".in")]:
        output = template.removesuffix(".in")
        if output in lines:  # Nothing proves which is generated: count the longer.
            lines[output] = max(lines[output], lines.pop(template))
    return lines


def growth_per_file(
    repo: Path, commits: tuple[str, str], before: Lines, after: Lines
) -> list[tuple[str, int]]:
    """Return the files that grew, largest first; a moved one from its old length."""
    renames = ("diff", "--find-renames", "--diff-filter=R", "--name-status", "-z")
    fields = checked_git(repo, *renames, *commits).split("\0")
    moved = dict(zip(fields[2::3], fields[1::3], strict=False))
    grown = [
        (path, lines - before.get(moved.get(path, path), 0))
        for path, lines in after.items()
    ]
    return sorted(
        (item for item in grown if item[1] > 0), key=lambda item: (-item[1], item[0])
    )


def pull_request_base(repo: Path) -> str:
    """Return the commit a pull request's merge commit was built on.

    Only the first parent of the merge commit is the whole base: on any other
    checkout ``HEAD^1`` would hide all but the last commit.
    """
    if not has_commit(repo, "HEAD^1"):
        raise ValueError(
            "the base commit is not in the checkout; check out with fetch-depth: 2"
        )
    if not has_commit(repo, "HEAD^2"):
        raise ValueError(
            "the checkout is not the merge commit of the pull request; check out "
            "the default ref of the pull_request event with fetch-depth: 2"
        )
    return "HEAD^1"


def has_label(api: Api) -> bool:
    """Return whether the pull request has the label now.

    A re-run gets the event of the first run, with the labels of that time, so
    they are read from GitHub. ``contents: read`` is enough for that.
    """
    try:
        path = f"repos/{os.environ['GITHUB_REPOSITORY']}/pulls"
        found = api(f"{path}/{int(os.environ['PR_NUMBER'])}")
        return LABEL in [label["name"] for label in found["labels"]]
    except (
        KeyError,
        OSError,
        TypeError,
        ValueError,
        subprocess.SubprocessError,
    ) as error:
        detail = repr(getattr(error, "stderr", None) or error)
        what = "re-run this job"
        # GitHub answers 403 to a rate limit too.
        if re.search(r"HTTP 40[34]", detail) and "rate limit" not in detail:
            what = (
                "a permission is missing, the job's token needs contents: read or "
                "pull-requests: read"
            )
        raise ValueError(f"could not read the labels, {what}: {detail}") from error


def report(text: str) -> None:
    """Print a text and add it to the job summary, when there is one."""
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            print(f"## Bash under {SOURCE}/\n\n{text}\n", file=handle)


def rule_link() -> str:
    """Return the address of the rule in the repository the job runs in."""
    server, repo = map(os.environ.get, ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY"))
    return f"{server}/{repo}/blob/HEAD/{RULE}" if server and repo else RULE


def advice(grown: list[tuple[str, int]]) -> str:
    """Return the files that grew most, the rule and what to do."""
    files = [f"- `{_UNSAFE.sub('?', path)}`: +{lines}" for path, lines in grown[:SHOWN]]
    return "\n".join(
        [
            "Files that grew most:",
            "",
            *files,
            "",
            "New logic is Python and Bash is only glue, so Bash does not grow.",
            f"The rule: {rule_link()}",
            "",
            "Two ways out:",
            "",
            "1. Move the logic to Python, or remove as much Bash elsewhere.",
            f"2. Ask a maintainer for the label `{LABEL}`, then re-run this job. This "
            "is also the way for a pull request that brings in an upstream version.",
        ]
    )


def judge(repo: Path, base: str, api: Api | None) -> int:
    """Report the last commit against a base; return 1 on growth without the label."""
    before, after = bash_lines(repo, base), bash_lines(repo, "HEAD")
    old, new = sum(before.values()), sum(after.values())
    numbers = f"{old:,} before, {new:,} after ({new - old:+,})"
    if new <= old:
        report(f"OK: Bash code did not grow: {numbers}.")
        return 0
    grown = growth_per_file(repo, (base, "HEAD"), before, after)
    text = f"Lines of Bash code: {numbers}.\n\n{advice(grown)}"
    if api is not None and has_label(api):
        report(f"Passed: approved with the label `{LABEL}`.\n\n{text}")
        return 0
    report(text)
    error = f"Bash under {SOURCE}/ grew: {numbers}. The job summary says what to do."
    print(f"::error title=Bash growth::{escape_command_data(error)}")
    return 1


def show_total(repo: Path, why: str) -> None:
    """Report the total, and why it is not judged."""
    now = bash_lines(repo, "HEAD")
    total = sum(now.values())
    change = "no earlier commit in the checkout"
    if has_commit(repo, "HEAD^1"):
        earlier = sum(bash_lines(repo, "HEAD^1").values())
        change = f"{total - earlier:+,} with the last commit"
    report(f"{total:,} lines of Bash code in {len(now)} files ({change}).\n\n{why}")


def main(argv: Sequence[str] | None = None, api: Api = gh_api) -> int:
    """Return 0 when Bash did not grow, was approved or is not judged, else 1."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo-root", type=Path, default=HERE.parents[2])
    parser.add_argument("--base-ref", help="compare with the merge base with this")
    args = parser.parse_args(argv)
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    event = os.environ.get("GITHUB_EVENT_NAME", "") if in_actions else ""
    try:
        if args.base_ref:
            base = checked_git(args.repo_root, "merge-base", args.base_ref, "HEAD")
            return judge(repo=args.repo_root, base=base.strip(), api=None)
        if event == "pull_request":
            base = pull_request_base(args.repo_root)
            return judge(repo=args.repo_root, base=base, api=api)
        why = "Not judged: no --base-ref given."
        if event:
            why = f"Not judged on {event}: the pull request already was."
        show_total(repo=args.repo_root, why=why)
    except ValueError as error:
        message = escape_command_data(f"Cannot compare the Bash code: {error}")
        print(f"::error title=Bash growth::{message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
