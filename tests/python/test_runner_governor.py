# SPDX-License-Identifier: MIT
"""Offline tests of the runner governor; every reading here is made up."""

import io
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
BLACKSMITH = "blacksmith-2vcpu-ubuntu-2604"
GITHUB = "ubuntu-26.04"
NOW = datetime(2026, 12, 29, 10, 17, 3, tzinfo=timezone.utc)
TOKEN = "synthetic-id|synthetic-secret"
PERIOD = {
    "window": "billing_period",
    "start": "2026-12-01T00:00:00+00:00",
    "resets_at": "2027-01-01T00:00:00+00:00",
}
WINDOW = ("2026-12-01T00:00:00Z", "2026-12-29T10:17:03Z")
REACHED = [{"blocked": True, "spent_usd": 0}]


def limits(**changes: Any) -> dict[str, Any]:
    """Return a $0 limit that blocks new jobs, with changes."""
    limit = {
        "group": "runners",
        "set": True,
        "limit_usd": 0,
        "enforced": True,
        "action": "block",
        # The words of the real answer do not contain "block".
        "on_limit": "Fails new GitHub Actions jobs on Blacksmith runners.",
        "usage": [{"spent_usd": 0, "blocked": False}],
        "period": PERIOD,
    }
    return {"limits": [{**limit, **changes}]}


def two_limits(**changes: Any) -> dict[str, Any]:
    """Return the safe limit, then a second one with changes."""
    return {"limits": limits()["limits"] + limits(**changes)["limits"]}


def usage(units: Any, jobs: Any = 5, **window: str) -> dict[str, Any]:
    """Return a period's usage in the CLI's shape."""
    return {
        "window": {"start": WINDOW[0], "end": WINDOW[1], **window},
        "summary": {"jobs": jobs, "billing_minutes": units},
    }


class World:
    """Fake services, starting on GitHub with a safe limit and no usage."""

    def __init__(self) -> None:
        self.limits: Any = limits()
        self.usage: Any = usage(0, jobs=0)
        self.variable: Any = {"value": GITHUB, "visibility": "selected"}
        self.asked: list[tuple[str, ...]] = []
        self.writes: list[tuple[str, Any]] = []

    def blacksmith(self, *arguments: str) -> Any:
        """Answer the two CLI calls; an exception stands for a failed one."""
        self.asked.append(arguments)
        answer = self.limits if arguments[0] == "limits" else self.usage
        if isinstance(answer, Exception):
            raise answer.with_traceback(None)
        return answer

    def github(self, method: str = "GET", body: Any = None) -> Any:
        """Serve and record access to the variable."""
        if method != "GET":
            self.writes.append((method, body))
        return self.variable


