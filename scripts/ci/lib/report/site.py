# SPDX-License-Identifier: MIT
"""A site on GitHub Pages: who could read it, whether it may go out, and how it is said.

A repository that is not public can have a site that everybody reads. ``TABLE`` decides:
such a site is published only when the calling workflow has said so once, or when GitHub
says clearly that only people with access can read it (#2175, #2203). What GitHub does
not say counts as public.
"""

from __future__ import annotations

from dataclasses import dataclass

from .message import Box, Message, Step, Value, Word

TITLE = "🌐 Site"
#: The line that confirms a public site, as it stands in the calling workflow.
CONFIRM = "pages"
LINE = "     with:\n+      confirm-public: pages"
MOST_FOLDERS = 5
ACCESS = "only people with access to the repository"
REPORTS = (
    "Reports of tests and coverage show file names, source code and error messages."
)


class Pages(Word):
    """What GitHub says about the site of the repository."""

    PUBLIC = "public"
    LIMITED = "limited"  # only people with access to the repository can read it
    MISSING = "missing"  # Pages is not set up
    UNCLEAR = "unclear"  # the answer does not say who can read it
    SILENT = "silent"  # there was no answer


class Stage(Word):
    """Where a site is on its way."""

    CHANGE = "change"  # on a pull request; nothing is published
    DEPLOY = "deploy"  # right before it is published
    PUBLISHED = "published"
    FAILED = "failed"  # it was allowed, and GitHub did not confirm it


class Verdict(Word):
    """Whether the site may be published."""

    OPEN = "open"  # the repository is public itself
    LIMITED = "limited"
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    MISSING = "missing"
    UNCLEAR = "unclear"
    SILENT = "silent"
    UNKNOWN = "unknown"  # nobody knows whether the repository is still public


#: For a repository that is not known to be public: the answer of GitHub, then the
#: verdict without the confirmation and with it.
TABLE: dict[Pages, tuple[Verdict, Verdict]] = {
    Pages.LIMITED: (Verdict.LIMITED, Verdict.LIMITED),
    Pages.PUBLIC: (Verdict.UNCONFIRMED, Verdict.CONFIRMED),
    Pages.MISSING: (Verdict.MISSING, Verdict.CONFIRMED),
    Pages.UNCLEAR: (Verdict.UNCLEAR, Verdict.CONFIRMED),
    Pages.SILENT: (Verdict.SILENT, Verdict.CONFIRMED),
}
MAY_GO = frozenset({Verdict.OPEN, Verdict.LIMITED, Verdict.CONFIRMED})
#: What the deployment asks again, so that a pull request is not red for it.
WAITS = frozenset({Verdict.UNCLEAR, Verdict.SILENT, Verdict.UNKNOWN})


@dataclass(frozen=True)
class Content:
    """What is on a site: how many files in each folder, never their names.

    ``more`` is how many folders are left out here.
    """

    files: int
    size: int
    folders: tuple[tuple[str, int], ...] = ()
    more: int = 0


@dataclass(frozen=True)
class Build:
    """The site this run has built.

    Attributes:
        content: What is on it, when somebody looked.
        download: Its address in this run, or nothing.
        days: How long it can be downloaded, or 0 when that is not known.
    """

    content: Content | None = None
    download: str = ""
    days: int = 0


@dataclass(frozen=True)
class Answer:
    """What GitHub says about the site of the repository.

    Attributes:
        pages: Who can read it.
        address: The address of the site, or nothing.
        live: Whether a site is there already.
    """

    pages: Pages
    address: str = ""
    live: bool = False


@dataclass(frozen=True)
class Facts:
    """What is known about a site.

    Attributes:
        visibility: public, private, internal or unknown, of the repository.
        answer: What GitHub says about its site.
        stage: Where the site is on its way.
        confirmed: Whether the calling workflow says that it may be public.
        build: What this run has built.
        answered: Whether GitHub said the visibility just now. The event of the run
            does not count: it can be old, also in a first attempt.
    """

    visibility: str
    answer: Answer
    stage: Stage
    confirmed: bool = False
    build: Build = Build()
    answered: bool = True


def confirmed(said: str) -> bool:
    """Return whether ``confirm-public`` confirms the site.

    Raises:
        ValueError: When it has another word; a mistyped one must not look like none.
    """
    if (word := said.strip()) not in ("", CONFIRM):
        raise ValueError(f"confirm-public can only be “{CONFIRM}” here")
    return bool(word)


def decide(facts: Facts) -> Verdict:
    """Return whether the site may be published, or why not."""
    if facts.visibility == "public":
        return Verdict.OPEN
    verdict = TABLE[facts.answer.pages][facts.confirmed]
    if verdict not in MAY_GO and not facts.answered:
        return Verdict.UNKNOWN
    return verdict


def is_red(facts: Facts) -> bool:
    """Tell whether the job fails.

    On a pull request nothing is published, so a missing answer waits for the
    deployment, which asks again. What is published stays so, with a warning.
    """
    verdict = decide(facts)
    if facts.stage in (Stage.FAILED, Stage.PUBLISHED):
        return facts.stage is Stage.FAILED
    if facts.stage is Stage.CHANGE and verdict in WAITS:
        return False
    return verdict not in MAY_GO


def posts(facts: Facts) -> bool:
    """Tell whether the message is worth a comment; a public repository has no news."""
    return facts.visibility != "public"


