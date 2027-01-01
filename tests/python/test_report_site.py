# SPDX-License-Identifier: MIT
"""A site of a private repository is never public by accident (#2175, #2203)."""

from __future__ import annotations

import io
import json
import re
import tarfile
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from report_build import LIB

from report import place, safe, site, site_facts  # isort: skip
from report.site import (
    Answer,
    Build,
    Content,
    Facts,
    Pages,
    Stage,
    Verdict,
)  # isort: skip

ADDRESS = "https://acme.github.io/billing/"
ZIP = "https://github.com/acme/billing/actions/runs/1/artifacts/2"
CONTENT = Content(216, 3_100_000, (("coverage", 214), ("docs", 1)))
HIDDEN = ("private", "internal", "unknown")
MAY = (Verdict.OPEN, Verdict.LIMITED, Verdict.CONFIRMED)
FACTS = Facts(
    "private",
    Answer(Pages.PUBLIC, ADDRESS),
    Stage.CHANGE,
    build=Build(CONTENT, ZIP, 7),
)


def _with(pages: Pages, *, live: bool = False, **more: Any) -> Facts:
    """Return the facts with another answer of GitHub."""
    changed: Facts = replace(FACTS, answer=Answer(pages, ADDRESS, live), **more)
    return changed


def _body(facts: Facts) -> str:
    """Return the message as comment and page have it."""
    whole: str = place.body(site.message(facts))
    return whole


@pytest.mark.parametrize("visibility", HIDDEN)
@pytest.mark.parametrize("stage", Stage)
@pytest.mark.parametrize("pages", Pages)
def test_only_a_clear_answer_or_the_confirmation_lets_a_site_out(
    visibility: str, stage: Stage, pages: Pages
) -> None:
    """Every other state stops, also one that nobody has seen yet."""
    for confirmed, answered in product((False, True), repeat=2):
        facts = Facts(visibility, Answer(pages), stage, confirmed, answered=answered)
        allowed = pages is Pages.LIMITED or confirmed
        assert_that(site.decide(facts) in site.MAY_GO).is_equal_to(allowed)
        if stage is Stage.DEPLOY:
            assert_that(site.is_red(facts)).is_not_equal_to(allowed)


def test_the_table_has_every_answer_of_github() -> None:
    """A new one has to be decided."""
    assert_that(set(site.TABLE)).is_equal_to(set(Pages))
    assert_that(site.MAY_GO).is_equal_to(frozenset(MAY))


@pytest.mark.parametrize("pages", Pages)
def test_a_public_repository_is_never_asked(pages: Pages) -> None:
    """It gets one line on the page and no comment."""
    for stage in Stage:
        facts = _with(pages, visibility="public", stage=stage)
        assert_that(site.decide(facts)).is_equal_to(Verdict.OPEN)
        assert_that(site.posts(facts)).is_false()
        assert_that(site.is_red(facts)).is_equal_to(stage is Stage.FAILED)
    said = place.one_line(site.message(replace(facts, stage=Stage.PUBLISHED)))
    address = f"[acme.github.io/billing]({ADDRESS})"
    assert_that(said).is_equal_to(f"**🌐 Site** · ✅ Published · {address}\n")


def test_what_waits_for_the_deployment_is_not_red_on_a_pull_request() -> None:
    """A missing answer is no mistake of the author; the deployment stops for it."""
    for pages, answered in product(Pages, (True, False)):
        facts = _with(pages, answered=answered)
        waits = pages in (Pages.SILENT, Pages.UNCLEAR) or (
            not answered and pages is not Pages.LIMITED
        )
        red = pages in (Pages.PUBLIC, Pages.MISSING) and answered
        assert_that(site.is_red(facts)).described_as(pages).is_equal_to(red)
        assert_that("The deployment asks again" in _body(facts)).is_equal_to(waits)
        assert_that(site.is_red(replace(facts, stage=Stage.DEPLOY))).is_equal_to(
            pages is not Pages.LIMITED
        )


def test_the_stop_says_what_would_be_public_and_what_to_do() -> None:
    """The line to add can be copied, and keeping it private is an answer too."""
    whole = _body(FACTS)
    assert_that(whole).starts_with(
        "## 🌐 Site\n\n> [!CAUTION]\n> **❌ This repository "
    )
    assert_that(whole).contains("is private, but the site would be public**")
    assert_that(whole).contains("| 👀 **Who could read it** | anyone on the internet |")
    assert_that(whole).contains(f"[acme.github.io/billing]({ADDRESS})")
    assert_that(whole).contains("216 files, 3.1 MB: coverage/ 214 files, docs/ 1 file")
    assert_that(whole).contains(f"[Download the site]({ZIP})")
    assert_that(whole).contains(f"```diff\n{site.LINE}\n```")
    assert_that(whole).contains("Keep it private? Remove the publishing job.")