@pytest.fixture(name="governor")
def fixture_governor(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the standalone governor without importing a project package."""
    return load_script("scripts/ci/runners/runner_governor.py")


@pytest.fixture(name="world")
def fixture_world(governor: ModuleType, monkeypatch: pytest.MonkeyPatch) -> World:
    """Replace both services and clear the settings and the step summary."""
    world = World()
    monkeypatch.setattr(governor, "run_blacksmith", world.blacksmith)
    monkeypatch.setattr(governor, "github", world.github)
    monkeypatch.setattr(governor, "datetime", FixedClock)
    for name in list(os.environ):
        if name.startswith("LGTM_CI_RUNNER_") or name == "GITHUB_STEP_SUMMARY":
            monkeypatch.delenv(name)
    return world


class FixedClock(datetime):
    """A clock that stands still at NOW."""

    @classmethod
    def now(cls, tz: Any = None) -> Any:
        """Return the fixed time."""
        return NOW.astimezone(tz)


@pytest.mark.parametrize(
    ("vcpus", "platform_rate", "minutes", "documented"),
    [
        (4, 1, 10, 20),
        (8, 1, 10, 40),
        (2, 0.625, 1, 0.625),
        (4, 0.625, 10, 12.5),
        (4, 2, 10, 40),
        (6, 20 / 3, 10, 200),
        (12, 20 / 3, 10, 400),
    ],
)
def test_contract_matches_every_documented_free_minute_example(
    governor: ModuleType,
    vcpus: int,
    platform_rate: float,
    minutes: int,
    documented: float,
) -> None:
    """CLI units (minutes x vCPUs x rate) convert to the documented free minutes."""
    contract = json.loads(governor.CONTRACT.read_text())
    answer = usage(minutes * vcpus * platform_rate)

    used = governor.free_minutes_used(answer, contract, WINDOW)

    assert_that(used).is_close_to(documented, 0.001)


@pytest.mark.parametrize(
    ("units", "env", "expected"),
    [
        (0, {}, BLACKSMITH),
        (5399, {}, BLACKSMITH),
        (5400, {}, GITHUB),
        (99999, {}, GITHUB),
        (2000, {"LGTM_CI_RUNNER_BUDGET_MINUTES": "1000"}, GITHUB),
        (0, {"LGTM_CI_RUNNER_BUDGET_MINUTES": "0"}, GITHUB),
        (2, {"LGTM_CI_RUNNER_BLACKSMITH_LABEL": "blacksmith-x"}, "blacksmith-x"),
        (2, {"LGTM_CI_RUNNER_BLACKSMITH_LABEL": ""}, BLACKSMITH),
    ],
)
def test_runner_follows_the_free_minutes(
    governor: ModuleType,
    world: World,
    units: int,
    env: dict[str, str],
    expected: str,
) -> None:
    """Blacksmith below the budget, GitHub from the budget on."""
    world.usage = usage(units, jobs=1 if units else 0)

    runner, _ = governor.decide(world.blacksmith, env, NOW)

    assert_that(runner).is_equal_to(expected)
    assert_that(world.asked).is_equal_to(
        [
            ("limits", "--group", "runners"),
            ("--start-time", WINDOW[0], "--end-time", WINDOW[1]),
        ],
    )


def test_usage_is_asked_for_blacksmiths_own_period_in_utc(
    governor: ModuleType,
    world: World,
) -> None:
    """The period comes from the limits answer, whatever zone each time names."""
    world.limits = limits(
        period={
            **PERIOD,
            "start": "2026-12-15T02:00:00+02:00",
            "resets_at": "2027-01-15T00:00:00Z",
        },
    )
    world.usage = usage(2, start="2026-12-15T00:00:00Z")
    local = NOW.astimezone(timezone(timedelta(hours=-5)))

    runner, _ = governor.decide(world.blacksmith, {}, local)

    assert_that(runner).is_equal_to(BLACKSMITH)
    assert_that(world.asked[1]).is_equal_to(
        ("--start-time", "2026-12-15T00:00:00Z", "--end-time", WINDOW[1]),
    )


@pytest.mark.parametrize("late", [0, 999_999])
def test_first_second_of_a_period_is_accepted(
    governor: ModuleType,
    world: World,
    late: int,
) -> None:
    """The CLI refuses a range without length, so it ends one second later."""
    start, end = WINDOW[0], "2026-12-01T00:00:01Z"
    world.usage = usage(0, jobs=0, end=end)
    now = datetime.fromisoformat(PERIOD["start"]).replace(microsecond=late)

    runner, _ = governor.decide(world.blacksmith, {}, now)

    assert_that(runner).is_equal_to(BLACKSMITH)
    assert_that(world.asked[1]).is_equal_to(("--start-time", start, "--end-time", end))


def test_limits_that_name_the_same_period_in_other_zones_agree(
    governor: ModuleType,
    world: World,
) -> None:
    """Two runners limits count as one period when the moments are the same."""
    local = {**PERIOD, "start": "2026-12-01T02:00:00+02:00"}
    world.limits["limits"] += limits(period=local)["limits"]

    runner, _ = governor.decide(world.blacksmith, {}, NOW)

    assert_that(runner).is_equal_to(BLACKSMITH)


@pytest.mark.parametrize(
    "change",
    [
        {"set": False},
        {"set": "a private value"},
        {"limit_usd": 5},
        {"limit_usd": None},
        {"limit_usd": False},
        {"enforced": False},
        {"enforced": None},
        {"action": "notify"},
        {"action": None},
        {"usage": [{"spent_usd": 0.01, "blocked": False}]},
        {"usage": [{"spent_usd": 0, "blocked": True}]},
    ],
)
def test_possible_cost_leaves_blacksmith_even_without_usage(
    governor: ModuleType,
    world: World,
    capsys: pytest.CaptureFixture[str],
    change: dict[str, Any],
) -> None:
    """Without a $0 blocking limit, or with it reached, GitHub is chosen.

    Also when somebody opened the variable to every repository.
    """
    world.variable = {"value": BLACKSMITH, "visibility": "all"}
    world.limits = limits(**change)
    world.usage = governor.GovernorError("usage unavailable")

    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(0)
    assert_that(world.writes).is_equal_to([("PATCH", {"value": GITHUB})])
    assert_that(capsys.readouterr().out).does_not_contain("private value")


@pytest.mark.parametrize(
    ("source", "answer"),
    [
        ("limits", None),
        ("limits", {}),
        ("limits", {"limits": []}),
        ("limits", {"limits": [None]}),
        ("limits", {"limits": [{"group": "proof"}]}),
        ("limits", limits(usage=[None])),
        ("limits", limits(usage=[{"blocked": False}])),
        ("limits", limits(usage=[{"spent_usd": 0}])),
        ("limits", limits(usage=[])),
        ("limits", limits(usage=None)),
        ("limits", limits(usage=5)),
        ("limits", limits(usage=[{"spent_usd": 10**400, "blocked": False}])),
        ("limits", {"limits": [None, *limits()["limits"]]}),
        ("limits", {"limits": limits()["limits"] + limits(group="")["limits"]}),
        ("limits", limits(period=None)),
        ("limits", limits(period={**PERIOD, "window": "day"})),
        ("limits", limits(period={**PERIOD, "start": "soon"})),
        ("limits", limits(period={**PERIOD, "resets_at": "2026-12-02T00:00:00Z"})),
        # A time without a zone, in either place.
        ("limits", limits(period={**PERIOD, "start": "2026-12-01T00:00:00"})),
        ("limits", limits(period={**PERIOD, "resets_at": "2027-01-01T00:00:00"})),
        ("limits", limits(period={**PERIOD, "resets_at": "2026-12-29T10:17:03Z"})),
        # A second runners limit with another period, or with none.
        ("limits", two_limits(period={**PERIOD, "start": "2026-12-15T00:00:00Z"})),
        ("limits", two_limits(period={**PERIOD, "resets_at": "2027-01-15T00:00:00Z"})),
        ("limits", two_limits(period={**PERIOD, "window": "day"})),
        ("limits", two_limits(period=None)),
        ("usage", None),
        ("usage", {}),
        ("usage", usage(None)),
        ("usage", usage(True)),
        ("usage", usage(-1)),
        ("usage", usage(float("nan"))),
        ("usage", usage(float("inf"))),
        ("usage", usage("12")),
        # What the CLI prints when its backend leaves the fields out.
        ("usage", usage(0, 0, start="", end="")),
        ("usage", usage(0, jobs=3)),
        ("usage", usage(200, jobs=-5)),
        ("usage", usage(200, jobs=1.5)),
        ("usage", usage(200, jobs=True)),
        ("usage", usage(200, jobs=None)),
        ("usage", usage(10, start="2026-11-01T00:00:00Z")),
        ("usage", usage(10, start="2026-12-01T23:59:59Z")),
        ("usage", usage(10, end="2026-12-02T00:00:00Z")),
    ],
)
def test_implausible_reading_changes_nothing(
    governor: ModuleType,
    world: World,
    capsys: pytest.CaptureFixture[str],
    source: str,
    answer: Any,
) -> None:
    """A reading that cannot be trusted fails the run and writes nothing."""
    setattr(world, source, answer)

    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(1)
    assert_that(world.writes).is_empty()
    assert_that(capsys.readouterr().out).contains("runner was not changed")


def test_unverified_contract_changes_nothing(
    governor: ModuleType,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Setting verified to false stops the switch."""
    contract = json.loads(governor.CONTRACT.read_text()) | {"verified": False}
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract))
    monkeypatch.setattr(governor, "CONTRACT", path)

    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(1)
    assert_that(world.writes).is_empty()


