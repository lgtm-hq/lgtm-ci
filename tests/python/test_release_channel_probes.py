# SPDX-License-Identifier: MIT
"""What each release channel is read as, against stubbed registries (#1937)."""

from __future__ import annotations

import http.client
import io
import time
import urllib.error
import urllib.request
import urllib.response
from email.message import Message
from typing import Any

import pytest
import release_channels as stubs
from assertpy import assert_that
from release_channel_http import (
    NotFound,
    Response,
    SameHostRedirects,
    Unreachable,
    fetch,
    fetch_object,
)
from release_channel_probes import (
    ChannelState,
    Target,
    check,
    targets,
)
from release_channel_versions import (
    is_prerelease,
    same_version,
    valid_version,
    version_key,
)

NEW, OLD = "1.2.3", "1.2.2"
TARGETS = {
    "pypi": Target("pypi", "tool"),
    "npm": Target("npm", "@example/tool"),
    "release-assets": Target("release-assets", ""),
    "homebrew": Target("homebrew", "tool"),
    "ghcr": Target("ghcr", "example/tool"),
}
#: The URL whose failure takes each channel down.
SOURCES = {
    "pypi": stubs.PYPI_URL,
    "npm": stubs.NPM_URL,
    "release-assets": stubs.release_url(NEW),
    "homebrew": stubs.FORMULA_URL,
    "ghcr": stubs.GHCR_TOKEN_URL,
}


def _check(
    kind: str,
    replies: stubs.Replies,
    expected: str = NEW,
    **overrides: str,
) -> ChannelState:
    """Check one channel against stubbed answers."""
    return check(
        TARGETS[kind],
        stubs.config(**overrides),
        expected,
        stubs.stub(replies),
    )


def test_every_configured_channel_is_a_target() -> None:
    """No configured channel is left out of the check."""
    assert_that(list(targets(stubs.config()))).is_equal_to(list(TARGETS.values()))


@pytest.mark.parametrize("kind", TARGETS)
def test_a_current_channel_agrees(kind: str) -> None:
    """A channel that shows the version has neither a problem nor an error."""
    state = _check(kind, stubs.registries(NEW))

    assert_that(state.settled).is_true()
    assert_that(state.version).is_equal_to(NEW)


@pytest.mark.parametrize("kind", TARGETS)
def test_a_channel_on_the_old_version_is_a_problem(kind: str) -> None:
    """A channel still on the previous version is wrong, not unreachable."""
    state = _check(kind, stubs.registries(OLD))

    assert_that(state.problem).contains(NEW)
    assert_that(state.error).is_none()


@pytest.mark.parametrize("kind", ["pypi", "npm", "homebrew"])
def test_a_behind_channel_reports_both_versions(kind: str) -> None:
    """The version shown and the version expected are both kept."""
    state = _check(kind, stubs.registries(OLD))

    assert_that(state.version).is_equal_to(OLD)
    assert_that(state.problem).is_equal_to(f"behind, expected {NEW}")


def test_a_newer_channel_is_ahead() -> None:
    """A channel past the expected version is not called behind."""
    state = _check("pypi", stubs.registries("1.3.0"))

    assert_that(state.problem).is_equal_to(f"ahead, expected {NEW}")


@pytest.mark.parametrize("kind", TARGETS)
def test_an_unreachable_channel_is_an_error(kind: str) -> None:
    """An outage is never read as a wrong version."""
    state = _check(kind, {**stubs.registries(NEW), SOURCES[kind]: stubs.down()})

    assert_that(state.error).is_equal_to("HTTP 503")
    assert_that(state.problem).is_none()


@pytest.mark.parametrize("kind", ["pypi", "npm", "homebrew"])
def test_a_package_the_registry_does_not_know_is_a_problem(kind: str) -> None:
    """A definite 404 counts as a missing channel."""
    replies = {**stubs.registries(NEW), SOURCES[kind]: NotFound("HTTP 404")}

    assert_that(_check(kind, replies).problem).starts_with("not found")


