#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Say who could read the site of a repository, and stop a public one by accident.

Usage: python3 -I pages_site.py look|comment

``look`` runs at each stage of a site (#2175, #2203): on a pull request, right before
the deployment and after it. It asks GitHub who can read the repository and its site,
decides, and writes one message. It exits 1 when the site must not go out. All values
come from the environment:

    STAGE             change, deploy, published or failed
    CONFIRM_PUBLIC    "pages" when the calling workflow confirms a public site
    GH_TOKEN          reads the repository and its site
    SITE_DIR          the built site, as a folder or as the package for Pages
    EARLIER_FACTS     the file of an earlier job of this run, for what is on the site
    SITE_URL          the address after the deployment
    SITE_COMMIT       what it was built from, or nothing when that is not known
    DOWNLOAD_URL      where the built site is in this run
    FACTS_FILE        where the facts go, for an artifact

Its output ``news`` is "true" when there is something to post, and ``commit`` is the
commit when it is a full one. The facts are no output:
GitHub drops one that has a secret in it, and the name of an owner often is one.

``comment`` makes the same message from FACTS_FILE and writes it to MESSAGE_FILE. Its
output ``number`` is the pull request of the event (EVENT_PR_NUMBER), while it is open
and has this commit, or the merged one whose merge made the commit, when exactly one
fits. Else it is empty, and the page has a line about it. Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import tarfile
from importlib import import_module
from pathlib import Path
from typing import Any

CI = Path(__file__).resolve().parents[1]
for _path in (str(CI / "bootstrap"), str(CI / "lib")):
    if _path not in sys.path:  # python3 -I leaves them off
        sys.path.insert(0, _path)

github_host: Any = import_module("github_host")
messages: Any = import_module("report.message")
place: Any = import_module("report.place")
repository: Any = import_module("repository_visibility")
site: Any = import_module("report.site")
site_facts: Any = import_module("report.site_facts")
COMMENT = "reusable-publish-site-comment"
#: How long the action deploy-pages keeps the ZIP of a pull request.
ZIP_DAYS = 7
UNPOSTED = (
    f"This is not in the pull request, because no job of this workflow calls {COMMENT}."
)


def _env(name: str) -> str:
    """Return a variable without outer blanks, or nothing."""
    return os.environ.get(name, "").strip()


def _ask(endpoint: str, accept: str = "json") -> tuple[int, bytes]:
    """Ask the own server about this repository."""
    where = f"repos/{_env('GITHUB_REPOSITORY')}{endpoint}"
    found: tuple[int, bytes] = github_host.own(where, _env("GH_TOKEN"), accept)
    return found


def _visibility() -> tuple[str, bool]:
    """Return the visibility of the repository, and whether GitHub said it just now.

    The event of the run is not asked: it can be older than a change of the settings,
    also in a first attempt that has waited.
    """
    status, body = _ask("")
    now = site_facts.read(body) if status == 200 else {}
    said, private = now.get("visibility"), now.get("private")
    if not isinstance(said, str) or not isinstance(private, bool):
        return repository.UNKNOWN, False
    known = {"visibility": said, "private": str(private).lower()}
    if repository.known_visibility(**known) == repository.UNKNOWN:
        return repository.UNKNOWN, False  # the two contradict each other
    server = github_host.url()
    if said == "public" and not repository.is_public(**known, server_url=server):
        said = repository.UNKNOWN  # public to the users of that server alone
    return said, True


def _content() -> Any:
    """Return what is on the built site, when this job or an earlier one saw it."""
    earlier = Path(_env("EARLIER_FACTS") or "no such file")
    if earlier.is_file():
        facts, _ = site_facts.unpacked(earlier.read_text("utf-8"), "")
        return facts.build.content
    folder = Path(_env("SITE_DIR") or "no such folder")
    try:
        return site_facts.content(folder) if folder.is_dir() else None
    except (OSError, tarfile.TarError) as error:
        print(f"The built site could not be read: {type(error).__name__}")
        return None


def _facts() -> Any:
    """Return everything that is known about the site."""
    visibility, answered = _visibility()
    answer = site.Answer(site.Pages.SILENT)
    if visibility != "public":
        answer = site_facts.answer(*_ask("/pages"))
    if address := _env("SITE_URL"):
        answer = site.Answer(answer.pages, address, True)
    package = Path(_env("SITE_DIR")) / site_facts.PACKAGE
    days = 0 if package.is_file() else ZIP_DAYS
    build = site.Build(_content(), _env("DOWNLOAD_URL"), days)
    return site.Facts(
        visibility,
        answer,
        site.Stage(_env("STAGE")),
        site.confirmed(_env("CONFIRM_PUBLIC")),
        build,
        answered,
    )


def _output(**values: str) -> None:
    """Set outputs of the step."""
    if target := _env("GITHUB_OUTPUT"):
        with Path(target).open("a", encoding="utf-8") as file:
            file.writelines(f"{name}={value}\n" for name, value in values.items())


def _comments() -> bool:
    """Tell whether the calling workflow posts this message.

    Its file is read from GitHub; without an answer nobody is told to add a job.
    """
    path = _env("GITHUB_WORKFLOW_REF").partition("@")[0]
    path = path.removeprefix(f"{_env('GITHUB_REPOSITORY')}/")
    commit = _env("GITHUB_WORKFLOW_SHA")
    status, body = _ask(f"/contents/{path}?ref={commit}", "raw")
    return status != 200 or COMMENT.encode() in body


def look() -> int:
    """Decide about the site and say it; exit 1 when it must not go out."""
    facts = _facts()
    message, red = site.message(facts), site.is_red(facts)
    news = site.posts(facts) and (red or facts.stage is not site.Stage.DEPLOY)
    file = Path(_env("FACTS_FILE"))
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(site_facts.packed(facts, _env("SITE_COMMIT")), encoding="utf-8")
    commit = _env("SITE_COMMIT")
    known = commit if site_facts.COMMIT.fullmatch(commit) else ""
    _output(news=str(news).lower(), commit=known)
    if news or red:
        asked = red and site.posts(facts) and facts.answered
        aside = UNPOSTED if asked and not _comments() else ""
        place.send(message, _env(place.SUMMARY), red=red, aside=aside)
    elif facts.stage is site.Stage.DEPLOY:
        print(place.log(message), end="")
    else:
        place.send_line(message, _env(place.SUMMARY))
    return int(red)


def _open(number: str, commit: str) -> str:
    """Return why the pull request of the event has no use for the message any more."""
    if not number:
        return "this run has no pull request"
    status, body = _ask(f"/pulls/{number}")
    if status != 200:
        return "GitHub did not answer"
    now = site_facts.read(body)
    if now.get("state") != "open":
        return "the pull request is not open any more"
    head = now.get("head")
    same = isinstance(head, dict) and commit and head.get("sha") == commit
    return "" if same else "the pull request has a newer commit"


PULL_PAGE = 100
MAX_PULL_PAGES = 10


def _pulls_page(commit: str, page: int) -> list[object] | None:
    """Return one page of pull requests associated with a commit, or None on error."""
    suffix = f"&page={page}" if page > 1 else ""
    status, body = _ask(f"/commits/{commit}/pulls?per_page={PULL_PAGE}{suffix}")
    if status != 200:
        return None
    try:
        found = json.loads(body)
    except ValueError:
        return None
    return found if isinstance(found, list) else None


def _merged(commit: str) -> tuple[str, str]:
    """Return the pull request whose merge made the commit, or why there is none."""
    if not commit:
        return "", "it is not known which commit the site was built from"
    fit: list[int] = []
    seen: set[int] = set()
    for page in range(1, MAX_PULL_PAGES + 1):
        found = _pulls_page(commit, page)
        if found is None:
            return "", "GitHub did not answer"
        for one in found:
            if not isinstance(one, dict):
                continue
            number = one.get("number")
            if (
                isinstance(number, int)
                and not isinstance(number, bool)
                and one.get("merged_at")
                and one.get("merge_commit_sha") == commit
                and number not in seen
            ):
                seen.add(number)
                fit.append(number)
        if len(found) < PULL_PAGE:
            break
    else:
        return "", "too many pull requests fit this commit"
    if len(fit) == 1:
        return str(fit[0]), ""
    return "", f"{len(fit)} merged pull requests fit this commit"


def comment() -> int:
    """Write the comment for the pull request it belongs to; none is no failure."""
    file = Path(_env("FACTS_FILE"))
    number, why = "", "the publishing job has handed over no facts about the site"
    if file.is_file():
        facts, commit = site_facts.unpacked(
            file.read_text("utf-8"), _env("DOWNLOAD_URL")
        )
        if facts.stage is site.Stage.CHANGE:
            number = _env("EVENT_PR_NUMBER")
            why = _open(number, commit)
        else:
            number, why = _merged(commit)
        if not why:
            place.send(site.message(facts), comment=_env("MESSAGE_FILE"), red=False)
    if why:
        note = messages.Message(site.TITLE, messages.Box.NOTE, "No comment", why)
        place.send_line(note, _env(place.SUMMARY))
    _output(number="" if why else number)
    return 0


def main(arguments: list[str]) -> int:
    """Run one command; a wrong value of the calling workflow is an error line."""
    command = {"look": look, "comment": comment}.get("".join(arguments))
    if command is None:
        print("usage: pages_site.py look|comment", file=sys.stderr)
        return 2
    try:
        return command()
    except ValueError as error:
        wrong = messages.Message(site.TITLE, messages.Box.FAILED, str(error))
        print(place.error_line(wrong))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
