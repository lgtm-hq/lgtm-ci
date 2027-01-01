# SPDX-License-Identifier: MIT
"""Many pins are looked up with few requests, and judged as before (#2231)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/actions/validate-action-pinning.sh"
PUBLIC, OWN = "https://github.com", "https://git.example.com"
RIGHT, WRONG, OBJECT = "a" * 40, "b" * 40, "c" * 40
#: git: the tags of each address, and what was asked with which login.
GIT = """#!{python}
import json, os, sys
from pathlib import Path

here = Path(__file__).parent
known = json.loads((here / "tags.json").read_text())
words = sys.argv[1:]
if words[0] != "ls-remote":
    sys.exit("unexpected git " + " ".join(words))
login = os.environ.get("GIT_CONFIG_VALUE_0", "")
with (here / "git-asked").open("a") as log:
    log.write(json.dumps([words[1], login]) + "\\n")
if words[1] not in known:
    sys.exit("fatal: repository not found")
for ref, sha in known[words[1]].items():
    if ref in words[2:]:
        print(sha, ref, sep="\\t")
"""
#: gh: the manifests by commit and path, for a query and for a single request.
GH = """#!{python}
import base64, json, re, sys
from pathlib import Path

here = Path(__file__).parent
files = json.loads((here / "files.json").read_text())
words = sys.argv[1:]
with (here / "gh-asked").open("a") as log:
    log.write(" ".join(words)[:80] + "\\n")
refused = json.loads((here / "refused.json").read_text())
if words[1] == "graphql" and refused[0] or words[1] != "graphql" and refused[1]:
    print('{{"message": "API rate limit exceeded"}}')
    sys.exit(refused[0] if words[1] == "graphql" else refused[1])
if words[1] == "graphql":
    data = {{}}
    one = r'(a[0-9]+):repository.owner:"([^"]+)",name:"([^"]+)".([^}}]+}}}}[^}}]+)'
    for alias, owner, name, rest in re.findall(one, words[3]):
        data[alias] = {{}}
        for place, what in re.findall(r'(m[01]):object.expression:"([^"]+)"', rest):
            text = files.get(f"{{owner}}/{{name}}@{{what}}")
            blob = {{"text": text, "isTruncated": "cut" in (text or "")}}
            data[alias][place] = blob if text else None
    said = {{"data": data}} | json.loads((here / "said.json").read_text())
    for name in said.pop("omitted", []):
        del data["a0"][name]
    print("HTTP/2.0 200 OK", "", json.dumps(said), sep="\\n")
    sys.exit(json.loads((here / "ends.json").read_text()) or "errors" in said)
if words[1] in files:
    sys.exit(print(files[words[1]]))
found = re.fullmatch(r"repos/([^/]+/[^/]+)/contents/(.+)[?]ref=(.+)", words[1])
text = files.get("alone " + found[1]) if found else None
if text is None:
    sys.exit("gh: Not Found (HTTP 404)")
print(base64.b64encode(text.encode()).decode())
"""
#: In the place of python3: github.com never answers. No test asks the real one.
ALONE = """#!/bin/sh
shift
exec {python} -I -c '
import runpy, sys, urllib.request
def connect(*_, **__):
    raise OSError
