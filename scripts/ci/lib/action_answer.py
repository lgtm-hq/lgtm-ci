# SPDX-License-Identifier: MIT
"""Ask GitHub about one pinned action, and say safely why there is no answer (#2240).

``Api`` keeps what one run has learnt: after GitHub has refused a request for a limit,
nothing more is asked of what that limit counts. Nothing is kept for another run.

An answer counts only when the request succeeded, in time, and what came back is
complete. Everything about a failure is decided by its one HTTP status (``status_of``);
when there are two, nothing is known. Why there is no answer is one code of ``SAYS``.
The words of GitHub, git or gh are never shown: they can quote anything, also a secret.

The run's own server is asked through ``run-gh``, with the token of the run. Only when
it says that it has no such thing is github.com asked as well, without the token, and
only for an action this library uses itself (``github_host.action``). A server that did
not answer, or refused, is no reason for that. Whether github.com may be asked is
settled before anything else about it, such as its limit. Standard library only.
"""

from __future__ import annotations

import base64
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.error
from collections.abc import Mapping
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Any

LIB = Path(__file__).resolve().parent
for _path in (str(LIB / "github"), str(LIB)):
    if _path not in sys.path:  # python3 -I leaves them off
        sys.path.insert(0, _path)
github_host: Any = import_module("github_host")
RUN_GH: str = import_module("gh_launcher").RUN_GH

#: Why there is no answer, and what to do. ``{when}`` is a time or "later".
SAYS = {
    "missing": "no such version or repository here, or this token may not read it",
    "version": "the repository has no such version",
    # A 404 is also the answer for what the token may not see.
    "outside": "not checked: this server shows no such version or repository to this "
    "token, and its name is not sent to github.com",
    "login": "GitHub did not accept the token; check it",
    "denied": "this token may not read the repository; check its access",
    "limit": "GitHub's hourly limit is used up; run this job again {when}",
    "slow": "GitHub asks to wait; run this job again {when}",
    "server": "GitHub has a problem; run this job again later",
    "network": "GitHub was not reached; run this job again, then check the network",
    "timeout": "GitHub did not answer in time; run this job again",
    "late": "no time was left to ask; run this job again",
    "unreadable": "GitHub's answer could not be read; run this job again",
    "partial": "GitHub answered only a part; run this job again",
    "tool": "gh could not be started; install it",
    "name": "this is no name of an action on GitHub",
}
COMMIT = re.compile(r"[0-9a-fA-F]{40}")
LIMIT = re.compile(r"API rate limit (already )?exceeded", re.IGNORECASE)
SLOW = re.compile(r"secondary rate limit", re.IGNORECASE)
#: Seconds for one request, and for everything that is asked in one run.
ONE, ALL = 60, 300
#: The longest wait that is believed: an hour, and some minutes for a wrong clock.
LONGEST = 65 * 60
PUBLIC = "github.com"


class Unanswered(Exception):
    """There is no answer; ``code`` is a key of ``SAYS``."""

    def __init__(self, code: str, when: str = "later") -> None:
        super().__init__(code)
        self.code, self.when = code, when

    def __str__(self) -> str:
        """Return the sentence for the log."""
        return SAYS[self.code].format(when=self.when)


def reason(status: int, headers: Mapping[str, str], said: str = "") -> Unanswered:
    """Return why a request that failed has no answer.

    Args:
        status: The HTTP status, or 0 when nothing came back.
        headers: The headers, with names in lower case.
        said: The words of gh or GitHub; they are only searched.
    """
    refused = status in (403, 429)
    # A query is refused with 200, and gh can say a limit without any status.
    words = said if refused or status in (0, 200) else ""
    if LIMIT.search(words) or refused and headers.get("x-ratelimit-remaining") == "0":
        return Unanswered("limit", _at(headers.get("x-ratelimit-reset", ""), 0))
    if status == 429 or SLOW.search(words) or refused and "retry-after" in headers:
        return Unanswered("slow", _at(headers.get("retry-after", ""), time.time()))
    codes = {0: "network", 200: "partial", 401: "login", 403: "denied"}
    codes |= {404: "missing", 422: "version"}
    return Unanswered(codes.get(status, "server" if status >= 500 else "unreadable"))


def status_of(first: int, said: str) -> int:
    """Return the one status of a request, 0 when none is named, or -1 for several.

    Args:
        first: The status of the answer itself, or 0.
        said: The words of gh, which name it as well.
    """
    named = {int(one) for one in re.findall(r"\(HTTP ([0-9]{3})\)", said)}
    named |= {first} - {0}
    return named.pop() if len(named) == 1 else -1 if named else 0


def _at(seconds: str, start: float) -> str:
    """Return "from 12:31 UTC" for a time that can be true, otherwise "later"."""
    if not re.fullmatch(r"[0-9]{1,12}", seconds):
        return "in about an hour" if not start else "later"
    at, now = start + int(seconds), time.time()
    if not now <= at <= now + LONGEST:
        return "in about an hour" if not start else "later"
    return f"from {datetime.fromtimestamp(at + 60, timezone.utc):%H:%M} UTC"


def parted(answer: str) -> tuple[int, dict[str, str], str]:
    """Split what ``gh api --include`` prints into status, headers and body."""
    head, _, body = answer.replace("\r\n", "\n").partition("\n\n")
    first, *lines = head.split("\n")
    found = re.fullmatch(r"HTTP/[0-9.]+ ([0-9]{3})( .*)?", first)
    if not found:
        return 0, {}, answer
    pairs = (line.partition(":") for line in lines)
    return int(found[1]), {n.lower(): v.strip() for n, _, v in pairs}, body