@pytest.mark.parametrize("arguments", [[], ["--dry-run", "true"]])
def test_dry_run_only_prints(
    governor: ModuleType,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    arguments: list[str],
) -> None:
    """The default is a dry run: it names the switch and makes no write."""
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))

    assert_that(governor.main(arguments)).is_equal_to(0)
    assert_that(world.writes).is_empty()
    assert_that(summary.read_text()).contains(f"Would switch to {BLACKSMITH}")


def test_live_switch_sends_only_the_value_and_a_repeat_writes_nothing(
    governor: ModuleType,
    world: World,
) -> None:
    """Visibility and repository list stay out of the one write."""
    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(0)
    assert_that(world.writes).is_equal_to([("PATCH", {"value": BLACKSMITH})])

    world.variable["value"] = BLACKSMITH
    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(0)
    assert_that(world.writes).is_length(1)


@pytest.mark.parametrize("variable", [None, {}, {"value": "x", "visibility": "all"}])
def test_variable_open_to_every_repository_is_refused(
    governor: ModuleType,
    world: World,
    variable: Any,
) -> None:
    """Blacksmith is chosen only for selected repositories."""
    world.variable = variable

    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(1)
    assert_that(world.writes).is_empty()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BUDGET_MINUTES", "3001"),
        ("BUDGET_MINUTES", "-1"),
        ("BUDGET_MINUTES", "many"),
        ("BLACKSMITH_LABEL", "ubuntu-latest"),
        ("BLACKSMITH_LABEL", "blacksmith-a\nb"),
    ],
)
def test_invalid_settings_are_refused(
    governor: ModuleType,
    name: str,
    value: str,
) -> None:
    """A budget above the free minutes or a foreign label is an error."""
    with pytest.raises(governor.GovernorError, match=name):
        governor.settings({f"LGTM_CI_RUNNER_{name}": value})