@pytest.mark.parametrize("kind", TARGETS)
@pytest.mark.parametrize("text", ["<html>", "[]", "{}", '{"info": 1, "assets": 2}'])
def test_a_malformed_answer_is_an_error(kind: str, text: str) -> None:
    """An answer in the wrong shape gives no verdict and does not crash."""
    replies = {**stubs.registries(NEW), SOURCES[kind]: Response(text, {})}

    assert_that(_check(kind, replies).error).is_not_none()


def test_a_version_with_markup_is_not_accepted() -> None:
    """Registry text outside the version alphabet never reaches a report."""
    replies = {**stubs.registries(NEW), stubs.PYPI_URL: stubs.pypi("1 | @x\n::error::")}

    assert_that(_check("pypi", replies).error).contains("no readable version")


def test_npm_compares_the_configured_dist_tag_only() -> None:
    """``next`` on the new major agrees while ``latest`` stays on the old one."""
    packument = stubs.npm("2.0.0", tag="next", latest="1.9.0")
    replies = {**stubs.registries(), stubs.NPM_URL: packument}

    on_next = _check("npm", replies, "2.0.0", NPM_DIST_TAG="next")
    on_latest = _check("npm", replies, "2.0.0")

    assert_that(on_next.settled).is_true()
    assert_that(on_latest.version).is_equal_to("1.9.0")
    assert_that(on_latest.problem).is_not_none()


def test_an_absent_npm_dist_tag_is_a_problem() -> None:
    """A packument that lists other tags proves that this one is missing."""
    replies = {**stubs.registries(), stubs.NPM_URL: stubs.npm(NEW)}

    state = _check("npm", replies, NPM_DIST_TAG="next")

    assert_that(state.problem).contains("no dist-tag next", NEW)
    assert_that(state.error).is_none()


def test_an_empty_npm_dist_tag_table_is_a_problem() -> None:
    """An empty table answers that the tag is not there."""
    replies = {stubs.NPM_URL: stubs.body({"dist-tags": {}})}

    state = _check("npm", replies)

    assert_that(state.problem).contains("no dist-tag latest", NEW)
    assert_that(state.error).is_none()


@pytest.mark.parametrize("kind", ["pypi", "npm", "homebrew"])
@pytest.mark.parametrize("version", [f"vv{NEW}", f"vv{NEW}-1", f"Vv{NEW}"])
def test_a_doubled_v_is_malformed(kind: str, version: str) -> None:
    """At most one leading ``v`` is removed from what a registry shows."""
    shown = stubs.registries(version)[SOURCES[kind]]
    replies = {**stubs.registries(NEW), SOURCES[kind]: shown}
    if kind == "homebrew":
        replies[stubs.FORMULA_URL] = Response(f'  version "{version}"\n', {})

    state = _check(kind, replies)

    assert_that(state.error).contains("no readable version")
    assert_that(state.problem).is_none()


@pytest.mark.parametrize(
    ("version", "plain_spelling"),
    [
        (f"{NEW}+build--linux", NEW),
        (f"v{NEW}+a-.b", NEW),
        (f"{NEW}-rc.1+build--linux", f"{NEW}rc1"),
        (f"{NEW}-1+build--linux", f"{NEW}-1"),
    ],
)
def test_build_metadata_pep440_cannot_read_is_ignored(
    version: str,
    plain_spelling: str,
) -> None:
    """Valid SemVer build metadata orders like the version without it."""
    assert_that(valid_version(version)).is_true()
    assert_that(same_version(version, plain_spelling)).is_true()
    assert_that(is_prerelease(version)).is_equal_to(is_prerelease(plain_spelling))


@pytest.mark.parametrize("tags", [None, [], {"next": None}])
def test_unusable_npm_dist_tags_are_an_error(tags: object) -> None:
    """Without a readable tag table nothing is known about the tag."""
    replies = {stubs.NPM_URL: stubs.body({"dist-tags": tags})}

    state = _check("npm", replies, NPM_DIST_TAG="next")

    assert_that(state.error).contains("dist-tags.next")
    assert_that(state.problem).is_none()


