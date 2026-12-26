# SPDX-License-Identifier: MIT
"""Verdicts, exit codes and reports of the release channel check (#1937)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import release_channels as stubs
from assertpy import assert_that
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


def test_an_audit_reads_nothing_twice(cli: ModuleType) -> None:
    """Finding the newest version already answers for most channels."""
    asked: list[str] = []

    def recorder(url: str, headers: Any = None, *, timeout: float = 30) -> Response:
        """Record each request."""
        del timeout
        asked.append(url)
        return stubs.stub(stubs.registries(NEW))(url, headers)

    outcome = cli.audit(stubs.config(), recorder, LATER)

    assert_that(outcome.status).is_equal_to("passed")
    assert_that(asked).contains(stubs.PYPI_URL).does_not_contain_duplicates()


def test_an_outage_of_a_skipped_channel_does_not_matter(
    audit: Callable[..., Any],
) -> None:
    """Homebrew gets no prereleases, so it need not answer for one."""
    replies = {
        stubs.NPM_URL: stubs.npm("1.3.0-1", tag="next"),
        stubs.FORMULA_URL: stubs.down(),
    }
    env = {"PYPI_PACKAGES": "", "RELEASE_ASSETS": "", "GHCR_IMAGES": ""}

    outcome = audit(replies, NPM_DIST_TAG="next", PRERELEASE_CHANNELS="npm", **env)
    compared = audit(
        replies,
        NPM_DIST_TAG="next",
        PRERELEASE_CHANNELS="npm homebrew",
        **env,
    )

    assert_that(outcome.status).is_equal_to("passed")
    assert_that(outcome.states[1].skipped).is_true()
    assert_that(compared.status).is_equal_to("degraded")


def test_an_absent_dist_tag_is_skew(audit: Callable[..., Any]) -> None:
    """A tag the registry does not list is missing, not unreadable."""
    outcome = audit(stubs.registries(NEW), NPM_DIST_TAG="next")

    assert_that(outcome.exit_code).is_equal_to(1)
    assert_that(outcome.message).contains("npm", "no dist-tag next")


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


def test_runs_and_jobs_beyond_the_first_page_are_found(
    audit: Callable[..., Any],
) -> None:
    """A busy workflow does not push the waiting release out of sight."""
    done = {"name": "Build", "status": "completed", "head_branch": "main"}
    job = {"name": "Publish to npm", "status": "waiting"}
    replies = {
        **_npm_waiting(done),
        stubs.RUNS_URL: stubs.runs(*[done] * 100),
        stubs.RUNS_URL.replace("&page=1", "&page=2"): stubs.runs(WAITING),
        stubs.JOBS_URL: stubs.body({"jobs": [done] * 100}),
        stubs.JOBS_URL.replace("&page=1", "&page=2"): stubs.body({"jobs": [job]}),
    }

    outcome = audit(
        replies,
        RELEASE_WORKFLOW="publish.yml",
        NPM_JOB_PREFIX="publish to npm",
    )

    assert_that(outcome.status).is_equal_to("skew")
    assert_that(outcome.message).contains("/actions/runs/7")


def test_the_run_listing_is_read_to_a_limit(cli: ModuleType) -> None:
    """A workflow with endless runs costs ten requests."""
    asked: list[str] = []
    done = {"status": "completed", "head_branch": "main"}

    def endless(url: str, headers: Any = None, *, timeout: float = 30) -> Response:
        """Return a full page of runs, whatever the page."""
        del timeout
        if "/runs?" in url:
            asked.append(url)
            return stubs.runs(*[done] * 100)
        return stubs.stub(HOMEBREW_BEHIND)(url, headers)

    config = stubs.config(RELEASE_WORKFLOW="publish.yml")
    outcome = cli.audit(config, endless, LATER)

    assert_that(outcome.status).is_equal_to("skew")
    assert_that(asked).is_length(10)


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

        def fetcher(url: str, headers: Any = None, *, timeout: float = 0) -> Response:
            """Answer from the current round."""
            del timeout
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
    # The last round leaves its requests 30 seconds before the limit.
    assert_that(pauses).is_equal_to([100, 50])


@pytest.mark.parametrize(
    ("replies", "code"),
    [(HOMEBREW_BEHIND, 1), (_behind(stubs.PYPI_URL, stubs.down()), 2)],
)
def test_no_request_outlives_the_time_limit(
    cli: ModuleType,
    replies: stubs.Replies,
    code: int,
) -> None:
    """Slow registries cannot stretch the gate, nor hide what is known."""
    now = 0.0
    spent: list[tuple[float, float]] = []

    def sleep(seconds: float) -> None:
        """Pass time without waiting."""
        nonlocal now
        now += seconds

    def slow(url: str, headers: Any = None, *, timeout: float = 30) -> Response:
        """Take three seconds per answer at first, then never answer."""
        spent.append((now, timeout))
        if now >= 30:
            sleep(timeout)
            raise stubs.down()
        sleep(3)
        return stubs.stub(replies)(url, headers)

    config = stubs.config(
        CHECK_MODE="release-gate",
        EXPECTED_VERSION=NEW,
        POLL_TIMEOUT_MINUTES="1",
        POLL_INTERVAL_SECONDS="10",
    )
    outcome = cli.gate(config, NEW, slow, clock=lambda: now, sleep=sleep)

    assert_that(now).is_equal_to(60)
    assert_that(all(at < 60 and at + limit <= 60 for at, limit in spent)).is_true()
    assert_that(outcome.exit_code).is_equal_to(code)


def test_channels_not_reached_in_time_give_no_verdict(cli: ModuleType) -> None:
    """A first round that eats the whole limit leaves the rest unknown."""
    asked: list[str] = []

    def slow(url: str, headers: Any = None, *, timeout: float = 30) -> Response:
        """Use up the time limit with one answer."""
        del timeout
        asked.append(url)
        return stubs.stub(stubs.registries(NEW))(url, headers)

    config = stubs.config(CHECK_MODE="release-gate", EXPECTED_VERSION=NEW)
    outcome = cli.gate(config, NEW, slow, clock=lambda: 1800 * len(asked))

    assert_that(asked).is_length(1)
    assert_that(outcome.exit_code).is_equal_to(2)
    assert_that(outcome.states[1].error).contains("time limit")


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


@pytest.fixture(name="main")
def fixture_main(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Callable[..., tuple[int, str, str]]:
    """Return ``_main`` bound to this test."""
    return partial(_main, cli, monkeypatch, tmp_path)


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
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Python's own exit code 1 must not be read as a wrong channel."""

    def broken(_url: str, _headers: Any = None, **_options: Any) -> Response:
        """Fail in a way no channel handles."""
        raise KeyError("bug\n::error::x ##[error]y")

    code, output, _summary = _main(cli, monkeypatch, tmp_path, broken)

    assert_that(code).is_equal_to(2)
    assert_that(output).contains("status=degraded\n")
    logged = capsys.readouterr().err
    assert_that(logged).contains("KeyError").does_not_contain("##[")
    assert_that(logged).does_not_match(r"(?m)^\s*::")


