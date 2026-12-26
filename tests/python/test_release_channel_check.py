# SPDX-License-Identifier: MIT
"""Verdicts, exit codes and reports of the release channel check (#1937)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import release_channels as stubs
from assertpy import assert_that
from release_channel_config import ConfigError, load_config
from release_channel_http import NotFound, Response

NEW, OLD = "1.2.3", "1.2.2"
NOW = datetime.fromisoformat(stubs.PUBLISHED.replace("Z", "+00:00"))
LATER = NOW + timedelta(days=1)
WAITING = {"id": 7, "status": "waiting", "head_branch": f"v{NEW}"}


@pytest.fixture(name="cli", scope="module")
def fixture_cli(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the command."""
    return load_script("scripts/ci/release/check-release-channels.py")


@pytest.fixture(name="audit")
def fixture_audit(cli: ModuleType) -> Callable[..., Any]:
    """Return an audit of stubbed registries, a day after publication."""

    def _audit(replies: stubs.Replies, now: datetime = LATER, **env: str) -> Any:
        """Run one audit."""
        return cli.audit(stubs.config(**env), stubs.stub(replies), now)

    return _audit


def _behind(url: str, reply: stubs.Reply) -> stubs.Replies:
    """Return registries on the new version except one."""
    return {**stubs.registries(NEW), url: reply}


HOMEBREW_BEHIND = _behind(stubs.FORMULA_URL, stubs.formula(OLD))


def test_audit_agrees_when_every_channel_does(audit: Callable[..., Any]) -> None:
    """The newest version is found without being told."""
    outcome = audit(stubs.registries(NEW))

    assert_that(outcome.status).is_equal_to("passed")
    assert_that(outcome.exit_code).is_equal_to(0)
    assert_that(outcome.expected).is_equal_to(NEW)
    assert_that(outcome.states).is_length(5)


@pytest.mark.parametrize(
    ("url", "reply", "label"),
    [
        (stubs.PYPI_URL, stubs.pypi(OLD), "PyPI"),
        (stubs.NPM_URL, stubs.npm(OLD), "npm"),
        (stubs.release_url(NEW), stubs.release(NEW, []), "GitHub release"),
        (stubs.FORMULA_URL, stubs.formula(OLD), "Homebrew"),
        (stubs.manifest_url(NEW), NotFound("HTTP 404"), "GHCR"),
    ],
)
def test_one_wrong_channel_is_skew(
    audit: Callable[..., Any],
    url: str,
    reply: stubs.Reply,
    label: str,
) -> None:
    """Any channel can raise the alarm, and is named."""
    outcome = audit(_behind(url, reply))

    assert_that(outcome.exit_code).is_equal_to(1)
    assert_that(outcome.message).contains(label, NEW)


@pytest.mark.parametrize(
    "url",
    [
        stubs.PYPI_URL,
        stubs.NPM_URL,
        stubs.LATEST_RELEASE_URL,
        stubs.FORMULA_URL,
        stubs.GHCR_TOKEN_URL,
    ],
)
def test_one_unreachable_channel_is_degraded(
    audit: Callable[..., Any],
    url: str,
) -> None:
    """An outage gets its own exit code."""
    outcome = audit(_behind(url, stubs.down()))

    assert_that(outcome.status).is_equal_to("degraded")
    assert_that(outcome.exit_code).is_equal_to(2)


def test_an_outage_beside_a_wrong_channel_names_both(
    audit: Callable[..., Any],
) -> None:
    """The verdict stays open, but the known problem is not hidden."""
    replies = {**HOMEBREW_BEHIND, stubs.PYPI_URL: stubs.down()}

    outcome = audit(replies, EXPECTED_VERSION=NEW)

    assert_that(outcome.exit_code).is_equal_to(2)
    assert_that(outcome.message).contains("PyPI", "Homebrew", OLD)


def test_no_version_anywhere_is_degraded(audit: Callable[..., Any]) -> None:
    """Without any version there is nothing to compare."""
    assert_that(audit({stubs.TAP_URL: stubs.body({})}).exit_code).is_equal_to(2)