def test_a_release_names_its_missing_assets() -> None:
    """Assets are matched by exact name, with the version filled in."""
    replies = stubs.registries()
    replies[stubs.release_url(NEW)] = stubs.release(NEW, ["SHA256SUMS"])

    state = _check("release-assets", replies)

    assert_that(state.problem).is_equal_to(f"missing assets: tool-{NEW}.tar.gz")


def test_an_asset_still_uploading_is_missing() -> None:
    """GitHub lists an asset before its upload has finished."""
    replies = stubs.registries()
    replies[stubs.release_url(NEW)] = stubs.body(
        {"assets": [{"name": "SHA256SUMS", "state": "starter"}]},
    )

    state = _check("release-assets", replies, RELEASE_ASSETS="SHA256SUMS")

    assert_that(state.problem).is_equal_to("missing assets: SHA256SUMS")


@pytest.mark.parametrize(
    ("latest", "problem"),
    [
        (stubs.digest("b"), f"latest is not the {NEW} image"),
        (NotFound("HTTP 404"), "no tag latest"),
    ],
)
def test_ghcr_latest_must_be_the_released_image(
    latest: stubs.Reply,
    problem: str,
) -> None:
    """``latest`` is compared by digest, and only on request."""
    replies = {**stubs.registries(), stubs.manifest_url("latest"): latest}

    assert_that(_check("ghcr", replies).problem).is_equal_to(problem)
    relaxed = _check("ghcr", replies, GHCR_CHECK_LATEST="false")
    assert_that(relaxed.settled).is_true()


def test_a_missing_ghcr_token_endpoint_is_an_error() -> None:
    """A 404 from the token endpoint says nothing about the image."""
    replies = {**stubs.registries(), stubs.GHCR_TOKEN_URL: NotFound("HTTP 404")}

    state = _check("ghcr", replies)

    assert_that(state.error).contains("token endpoint", "404")
    assert_that(state.problem).is_none()


def test_ghcr_without_a_digest_header_is_an_error() -> None:
    """A manifest answer without its digest proves nothing."""
    replies = {**stubs.registries(), stubs.manifest_url(NEW): Response("{}", {})}

    assert_that(_check("ghcr", replies).error).contains("digest")


def test_an_unreadable_tap_is_an_error_not_a_missing_formula() -> None:
    """GitHub answers 404 for a repository the token cannot see."""
    replies = stubs.registries()
    del replies[stubs.FORMULA_URL], replies[stubs.TAP_URL]

    assert_that(_check("homebrew", replies).error).contains("not readable")


def test_prereleases_skip_the_channels_they_do_not_publish_to() -> None:
    """Homebrew and npm are skipped by default, and never asked."""
    for kind in ("npm", "homebrew"):
        state = _check(kind, {}, "1.3.0rc1")
        assert_that(state.skipped).is_true()
        assert_that(state.settled).is_true()


def test_a_prerelease_npm_channel_is_compared_when_listed() -> None:
    """npm and PyPI spell one prerelease differently and still agree."""
    replies = {stubs.NPM_URL: stubs.npm("1.3.0-rc.1", tag="next")}

    state = _check(
        "npm",
        replies,
        "1.3.0rc1",
        NPM_DIST_TAG="next",
        PRERELEASE_CHANNELS="npm",
    )

    assert_that(state.skipped).is_false()
    assert_that(state.settled).is_true()


@pytest.mark.parametrize(
    ("versions", "settled"),
    [(["1.2.3", "1.3.0rc1"], True), (["1.2.3"], False)],
)
def test_pypi_prereleases_are_read_from_the_version_list(
    versions: list[str],
    settled: bool,
) -> None:
    """``info.version`` stays on the stable release, so it is not used."""
    replies = {
        **stubs.registries(),
        stubs.SIMPLE_URL: stubs.body({"versions": versions}),
    }

    assert_that(_check("pypi", replies, "1.3.0-rc.1").settled).is_equal_to(settled)