@pytest.fixture(name="calls")
def fixture_calls(
    governor: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[list[str], dict[str, Any]]]:
    """Record the CLI calls and answer each with a small JSON object."""
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def run(command: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
        """Stand in for the CLI."""
        calls.append((command, options))
        if "fail" in command:
            raise subprocess.CalledProcessError(1, command, stderr=TOKEN)
        return subprocess.CompletedProcess(command, 0, stdout='{"ok": 1}')

    monkeypatch.setattr(governor.subprocess, "run", run)
    monkeypatch.setenv("BLACKSMITH_ORG_TOKEN", TOKEN)
    monkeypatch.setenv("GH_TOKEN", "synthetic-github-token")
    return calls


def test_cli_gets_the_token_on_stdin_only(
    governor: ModuleType,
    calls: list[tuple[list[str], dict[str, Any]]],
) -> None:
    """No credential in arguments or environment, and HOME is gone afterwards."""
    assert_that(governor.run_blacksmith("limits")).is_equal_to({"ok": 1})

    (login, login_options), (query, query_options) = calls
    assert_that(login_options["input"]).is_equal_to(TOKEN)
    assert_that(query_options["input"]).is_empty()
    assert_that(query).is_equal_to(
        ["blacksmith", "usage", "limits", "--format", "json"]
    )
    assert_that(login[-2:]).is_equal_to(["--organization", governor.ORG])
    for command, options in calls:
        assert_that(options["capture_output"]).is_true()
        assert_that(" ".join(command)).does_not_contain(TOKEN)
        assert_that(options["env"]).does_not_contain_key("BLACKSMITH_ORG_TOKEN")
        assert_that(options["env"]).does_not_contain_key("GH_TOKEN")
        assert_that(options["env"]["BLACKSMITH_DISABLE_AUTO_UPDATE"]).is_equal_to("1")
    assert_that(Path(login_options["env"]["HOME"]).exists()).is_false()
    assert_that(login).contains("--non-interactive")


def test_cli_failure_does_not_repeat_its_output(
    governor: ModuleType,
    calls: list[tuple[list[str], dict[str, Any]]],
) -> None:
    """The error names the command, not what the CLI wrote."""
    with pytest.raises(governor.GovernorError) as caught:
        governor.run_blacksmith("fail")

    assert_that(str(caught.value)).is_equal_to("'blacksmith usage' failed")
    assert_that(Path(calls[0][1]["env"]["HOME"]).exists()).is_false()


def test_missing_token_is_named(
    governor: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The message says which secret to set."""
    monkeypatch.delenv("BLACKSMITH_ORG_TOKEN", raising=False)

    with pytest.raises(governor.GovernorError, match="BLACKSMITH_ORG_TOKEN"):
        governor.run_blacksmith("limits")


@pytest.mark.parametrize("error", [OSError, "IncompleteRead"])
def test_github_errors_are_redacted_and_redirects_refused(
    governor: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    error: Any,
) -> None:
    """A failed request shows no response content and follows no redirect."""
    if error == "IncompleteRead":
        error = governor.http.client.IncompleteRead

    def fail(*_args: Any, **_options: Any) -> Any:
        """Raise with content that must not be shown."""
        raise error(b"synthetic-secret")

    opener = SimpleNamespace(open=fail)
    monkeypatch.setenv("GH_TOKEN", "synthetic-github-token")
    monkeypatch.setattr(governor.urllib.request, "build_opener", lambda _: opener)
    with pytest.raises(governor.GovernorError) as caught:
        governor.github("PATCH", {"value": GITHUB})

    assert_that(str(caught.value)).does_not_contain("synthetic-secret")
    redirect = governor.NoRedirect().redirect_request(None, None, 302, "", {}, "x")
    assert_that(redirect).is_none()


def test_the_write_is_a_json_request_without_redirects(
    governor: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One PATCH of the value, sent as JSON through the opener that refuses them."""
    sent: list[Any] = []

    def build(handler: Any) -> Any:
        """Record the handler and stand in for the opener."""
        sent.append(handler)

        def open_url(request: Any, timeout: int) -> Any:
            """Record the request and answer like GitHub does: empty."""
            sent.extend((request, timeout))
            return io.BytesIO(b"")

        return SimpleNamespace(open=open_url)

    monkeypatch.setenv("GH_TOKEN", "synthetic-github-token")
    monkeypatch.setattr(governor.urllib.request, "build_opener", build)

    assert_that(governor.github("PATCH", {"value": GITHUB})).is_none()

    handler, request = sent[0], sent[1]
    assert_that(handler).is_instance_of(governor.NoRedirect)
    assert_that(request.get_method()).is_equal_to("PATCH")
    assert_that(json.loads(request.data)).is_equal_to({"value": GITHUB})
    assert_that(request.get_header("Content-type")).is_equal_to("application/json")

    monkeypatch.delenv("GH_TOKEN")
    with pytest.raises(governor.GovernorError, match="GH_TOKEN"):
        governor.github()


def test_workflow_contract() -> None:
    """Runner, triggers, permissions and the enable switch stay as documented."""
    workflow = yaml.safe_load(
        (ROOT / ".github/workflows/runner-governor.yml").read_text(),
    )
    assert_that(workflow["permissions"]).is_empty()
    assert_that(workflow["concurrency"]["group"]).is_equal_to("runner-governor")
    dispatch = workflow["on"]["workflow_dispatch"]
    assert_that(dispatch["inputs"]["dry-run"]["default"]).is_true()
    job = workflow["jobs"]["governor"]
    assert_that(job["runs-on"]).is_equal_to(GITHUB)
    assert_that(job["if"]).contains(
        "github.ref == 'refs/heads/main'",
        "vars.LGTM_CI_RUNNER_GOVERNOR_ENABLED == 'true'",
    )
    assert_that(job["permissions"]).is_equal_to({"contents": "read"})
    step = next(s for s in job["steps"] if "DRY_RUN" in s.get("env", {}))
    assert_that(step).does_not_contain_key("if")
    assert_that(step["env"]["DRY_RUN"]).is_equal_to(
        "${{ (vars.LGTM_CI_RUNNER_GOVERNOR_ENABLED != 'true' || inputs.dry-run) "
        "&& 'true' || 'false' }}",
    )
    harden = job["steps"][0]
    assert_that(harden["uses"]).starts_with("step-security/harden-runner@")
    assert_that(harden["with"]["allowed-endpoints"]).contains("['runner-governor']")
    assert_that(harden["with"]["egress-policy"]).is_equal_to(
        "${{ vars.LGTM_CI_EGRESS_POLICY == 'audit' && 'audit' || 'block' }}",
    )
    assert_that(job["steps"][1]["name"]).is_equal_to("Verify harden-runner agent")
    assert_that(job["steps"][-1]["name"]).is_equal_to("Recheck harden-runner agent")
    notifier = workflow["jobs"]["notify-failure"]
    assert_that(notifier["with"]["runner-image"]).is_equal_to(GITHUB)
    assert_that(notifier["if"]).contains("inputs.dry-run")


def test_governor_action_pinning_offline(tmp_path: Path) -> None:
    """Validate the governor action pins without tag or transitive reads.

    The check reads folders, so the file is copied into one of its own.
    """
    shutil.copy(ROOT / ".github/workflows/runner-governor.yml", tmp_path)
    env = {
        **os.environ,
        "INPUT_SCAN_PATHS": str(tmp_path),
        "INPUT_VERIFY_TAGS": "false",
        "INPUT_AUDIT_TRANSITIVE": "false",
    }
    result = subprocess.run(
        ["bash", "scripts/ci/actions/validate-action-pinning.sh"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).described_as(result.stderr).is_equal_to(0)
    assert_that(result.stdout).contains("Workflow files: 1")


def test_installer_rejects_wrong_bytes_without_escape_hatch(tmp_path: Path) -> None:
    """Reach checksum verification on a supported platform and reject corruption."""
    mock_bin = tmp_path / "bin"
    mock_bin.mkdir()
    uname = mock_bin / "uname"
    uname.write_text(
        '#!/bin/bash\ncase "$1" in -s) echo Linux;; -m) echo x86_64;; esac\n',
    )
    uname.chmod(0o755)
    curl = mock_bin / "curl"
    curl.write_text(
        "#!/bin/bash\n"
        # Stop before the output path, then write corrupt bytes for verification.
        'while [[ "$1" != -o ]]; do shift; done\n'
        'printf "corrupted fixture" > "$2"\n',
    )
    curl.chmod(493)
    env = {
        **os.environ,
        "PATH": str(mock_bin) + os.pathsep + os.environ["PATH"],
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_PATH": str(tmp_path / "path"),
        "LGTM_CI_ALLOW_UNVERIFIED": "1",
    }
    result = subprocess.run(
        ["bash", "scripts/ci/runners/install-blacksmith.sh"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).is_not_equal_to(0)
    assert_that(result.stderr.lower()).contains("checksum")
    assert_that(result.stderr).does_not_contain("requires Linux x64")
    assert_that((tmp_path / "runner-governor-bin/blacksmith").exists()).is_false()
    assert_that((tmp_path / "path").exists()).is_false()


@pytest.mark.parametrize("platform", ["Darwin/x86_64", "Linux/aarch64"])
def test_installer_platform_guard(tmp_path: Path, platform: str) -> None:
    """Unsupported platforms stop before download and checksum verification."""
    mock_bin = tmp_path / "bin"
    mock_bin.mkdir()
    system, machine = platform.split("/")
    uname = mock_bin / "uname"
    uname.write_text(
        f'#!/bin/bash\ncase "$1" in -s) echo {system};; -m) echo {machine};; esac\n',
    )
    uname.chmod(0o755)
    curl = mock_bin / "curl"
    curl.write_text('#!/bin/bash\necho "download must not run" >&2\nexit 99\n')
    curl.chmod(0o755)
    result = subprocess.run(
        ["bash", "scripts/ci/runners/install-blacksmith.sh"],
        cwd=ROOT,
        env={**os.environ, "PATH": str(mock_bin) + os.pathsep + os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )
    assert_that(result.returncode).is_equal_to(1)
    assert_that(result.stderr).contains("requires Linux x64")
    assert_that(result.stderr).does_not_contain("download must not run")


@pytest.mark.parametrize(
    "answer",
    [
        two_limits(
            period={**PERIOD, "start": "2026-12-02T00:00:00Z"},
            usage=[{"blocked": True, "spent_usd": 0}],
        ),
        {"limits": limits(usage=[])["limits"] + limits(limit_usd=5)["limits"]},
        two_limits(period=None, enforced=False),
        {"limits": [None, *limits(limit_usd=5)["limits"]]},
        {"limits": ["x", *limits(set=False)["limits"]]},
        {"limits": limits(usage=[])["limits"] + limits(usage=REACHED)["limits"]},
        {"limits": limits(usage=None)["limits"] + limits(usage=REACHED)["limits"]},
        limits(usage=[{"blocked": "x", "spent_usd": 0}, *REACHED]),
        limits(usage=[{"blocked": False, "spent_usd": -1}, *REACHED]),
        # The entry could cover our runners although it does not say so.
        {"limits": limits()["limits"] + limits(group=None, limit_usd=50)["limits"]},
    ],
)
def test_an_unreadable_value_does_not_hide_a_possible_cost(
    governor: ModuleType,
    world: World,
    answer: dict[str, Any],
) -> None:
    """A clear sign of cost moves the jobs to GitHub, whatever else is odd (#2148)."""
    world.variable["value"] = BLACKSMITH
    world.limits = answer

    assert_that(governor.main(["--dry-run", "false"])).is_equal_to(0)
    assert_that(world.writes).is_equal_to([("PATCH", {"value": GITHUB})])