def test_an_expected_version_overrides_the_newest(audit: Callable[..., Any]) -> None:
    """Channels that agree on the wrong version still fail."""
    outcome = audit(stubs.registries(OLD), EXPECTED_VERSION=f"v{NEW}")

    assert_that(outcome.exit_code).is_equal_to(1)
    assert_that(outcome.expected).is_equal_to(NEW)


@pytest.mark.parametrize(
    ("minutes", "settle", "status"),
    [(119, "120", "settling"), (121, "120", "skew"), (5, "1", "skew")],
)
def test_the_settle_window_excuses_a_new_version(
    audit: Callable[..., Any],
    minutes: int,
    settle: str,
    status: str,
) -> None:
    """Lag is excused by the age of the version, within the given window."""
    now = NOW + timedelta(minutes=minutes)

    outcome = audit(HOMEBREW_BEHIND, now, SETTLE_MINUTES=settle)

    assert_that(outcome.status).is_equal_to(status)


@pytest.mark.parametrize(
    ("run", "status"),
    [
        (WAITING, "in-flight"),
        ({**WAITING, "status": "queued"}, "in-flight"),
        ({**WAITING, "status": "completed"}, "skew"),
        ({**WAITING, "head_branch": f"v{OLD}"}, "skew"),
        ({**WAITING, "head_branch": "main"}, "skew"),
        ({**WAITING, "head_branch": None}, "skew"),
    ],
)
def test_only_an_unfinished_run_of_this_version_excuses_lag(
    audit: Callable[..., Any],
    run: Mapping[str, Any],
    status: str,
) -> None:
    """A release nobody approved must not silence a later one."""
    replies = {**HOMEBREW_BEHIND, stubs.RUNS_URL: stubs.runs(run)}

    outcome = audit(replies, RELEASE_WORKFLOW="publish.yml")

    assert_that(outcome.status).is_equal_to(status)


@pytest.mark.parametrize(
    "reply",
    [stubs.down(), NotFound("HTTP 404"), Response("[]", {}), Response("{}", {})],
)
def test_unreadable_runs_are_degraded(
    audit: Callable[..., Any],
    reply: stubs.Reply,
) -> None:
    """Skew is not reported while a running release cannot be ruled out."""
    replies = {**HOMEBREW_BEHIND, stubs.RUNS_URL: reply}

    outcome = audit(replies, RELEASE_WORKFLOW="publish.yml")

    assert_that(outcome.exit_code).is_equal_to(2)
    assert_that(outcome.message).contains("Homebrew", OLD)


def _npm_waiting(job: Mapping[str, Any]) -> stubs.Replies:
    """Return a release whose npm package lags behind an unfinished run."""
    return {
        **_behind(stubs.NPM_URL, stubs.npm(OLD)),
        stubs.RUNS_URL: stubs.runs({**WAITING, "id": None}, WAITING),
        stubs.JOBS_URL: stubs.body({"jobs": [job]}),
    }


@pytest.mark.parametrize(
    ("job", "status"),
    [
        ({"name": "Publish to npm / upload", "status": "waiting"}, "skew"),
        ({"name": "Publish to npm / upload", "status": "completed"}, "in-flight"),
        ({"name": "Publish to PyPI", "status": "waiting"}, "in-flight"),
    ],
)
def test_an_npm_publish_left_waiting_alarms_with_its_run(
    audit: Callable[..., Any],
    job: Mapping[str, Any],
    status: str,
) -> None:
    """Past the settle window a stalled npm job needs a person."""
    outcome = audit(
        _npm_waiting(job),
        RELEASE_WORKFLOW="publish.yml",
        NPM_JOB_PREFIX="publish to npm",
    )

    assert_that(outcome.status).is_equal_to(status)
    link = f"https://github.com/{stubs.REPO}/actions/runs/7"
    assert_that(link in outcome.message).is_equal_to(status == "skew")


