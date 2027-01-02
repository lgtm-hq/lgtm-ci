# SPDX-License-Identifier: MIT
"""The pin check is green only when every version it asked about has an answer (#2240).

Most tests run the real script with a stand-in for git and gh: git knows no tag, and gh
gives the answer a test wrote for a version, or an error.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/actions/validate-action-pinning.sh"
sys.path.insert(0, str(ROOT / "scripts/ci/lib"))
pins: Any = import_module("report.pins")
place: Any = import_module("report.place")
RIGHT, WRONG = "a" * 40, "b" * 40
GONE = "HTTP/2.0 404 Not Found\n\n{}"
BROKEN = "HTTP/2.0 502 Bad Gateway\n\n<html>hunter2</html>"
GH = """#!{python}
import json, sys
from pathlib import Path

here = Path(__file__).parent
words = " ".join(sys.argv[1:])
with (here / "asked").open("a") as log:
    log.write(words + "\\n")
for part, text in json.loads((here / "answers.json").read_text()).items():
    if part in words:
        print(text)
        sys.exit(text.startswith("HTTP/"))
sys.exit("gh: Not Found (HTTP 404)")
"""


class Run:
    """One run of the check."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "bin").mkdir()
        (root / "flows").mkdir()
        self.program("git", "#!/bin/sh\nexit 128\n")
        self.program("gh", GH.format(python=sys.executable))
        self.code, self.said, self.page = -1, "", ""
        self.outputs: dict[str, str] = {}

    def program(self, name: str, text: str) -> None:
        """Put a program on the path of the check."""
        (self.root / "bin" / name).write_text(text)
        (self.root / "bin" / name).chmod(0o755)

    def check(
        self, flow: str, answers: dict[str, str] | None = None, **env: str
    ) -> Run:
        """Run the check on one workflow."""
        (self.root / "flows/ci.yml").write_text(flow)
        (self.root / "bin/answers.json").write_text(json.dumps(answers or {}))
        for name in ("output", "page", "bin/asked"):
            (self.root / name).write_text("")
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.root),
                "LANG": "en_US.UTF-8",
                "GH_TOKEN": "token-of-this-run",
                "GITHUB_SERVER_URL": "https://github.com",
                "GITHUB_OUTPUT": str(self.root / "output"),
                "GITHUB_STEP_SUMMARY": str(self.root / "page"),
                "INPUT_SCAN_PATHS": "flows",
                "INPUT_VERIFY_TAGS": "true",
                **env,
            },
            cwd=self.root,
            check=False,
            capture_output=True,
            text=True,
        )
        self.code, self.said = done.returncode, done.stdout + done.stderr
        self.page = (self.root / "page").read_text("utf-8")
        lines = (self.root / "output").read_text().splitlines()
        self.outputs = dict(line.split("=", 1) for line in lines)
        return self

    def asked(self) -> int:
        """Return how often gh was called."""
        return len((self.root / "bin/asked").read_text().splitlines())


@pytest.fixture(name="run")
def fixture_run(tmp_path: Path) -> Run:
    """Return a run that has not started."""
    return Run(tmp_path)


def _pin(name: str, sha: str = RIGHT, tag: str = "v1") -> str:
    return f"      - uses: {name}@{sha} # {tag}\n"


def _counts(run: Run) -> list[str]:
    """Return the counts as offenders and warnings."""
    return [run.outputs["offenders"], run.outputs["warnings"]]