@pytest.mark.parametrize(
    ("pages", "answered", "said"),
    [
        (Pages.PUBLIC, True, "the site would be public"),
        (Pages.MISSING, True, "choose “GitHub Actions” as the source"),
        (Pages.UNCLEAR, True, "does not say who could read the site"),
        (Pages.SILENT, True, "did not answer who could read the site"),
        (Pages.SILENT, False, "whether this repository is still public"),
    ],
)
def test_each_stop_has_its_own_sentence(
    pages: Pages, answered: bool, said: str
) -> None:
    """And says what to do next."""
    facts = _with(pages, answered=answered, stage=Stage.DEPLOY)
    message = site.message(facts)
    assert_that(place.body(message)).contains(said)
    assert_that(message.steps).is_not_empty()
    results = {
        site.message(replace(facts, answer=Answer(one))).result
        for one in Pages
        if one is not Pages.LIMITED
    }
    assert_that(results).is_length(4 if answered else 1)


def test_before_and_after_the_merge() -> None:
    """One message that changes: built, confirmed, published, or not."""
    limited = _with(Pages.LIMITED, live=True)
    confirmed = replace(FACTS, confirmed=True)
    for facts, words in (
        (limited, ("✅ Built", "after the merge.", "Live now, without this change")),
        (
            limited,
            (
                "| only people with access to the repository |",
                "for 7 days, by people",
            ),
        ),
        (confirmed, ("✅ Confirmed", "after the merge, and anyone can read it.")),
        (replace(confirmed, stage=Stage.PUBLISHED), ("✅ Published", "| anyone |")),
        (replace(limited, stage=Stage.FAILED), ("> [!CAUTION]", "did not confirm")),
    ):
        assert_that(_body(facts)).contains(*words).does_not_contain("confirm-public")


def test_the_name_of_a_folder_is_only_shown() -> None:
    """It comes from the change; no file is named, and a long list is cut."""
    names = ["<img src=x>", "@octo", "a|b", "[x](https://evil.example)", "c", "d", "e"]
    content = Content(1_000, 999, tuple((name, 1) for name in names))
    whole = _body(replace(FACTS, build=Build(content)))
    assert_that(whole).contains("2 more folders").contains("1000 files, 999 bytes")
    assert_that(whole).does_not_contain("laid out")
    assert_that(safe.inert(whole)).is_true()
    assert_that(whole).does_not_contain("<img").does_not_contain("](https://evil")


@pytest.mark.parametrize("said", ["", " \n", "pages", " pages "])
def test_the_confirmation_is_one_word(said: str) -> None:
    """Nothing is no confirmation."""
    assert_that(site.confirmed(said)).is_equal_to(bool(said.strip()))


@pytest.mark.parametrize(
    "said", ["true", "page", "Pages", "*", "pages image", "pages pages"]
)
def test_a_wrong_word_is_a_mistake_and_no_answer(said: str) -> None:
    """It would look confirmed in the workflow, and it is not."""
    with pytest.raises(ValueError, match="confirm-public"):
        site.confirmed(said)


@pytest.mark.parametrize(
    ("status", "body", "who"),
    [
        (200, {"public": False}, Pages.LIMITED),
        (200, {"public": True}, Pages.PUBLIC),
        (200, {}, Pages.UNCLEAR),
        (200, {"public": None}, Pages.UNCLEAR),
        (200, {"public": "false"}, Pages.UNCLEAR),
        (200, {"public": 0}, Pages.UNCLEAR),
        (200, [], Pages.UNCLEAR),
        (200, '{"public": true, "public": false}', Pages.UNCLEAR),
        (404, {"public": False}, Pages.MISSING),
        (403, {"public": False}, Pages.SILENT),
        (500, {}, Pages.SILENT),
        (0, {}, Pages.SILENT),
    ],
)
def test_only_a_clear_no_limits_a_site(status: int, body: object, who: Pages) -> None:
    """A private site cannot be tried here; this stands in for it."""
    text = body if isinstance(body, str) else json.dumps(body)
    assert_that(site_facts.answer(status, text.encode())).is_equal_to(Answer(who))
    assert_that(site_facts.answer(200, b"<html>")).is_equal_to(Answer(Pages.UNCLEAR))


