# SPDX-License-Identifier: MIT
"""What a site holds, and what the answer of the Pages API says (#2203).

The site on a pull request is built by somebody's change. Its files are counted and
never opened, and a package is read without unpacking it.

``packed`` and ``unpacked`` carry the facts to the job that comments. It takes values
of known kinds and no text of a message, so nobody else can put words into it.
"""

from __future__ import annotations

import json
import re
import tarfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from .site import MOST_FOLDERS, Answer, Build, Content, Facts, Pages, Stage

PACKAGE = "artifact.tar"  # what actions/upload-pages-artifact puts into its ZIP
ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/-]*)?")
COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
VISIBILITIES = ("public", "private", "internal", "unknown")


def content(folder: Path) -> Content | None:
    """Return what is on the site in a folder, or None when there is none.

    Raises:
        OSError: When a file cannot be read.
        tarfile.TarError: When a package is damaged.
    """
    package = folder / PACKAGE
    alone = package.is_file() and len(list(folder.iterdir())) == 1
    sizes = list(_packed(package) if alone else _laid(folder))
    if not sizes:
        return None
    tops = Counter(path.parts[0] for path, _ in sizes if len(path.parts) > 1)
    most = sorted(tops.items(), key=lambda one: (-one[1], one[0]))
    size = sum(size for _, size in sizes)
    more = len(most[MOST_FOLDERS:])
    return Content(len(sizes), size, tuple(most[:MOST_FOLDERS]), more)


def _packed(package: Path) -> Iterator[tuple[PurePosixPath, int]]:
    """Yield the path and size of each file in a package."""
    with tarfile.open(package) as archive:
        for member in archive:
            if member.isfile():
                yield PurePosixPath(member.name.removeprefix("./")), member.size


def _laid(folder: Path) -> Iterator[tuple[PurePosixPath, int]]:
    """Yield the path and size of each file below a folder; a link is none."""
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink():
            name = PurePosixPath(path.relative_to(folder).as_posix())
            yield name, path.stat().st_size


def read(text: str | bytes) -> dict[str, Any]:
    """Return an object of JSON, or an empty one when it is not clear.

    A name that is there twice has two answers, which is none.
    """

    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        """Refuse a second value."""
        found = dict(pairs)
        if len(found) < len(pairs):
            raise ValueError("a name is there twice")
        return found

    try:
        said = json.loads(text, object_pairs_hook=once)
    except (ValueError, RecursionError):
        return {}
    return said if isinstance(said, dict) else {}


def link(address: object) -> str:
    """Return the address of a site, or nothing when it is no plain one."""
    plain = isinstance(address, str) and ADDRESS.fullmatch(address)
    return str(address) if plain else ""


def answer(status: int, body: bytes) -> Answer:
    """Return what the Pages API says; only a clear ``"public": false`` limits a site.

    Args:
        status: The status of the answer, or 0 when there was none.
        body: The answer of ``GET /repos/{owner}/{repo}/pages``.
    """
    if status == 404:
        return Answer(Pages.MISSING)
    if status != 200:
        return Answer(Pages.SILENT)
    site = read(body)
    public = site.get("public")
    who = Pages.UNCLEAR
    if isinstance(public, bool):
        who = Pages.PUBLIC if public else Pages.LIMITED
    return Answer(who, link(site.get("html_url")), site.get("status") == "built")


def packed_content(found: Content | None) -> dict[str, Any] | None:
    """Return what is on a site as plain values."""
    return dict(vars(found)) if found else None


def unpacked_content(said: object) -> Content | None:
    """Return what is on a site from plain values.

    Raises:
        ValueError: When it is something else.
    """
    if said is None:
        return None
    given = said if isinstance(said, dict) else {}
    folders = given.get("folders")
    if not isinstance(folders, list):
        raise ValueError("the facts of the site are damaged: folders")
    return Content(
        _number(given, "files"),
        _number(given, "size"),
        tuple(_folder(one) for one in folders),
        _number(given, "more"),
    )


def _folder(said: object) -> tuple[str, int]:
    """Return the name of a folder and the number of its files."""
    if not isinstance(said, list) or len(said) != 2 or not isinstance(said[0], str):
        raise ValueError("the facts of the site are damaged: folders")
    return said[0], _number({"folders": said[1]}, "folders")


def packed(facts: Facts, commit: str) -> str:
    """Return the facts as one line, with the commit the site was built from.

    Args:
        facts: What is known about the site. Of the download only whether there is one.
        commit: Its full SHA; anything else is left out.
    """
    return json.dumps(
        {
            "visibility": facts.visibility,
            "pages": str(facts.answer.pages),
            "address": facts.answer.address,
            "live": facts.answer.live,
            "stage": str(facts.stage),
            "confirmed": facts.confirmed,
            "answered": facts.answered,
            "content": packed_content(facts.build.content),
            "download": bool(facts.build.download),
            "days": facts.build.days,
            "commit": commit if COMMIT.fullmatch(commit) else "",
        }
    )


def unpacked(text: str, download: str) -> tuple[Facts, str]:
    """Return the facts and the commit from what ``packed`` made.

    Args:
        text: The line of the other job.
        download: The address of this run, for a site that can be downloaded.

    Raises:
        ValueError: When a value is missing or of another kind.
    """
    given = read(text)
    visibility, commit = given.get("visibility"), given.get("commit")
    if visibility not in VISIBILITIES or not isinstance(commit, str):
        raise ValueError("the facts of the site are damaged")
    build = Build(
        unpacked_content(given.get("content")),
        download if _flag(given, "download") else "",
        _number(given, "days"),
    )
    pages, stage = Pages(given.get("pages")), Stage(given.get("stage"))
    answer_ = Answer(pages, link(given.get("address")), _flag(given, "live"))
    confirmed, answered = _flag(given, "confirmed"), _flag(given, "answered")
    facts = Facts(str(visibility), answer_, stage, confirmed, build, answered)
    return facts, commit if COMMIT.fullmatch(commit) else ""


def _number(given: dict[str, Any], name: str) -> int:
    """Return a whole number that is not negative."""
    value = given.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"the facts of the site are damaged: {name}")
    return value


def _flag(given: dict[str, Any], name: str) -> bool:
    """Return a yes or a no."""
    value = given.get(name)
    if not isinstance(value, bool):
        raise ValueError(f"the facts of the site are damaged: {name}")
    return value
