# SPDX-License-Identifier: MIT
"""One action asked alone: what counts as an answer, and what is said else (#2240)."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import time
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SHA = "a" * 40
OWN = "https://git.example.com"
PUBLIC = "https://github.com"
LIMIT = "gh: API rate limit exceeded for installation ID 1. (HTTP 403)"
USED = "x-ratelimit-remaining: 0"
#: gh: prints one of the answers, by a part of what is asked, and notes the question.
GH = """#!{python}
import json, sys
from pathlib import Path

here = Path(__file__).parent
with (here / "asked").open("a") as log:
    log.write(sys.argv[2] + "\\n")
for part, (code, out, err) in json.loads((here / "answers.json").read_text()).items():
    if part in sys.argv[2]:
        sys.stdout.write(out)
        sys.stderr.write(err)
        sys.exit(code)
sys.exit(9)
"""


class Hub:
    """The own server and github.com, both as stand-ins."""

    def __init__(self, module: ModuleType, root: Path) -> None:
        self.module, self.root = module, root
        self.answers: dict[str, tuple[int, str, str]] = {}
        #: What github.com answers, or the error it gives.
        self.public: object = {"sha": SHA}
        self.broken: Exception | None = None
        self.outside: list[str] = []
        #: Gets the longest wait for github.com, while that answers.
        self.meanwhile: Callable[[float], object] = float
        (root / "gh").write_text(GH.format(python=sys.executable))
        (root / "gh").chmod(0o755)
        (root / "asked").write_text("")

    def says(self, part: str, status: int, body: str, *headers: str) -> None:
        """Let the own server answer whatever has this part in its name."""
        head = "\r\n".join([f"HTTP/2.0 {status} Something", *headers])
        failed = status >= 400
        error = f"gh: a word with token=hunter2 (HTTP {status})" if failed else ""
        self.answers[part] = (int(failed), f"{head}\r\n\r\n{body}", error)

    def api(self) -> Any:
        """Return the requests of a new run."""
        (self.root / "answers.json").write_text(json.dumps(self.answers))
        return self.module.Api()

    def asked(self) -> list[str]:
        """Return what the own server was asked."""
        return (self.root / "asked").read_text().splitlines()

    def open(self, request: Any, timeout: float) -> io.BytesIO:
        """Stand in for the connection to github.com."""
        self.outside.append(request.full_url)
        self.meanwhile(timeout)
        if self.broken:
            raise self.broken
        return io.BytesIO(json.dumps(self.public).encode())


@pytest.fixture(name="hub")
def fixture_hub(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Hub:
    """Return the stand-ins; the run is on a server of its own."""
    hub = Hub(load_script("scripts/ci/lib/action_answer.py"), tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setenv("GITHUB_SERVER_URL", OWN)
    monkeypatch.setenv("GH_TOKEN", "token-of-this-run")
    monkeypatch.setattr("urllib.request.OpenerDirector.open", hub.open)
    return hub


def why(hub: Hub, name: str = "acme/tool", api: Any = None) -> str:
    """Return the code of the reason why a version has no commit."""
    with pytest.raises(hub.module.Unanswered) as caught:
        (api or hub.api()).commit(name, "v1")
    assert_that(str(caught.value)).does_not_contain("hunter2").does_not_contain("{")
    return str(caught.value.code)


@pytest.mark.parametrize(
    ("status", "headers", "code"),
    [
        (401, [], "login"),
        (403, [], "denied"),
        (403, ["x-ratelimit-remaining: 41"], "denied"),
        (403, [USED], "limit"),
        (429, [USED], "limit"),
        (429, [], "slow"),
        (403, ["retry-after: 30"], "slow"),
        (404, [], "outside"),
        (422, [], "version"),
        (500, [], "server"),
        (503, [USED], "server"),
        (302, [], "unreadable"),
    ],
)
def test_a_refusal_has_its_own_reason(
    hub: Hub, status: int, headers: list[str], code: str
) -> None:
    """And no other than a 404 leads to github.com, not even with a known action."""
    hub.says("commits", status, "", *headers)
    hub.answers["commits"] = (1, *hub.answers["commits"][1:])
    assert_that(why(hub)).is_equal_to(code)
    assert_that(hub.outside).is_empty()
    if status != 404:
        assert_that(why(hub, "actions/checkout")).is_equal_to(code)
        assert_that(hub.outside).is_empty()


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ((1, "", LIMIT), "limit"),
        ((1, "", "gh: You have exceeded a secondary rate limit"), "slow"),
        ((1, "", "gh: Not Found (HTTP 404)"), "outside"),
        ((1, "", "error connecting to git.example.com"), "network"),
        ((1, SHA, "unexpected end"), "network"),
        ((127, "", "gh: command not found"), "tool"),
        ((0, "", ""), "unreadable"),
        ((0, "null\n", ""), "unreadable"),
        ((0, SHA[:39], ""), "unreadable"),
        ((0, f"{SHA}\n{'b' * 40}\n", ""), "unreadable"),
        ((0, "<html>", ""), "unreadable"),
        ((0, f"HTTP/2.0 503 Down\n\n{SHA}", ""), "server"),
        ((1, f"HTTP/2.0 200 OK\n\n{SHA}", ""), "partial"),
        ((0, f"HTTP/2.0 200 OK\n\n{SHA}", "gh: Down (HTTP 503)"), "unreadable"),
        ((1, "", "gh: Not Found (HTTP 404), then Down (HTTP 503)"), "unreadable"),
        ((1, "HTTP/2.0 404 Not Found\n\n", "gh: Down (HTTP 503)"), "unreadable"),
        ((1, "", f"{LIMIT[:-10]}(HTTP 503)"), "server"),
    ],
)
def test_what_is_not_complete_is_no_answer(
    hub: Hub, answer: tuple[int, str, str], code: str
) -> None:
    """Also a commit that is printed by a request that failed."""
    hub.answers["commits"] = answer
    assert_that(why(hub)).is_equal_to(code)
    if code != "outside":  # and github.com is not asked in its place
        assert_that(why(hub, "actions/checkout")).is_equal_to(code)
    assert_that(hub.outside).is_empty()


def test_a_commit_is_compared_in_small_letters(hub: Hub) -> None:
    """The API and the workflow may write it in another way."""
    hub.says("commits", 200, SHA.upper() + "\n")
    assert_that(hub.api().commit("acme/tool", "v1")).is_equal_to(SHA)


@pytest.mark.parametrize(
    ("public", "code"),
    [
        (404, "missing"),
        (403, "denied"),
        (502, "server"),
        (urllib.error.URLError("no route, token=hunter2"), "network"),
        ({"sha": None}, "unreadable"),
        ([], "unreadable"),
    ],
)
def test_github_com_can_have_no_answer_either(
    hub: Hub, public: object, code: str
) -> None:
    """It was asked then, which is something else than a name that is not sent."""
    hub.says("commits", 404, "")
    if isinstance(public, int):
        public = urllib.error.HTTPError(PUBLIC, public, "", Message(), None)
    if isinstance(public, Exception):
        hub.broken = public
    hub.public = public
    assert_that(why(hub, "actions/checkout")).is_equal_to(code)
    assert_that(hub.outside).is_length(1)


def test_github_com_answers_for_a_known_action(
    hub: Hub, capsys: pytest.CaptureFixture[str]
) -> None:
    """The log says whose answer it is."""
    hub.says("commits", 404, "")
    assert_that(hub.api().commit("actions/checkout", "v4")).is_equal_to(SHA)
    assert_that(capsys.readouterr().out).contains("answered by github.com")


def test_on_github_com_a_404_is_final(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """There is no other server to ask."""
    monkeypatch.setenv("GITHUB_SERVER_URL", PUBLIC)
    hub.says("commits", 404, "")
    assert_that(why(hub, "actions/checkout")).is_equal_to("missing")
    assert_that(hub.outside).is_empty()


@pytest.mark.parametrize(
    ("used", "words", "code"),
    [("0", "", "limit"), ("", "You have exceeded a secondary rate limit", "slow")],
)
def test_a_limit_of_github_com_stops_only_requests_there(
    hub: Hub, used: str, words: str, code: str
) -> None:
    """The own server is still asked, and a name that is not sent stays one."""
    headers = Message()
    headers["X-RateLimit-Remaining"] = used
    body = io.BytesIO(words.encode())
    hub.broken = urllib.error.HTTPError(PUBLIC, 403, "", headers, body)
    hub.says("commits", 404, "")
    api = hub.api()
    for _ in range(3):
        assert_that(why(hub, "actions/checkout", api)).is_equal_to(code)
    assert_that(why(hub, "acme/tool", api)).is_equal_to("outside")
    assert_that(hub.outside).is_length(1)
    assert_that(hub.asked()).is_length(4)


def test_a_limit_in_the_body_alone_stops_the_requests(hub: Hub) -> None:
    """The words of gh need not repeat it."""
    hub.says("commits", 403, '{"message": "You have exceeded a secondary rate limit"}')
    api = hub.api()
    for _ in range(3):
        assert_that(why(hub, api=api)).is_equal_to("slow")
    assert_that(hub.asked()).is_length(1)


def test_github_com_gets_only_the_time_that_is_left(hub: Hub) -> None:
    """What comes after the end is no answer."""
    hub.says("commits", 404, "")
    api = hub.api()
    waits: list[float] = []
    hub.meanwhile = waits.append
    api.end = time.monotonic() + 20
    api.commit("actions/checkout", "v4")
    assert_that(waits[0]).is_between(1, 20)
    hub.meanwhile = lambda _: setattr(api, "end", time.monotonic())
    assert_that(why(hub, "actions/checkout", api)).is_equal_to("late")


def test_no_limit_reaches_another_run(hub: Hub) -> None:
    """Two runs at the same time have other tokens, and a new one starts afresh."""
    hub.says("commits", 403, "", USED)
    used = hub.api()
    assert_that(why(hub, api=used)).is_equal_to("limit")
    hub.says("commits", 200, SHA)
    assert_that(hub.api().commit("acme/tool", "v1")).is_equal_to(SHA)
    assert_that(why(hub, api=used)).is_equal_to("limit")
    assert_that(hub.asked()).is_length(2)


@pytest.mark.parametrize(
    ("reset", "said"),
    [
        (600, r"run this job again from \d\d:\d\d UTC"),
        (-5, "run this job again in about an hour"),
        (90_000, "run this job again in about an hour"),
        (None, "run this job again in about an hour"),
    ],
    ids=["soon", "past", "far", "no number"],
)
def test_a_time_is_said_only_when_it_can_be_true(
    hub: Hub, reset: int | None, said: str
) -> None:
    """A clock or a header can be wrong."""
    at = "soon" if reset is None else str(int(time.time()) + reset)
    hour = hub.module.reason(
        403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": at}
    )
    assert_that(str(hour)).matches(said)
    wait = "soon" if reset is None else str(reset)
    short = str(hub.module.reason(429, {"retry-after": wait}))
    assert_that(short).matches("from .* UTC" if reset == 600 else "again later")


def test_the_time_for_all_requests_has_an_end(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that hangs is given up, and after the last second nothing is asked."""
    hub.says("commits", 200, SHA)
    api = hub.api()

    def hang(command: list[str], **more: Any) -> None:
        assert_that(more["timeout"]).is_between(1, hub.module.ONE)
        raise subprocess.TimeoutExpired(command, 1)

    with monkeypatch.context() as patch:
        patch.setattr(hub.module.subprocess, "run", hang)
        assert_that(why(hub, api=api)).is_equal_to("timeout")
    api.end = time.monotonic()
    assert_that(why(hub, api=api)).is_equal_to("late")
    assert_that(hub.asked()).is_empty()


TEXT = "name: x\n"
CODED = base64.encodebytes(TEXT.encode()).decode()


@pytest.mark.parametrize(
    ("first", "second", "found"),
    [
        ((200, CODED), (404, ""), TEXT),
        ((404, ""), (200, CODED), TEXT),
        ((404, ""), (404, ""), "outside"),
        ((500, ""), (200, CODED), "server"),
        ((200, CODED[:-3]), (200, CODED), "unreadable"),
        ((200, "null"), (200, CODED), "unreadable"),
        ((200, ""), (200, CODED), "unreadable"),
    ],
)
def test_the_first_manifest_counts(
    hub: Hub, first: tuple[int, str], second: tuple[int, str], found: str
) -> None:
    """The other name is read only when the server says that this one is not there."""
    hub.says("action.yml", *first)
    hub.says("action.yaml", *second)
    files = ["action.yml", "action.yaml"]
    try:
        said = hub.api().manifest("acme/tool", SHA, files)
    except hub.module.Unanswered as error:
        said = error.code
    assert_that(said).is_equal_to(found)