def test_every_place_is_counted_once_and_the_worst_comes_first(run: Run) -> None:
    """Five versions asked, three checked: two right and one wrong; two open."""
    flow = _pin("acme/a") * 2 + _pin("acme/a", WRONG) + _pin("acme/off") * 2
    flow += "      - uses: acme/plain@main\n"
    answers = {"acme/a/commits/v1": RIGHT, "acme/off/commits/v1": BROKEN}
    run.check(flow, answers)
    assert_that(run.code).described_as(run.said).is_equal_to(1)
    assert_that(_counts(run)).is_equal_to(["2", "2"])
    for shown in ("Versions requested: 5", "Checked: 3 (2 right, 1 wrong)"):
        assert_that(run.said).contains(shown)
    for shown in ("No answer: 2", "Lines that break the rules: 1"):
        assert_that(run.said).contains(shown)
    # Each place has its own line, also when the version is asked for once.
    for text in (run.said, run.page):
        places = [int(at) for at in re.findall(r"flows/ci\.yml:([0-9]+)", text)]
        assert_that(places).is_equal_to([6, 3, 4, 5])
    assert_that(run.page).contains("2 pins are wrong", "2 of 5 versions could not be")
    assert_that(run.said).contains("::error title=📌 Pinned actions::2 pins are wrong.")
    assert_that(run.said + run.page).does_not_contain("hunter2")
    assert_that(run.asked()).is_equal_to(2)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (BROKEN, "GitHub has a problem"),
        (GONE, "no such version or repository here, or this token may not read it"),
        ("HTTP/2.0 401 Unauthorized\n\n", "GitHub did not accept the token"),
        ("HTTP/2.0 403 Forbidden\n\n", "this token may not read the repository"),
        ("HTTP/2.0 422 Unprocessable\n\n", "the repository has no such version"),
        ("HTTP/2.0 429 Too Many\n\n", "GitHub asks to wait"),
        ("null", "could not be read"),
        (RIGHT[:12], "could not be read"),
    ],
)
def test_a_version_without_an_answer_is_red_and_says_why(
    run: Run, answer: str, why: str
) -> None:
    """A pin that looks right is not confirmed; one that only advises stays green."""
    run.check(_pin("acme/a"), {"acme/a/commits": answer})
    assert_that(run.code).described_as(run.said).is_equal_to(1)
    assert_that(run.said).contains(why, "The check is not complete")
    assert_that(run.page).contains("[!CAUTION]", why)
    assert_that(_counts(run)).is_equal_to(["0", "1"])
    run.check(_pin("acme/a"), {"acme/a/commits": answer}, INPUT_ENFORCE="false")
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.page).contains("[!WARNING]", why, "The check is not complete")
    assert_that(run.page).contains("This check only advises and does not fail")
    assert_that(run.said).does_not_contain("::error")
    assert_that(_counts(run)).is_equal_to(["0", "1"])


def test_what_the_own_server_lacks_and_is_not_asked_elsewhere_is_no_error(
    run: Run,
) -> None:
    """It is counted on its own and not as checked; a refusal there is red."""
    own = "https://git.example.com"
    flow = _pin("acme/a") + _pin("acme/private")
    run.check(flow, {"acme/a/commits": RIGHT}, GITHUB_SERVER_URL=own)
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.said).contains("Checked: 1 (1 right, 0 wrong)", "No answer: 0")
    assert_that(run.said).contains("Not asked about: 1", "The check is not complete")
    assert_that(run.said).does_not_contain("All action references")
    assert_that(run.page).contains("[!WARNING]", "1 version was not asked about")
    assert_that(_counts(run)).is_equal_to(["0", "1"])
    answers = {"acme/a/commits": RIGHT, "acme/private": "HTTP/2.0 403 Forbidden\n\n"}
    run.check(flow, answers, GITHUB_SERVER_URL=own)
    assert_that(run.code).described_as(run.said).is_equal_to(1)


def test_the_look_into_composite_actions_alone_is_never_red(run: Run) -> None:
    """Also when no manifest could be read."""
    answers = {"acme/a/commits": RIGHT, "graphql": BROKEN, "contents": BROKEN}
    run.check(_pin("acme/a"), answers, INPUT_AUDIT_TRANSITIVE="true")
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.page).contains("[!TIP]", "could not fetch composite action")
    assert_that(run.page).contains("1 version matches its commit")
    assert_that(_counts(run)).is_equal_to(["0", "1"])


def test_without_verification_nothing_is_called_checked(run: Run) -> None:
    """No request, no match, and still the rule for the line itself."""
    run.check(_pin("acme/a", WRONG), INPUT_VERIFY_TAGS="false")
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.said).contains("Verification is disabled", "No pin breaks the rule")
    assert_that(run.said + run.page).does_not_contain("match")
    assert_that(run.said + run.page).does_not_contain("Checked")
    run.check(f"      - uses: acme/a@{WRONG}\n", INPUT_VERIFY_TAGS="false")
    assert_that(run.code).is_equal_to(1)
    assert_that(run.asked()).is_zero()


