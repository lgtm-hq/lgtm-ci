#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check that every release channel shows the released version (#1937).

Compares PyPI, npm, the GitHub release's assets, Homebrew formulas and GHCR
images. Inputs come from the environment (``release_channel_config.py``).

``release-gate`` ends a release: it asks again until every channel shows
``EXPECTED_VERSION`` or the time limit passes. ``audit`` is a scheduled alarm:
it asks once, and keeps quiet while the version is younger than the settle
window or its release run is unfinished.

Exit codes, never mixed:
    0 - every channel agrees, or the difference is expected for now.
    1 - a channel is behind, ahead or missing the version.
    2 - no verdict: a channel or the GitHub API gave no usable answer, or an
        input is invalid.

Usage:
    bash scripts/ci/release/check-release-channels.sh
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import importlib
import os
import secrets
import sys
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
for _path in (HERE.parent / "lib", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

# pylint: disable=wrong-import-position
from release_channel_config import (  # noqa: E402
    NPM,
    RELEASE_GATE,
    Config,
    ConfigError,
    load_config,
)
from release_channel_http import (  # noqa: E402
    TIMEOUT_SECONDS,
    Fetcher,
    NotFound,
    Unreachable,
    fetch,
    reading_once,
    reading_until,
)
from release_channel_probes import (  # noqa: E402
    ChannelState,
    check,
    observe,
    skips,
    targets,
)
from release_channel_runs import in_flight  # noqa: E402
from release_channel_text import log_lines  # noqa: E402
from release_channel_versions import same_version, version_key  # noqa: E402

escape_command_data = importlib.import_module(
    "workflow_command",
).escape_command_data

EXIT_CODES = {
    "passed": 0,
    "settling": 0,
    "in-flight": 0,
    "skew": 1,
    "degraded": 2,
    "invalid": 2,
}


class Outcome(NamedTuple):
    """The verdict of one run."""

    status: str
    message: str
    expected: str | None = None
    states: Sequence[ChannelState] = ()

    @property
    def exit_code(self) -> int:
        """Return the process exit code of the status."""
        return EXIT_CODES[self.status]


def _describe(states: Sequence[ChannelState]) -> str:
    """Name each channel that is wrong, with the version it shows."""
    return "; ".join(
        (
            f"{state.target.label} shows {state.version} ({state.problem})"
            if state.version
            else f"{state.target.label}: {state.problem}"
        )
        for state in states
        if state.problem
    )


def _judge(expected: str, states: Sequence[ChannelState]) -> Outcome:
    """Turn channel states into a verdict; an unanswered channel comes first."""
    wrong = _describe(states)
    unanswered = ", ".join(s.target.label for s in states if s.error)
    if unanswered:
        message = f"No verdict: could not read {unanswered}."
        if wrong:
            message += f" Already wrong: {wrong}."
        return Outcome("degraded", message, expected, states)
    if wrong:
        return Outcome("skew", f"Expected {expected}. {wrong}.", expected, states)
    message = f"Every channel shows {expected}."
    if any(state.skipped for state in states):
        message = f"Every channel that publishes prereleases shows {expected}."
        if all(state.skipped for state in states):
            message = f"No configured channel publishes the prerelease {expected}."
    return Outcome("passed", message, expected, states)


def _newest(config: Config, fetcher: Fetcher) -> Outcome | str:
    """Return the newest version any channel shows, or why there is none."""
    seen = [
        state
        for target in targets(config)
        if (state := observe(target, config, fetcher)) is not None
    ]
    versions = [state.version for state in seen if state.version]
    newest: str | None = max(versions, key=version_key, default=None)
    unanswered = ", ".join(
        state.target.label
        for state in seen
        if state.error and not (newest and skips(state.target, config, newest))
    )
    if unanswered:
        message = f"No verdict: could not read {unanswered}."
        return Outcome("degraded", message, None, seen)
    if newest is None:
        message = "No verdict: no channel shows a version."
        return Outcome("degraded", message, None, seen)
    return newest


def _still_settling(config: Config, outcome: Outcome, now: datetime) -> str | None:
    """Say why a version this new may still lag, or return None."""
    stamps = [
        state.published_at
        for state in outcome.states
        if state.published_at
        and state.version
        and same_version(state.version, str(outcome.expected))
    ]
    if not stamps:
        return None
    minutes = (now - min(stamps)).total_seconds() / 60
    if minutes >= config.settle_minutes:
        return None
    return (
        f"{outcome.expected} is {minutes:.0f} minutes old (settle window "
        f"{config.settle_minutes}), so channels may still lag."
    )


def audit(config: Config, fetcher: Fetcher, now: datetime) -> Outcome:
    """Check every channel once, excusing lag that is still expected.

    Args:
        config: The run's configuration.
        fetcher: Reader to use.
        now: Current time.

    Returns:
        The verdict.
    """
    fetcher = reading_once(fetcher)
    newest = config.expected or _newest(config, fetcher)
    if isinstance(newest, Outcome):
        return newest
    expected = newest
    states = [check(target, config, expected, fetcher) for target in targets(config)]
    outcome = _judge(expected, states)
    if outcome.status != "skew":
        return outcome

    if settling := _still_settling(config, outcome, now):
        return outcome._replace(status="settling", message=settling)

    npm_behind = any(s.problem and s.target.kind == NPM for s in states)
    try:
        flight = in_flight(config, expected, fetcher, npm_behind=npm_behind)
    except (NotFound, Unreachable) as exc:
        message = (
            f"No verdict: channels disagree, but the runs of "
            f"{config.release_workflow} could not be read ({exc}). {outcome.message}"
        )
        return outcome._replace(status="degraded", message=message)
    if flight.npm_run_urls:
        message = (
            f"{outcome.message} The npm job of this release is unfinished past "
            f"the settle window and may need approval: {', '.join(flight.npm_run_urls)}"
        )
        outcome = outcome._replace(message=message)
    elif flight.running:
        message = (
            f"A {config.release_workflow} run for {expected} has not finished, "
            "so channels may still lag."
        )
        outcome = outcome._replace(status="in-flight", message=message)
    return outcome


def gate(
    config: Config,
    expected: str,
    fetcher: Fetcher,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Outcome:
    """Ask until every channel shows ``expected`` or the time limit passes.

    A channel that has shown the version is not asked again. The last round
    starts one request timeout before the limit, and no request starts after it.

    Args:
        config: The run's configuration.
        expected: Version every channel must show.
        fetcher: Reader to use.
        clock: Monotonic time source, in seconds.
        sleep: Pause function.

    Returns:
        The verdict on the last answer of each channel.
    """
    deadline = clock() + config.poll_timeout_seconds
    fetcher = reading_until(deadline, fetcher, clock)
    states = {t: check(t, config, expected, fetcher) for t in targets(config)}
    while waiting := [t for t, state in states.items() if not state.settled]:
        left = deadline - clock()
        if left <= TIMEOUT_SECONDS:
            break
        names = ", ".join(target.label for target in waiting)
        print(f"Waiting for {names} ({left / 60:.0f} minutes left)", flush=True)
        sleep(min(left - TIMEOUT_SECONDS, config.poll_interval_seconds))
        for target in waiting:
            state = check(target, config, expected, fetcher)
            if state.error and clock() >= deadline:
                # Cut short by the limit: the previous answer says more.
                break
            states[target] = state
    return _judge(expected, list(states.values()))


def render(outcome: Outcome) -> str:
    """Return the verdict and the per-channel table as Markdown."""
    lines = [f"## Release channels: {outcome.status}", "", outcome.message]
    if outcome.states:
        lines += ["", "| Channel | Version | Status |", "| --- | --- | --- |"]
    for state in outcome.states:
        if state.error:
            status = f"unreachable: {state.error}"
        elif state.skipped:
            status = "skipped: prereleases do not publish here"
        elif outcome.expected is None and not state.problem:
            status = "not compared"
        else:
            status = state.problem or "ok"
        name = state.target.label
        lines.append(f"| {name} | {state.version or '-'} | {status} |")
    return "\n".join(lines)


def _write_outputs(outcome: Outcome, report: str, env: Mapping[str, str]) -> None:
    """Write the step outputs; a later value replaces an earlier one."""
    if path := env.get("GITHUB_OUTPUT"):
        # A random delimiter: no registry can end the value early.
        mark = f"summary-{secrets.token_hex(16)}"
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(
                f"status={outcome.status}\n"
                f"exit-code={outcome.exit_code}\n"
                f"expected-version={outcome.expected or ''}\n"
                f"summary<<{mark}\n{report}\n{mark}\n",
            )


def _log(outcome: Outcome, report: str) -> None:
    """Print the report, and an annotation when the run fails."""
    print(report)
    if outcome.exit_code:
        text = escape_command_data(outcome.message)
        print(f"::error title=Release channels {outcome.status}::{text}")


def publish(outcome: Outcome, env: Mapping[str, str]) -> None:
    """Write the log, the step outputs and the step summary."""
    report = render(outcome)
    _log(outcome, report)
    _write_outputs(outcome, report, env)
    if path := env.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(f"{report}\n")


def run(env: Mapping[str, str], fetcher: Fetcher) -> Outcome:
    """Return the verdict for the inputs in ``env``."""
    try:
        config = load_config(env)
    except ConfigError as exc:
        return Outcome("invalid", f"Invalid input. {exc}")
    if config.mode == RELEASE_GATE and config.expected:
        return gate(config, config.expected, fetcher)
    return audit(config, fetcher, datetime.now(tz=UTC))


def _internal_error(exc: Exception, message: str) -> Outcome:
    """Log an unexpected error and return it as no verdict."""
    print(log_lines("".join(traceback.format_exception(exc))), file=sys.stderr)
    return Outcome("degraded", f"No verdict: internal {type(exc).__name__}{message}")


def main(fetcher: Fetcher = fetch) -> int:
    """Run the check and return its exit code."""
    # Python exits 1 on an uncaught error, which would read as skew.
    # pylint: disable=broad-exception-caught
    try:
        outcome = run(os.environ, fetcher)
    except Exception as exc:
        outcome = _internal_error(exc, ".")
    try:
        publish(outcome, os.environ)
    except Exception as exc:
        message = f" while reporting. {outcome.message}"
        outcome = _internal_error(exc, message)
        try:
            report = render(outcome)
            _log(outcome, report)
            _write_outputs(outcome, report, os.environ)
        except Exception as again:
            _internal_error(again, message)
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