def test_the_answer_has_the_address_and_whether_it_is_live() -> None:
    """A site that was never built has no page to look at."""
    for status, live in (("built", True), (None, False), ("errored", False)):
        body = {"public": True, "html_url": ADDRESS, "status": status}
        found = site_facts.answer(200, json.dumps(body).encode())
        assert_that(found).is_equal_to(Answer(Pages.PUBLIC, ADDRESS, live))


def _lay(folder: Path) -> None:
    """Write a small site with a link that leads out of it."""
    for name in ("index.html", "docs/a.html", "docs/b/c.html"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("12345")
    (folder / "docs/out").symlink_to("/etc/hosts")


def test_a_folder_and_a_package_are_counted_alike(tmp_path: Path) -> None:
    """A link is not followed, and nothing is unpacked."""
    plain, packed = tmp_path / "plain", tmp_path / "packed"
    _lay(plain)
    packed.mkdir()
    with tarfile.open(packed / site_facts.PACKAGE, "w") as archive:
        archive.add(plain, arcname=".")
        info = tarfile.TarInfo("../../escaped")
        archive.addfile(info, io.BytesIO())
    assert_that(site_facts.content(plain)).is_equal_to(Content(3, 15, (("docs", 2),)))
    found = site_facts.content(packed)
    assert_that(found and found.files).is_equal_to(4)
    assert_that(list(packed.iterdir())).is_length(1)
    (tmp_path / "empty").mkdir()
    assert_that(site_facts.content(tmp_path / "empty")).is_none()


def test_the_subject_is_about_sites_alone() -> None:
    """It uses the shared message and nothing of the test report."""
    for name in ("site", "site_facts"):
        text = (LIB / f"report/{name}.py").read_text("utf-8")
        used = set(re.findall(r"^from \.(\w+) import", text, re.MULTILINE))
        assert_that(used - {"message", "site"}).is_empty()


@pytest.mark.parametrize("pages", Pages)
@pytest.mark.parametrize("visibility", HIDDEN)
def test_what_is_published_is_never_denied(visibility: str, pages: Pages) -> None:
    """A later answer adds a warning, and the job stays as it was."""
    for confirmed, answered in product((False, True), repeat=2):
        facts = _with(
            pages,
            visibility=visibility,
            stage=Stage.PUBLISHED,
            confirmed=confirmed,
            answered=answered,
        )
        whole = _body(facts)
        clear = site.decide(facts) in MAY
        assert_that(site.is_red(facts)).is_false()
        assert_that(whole).contains("✅ Published" if clear else "⚠️ Published")
        assert_that(whole).does_not_contain("Nothing is published")
        assert_that(whole).does_not_contain("would be public")
        failed = site.message(replace(facts, stage=Stage.FAILED))
        assert_that(failed.result).contains("did not confirm")


def test_the_facts_travel_whole_and_bring_no_words() -> None:
    """The other job makes the same message from them."""
    sha = "a" * 40
    for facts in (
        FACTS,
        replace(FACTS, stage=Stage.PUBLISHED, confirmed=True, build=Build()),
        replace(FACTS, visibility="unknown", answer=Answer(Pages.SILENT)),
    ):
        line = site_facts.packed(facts, sha)
        assert_that(line).does_not_contain("\n")
        assert_that(site_facts.unpacked(line, ZIP)).is_equal_to((facts, sha))
        assert_that(
            site_facts.unpacked(site_facts.packed(facts, "x"), ZIP)[1]
        ).is_empty()


@pytest.mark.parametrize(
    "change",
    [
        {"visibility": "open"},
        {"visibility": []},
        {"pages": "maybe"},
        {"stage": None},
        {"live": "yes"},
        {"confirmed": 1},
        {"days": -1},
        {"days": True},
        {"commit": 7},
        {"content": "# Words"},
        {"content": {"files": 1, "size": 1, "folders": [["a", "b"]], "more": 0}},
        {"content": {"files": 1, "size": 1, "folders": "ab", "more": 0}},
    ],
)
def test_damaged_facts_are_refused(change: dict[str, Any]) -> None:
    """Nothing is guessed from them."""
    given = json.loads(site_facts.packed(FACTS, "")) | change
    with pytest.raises(ValueError, match="damaged|is not a valid"):
        site_facts.unpacked(json.dumps(given), ZIP)


def test_only_a_plain_address_is_linked() -> None:
    """It comes from an answer and passes through another job."""
    for address in ("javascript:x", "https://a b", "http://a.b", "https://a@b/", 7):
        assert_that(site_facts.link(address)).is_empty()
    assert_that(site_facts.link(ADDRESS)).is_equal_to(ADDRESS)