def test_a_stalled_npm_job_does_not_explain_another_channel(
    audit: Callable[..., Any],
) -> None:
    """When npm is current its job is never looked up."""
    replies = {
        **HOMEBREW_BEHIND,
        stubs.RUNS_URL: stubs.runs(WAITING),
        stubs.JOBS_URL: stubs.down(),
    }

    outcome = audit(
        replies,
        RELEASE_WORKFLOW="publish.yml",
        NPM_JOB_PREFIX="publish to npm",
    )

    assert_that(outcome.status).is_equal_to("in-flight")


@pytest.fixture(name="gate")
def fixture_gate(cli: ModuleType) -> Callable[..., tuple[Any, list[float]]]:
    """Return a release gate on a fake clock, with the pauses it made."""

    def _gate(rounds: list[stubs.Replies], **env: str) -> tuple[Any, list[float]]:
        """Run the gate; each pause moves on to the next set of answers."""
        pauses: list[float] = []

        def fetcher(url: str, headers: Any = None) -> Response:
            """Answer from the current round."""
            current = rounds[min(len(pauses), len(rounds) - 1)]
            return stubs.stub(current)(url, headers)

        config = stubs.config(
            CHECK_MODE="release-gate",
            EXPECTED_VERSION=NEW,
            POLL_TIMEOUT_MINUTES="3",
            **env,
        )
        outcome = cli.gate(
            config,
            NEW,
            fetcher,
            clock=lambda: sum(pauses),
            sleep=pauses.append,
        )
        return outcome, pauses

    return _gate


def test_the_gate_passes_at_once_when_all_agree(gate: Callable[..., Any]) -> None:
    """A finished release is not kept waiting."""
    outcome, pauses = gate([stubs.registries(NEW)])

    assert_that(outcome.status).is_equal_to("passed")
    assert_that(pauses).is_empty()


def test_the_gate_waits_for_the_last_channel(gate: Callable[..., Any]) -> None:
    """Lag and an outage both clear when the channels come round."""
    first = {**HOMEBREW_BEHIND, stubs.PYPI_URL: stubs.down()}

    outcome, pauses = gate([first, HOMEBREW_BEHIND, stubs.registries(NEW)])

    assert_that(outcome.status).is_equal_to("passed")
    assert_that(pauses).is_equal_to([60, 60])


def test_a_channel_that_agreed_is_not_asked_again(gate: Callable[..., Any]) -> None:
    """A registry going down after it agreed does not matter."""
    second = {**stubs.registries(NEW), stubs.PYPI_URL: stubs.down()}

    outcome, _pauses = gate([HOMEBREW_BEHIND, second])

    assert_that(outcome.status).is_equal_to("passed")


def test_the_gate_ends_red_naming_homebrew_and_both_versions(
    gate: Callable[..., Any],
) -> None:
    """A tap that never updates fails the release at the time limit."""
    outcome, pauses = gate([HOMEBREW_BEHIND], POLL_INTERVAL_SECONDS="100")

    assert_that(outcome.exit_code).is_equal_to(1)
    assert_that(outcome.message).contains("Homebrew", OLD, NEW)
    assert_that(pauses).is_equal_to([100, 80])


def test_the_gate_keeps_an_outage_apart_from_skew(gate: Callable[..., Any]) -> None:
    """A registry that never answers gives no verdict."""
    outcome, _pauses = gate([_behind(stubs.NPM_URL, stubs.down())])

    assert_that(outcome.exit_code).is_equal_to(2)


