# SPDX-License-Identifier: MIT
"""Every call goes to the server of the run, with the token of the run (#2183)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from assertpy import assert_that
from gh_recorder import Recorder

ROOT = Path(__file__).resolve().parents[2]
CI = ROOT / "scripts/ci"
BASH_UNDER_TEST = "scripts/ci/lib/github/run-gh"
RUN_GH = str(ROOT / BASH_UNDER_TEST)
RUN, MACHINE = "token-of-this-run", "token-of-the-machine"
SHA = "a" * 40
SERVERS = ("https://github.com", "https://acme.ghe.com", "https://git.example.com")


@pytest.fixture(name="gh")
def fixture_gh(tmp_path: Path) -> Recorder:
    """Return the stand-in for ``gh``."""
    return Recorder(tmp_path)


@pytest.fixture(name="host")
def fixture_host(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Return the module for requests without ``gh``."""
    return load_script("scripts/ci/lib/github_host.py")


@pytest.mark.parametrize("server", SERVERS)
@pytest.mark.parametrize("variable", ["GH_TOKEN", "GITHUB_TOKEN"])
def test_the_launcher_sets_server_and_token_for_one_call(
    gh: Recorder, server: str, variable: str
) -> None:
    """Whatever the machine has; the words are handed on as they are."""
    words = ["pr", "view", "--json", "a b", "--", "-R", "x.example/o/r", ""]
    env = {variable: RUN, "GITHUB_SERVER_URL": server, "GH_ENTERPRISE_TOKEN": MACHINE}
    calls = gh.run(RUN_GH, *words[:4], **env)
    assert_that(calls).is_length(1)
    assert_that(calls[0][:2]).is_equal_to((server.removeprefix("https://"), RUN))
    assert_that(gh.run(RUN_GH, *words, **env)[0].words).is_equal_to(words)


@pytest.mark.parametrize("server", ["", "https://github.com", "https://github.com/"])
def test_on_github_com_and_at_a_terminal_nothing_is_touched(
    gh: Recorder, server: str
) -> None:
    """``gh`` gets each variable as the caller has it, a server in GH_REPO too."""
    env = {"GH_TOKEN": RUN, "GH_ENTERPRISE_TOKEN": MACHINE, "GH_REPO": "x.example/p/q"}
    env |= {"GITHUB_REPOSITORY": "o/r"}
    env |= {"GITHUB_SERVER_URL": server} if server else {"GH_HOST": "mine.example"}
    before = gh.run("gh", "pr", "view", "1", **env)[0]
    after = gh.run(RUN_GH, "pr", "view", "1", **env)[0]
    own = {"_", "SHLVL", "PWD", "OLDPWD", "__CF_USER_TEXT_ENCODING"}  # of the shell
    assert_that({k: v for k, v in after.env.items() if k not in own}).is_equal_to(
        {k: v for k, v in before.env.items() if k not in own}
    )
    assert_that(after[:3]).is_equal_to(before[:3])


@pytest.mark.parametrize("server", SERVERS)
@pytest.mark.parametrize("script", ["delete-run-pages-artifacts", "verify-attestation"])
def test_the_server_of_the_run_wins_over_a_variable_of_the_job(
    gh: Recorder, tmp_path: Path, script: str, server: str
) -> None:
    """A ``GH_HOST`` of the job would get the token of the run."""
    env = {"GITHUB_SERVER_URL": server, "GH_HOST": "job.example", "GH_TOKEN": RUN}
    env |= {"GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "1", "OWNER": "o"}
    env |= {"STEP": "verify", "TARGET": "oci://x.example/i", "TARGET_TYPE": "image"}
    env |= {"RUNNER_TEMP": str(tmp_path)}
    calls = gh.run("bash", str(ROOT / f"scripts/ci/actions/{script}.sh"), **env)
    assert_that(calls).is_not_empty()
    assert_that({call[:2] for call in calls}).is_equal_to(
        {(server.removeprefix("https://"), RUN)}
    )


@pytest.mark.parametrize("server", SERVERS[1:])
def test_without_a_token_of_the_run_there_is_none(gh: Recorder, server: str) -> None:
    """``gh`` then fails; it does not become the machine."""
    env = {"GH_ENTERPRISE_TOKEN": MACHINE, "GITHUB_ENTERPRISE_TOKEN": MACHINE}
    calls = gh.run(RUN_GH, "api", "x", GITHUB_SERVER_URL=server, **env)
    assert_that(calls[0].token).is_empty()


@pytest.mark.parametrize(
    "env",
    [
        {"GITHUB_SERVER_URL": "http://git.example.com"},
        {"GITHUB_SERVER_URL": "https://u@git.example.com"},
        {"GITHUB_SERVER_URL": "https://git.example.com/x"},
        {"GITHUB_SERVER_URL": "github.com"},
        {"GITHUB_SERVER_URL": SERVERS[1], "GH_REPO": "x.example/o/r"},
    ],
)
def test_a_server_nobody_understands_starts_nothing(
    gh: Recorder, env: dict[str, str]
) -> None:
    """``gh`` would ask github.com, or the other server, with the token."""
    assert_that(gh.run(RUN_GH, "api", "x", GH_TOKEN=RUN, **env)).is_empty()
    assert_that(gh.code).is_equal_to(1)
    assert_that(gh.said).contains("::error title=GitHub server::")


def test_the_launcher_becomes_gh(gh: Recorder, tmp_path: Path) -> None:
    """A time limit, a signal and the exit code are those of ``gh`` itself."""
    gh.program("gh", "#!/bin/sh\necho $$; echo $PPID; cat; exit 19\n")
    env = gh.base | {"GITHUB_SERVER_URL": SERVERS[2]}
    with subprocess.Popen([RUN_GH], env=env, stdin=-1, stdout=-1) as process:
        said, _ = process.communicate(b"input")
    lines = said.decode().splitlines()
    assert_that(lines[0]).is_equal_to(str(process.pid))
    assert_that([lines[2], process.returncode]).is_equal_to(["input", 19])
    # A folder with Bash alone: GitHub's runners have gh in /usr/bin.
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / "bash").symlink_to(shutil.which("bash") or "/bin/bash")
    done = subprocess.run(
        [RUN_GH, "api"], env={"PATH": str(alone)}, check=False, capture_output=True
    )
    assert_that(done.returncode).is_equal_to(127)