class Api:
    """The requests of one run, and the limits it has met."""

    def __init__(self) -> None:
        self.end = time.monotonic() + ALL
        #: What is not asked any more: ``core``, ``graphql`` or ``PUBLIC``.
        self.stopped: dict[str, Unanswered] = {}

    def left(self) -> float:
        """Return the seconds the next request may take.

        Raises:
            Unanswered: When the time of the run is used up.
        """
        left = min(float(ONE), self.end - time.monotonic())
        if left <= 0:
            raise Unanswered("late")
        return left

    def _stop(self, what: str, why: Unanswered) -> None:
        """Ask nothing more of a limit that is used up, and say so once."""
        if why.code not in ("limit", "slow"):
            return
        # A wait GitHub asks for is meant for every request with this token.
        both = ("core", "graphql") if why.code == "slow" else (what,)
        for one in (PUBLIC,) if what == PUBLIC else both:
            self.stopped.setdefault(one, why)
        kind = {"core": "single requests", "graphql": "combined queries"}
        kinds = kind.get(what, "requests to github.com")
        _note(f"No more {kinds} in this run: {why}.")

    def ask(self, what: str, command: list[str]) -> tuple[str, Unanswered | None]:
        """Ask the run's own server.

        Args:
            what: The limit that counts it, ``core`` or ``graphql``.
            command: ``run-gh api`` and its arguments.

        Returns:
            The body, and why the request failed or None.

        Raises:
            Unanswered: When nothing was asked, or nothing came back in time.
        """
        if what in self.stopped:
            raise self.stopped[what]
        try:
            done = subprocess.run(
                [*command, "--include"],
                check=False,
                capture_output=True,
                timeout=self.left(),
            )
        except subprocess.TimeoutExpired as error:
            raise Unanswered("timeout") from error
        except OSError as error:
            raise Unanswered("tool") from error
        if done.returncode == 127:  # run-gh found no gh
            raise Unanswered("tool")
        self.left()
        first, headers, body = parted(done.stdout.decode("utf-8", "replace"))
        said = done.stderr.decode("utf-8", "replace")
        status = status_of(first, said)
        if done.returncode == 0 and (status == 0 or 200 <= status < 300):
            return body, None
        # The body of a refusal has GitHub's words; any other can hold somebody's file.
        why = reason(status, headers, said + body if status >= 400 else said)
        self._stop(what, why)
        return body, why

    def outside(self, endpoint: str, own: Unanswered) -> Any:
        """Return what github.com says about a public action the own server lacks.

        Raises:
            Unanswered: When it is not asked, or has no answer.
        """
        try:
            github_host.may_ask(endpoint)
        except LookupError as error:  # on github.com itself the answer was given
            raise (Unanswered("outside") if error.args else own) from error
        if PUBLIC in self.stopped:
            raise self.stopped[PUBLIC]
        try:
            answer = json.loads(github_host.public(endpoint, self.left()))
            self.left()
            return answer
        except urllib.error.HTTPError as error:
            headers = {name.lower(): value for name, value in error.headers.items()}
            why = reason(error.code, headers, _words(error))
        except ValueError as error:
            raise Unanswered("unreadable") from error
        except (OSError, http.client.HTTPException) as error:
            raise Unanswered("network") from error
        self._stop(PUBLIC, why)
        raise why

    def commit(self, name: str, tag: str) -> str:
        """Return the commit a version names.

        Raises:
            Unanswered: When nobody says it.
        """
        endpoint = f"repos/{name}/commits/{tag}"
        sha: Any
        sha, why = self.ask("core", [RUN_GH, "api", endpoint, "--jq", ".sha"])
        if why:
            if why.code != "missing":
                raise why
            said = self.outside(endpoint, why)
            sha = said.get("sha") if isinstance(said, dict) else None
            _note(f"{name}@{tag}: not found on this server, answered by {PUBLIC}")
        if not isinstance(sha, str) or not COMMIT.fullmatch(sha.strip()):
            raise Unanswered("unreadable")
        return sha.strip().lower()

    def manifest(self, name: str, sha: str, files: list[str]) -> str:
        """Return the first of these files that is there at a commit.

        Raises:
            Unanswered: When none is there, or it is not certain which one counts.
        """
        why = Unanswered("missing")
        places = [f"repos/{name}/contents/{file}?ref={sha}" for file in files]
        for place in places:
            said, failed = self.ask("core", [RUN_GH, "api", place, "--jq", ".content"])
            if not failed:
                return _text(said)
            if failed.code != "missing":
                raise failed
            why = failed
        for place in places:
            try:
                answer = self.outside(place, why)
            except Unanswered as error:
                if error.code != "missing":
                    raise
                continue
            return _text(answer.get("content") if isinstance(answer, dict) else None)
        raise why


def _note(words: str) -> None:
    """Hand a sentence of this library to the script, for the log."""
    print("note", words, sep="\t")


def _words(error: urllib.error.HTTPError) -> str:
    """Return the start of what github.com says about a failure, to search in it."""
    try:
        return error.read(10_000).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""


def _text(content: Any) -> str:
    """Return the text of a file as the API sends it.

    Raises:
        Unanswered: When it is empty or not complete.
    """
    try:
        text = base64.b64decode("".join(content.split()), validate=True).decode()
    except (AttributeError, ValueError) as error:
        raise Unanswered("unreadable") from error
    if not text.strip():
        raise Unanswered("unreadable")
    return text