@pytest.mark.parametrize("name", ["ENFORCE", "VERIFY_TAGS", "AUDIT_TRANSITIVE"])
@pytest.mark.parametrize("value", ["True", "yes", "off", ""])
def test_a_misspelled_switch_turns_nothing_off(run: Run, name: str, value: str) -> None:
    """The check is red before it looks at a file, and names the switch."""
    run.check(_pin("acme/a"), {"acme/a": RIGHT}, **{f"INPUT_{name}": value})
    assert_that(run.code).described_as(run.said).is_equal_to(2)
    assert_that(run.said).contains(f"INPUT_{name} must be true or false, not '{value}'")
    assert_that(run.asked()).is_zero()


def test_a_folder_named_twice_is_read_once_and_none_is_no_success(run: Run) -> None:
    """Also when one folder lies in the other; no file means nothing was checked."""
    answers = {"acme/a/commits": RIGHT}
    twice = "flows ./flows . flows/"
    run.check(_pin("acme/a"), answers, INPUT_SCAN_PATHS=twice)
    assert_that(run.said).contains("Versions requested: 1", "Workflow files: 1")
    run.check(_pin("acme/a"), answers, INPUT_SCAN_PATHS="bin nowhere")
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.page).contains("[!WARNING]", "No workflow files found")
    assert_that(run.said).does_not_contain("match")
    assert_that(run.said).does_not_contain("All action references")
    assert_that(_counts(run)).is_equal_to(["0", "0"])


def test_a_list_that_was_cut_short_is_an_error(tmp_path: Path) -> None:
    """A place that got lost must not look like one that is right."""
    whole = "match\0a.yml:1\0acme/a@1\0v1\0said\0"
    script = ROOT / "scripts/ci/actions/report_action_pins.py"
    env = {"INPUT_ENFORCE": "true", "INPUT_VERIFY_TAGS": "true"}
    audit = "audit\0\0acme/a@1\0\0said\0"
    for text, code in (
        (whole + audit, 0),
        (whole + audit[:-1], 2),
        (whole + audit + "open\0b.yml:1\0", 2),
        # Whole findings, but not as many as the script has made.
        ("", 2),
        (whole, 2),
        (audit, 2),
        (whole + whole, 2),
    ):
        (tmp_path / "found").write_text(text)
        command = [sys.executable, "-I", str(script), str(tmp_path / "found")]
        command += ["1", "1", "1"]
        done = subprocess.run(command, env=env, check=False, capture_output=True)
        assert_that(done.returncode).is_equal_to(code)


def test_a_finding_lost_before_the_report_is_an_error(run: Run) -> None:
    """An empty list is no scan without findings; the script knows how many it made."""
    lose = 'case "$*" in *report_action_pins*) : >"$3" ;; esac'
    run.program("python3", f'#!/bin/sh\n{lose}\nexec "{sys.executable}" "$@"\n')
    for flow, answer in ((_pin("acme/a"), BROKEN), ("  - uses: acme/a@main\n", RIGHT)):
        run.check(flow, {"acme/a/commits": answer})
        assert_that(run.code).described_as(run.said).is_equal_to(2)
        assert_that(run.said).contains("The list of what was found is not complete")
        assert_that(run.outputs).is_empty()


def test_hundreds_of_places_fit_and_no_name_can_act() -> None:
    """The page keeps its limit, the counts and the first places."""
    evil = "a|b\n::error::x\n<img src=x>@someone.yml:1"
    found = [pins.Finding(pins.Kind.WRONG, evil, "acme/a@1", "v1", WRONG)]
    for kind in (pins.Kind.OPEN, pins.Kind.AUDIT):
        found += [
            pins.Finding(kind, f"flows/{at}.yml:1", "acme/b" * 9, "v1", "why " * 9)
            for at in range(900)
        ]
    scan = pins.Scan(tuple(found), 900, enforce=True, verify=True)
    page = place.body(pins.message(scan))
    assert_that(len(page.encode())).is_less_than_or_equal_to(place.LIMIT)
    assert_that(page).contains("1 pin is wrong", "900 of 901 versions", "Shortened")
    # Every name is code in one line, so nothing in it can act.
    assert_that(page).contains("| `flows/0.yml:1` |")
    assert_that(page).contains(r"| `a\|b ::error::x <img src=x>@someone.yml:1` |")
    lines = [place.log_line(line) for line in pins.lines(scan)]
    assert_that(lines).is_length(1803)
    assert_that(
        [one for one in lines if one.startswith("::") or "\n" in one]
    ).is_empty()