def message(facts: Facts) -> Message:
    """Return what there is to say about the site; what has happened comes first."""
    verdict = decide(facts)
    if facts.stage is Stage.PUBLISHED:
        return _published(facts, verdict)
    if facts.stage is Stage.FAILED:
        return Message(
            TITLE,
            Box.FAILED,
            "GitHub did not confirm that the site was published",
            said="The log of the job has the reason.",
            facts=_rows(facts, "Address"),
            steps=(Step("Run the failed job again."),),
        )
    if verdict not in MAY_GO:
        return _stopped(facts, verdict)
    when = "Will be published after the merge"
    if facts.stage is Stage.DEPLOY:
        when = "Is published next"
    result, said = "Built", f"{when}."
    if verdict is Verdict.CONFIRMED:
        result, said = "Confirmed", f"{when}, and anyone can read it."
    label = "Live now, without this change" if facts.answer.live else "Address"
    return Message(TITLE, Box.PASSED, result, said, _rows(facts, label))


def _published(facts: Facts, verdict: Verdict) -> Message:
    """Return that the site is out, and a warning when its readers are not clear."""
    rows = _rows(facts, "Address")
    if verdict in MAY_GO:
        return Message(TITLE, Box.PASSED, "Published", facts=rows)
    settings = "Open the settings of the repository, then Pages"
    if verdict is Verdict.UNCONFIRMED:
        return Message(
            TITLE,
            Box.ATTENTION,
            "Published, and now anyone can read it",
            "That changed while the site was published, and nobody has confirmed it.",
            rows,
            (
                Step("Is that right? Add this line once:", Value(LINE, diff=True)),
                Step(f"Is it not? {settings}, and take the site down."),
            ),
        )
    return Message(
        TITLE,
        Box.ATTENTION,
        "Published, but we could not check again who can read it",
        "It was allowed right before. GitHub gave no clear answer after it.",
        rows,
        (Step(f"{settings}, to see who can read it."),),
    )


def _stopped(facts: Facts, verdict: Verdict) -> Message:
    """Return why nothing is published, and what to do about it."""
    waits = not is_red(facts)
    repository = f"This repository is {facts.visibility}"
    if facts.visibility == "unknown":
        repository = "This repository may be private"
    confirm = Step(
        "Publish it anyway, for anyone to read? Add this line once:",
        Value(LINE, diff=True),
    )
    keep = Step(
        "Keep it private? Remove the publishing job. The built site stays in the run, "
        "for people with access."
    )
    again = Step("Run this job again.")
    setup = Step(
        "Open the settings of the repository, then Pages, and choose “GitHub Actions” "
        "as the source. Run this job again."
    )
    results = {
        Verdict.UNCONFIRMED: (
            f"{repository}, but the site would be public",
            REPORTS,
            (confirm, keep),
        ),
        Verdict.MISSING: (
            "GitHub Pages is not set up for this repository",
            f"{repository}, and nobody can tell yet who could read the site.",
            (setup, confirm, keep),
        ),
        Verdict.UNCLEAR: (
            "GitHub does not say who could read the site",
            f"{repository}, so the site counts as public.",
            (confirm, keep),
        ),
        Verdict.SILENT: (
            "GitHub did not answer who could read the site",
            f"{repository}, so the site counts as public.",
            (again, confirm, keep),
        ),
        Verdict.UNKNOWN: (
            "GitHub did not answer, so we do not know whether this repository is still "
            "public",
            "Nothing is published.",
            (Step("Run it again later."),),
        ),
    }
    result, said, steps = results[verdict]
    if waits:
        said = (
            "Nothing is published here. The deployment asks again, and it stops when "
            "the site would be public."
        )
        steps = () if verdict is Verdict.UNKNOWN else (confirm,)
    return Message(
        TITLE,
        Box.ATTENTION if waits else Box.FAILED,
        result,
        said,
        _rows(facts, "Address"),
        steps,
    )


def _rows(facts: Facts, label: str) -> tuple[tuple[str, Value], ...]:
    """Return who reads the site, where it is and what is on it."""
    verdict = decide(facts)
    limited = verdict is Verdict.LIMITED
    reader = ACCESS if limited else "anyone"
    if verdict not in MAY_GO:
        known = verdict is Verdict.UNCONFIRMED
        reader = "anyone on the internet" if known else "not known, maybe anyone"
    could = "can" if facts.stage is Stage.PUBLISHED or verdict in MAY_GO else "could"
    rows = [(f"👀 Who {could} read it", Value(reader))]
    if address := facts.answer.address:
        shown = address.removeprefix("https://").rstrip("/")
        rows.append((f"🔗 {label}", Value(shown, url=address)))
    build = facts.build
    if build.content:
        rows.append(("🗂️ What is on it", Value(_said(build.content))))
    if build.download:
        rows.append(("📦 This change", Value("Download the site", url=build.download)))
        days = f"for {build.days} days, " if build.days else ""
        who = "by people with access to the repository"
        rows.append(("⏳ Can be downloaded", Value(f"{days}{who}")))
    return tuple(rows)


def _said(content: Content) -> str:
    """Return the folders with the most files, all files and their size."""
    most = sorted(content.folders, key=lambda one: (-one[1], one[0]))
    parts = [f"{name}/ {_files(number)}" for name, number in most[:MOST_FOLDERS]]
    if (more := content.more + len(most[MOST_FOLDERS:])) > 0:
        parts.append(f"{more} more folder{'' if more == 1 else 's'}")
    whole = f"{_files(content.files)}, {_size(content.size)}"
    return f"{whole}: {', '.join(parts)}" if parts else whole


def _files(number: int) -> str:
    """Return a number of files in words."""
    return f"{number} file{'' if number == 1 else 's'}"


def _size(size: int) -> str:
    """Return a size in the largest unit that leaves a whole number before it."""
    number = float(size)
    for unit in ("bytes", "KB", "MB"):
        if number < 1000:
            return f"{number:.0f} {unit}" if unit == "bytes" else f"{number:.1f} {unit}"
        number /= 1000
    return f"{number:.1f} GB"