def _main(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fetcher: Callable[..., Response],
    **env: str,
) -> tuple[int, str, str]:
    """Run the command and return its exit code, outputs and summary."""
    output, summary = tmp_path / "output", tmp_path / "summary"
    values = {
        **stubs.ENV,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
        **env,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    code: int = cli.main(fetcher)
    return (
        code,
        output.read_text(encoding="utf-8"),
        summary.read_text(encoding="utf-8"),
    )


def test_main_reports_a_failed_gate_everywhere(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Outputs, summary, table and annotation all carry the verdict."""
    monkeypatch.setattr(cli.gate, "__kwdefaults__", _instant_clock())

    code, output, summary = _main(
        cli,
        monkeypatch,
        tmp_path,
        stubs.stub(HOMEBREW_BEHIND),
        CHECK_MODE="release-gate",
        EXPECTED_VERSION=NEW,
    )

    assert_that(code).is_equal_to(1)
    assert_that(output).contains(
        "status=skew\n",
        "exit-code=1\n",
        f"expected-version={NEW}\n",
        "summary<<summary-",
    )
    row = f"| Homebrew `tool` | {OLD} | behind, expected {NEW} |"
    assert_that(summary).contains(row, f"| PyPI `tool` | {NEW} | ok |")
    assert_that(output).contains(row)
    assert_that(capsys.readouterr().out).contains(
        "::error title=Release channels skew::"
    )


def _instant_clock() -> dict[str, Any]:
    """Return a clock whose pauses take no real time."""
    pauses: list[float] = []
    return {"clock": lambda: sum(pauses), "sleep": pauses.append}


def test_main_audits_against_the_current_time(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A version published just now is still settling."""
    fresh = datetime.now(tz=UTC).isoformat()
    files = [{"upload_time_iso_8601": fresh}]
    pypi = stubs.body({"info": {"version": "1.2.4"}, "urls": files})
    replies = _behind(stubs.PYPI_URL, pypi)

    code, output, _summary = _main(cli, monkeypatch, tmp_path, stubs.stub(replies))

    assert_that(code).is_equal_to(0)
    assert_that(output).contains("status=settling\n")


def test_main_shows_skipped_and_unreachable_channels(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A skipped channel is visible, so it is not mistaken for a checked one."""
    code, _output, summary = _main(
        cli,
        monkeypatch,
        tmp_path,
        stubs.stub({stubs.SIMPLE_URL: stubs.down()}),
        EXPECTED_VERSION="1.3.0rc1",
    )

    assert_that(code).is_equal_to(2)
    assert_that(summary).contains(
        "| Homebrew `tool` | - | skipped: prereleases do not publish here |",
        "| PyPI `tool` | - | unreachable: HTTP 503 |",
    )


@pytest.mark.parametrize(
    ("channels", "message"),
    [("pypi", "publishes prereleases shows"), ("ghcr", "No configured channel")],
)
def test_a_prerelease_verdict_says_what_was_compared(
    audit: Callable[..., Any],
    channels: str,
    message: str,
) -> None:
    """Green with skipped channels does not claim that every channel agreed."""
    replies = {stubs.SIMPLE_URL: stubs.body({"versions": ["1.3.0rc1"]})}

    outcome = audit(
        replies,
        EXPECTED_VERSION="1.3.0rc1",
        PRERELEASE_CHANNELS=channels,
        GHCR_IMAGES="",
    )

    assert_that(outcome.exit_code).is_equal_to(0)
    assert_that(outcome.message).contains(message)


def test_an_internal_error_is_not_skew(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Python's own exit code 1 must not be read as a wrong channel."""

    def broken(_url: str, _headers: Any = None) -> Response:
        """Fail in a way no channel handles."""
        raise KeyError("bug")

    code, output, _summary = _main(cli, monkeypatch, tmp_path, broken)

    assert_that(code).is_equal_to(2)
    assert_that(output).contains("status=degraded\n")


def test_main_refuses_a_bad_input_without_any_request(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Nothing is fetched for an input that fails validation."""
    asked: list[str] = []

    def recorder(url: str, _headers: Any = None) -> Response:
        """Record a request that should not happen."""
        asked.append(url)
        return Response("{}", {})

    code, output, summary = _main(
        cli,
        monkeypatch,
        tmp_path,
        recorder,
        PYPI_PACKAGES="--index-url",
    )

    assert_that(code).is_equal_to(2)
    assert_that(output).contains("status=invalid\n")
    assert_that(summary).contains("PYPI_PACKAGES")
    assert_that(asked).is_empty()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHECK_MODE", "watch"),
        ("EXPECTED_VERSION", "main"),
        ("EXPECTED_VERSION", "1.2.3/../x"),
        ("EXPECTED_VERSION", "1.2.3\nstatus=ok"),
        ("EXPECTED_VERSION", "1" + ".1" * 40 + "/"),
        ("PYPI_PACKAGES", "../simple"),
        ("PYPI_PACKAGES", "https://evil.example/x"),
        ("NPM_PACKAGES", "-g"),
        ("NPM_PACKAGES", "@scope/a/b"),
        ("NPM_PACKAGES", "tool@latest"),
        ("NPM_DIST_TAG", "--tag"),
        ("NPM_DIST_TAG", "a/b"),
        ("RELEASE_ASSETS", "../x"),
        ("RELEASE_ASSETS", "{tag}.zip"),
        ("RELEASE_ASSETS", "a|b"),
        ("TAP_FORMULAS", "../tool"),
        ("TAP_FORMULAS", "Formula/tool.rb"),
        ("TAP_REPOSITORY", "https://github.com/a/b"),
        ("TAP_REPOSITORY", "owner/.."),
        ("TAP_REPOSITORY", "owner"),
        ("GHCR_IMAGES", "docker.io/library/x:1"),
        ("GHCR_IMAGES", "tool"),
        ("GHCR_IMAGES", "a/b?x=1"),
        ("GHCR_CHECK_LATEST", "yes"),
        ("PRERELEASE_CHANNELS", "pypi gem"),
        ("SETTLE_MINUTES", "-1"),
        ("SETTLE_MINUTES", "1.5"),
        ("RELEASE_WORKFLOW", "../publish.yml"),
        ("RELEASE_WORKFLOW", "publish"),
        ("NPM_JOB_PREFIX", "a\nb"),
        ("POLL_TIMEOUT_MINUTES", "0"),
        ("POLL_INTERVAL_SECONDS", "1"),
        ("GITHUB_REPOSITORY", ""),
    ],
)
def test_unsafe_inputs_are_refused(name: str, value: str) -> None:
    """Flags, paths, URLs and line breaks never reach a request."""
    with pytest.raises(ConfigError, match=name):
        load_config({**stubs.ENV, name: value})


@pytest.mark.parametrize(
    ("env", "reason"),
    [
        ({"CHECK_MODE": "audit"}, "no channel"),
        ({"TAP_FORMULAS": "tool"}, "TAP_REPOSITORY"),
        ({"GHCR_IMAGES": "example/tool"}, "alone needs EXPECTED_VERSION"),
        ({"CHECK_MODE": "release-gate", "PYPI_PACKAGES": "tool"}, "EXPECTED_VERSION"),
        (
            {
                "CHECK_MODE": "release-gate",
                "PYPI_PACKAGES": "tool",
                "EXPECTED_VERSION": NEW,
                "POLL_TIMEOUT_MINUTES": "41",
                "JOB_TIMEOUT_MINUTES": "45",
            },
            "timeout-minutes",
        ),
    ],
)
def test_inputs_that_cannot_reach_a_verdict_are_refused(
    env: dict[str, str],
    reason: str,
) -> None:
    """A gate that would always pass, or never report, does not start."""
    base = {"CHECK_MODE": "audit", "GITHUB_REPOSITORY": stubs.REPO}

    with pytest.raises(ConfigError, match=reason):
        load_config({**base, **env})


def test_lists_split_on_any_whitespace_without_repeats() -> None:
    """A folded or literal YAML block works, and repeats are asked once."""
    config = stubs.config(
        PYPI_PACKAGES="tool-a\n  tool-b tool-a\n",
        GHCR_IMAGES="ghcr.io/example/tool example/tool",
    )

    assert_that(config.pypi_packages).is_equal_to(("tool-a", "tool-b"))
    assert_that(config.ghcr_images).is_equal_to(("example/tool",))