@pytest.mark.parametrize("name", ["\n/ci.yml", "x|y.yml", "a\nb.yml", "|v9|.yml"])
def test_the_name_of_a_file_never_changes_what_is_asked(run: Run, name: str) -> None:
    """Each file is read, its place is shown, and the version in it is compared."""
    (run.root / "flows" / name).parent.mkdir(exist_ok=True)
    (run.root / "flows" / name).write_text(_pin("acme/b"))
    answers = {"acme/a/commits/v1": RIGHT, "acme/b/commits/v1": RIGHT}
    run.check(_pin("acme/a"), answers)
    assert_that(run.code).described_as(run.said).is_zero()
    assert_that(run.said).contains("Checked: 2 (2 right, 0 wrong)", "files: 2")
    run.check(_pin("acme/a"), {"acme/a/commits/v1": RIGHT, "acme/b/commits": WRONG})
    assert_that(run.code).is_equal_to(1)
    assert_that(run.said).contains("yml:1: acme/b@aaaa", "Checked: 2 (1 right, 1 wro")


def test_a_list_of_files_that_broke_off_is_an_error(run: Run) -> None:
    """What was listed before is no whole scan, and no reading hangs on another tool."""
    answers = {"acme/a/commits": RIGHT}
    run.program("sed", "#!/bin/sh\nexit 1\n")
    run.check(_pin("acme/a"), answers)
    assert_that(run.said).contains("Versions requested: 1")
    run.program("find", "#!/bin/sh\nprintf 'flows/ci.yml\\0'\nexit 1\n")
    run.check(_pin("acme/a"), answers)
    assert_that(run.code).described_as(run.said).is_equal_to(2)
    assert_that(run.said).contains("could not list every file in flows")
    assert_that(run.said).does_not_contain("match")


def test_a_malformed_manifest_does_not_cost_the_match(run: Run) -> None:
    """The file is asked for alone; the audit only warns."""
    for blob in ('"not a blob"', "{}", '{"text": 7, "isTruncated": false}', "[1]"):
        query = f'{{"data": {{"a0": {{"m0": {blob}, "m1": null}}}}}}'
        answers = {"acme/a/commits": RIGHT, "graphql": query}
        run.check(_pin("acme/a"), answers, INPUT_AUDIT_TRANSITIVE="true")
        assert_that(run.code).described_as(run.said).is_zero()
        assert_that(run.said).contains("Checked: 1 (1 right, 0 wrong)")
        assert_that(_counts(run)).is_equal_to(["0", "1"])
        assert_that((run.root / "bin/asked").read_text()).contains("contents/action.y")


def test_a_file_named_like_a_reason_is_no_answer(run: Run) -> None:
    """Only a commit counts for a version."""
    answers = {"acme/a/commits": "HTTP/2.0 422 Unprocessable\n\n"}
    (run.root / "!version the repository has no such version").write_text(RIGHT)
    run.check(_pin("acme/a"), answers)
    assert_that(_counts(run)).described_as(run.said).is_equal_to(["0", "1"])
    assert_that(run.said).contains("No answer: 1", "Checked: 0")


def test_a_page_that_cannot_be_written_changes_nothing_else(run: Run) -> None:
    """The log has everything, and no file of another step gets the message."""
    other = run.root / "other"
    other.write_text("mine")
    for answer, enforce, code in (
        (RIGHT, "true", 0),
        (BROKEN, "false", 0),
        (BROKEN, "true", 1),
    ):
        run.check(
            _pin("acme/a"),
            {"acme/a/commits": answer},
            INPUT_ENFORCE=enforce,
            GITHUB_STEP_SUMMARY=str(run.root),
            MESSAGE_FILE=str(other),
        )
        assert_that(run.code).described_as(run.said).is_equal_to(code)
        assert_that(run.said).contains("page of this run could not", "requested: 1")
        assert_that(run.said).does_not_contain("Traceback")
        assert_that("::error" in run.said).is_equal_to(bool(code))
    assert_that(other.read_text()).is_equal_to("mine")