urllib.request.OpenerDirector.open = connect
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' "$@"
"""
PLAIN = "name: x\nruns:\n  using: node24\n"
NESTED = "runs:\n  using: composite\n  steps:\n    - uses: acme/inner@v1\n"


class Check:
    """The pin check with stand-ins for git and gh."""

    def __init__(self, root: Path) -> None:
        self.root = root
        for name, text in (("git", GIT), ("gh", GH), ("python3", ALONE)):
            (root / name).write_text(text.format(python=sys.executable))
            (root / name).chmod(0o755)
        self.tags: dict[str, dict[str, str]] = {}
        self.files: dict[str, str] = {}
        #: What the combined query says besides the files.
        self.said: dict[str, object] = {}
        #: How gh ends after a query it has answered.
        self.ends = 0
        #: What gh says on a query and on a single request, when it is refused.
        self.refused = ["", ""]
        self.lines: list[str] = []

    def pin(self, name: str, tag: str, sha: str = RIGHT, server: str = PUBLIC) -> None:
        """Pin an action in the workflow; its tag names the right commit."""
        self.lines.append(f"      - uses: {name}@{sha} # {tag}")
        repository = "/".join(name.split("/")[:2])
        refs = self.tags.setdefault(f"{server}/{repository}", {})
        refs[f"refs/tags/{tag}"] = RIGHT
        folder = name.removeprefix(repository).lstrip("/")
        path = f"{folder}/action.yml".lstrip("/")
        self.files[f"{repository}@{sha}:{path}"] = PLAIN

    def run(self, server: str = PUBLIC) -> tuple[int, str]:
        """Run the check; return its exit code and what it said."""
        (self.root / "flows").mkdir(exist_ok=True)
        (self.root / "flows/ci.yml").write_text("\n".join(self.lines))
        (self.root / "tags.json").write_text(json.dumps(self.tags))
        (self.root / "files.json").write_text(json.dumps(self.files))
        (self.root / "said.json").write_text(json.dumps(self.said))
        (self.root / "ends.json").write_text(json.dumps(self.ends))
        (self.root / "refused.json").write_text(json.dumps(self.refused))
        for name in ("git-asked", "gh-asked"):
            (self.root / name).write_text("")
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.root),
                "LANG": "en_US.UTF-8",
                "GH_TOKEN": "token-of-this-run",
                "GITHUB_SERVER_URL": server,
                "INPUT_SCAN_PATHS": "flows",
                "INPUT_VERIFY_TAGS": "true",
                "INPUT_AUDIT_TRANSITIVE": "true",
            },
            cwd=self.root,
            check=False,
            capture_output=True,
            text=True,
        )
        return done.returncode, done.stdout + done.stderr

    def asked(self, name: str) -> list[str]:
        """Return the calls of git or gh."""
        return (self.root / f"{name}-asked").read_text().splitlines()


@pytest.fixture(name="check")
def fixture_check(tmp_path: Path) -> Check:
    """Return a check with no pins yet."""
    return Check(tmp_path)


def test_the_number_of_requests_does_not_grow_with_the_pins(check: Check) -> None:
    """Forty actions, each used twice: one query, and git once for each repository."""
    for number in range(40):
        for _ in range(2):
            check.pin(f"acme/a{number}", "v1.2.3")
    code, said = check.run()
    assert_that(code).described_as(said).is_zero()
    assert_that(said).contains("All action references follow SHA pinning")
    assert_that(check.asked("gh")).is_length(1)
    assert_that(check.asked("git")).is_length(40)


@pytest.mark.parametrize(
    ("refs", "code"),
    [
        ({"refs/tags/v1": RIGHT}, 0),
        ({"refs/tags/v1": WRONG}, 1),
        ({"refs/tags/v1": OBJECT, "refs/tags/v1^{}": RIGHT}, 0),
        ({"refs/tags/v1": RIGHT, "refs/tags/v1^{}": WRONG}, 1),
        ({"refs/heads/v1": RIGHT}, 0),
        ({"refs/heads/v1": WRONG}, 1),
        ({"refs/heads/v1": WRONG, "refs/tags/v1": RIGHT}, 0),
    ],
    ids=["tag", "moved", "annotated", "annotated-moved", "branch", "other", "both"],
)
def test_a_version_names_the_same_commit_as_for_the_api(
    check: Check, refs: dict[str, str], code: int
) -> None:
    """An annotated tag is the commit it names, and a moved tag is an error."""
    check.pin("acme/tool/sub", "v1")
    check.tags[f"{PUBLIC}/acme/tool"] = refs
    found, said = check.run()
    assert_that(found).described_as(said).is_equal_to(code)
    assert_that("pinned SHA does not match v1" in said).is_equal_to(bool(code))


def test_what_has_no_answer_is_asked_alone(check: Check) -> None:
    """And when nobody knows it, the warning is that of before."""
    check.pin("acme/known", "v1")
    check.pin("acme/gone", "v1")
    del check.tags[f"{PUBLIC}/acme/gone"]
    del check.files[f"acme/known@{RIGHT}:action.yml"]
    check.files["alone acme/known"] = NESTED
    code, said = check.run()
    assert_that(code).is_equal_to(1)
    assert_that(said).contains("acme/gone@", "could not resolve v1 via GitHub API")
    assert_that(said).contains("nested acme/inner@v1 uses mutable tag ref")
    assert_that(check.asked("gh")).is_length(3)


def test_a_manifest_from_the_query_is_read_like_any_other(check: Check) -> None:
    """Also an action.yaml in a folder, and without another request."""
    check.pin("acme/tool/sub", "v1")
    check.files = {f"acme/tool@{RIGHT}:sub/action.yaml": NESTED}
    _, said = check.run()
    assert_that(said).contains(f"acme/tool/sub@{RIGHT}: nested acme/inner@v1")
    assert_that(check.asked("gh")).is_length(1)


def test_git_asks_only_the_server_of_the_run(check: Check) -> None:
    """Github.com learns no name from git, and nothing of the token is said."""
    check.pin("acme/inside", "v1", server=OWN)
    check.pin("actions/checkout", "v4", server=PUBLIC)
    _, said = check.run(OWN)
    asked = [json.loads(line) for line in check.asked("git")]
    names = ("acme/inside", "actions/checkout")
    assert_that({address for address, _ in asked}).is_equal_to(
        {f"{OWN}/{name}" for name in names}
    )
    assert_that([login for _, login in asked if not login]).is_empty()
    assert_that(said).does_not_contain("token-of-this-run")


def test_a_tag_moved_on_the_own_server_is_an_error_when_git_is_silent(
    check: Check,
) -> None:
    """Public git still has the pinned commit, and must not stand in for the server."""
    check.pin("actions/checkout", "v4", server=PUBLIC)
    check.files["repos/actions/checkout/commits/v4"] = WRONG
    code, said = check.run(OWN)
    assert_that(code).described_as(said).is_equal_to(1)
    assert_that(said).contains(f"does not match v4; resolved {WRONG}")


@pytest.mark.parametrize(
    "said",
    [
        {"errors": [{"path": ["a0", "m0"], "message": "timeout"}]},
        {"errors": [{"path": ["a0"], "message": "x"}]},
        {"errors": [{"message": "something went wrong"}]},
        {"omitted": ["m0"]},
    ],
    ids=["the file", "the action", "anything", "left out"],
)
def test_an_answer_in_doubt_does_not_choose_the_other_manifest(
    check: Check, said: dict[str, object]
) -> None:
    """action.yaml is there and harmless; action.yml, which counts, is asked alone."""
    check.pin("acme/tool", "v1")
    del check.files[f"acme/tool@{RIGHT}:action.yml"]
    check.files[f"acme/tool@{RIGHT}:action.yaml"] = PLAIN
    check.files["alone acme/tool"] = NESTED
    check.said = said
    _, page = check.run()
    assert_that(page).contains("nested acme/inner@v1 uses mutable tag ref")


def test_an_error_about_one_action_leaves_the_others(check: Check) -> None:
    """A repository that is not there costs one more request, not all of them."""
    for number in range(5):
        check.pin(f"acme/a{number}", "v1")
    check.said = {"errors": [{"path": ["a0"], "type": "NOT_FOUND"}]}
    check.run()
    assert_that(check.asked("gh")).is_length(3)


@pytest.mark.parametrize(
    "line",
    [
        f"      - uses: --upload-pack=x/y@{RIGHT} # v1",
        f'      - uses: acme/a"b@{RIGHT} # v1',
        f"      - uses: acme/a|b@{RIGHT} # v1",
        f"      - uses: ../../x@{RIGHT} # v1",
    ],
)
def test_an_unusual_name_reaches_neither_git_nor_a_query(
    check: Check, line: str
) -> None:
    """The words come from a pull request."""
    check.lines = [line]
    check.run()
    assert_that(check.asked("git")).is_empty()
    assert_that([one for one in check.asked("gh") if "graphql" in one]).is_empty()


def test_a_manifest_that_was_cut_short_is_not_judged(check: Check) -> None:
    """It is asked alone, and the other name does not stand in for it."""
    check.pin("acme/tool", "v1")
    check.files[f"acme/tool@{RIGHT}:action.yml"] = "cut"
    check.files[f"acme/tool@{RIGHT}:action.yaml"] = PLAIN
    check.files["alone acme/tool"] = NESTED
    _, said = check.run()
    assert_that(said).contains("nested acme/inner@v1")


LIMIT = "gh: API rate limit exceeded for installation ID 1. (HTTP 403)"
ALREADY = "GraphQL: API rate limit already exceeded for user ID 1."
KINDS = ("combined queries", "single requests")


@pytest.mark.parametrize(
    ("refused", "silent", "asked"),
    [
        ([ALREADY, LIMIT], True, ["api repos/a", "api graphql"]),
        ([ALREADY, LIMIT], False, ["api graphql"]),
        (["", LIMIT], True, ["api repos/a", "api graphql", "api graphql"]),
        ([ALREADY + "\n", LIMIT + "\n"], True, ["api repos/a", "api graphql"]),
    ],
    ids=["both limits", "git knows the tags", "single requests", "line ends"],
)
def test_the_check_stops_after_a_refusal(
    check: Check, refused: list[str], silent: bool, asked: list[str]
) -> None:
    """One refusal and one line for each limit, for any number of pins."""
    for number in range(41):
        check.pin(f"acme/a{number}", "v1")
    if silent:
        check.tags = {}
    check.refused = refused
    code, said = check.run()
    # Red for a version nobody could ask about, never for a manifest alone (#2240).
    assert_that(code).described_as(said).is_equal_to(int(silent))
    assert_that([line[:11] for line in check.asked("gh")]).is_equal_to(asked)
    met = [name for name, used in zip(KINDS, refused, strict=True) if used]
    met = met if silent else met[:1]
    lines = [line for line in said.splitlines() if "No more " in line]
    names = [line.split("No more ")[1].split(" in ")[0] for line in lines]
    assert_that(names).is_equal_to(met[::-1])
    assert_that(said).contains(
        "verification warning(s)", ": could not " if refused[0] else "(could not "
    )


def test_a_refused_query_does_not_hide_a_moved_tag(check: Check) -> None:
    """A single request has a limit of its own, so the tag is still asked for."""
    check.pin("acme/tool", "v1")
    check.tags = {}
    check.files["repos/acme/tool/commits/v1"] = WRONG
    check.refused = [ALREADY, ""]
    code, said = check.run()
    assert_that(code).described_as(said).is_equal_to(1)
    assert_that(said).contains(f"does not match v1; resolved {WRONG}")


def test_an_error_is_never_shown_as_it_is(check: Check) -> None:
    """It can stand beside a secret; a wait GitHub asks for stops every request."""
    for number in range(3):
        check.pin(f"acme/a{number}", "v1")
    check.tags = {}
    check.refused = ["", "gh: You have exceeded a secondary rate limit, token=hunter2"]
    _, said = check.run()
    assert_that([line[:11] for line in check.asked("gh")]).is_equal_to(["api repos/a"])
    assert_that(said).contains("GitHub asks to wait").does_not_contain("hunter2")


@pytest.mark.parametrize("end", ["exit 3", "kill -9 $$"])
def test_a_lookup_that_ends_early_confirms_nothing(check: Check, end: str) -> None:
    """Not what it said before either: no match, no wrong pin, and no word of it."""
    said = "".join(rf"acme/a{at}@v1\t{RIGHT}\n" for at in range(2))
    text = f"printf '{said}'; echo '::error::hunter2' >&2; {end}"
    check.pin("acme/a0", "v1")
    check.pin("acme/a1", "v1", WRONG)
    other = f'case "$*" in *action_lookup*) ;; *) exec "{sys.executable}" "$@" ;; esac'
    (check.root / "python3").write_text(f"#!/bin/sh\n{other}\n{text}\n")
    (check.root / "python3").chmod(0o755)
    code, said = check.run()
    assert_that(code).is_equal_to(1)
    assert_that(said).contains("The lookup of the actions ended early")
    assert_that(said.count("v1 via GitHub API: it was not looked up")).is_equal_to(2)
    assert_that(said).does_not_contain("All action references")
    assert_that(said).does_not_contain("hunter2")
    assert_that(said).does_not_contain("does not match")


def test_bytes_that_are_no_text_do_not_end_the_lookup(check: Check) -> None:
    """One repository git fails on leaves the others, and is asked alone."""
    check.pin("acme/odd", "v1")
    check.pin("acme/tool", "v1", WRONG)
    git = (check.root / "git").read_text()
    odd = 'if "acme/odd" in words[1]:\n    sys.stderr.buffer.write(bytes([255]))\n'
    (check.root / "git").write_text(git + odd + "    sys.exit(3)\n")
    check.files["repos/acme/odd/commits/v1"] = WRONG
    code, said = check.run()
    assert_that(code).described_as(said).is_equal_to(1)
    assert_that(said).contains("2 action pinning violation(s)")


def test_a_query_that_failed_as_a_whole_is_no_answer(check: Check) -> None:
    """Its files look right, but nothing says which part went wrong."""
    check.pin("acme/tool", "v1")
    check.ends = 1
    _, said = check.run()
    assert_that(said).contains("could not fetch composite action manifest")
    assert_that(said).does_not_contain("All action references")


def test_two_answers_of_git_for_one_tag_are_none(check: Check) -> None:
    """The tag is asked alone then, and the pin that is wrong is found."""
    check.pin("acme/tool", "v1")
    git = (check.root / "git").read_text()
    twice = f'print("{RIGHT}", "refs/tags/v1", sep="\\t")\n'
    twice += f'print("{WRONG}", "refs/tags/v1", sep="\\t")\n'
    (check.root / "git").write_text(git + twice)
    check.files["repos/acme/tool/commits/v1"] = WRONG
    code, said = check.run()
    assert_that(code).described_as(said).is_equal_to(1)