def test_ghcr_prerelease_does_not_compare_latest() -> None:
    """A prerelease image is not expected to become ``latest``."""
    replies = {**stubs.registries(), stubs.manifest_url("1.3.0rc1"): stubs.digest("b")}

    assert_that(_check("ghcr", replies, "1.3.0rc1").settled).is_true()


@pytest.mark.parametrize(
    ("older", "newer"),
    [
        ("1.2.9", "1.2.10"),
        ("0.9.1rc1", "0.9.1"),
        ("1.3.0-rc.1", "1.3.0-next.1"),
        ("1.3.0-next.1", "1.3.0"),
        ("1.2.3", "1.3.0-canary.1"),
        ("main", "0.0.1"),
        ("1.2.3oops", "0.0.1"),
        ("1.2.3-1", "1.2.3"),
        ("1.2.3-2", "1.2.3-10"),
        ("1.2.3-1", "1.2.3-alpha.1"),
        ("1.3.0-next.2", "1.3.0-next.10"),
        ("1.2.3-1", "1.2.3.post1"),
    ],
)
def test_versions_sort_oldest_first(older: str, newer: str) -> None:
    """Numbers compare as numbers, and a prerelease precedes its release."""
    assert_that(version_key(older) < version_key(newer)).is_true()


def test_version_spellings_and_prereleases() -> None:
    """A leading v or a separator does not make another version."""
    assert_that(same_version("v1.2.3", "1.2.3")).is_true()
    assert_that(same_version("1.2.3rc1", "1.2.3-rc.1")).is_true()
    assert_that(same_version("1.2.3-next.1", "1.2.3-next.2")).is_false()
    assert_that(same_version("1.2.3-1", "1.2.3.post1")).is_false()
    for version in ("1.2.3", "1.2.3.post1", "1.2.3+build.7"):
        assert_that(is_prerelease(version)).is_false()
    for version in ("1.2.3rc1", "1.2.3.dev1", "1.2.3-next.1", "1.2.3-1", "1.2.3-0.3"):
        assert_that(is_prerelease(version)).is_true()


@pytest.mark.parametrize(
    "version",
    ["1.2.3oops", "1.2.3-", "1.2.3-a..b", "1.2-next", "main", "", "1.2.3\n", "١.٢.٣"],
)
def test_a_malformed_version_is_never_taken_for_a_prerelease(version: str) -> None:
    """Guessing "prerelease" would skip the channels that do not get one."""
    assert_that(valid_version(version)).is_false()
    assert_that(is_prerelease).raises(ValueError).when_called_with(version)


def _opener(monkeypatch: pytest.MonkeyPatch, result: Any) -> list[Any]:
    """Replace the network with ``result`` and record each request."""
    seen: list[Any] = []

    def respond(_self: object, request: Any, **options: Any) -> Any:
        """Return or raise the canned result."""
        request.timeout = options["timeout"]
        seen.append(request)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", respond)
    return seen


def _http_error(code: int) -> urllib.error.HTTPError:
    """Return an HTTP error answer."""
    return urllib.error.HTTPError("https://x", code, "", Message(), io.BytesIO())


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (_http_error(404), NotFound),
        (_http_error(403), Unreachable),
        (_http_error(503), Unreachable),
        (
            urllib.error.URLError("no <route>| https://cdn.invalid/file?sig=secret"),
            Unreachable,
        ),
        (TimeoutError("timed out"), Unreachable),
        (http.client.IncompleteRead(b""), Unreachable),
    ],
)
def test_only_a_404_means_not_found(
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    raised: type[Exception],
) -> None:
    """Every other failure leaves the channel unknown, in plain characters."""
    _opener(monkeypatch, failure)

    with pytest.raises(raised) as caught:
        fetch("https://pypi.org/pypi/tool/json")

    assert_that(str(caught.value)).does_not_match(r"[<|]").does_not_contain("secret")