@pytest.mark.parametrize("broken", ["GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"])
def test_a_report_that_cannot_be_written_is_not_skew(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    broken: str,
) -> None:
    """Exit code 1 is kept for a wrong channel, and the last outputs agree."""
    output = tmp_path / "output"
    env = {
        **stubs.ENV,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        broken: str(tmp_path),
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    code = cli.main(stubs.stub(HOMEBREW_BEHIND))

    assert_that(code).is_equal_to(2)
    assert_that(capsys.readouterr().out).contains("while reporting", "Homebrew", OLD)
    assert_that(output.exists()).is_equal_to(broken != "GITHUB_OUTPUT")
    if output.exists():
        last = output.read_text(encoding="utf-8").rpartition("exit-code=")[2]
        assert_that(last).starts_with("2\n")


def test_main_refuses_a_bad_input_without_any_request(
    cli: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Nothing is fetched for an input that fails validation."""
    asked: list[str] = []

    def recorder(url: str, _headers: Any = None, **_options: Any) -> Response:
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
    "name",
    ["CHECK_MODE", "EXPECTED_VERSION", "PYPI_PACKAGES", "SETTLE_MINUTES"],
)
@pytest.mark.parametrize(
    "value",
    [
        "x##[warning]y",
        "##[set-output",
        "[click](https://evil.example)",
        "`|<b>|`",
        "x\n::error::y\x1b[31m",
    ],
)
def test_a_rejected_value_is_inert_wherever_it_is_shown(
    main: Callable[..., tuple[int, str, str]],
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
) -> None:
    """The runner and Markdown see plain text, in a code span."""
    code, output, summary = main(stubs.stub({}), **{name: value})

    assert_that(code).is_equal_to(2)
    streams = capsys.readouterr()
    for text in (output, summary, streams.out, streams.err):
        assert_that(text).does_not_match(r"##\[|\]\(|<b>|\x1b|(?m:^\s*::error::)")
    assert_that(summary).matches(rf"{name}: `[^`\n]+` is not")


@pytest.mark.parametrize("version", [f"vv{NEW}", f"vv{NEW}-1"])
def test_a_doubled_v_from_a_registry_exits_two(
    main: Callable[..., tuple[int, str, str]],
    version: str,
) -> None:
    """A malformed version gives no verdict, neither green nor skew."""
    code, output, summary = main(
        stubs.stub({stubs.PYPI_URL: stubs.pypi(version)}),
        EXPECTED_VERSION=NEW,
        NPM_PACKAGES="",
        RELEASE_ASSETS="",
        TAP_FORMULAS="",
        GHCR_IMAGES="",
    )

    assert_that(code).is_equal_to(2)
    assert_that(output).contains("status=degraded\n")
    assert_that(summary).contains("no readable version")


def test_one_package_of_several_behind_fails_the_run(
    main: Callable[..., tuple[int, str, str]],
) -> None:
    """Each package of a list is compared and shown on its own."""
    replies = {
        "https://pypi.org/pypi/pkg-a/json": stubs.pypi(NEW),
        "https://pypi.org/pypi/pkg-b/json": stubs.pypi(OLD),
    }

    code, output, summary = main(
        stubs.stub(replies),
        PYPI_PACKAGES="pkg-a pkg-b",
        NPM_PACKAGES="",
        RELEASE_ASSETS="",
        TAP_FORMULAS="",
        GHCR_IMAGES="",
    )

    assert_that(code).is_equal_to(1)
    assert_that(output).contains("status=skew\n", f"expected-version={NEW}\n")
    assert_that(summary).contains(
        f"| PyPI `pkg-a` | {NEW} | ok |",
        f"| PyPI `pkg-b` | {OLD} | behind, expected {NEW} |",
    )