def test_python_without_gh_gets_the_error_of_a_program_that_is_not_there(
    load_script: Callable[[str], ModuleType], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request that was never sent may be sent again; exit 127 would not say so."""
    monkeypatch.setenv("PATH", "/nowhere")
    scan = load_script("scripts/ci/maintenance/duplication_scan.py")
    client = scan.GitHub.__new__(scan.GitHub)
    client.source_token = client.write_token = ""
    with pytest.raises(scan.GitHubNotSentError):
        client.api("repos/o/r")
    pins = load_script("scripts/ci/release/tool_pin_api.py")
    with pytest.raises(FileNotFoundError, match="gh"):
        pins.gh_api("x")
    with pytest.raises(FileNotFoundError, match="gh"):
        pins.gh([pins.RUN_GH, "pr"])


@pytest.mark.parametrize("server", SERVERS)
def test_an_image_attestation_reaches_gh(gh: Recorder, server: str) -> None:
    """``oci://`` is an artifact, not a server for the token."""
    image = "oci://ghcr.io/o/sample@sha256:" + "b" * 64
    env = {"STEP": "verify", "TARGET_TYPE": "image", "OWNER": "o", "TARGET": image}
    env |= {"SUBJECT_PATH": image, "SUBJECT_NAME": image, "RUNNER_TEMP": str(gh.folder)}
    env |= {"GH_TOKEN": RUN, "GITHUB_SERVER_URL": server}
    calls = gh.run("bash", str(CI / "actions/verify-attestation.sh"), **env)
    assert_that(calls).described_as(gh.said).is_length(1)
    assert_that(calls[0].words[:2]).is_equal_to(["attestation", "verify"])
    assert_that(gh.code).is_equal_to(0)


@pytest.mark.parametrize("server", SERVERS)
def test_a_program_of_the_caller_sees_nothing_of_this(
    gh: Recorder, server: str
) -> None:
    """Loading the libraries leaves PATH, server and token variables alone."""
    env = {"GH_REPO": "p/q", "GITHUB_SERVER_URL": server, "GH_TOKEN": RUN}
    text = 'env -0 >before; source "$0"; source "$1"; env -0 >after'
    files = [str(CI / "lib/github.sh"), str(CI / "lib/github/tracking_issue.sh")]
    gh.run("bash", "-c", text, *files, **env)
    before, after = (
        set((gh.folder / name).read_text().split("\0")) for name in ("before", "after")
    )
    changed = {row.partition("=")[0] for row in before ^ after}
    assert_that({n for n in changed if re.match(r"PATH$|GH_|GITHUB_", n)}).is_empty()


@pytest.mark.parametrize(
    ("server", "api"),
    [
        ("", "https://api.github.com"),
        ("https://github.com/", "https://api.github.com"),
        ("https://acme.ghe.com", "https://api.acme.ghe.com"),
        ("https://git.example.com", "https://git.example.com/api/v3"),
    ],
)
def test_the_address_of_the_api(
    host: ModuleType, monkeypatch: pytest.MonkeyPatch, server: str, api: str
) -> None:
    """At a terminal it is that of github.com."""
    monkeypatch.setenv("GITHUB_SERVER_URL", server)
    assert_that(host.api_url()).is_equal_to(api)
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://x.example/y")
    with pytest.raises(ValueError, match="GITHUB_SERVER_URL"):
        host.api_url()


#: In the place of python3: github.com as everybody sees it. No test asks the real one.
OUTSIDE = """#!/bin/sh
case "$2" in */github_host.py | */action_lookup.py) ;; *) exec PYTHON "$@" ;; esac
exec PYTHON -c '
import io, json, os, runpy, sys, urllib.request
def connect(self, request, *args, **options):
    with open("public", "a") as asked:
        asked.write(request.full_url + " " + str(dict(request.header_items())) + "\\n")
    answers = json.loads(os.environ["OUTSIDE"])
    found = next(v for k, v in answers.items() if k in request.full_url)
    return io.BytesIO(json.dumps(found).encode())
urllib.request.OpenerDirector.open = connect
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' "$2" "$3" "$4"
"""


@pytest.mark.parametrize("name", ["actions/checkout", "docker/unlisted", "a/b"])
@pytest.mark.parametrize("known", [True, False], ids=["there", "not there"])
@pytest.mark.parametrize("server", SERVERS)
def test_an_action_is_looked_for_as_a_runner_does(
    gh: Recorder, server: str, known: bool, name: str
) -> None:
    """The own server, then github.com without the token for an action we use."""
    gh.program("python3", OUTSIDE.replace("PYTHON", sys.executable))
    (gh.folder / "workflows").mkdir()
    flow = f"      - uses: {name}/sub@{SHA} # v1.2.3\n"
    (gh.folder / "workflows/a.yml").write_text(flow)
    env = {"INPUT_SCAN_PATHS": "workflows", "INPUT_VERIFY_TAGS": "true"}
    gh.program("git", "#!/bin/sh\nexit 128\n")  # it asks no real server
    # The real gh prints the body of an error on its standard output.
    env |= {"ANSWER": SHA if known else 'HTTP/2.0 404 Not Found\n\n{"sha": null}'}
    env |= {"GH_EXIT": "0" if known else "1", "GH_TOKEN": RUN}
    env |= {"OUTSIDE": json.dumps({"commits": {"sha": SHA}})}
    script = str(CI / "actions/validate-action-pinning.sh")
    calls = gh.run("bash", script, **env, GITHUB_SERVER_URL=server)
    assert_that([c[:2] for c in calls]).is_equal_to([(server[8:], RUN)])
    asked = gh.folder / "public"
    then = not known and server != SERVERS[0] and name == "actions/checkout"
    assert_that(asked.exists()).is_equal_to(then)
    if then:
        assert_that(asked.read_text()).contains(f"repos/{name}/commits/v1.2.3")
        assert_that(asked.read_text()).does_not_contain(RUN)
    # Red without an answer; not for a name that is not sent to github.com (#2240).
    silent = not known and not then and server == SERVERS[0]
    assert_that(gh.code).described_as(gh.said).is_equal_to(int(silent))
    assert_that("could not resolve v1.2.3" in gh.said).is_not_equal_to(known or then)
    private = not known and server != SERVERS[0] and not then
    message = "and its name is not sent to github.com"
    assert_that(message in gh.said).is_equal_to(private)
    assert_that("answered by github.com" in gh.said).is_equal_to(then)


def test_the_public_actions_are_those_this_library_pins(host: ModuleType) -> None:
    """Exactly these repositories, not everything of their owners."""
    pinned = {
        name.lower()
        for path in (ROOT / ".github").rglob("*.yml")
        for name in re.findall(
            r"^\s*(?:- )?uses: ([\w-][\w.-]*/[\w.-]+)[/@]",
            path.read_text("utf-8"),
            re.M,
        )
    }
    assert_that(set(host.ACTIONS)).is_equal_to(pinned)


@pytest.mark.parametrize("server", ["", *SERVERS])
def test_the_store_check_reads_github_com_and_its_own_issues(
    gh: Recorder, server: str
) -> None:
    """The release and its proofs are public; the issue is where the run is."""
    gh.program("python3", OUTSIDE.replace("PYTHON", sys.executable))
    digest = "sha256:" + "b" * 64
    release = {"tag_name": "v1", "assets": [{"name": "a", "digest": digest}]}
    store = "https://tmaproduction.blob.core.windows.net/x?sig=y"
    proofs = {"attestations": [{"bundle_url": store}]}
    env = {"OUTSIDE": json.dumps({"releases": release, "attestations": proofs})}
    # On github.com gh answers all three questions.
    public = {"/releases/": release, "/attestations/": proofs}
    told = public if server in ("", SERVERS[0]) else {}
    env |= {"ANSWERS": json.dumps(told), "ANSWER": ""}
    env |= {"GITHUB_REPOSITORY": "o/r", "GH_TOKEN": RUN, "SUBJECT_REPO": "cli/cli"}
    env |= {"GITHUB_SERVER_URL": server} if server else {}
    script = str(CI / "maintenance/attestation-store-drift.sh")
    calls = gh.run("bash", script, **env)
    own = [call for call in calls if "repos/o/r/issues" in " ".join(call.words)]
    asked = gh.folder / "public"
    if server in ("", SERVERS[0]):
        assert_that(asked.exists()).is_false()
        assert_that({call[:2] for call in calls}).is_equal_to({("github.com", RUN)})
        assert_that(calls[0].words).is_equal_to(
            ["api", "repos/cli/cli/releases/latest"]
        )
        assert_that(own).described_as(gh.said).is_not_empty()
        assert_that(gh.code).described_as(gh.said).is_equal_to(0)
        return
    lines = asked.read_text().splitlines()
    assert_that(lines).is_length(2)
    assert_that(lines[0]).starts_with("https://api.github.com/repos/cli/cli/releases/")
    assert_that(lines[1]).contains(f"/attestations/{digest}")
    assert_that(asked.read_text()).does_not_contain(RUN)
    assert_that(own).described_as(gh.said).is_not_empty()
    assert_that({call[:2] for call in calls}).is_equal_to({(server[8:], RUN)})
    assert_that(gh.code).described_as(gh.said).is_equal_to(0)


@pytest.mark.parametrize(
    ("server", "name"),
    [*[(one, one[8:]) for one in SERVERS], ("", "github.com"), ("x", None)],
)
def test_a_push_goes_to_the_own_server(
    gh: Recorder, server: str, name: str | None
) -> None:
    """The address of the remote holds the token of the app; GH_HOST never moves it."""
    gh.program("git", '#!/bin/sh\necho "$@" >> git-calls\n')
    env = {"GH_APP_TOKEN": RUN, "GH_REPOSITORY": "o/r", "GH_HOST": "other.example"}
    env |= {"GITHUB_SERVER_URL": server} if server else {}
    gh.run("bash", str(CI / "release/configure-git-remote.sh"), **env)
    calls = gh.folder / "git-calls"
    assert_that(gh.code).is_equal_to(0 if name else 1)
    assert_that(calls.exists()).is_equal_to(bool(name))
    if name:
        wanted = f"remote set-url origin https://x-access-token:{RUN}@{name}/o/r.git\n"
        assert_that(calls.read_text()).is_equal_to(wanted)


@pytest.mark.parametrize(
    ("server", "sent"),
    [
        ("", True),
        ("https://github.com/", True),
        ("https://acme.ghe.com", False),
        ("https://git.example.com", False),
        ("github.com", False),
        ("https://github.com.example", False),
    ],
)
def test_the_registry_gets_a_token_of_github_com_alone(
    gh: Recorder, server: str, sent: bool
) -> None:
    """The library is loaded by itself; an address nobody understands is another."""
    gh.program("curl", '#!/bin/sh\necho "$@" >> curls\necho \'{"token":"t"}\'\n')
    text = 'source "$0"; ghcr_exchange_registry_token example image dummy'
    library = str(CI / "lib/ghcr/registry.sh")
    gh.run("bash", "-c", text, library, GITHUB_SERVER_URL=server)
    assert_that((gh.folder / "curls").exists()).is_equal_to(sent)
    assert_that(gh.code).is_equal_to(0 if sent else 1)


def test_every_job_checks_the_launcher_out() -> None:
    """A job with a part of the library has the folder its script needs."""
    asking = {
        path.relative_to(ROOT).as_posix()
        for path in CI.rglob("*.sh")
        if "run-gh" in path.read_text("utf-8")
    }
    seen, poor = 0, []
    for flow in sorted((ROOT / ".github/workflows").glob("*.yml")):
        jobs = yaml.safe_load(flow.read_text("utf-8")).get("jobs", {})
        for job, spec in jobs.items():
            steps = spec.get("steps", [])
            runs = " ".join(str(step.get("run", "")) for step in steps)
            if not any(f".lgtm-ci-tooling/{script}" in runs for script in asking):
                continue
            seen += 1
            harden = [s for s in steps if "checkout-and-harden" in str(s.get("uses"))]
            with_ = [step.get("with", {}) for step in harden or steps]
            parts = " ".join(
                str(one.get(f"sparse-checkout{more}", ""))
                for one in with_
                for more in ("", "-extra")
            ).split()
            folders = ("scripts/ci", "scripts/ci/lib", "scripts/ci/lib/github")
            if not any(part.rstrip("/") in folders for part in parts):
                poor.append(f"{flow.name}: {job}")
    assert_that(seen).is_greater_than(20)
    assert_that(poor).is_empty()