@pytest.mark.parametrize(
    ("url", "sent"),
    [("https://api.github.com/x", True), ("https://pypi.org/x", False)],
)
def test_the_github_token_goes_to_github_only(
    monkeypatch: pytest.MonkeyPatch,
    url: str,
    sent: bool,
) -> None:
    """No registry ever receives the workflow token."""
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    response = io.BytesIO(b"{}")
    response.headers = Message()  # type: ignore[attr-defined]
    seen = _opener(monkeypatch, response)

    fetch(url)

    assert_that(seen[0].has_header("Authorization")).is_equal_to(sent)


@pytest.mark.parametrize(("asked", "used"), [(4.5, 4.5), (900, 30)])
def test_a_request_never_waits_longer_than_it_may(
    monkeypatch: pytest.MonkeyPatch,
    asked: float,
    used: float,
) -> None:
    """A caller can shorten the timeout, not lengthen it."""
    seen = _opener(monkeypatch, TimeoutError("timed out"))

    with pytest.raises(Unreachable):
        fetch("https://pypi.org/x", timeout=asked)

    assert_that(seen[0].timeout).is_equal_to(used)


def test_a_redirect_to_another_host_is_refused() -> None:
    """The token header must not follow a redirect off the host."""
    handler = SameHostRedirects()
    request = urllib.request.Request("https://api.github.com/a")

    def redirect(target: str) -> Any:
        """Offer a redirect to ``target``."""
        return handler.redirect_request(
            request,
            io.BytesIO(),
            301,
            "",
            Message(),
            target,
        )

    assert_that(redirect("https://api.github.com/b").full_url).ends_with("/b")
    for target in ("https://evil.example/b", "http://api.github.com/b"):
        with pytest.raises(Unreachable):
            redirect(target)


def _redirecting(
    monkeypatch: pytest.MonkeyPatch,
    seconds_per_hop: float,
) -> list[tuple[str, float]]:
    """Answer one redirect and then a body, each hop taking the given time."""
    now = [100.0]
    sent: list[tuple[str, float]] = []

    def https_open(_self: object, request: Any) -> Any:
        """Record the request and answer it."""
        sent.append((request.full_url, request.timeout))
        now[0] += seconds_per_hop
        headers = Message()
        code = 200
        if len(sent) == 1:
            code, headers["Location"] = 302, "/moved"
        response = urllib.response.addinfourl(
            io.BytesIO(b"{}"),
            headers,
            request.full_url,
            code,
        )
        response.msg = ""  # type: ignore[attr-defined]
        return response

    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", https_open)
    return sent


@pytest.mark.parametrize("seconds", [5.0, 7.0])
def test_no_redirect_is_followed_once_the_time_has_passed(
    monkeypatch: pytest.MonkeyPatch,
    seconds: float,
) -> None:
    """A redirect that arrives at or after the limit starts no request."""
    sent = _redirecting(monkeypatch, seconds)

    with pytest.raises(Unreachable, match="time limit"):
        fetch("https://pypi.org/x", timeout=5)

    assert_that(sent).is_equal_to([("https://pypi.org/x", 5.0)])


def test_a_redirected_request_gets_only_the_time_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second hop does not start the timeout again."""
    sent = _redirecting(monkeypatch, 2.0)

    assert_that(fetch("https://pypi.org/x", timeout=5).body).is_equal_to("{}")
    assert_that(sent).is_equal_to(
        [("https://pypi.org/x", 5.0), ("https://pypi.org/moved", 3.0)],
    )


def test_only_https_is_fetched() -> None:
    """A plain HTTP URL is a programming error, not an outage."""
    assert_that(fetch).raises(ValueError).when_called_with("http://pypi.org/x")


def test_fetch_object_passes_headers_on() -> None:
    """The PyPI list needs its Accept header to answer JSON."""
    seen: list[Any] = []

    def fetcher(url: str, headers: Any = None, *, timeout: float = 0) -> Response:
        """Record the headers."""
        del timeout
        seen.append((url, headers))
        return Response("{}", {})

    fetch_object(fetcher, "https://pypi.org/x", {"Accept": "a"})

    assert_that(seen).is_equal_to([("https://pypi.org/x", {"Accept": "a"})])