def test_the_only_place_of_a_kind_stays_on_a_short_page() -> None:
    """Many wrong pins do not push out the one without an answer."""
    wrong = [
        pins.Finding(pins.Kind.WRONG, f"flows/{at}.yml:1", "acme/b" * 30, "v1", WRONG)
        for at in range(400)
    ]
    lone = pins.Finding(pins.Kind.OPEN, "flows/lone.yml:7", "acme/a@1", "v1", "why")
    scan = pins.Scan((*wrong, lone), 400, enforce=True, verify=True)
    for limit in (place.LIMIT, 9_000):
        page = place.body(pins.message(scan), limit)
        assert_that(page).contains("flows/lone.yml:7", "flows/0.yml:1", "Shortened")


@pytest.mark.parametrize(
    ("kinds", "verify", "times"),
    [
        (["WRONG", "MATCH"], True, 0),
        (["LOCAL"], True, 1),
        (["WRONG", "LOCAL", "OPEN", "OUTSIDE"], True, 1),
        (["LOCAL"], False, 1),
        ([], False, 1),
        (["MATCH", "AUDIT"], True, 0),
    ],
)
def test_what_was_not_compared_is_said_once(
    kinds: list[str], verify: bool, times: int
) -> None:
    """Also when the check only advises; what was compared is not called incomplete."""
    found = [pins.Finding(pins.Kind[kind], "a.yml:1", "a/b@1", "v1") for kind in kinds]
    scan = pins.Scan(tuple(found), 1, enforce=False, verify=verify)
    said = place.body(pins.message(scan))
    assert_that(said.count("The check is not complete")).is_equal_to(times)
    assert_that(said.count("only advises and does not fail")).is_equal_to(1)


def test_one_pin_is_one_pin(run: Run) -> None:
    """And the step says where to look."""
    run.check(_pin("acme/a"), {"acme/a/commits": BROKEN})
    assert_that(run.page).contains("One version could not be checked")
    assert_that(run.page).contains("Follow the instructions next to each unchecked pin")


def test_renamed_copy_tooling_ref_verifies_against_called_repo(run: Run) -> None:
    """Literal tooling-ref checks the called renamed copy, regardless of key order."""
    wf = f"acme/my-ci/.github/workflows/reusable-test.yml@{RIGHT} # v1.2.3"
    ref = f"tooling-ref: {RIGHT} # v1.2.3"
    flows = (
        f"jobs:\n  ci:\n    uses: {wf}\n    with:\n      {ref}\n",
        f"jobs:\n  ci:\n    with:\n      {ref}\n    uses: {wf}\n",
    )
    for flow in flows:
        run.check(
            flow,
            {
                "acme/my-ci/commits": RIGHT,
                "lgtm-hq/lgtm-ci/commits": GONE,
            },
        )
        assert_that(run.code).described_as(run.said).is_equal_to(0)
        assert_that(_counts(run)).is_equal_to(["0", "0"])
        assert_that(run.said).contains("Checked: 2 (2 right, 0 wrong)")

        run.check(
            flow,
            {
                "acme/my-ci/commits": WRONG,
                "lgtm-hq/lgtm-ci/commits": RIGHT,
            },
        )
        assert_that(run.code).described_as(run.said).is_equal_to(1)
        assert_that(run.page).contains("acme/my-ci")

    four_space = (
        "jobs:\n"
        "    first:\n"
        f"        uses: {wf}\n"
        "        with:\n"
        f"            tooling-ref: {RIGHT} # v1.2.3\n"
        "    second:\n"
        f"        uses: beta/other-ci/.github/workflows/run.yml@{WRONG} # v2.0.0\n"
        "        with:\n"
        f"            tooling-ref: {WRONG} # v2.0.0\n"
    )
    run.check(
        four_space,
        {
            "acme/my-ci/commits": RIGHT,
            "beta/other-ci/commits": WRONG,
            "lgtm-hq/lgtm-ci/commits": GONE,
        },
    )
    assert_that(run.code).described_as(run.said).is_equal_to(0)
    assert_that(run.said).contains("Checked: 4 (4 right, 0 wrong)")
