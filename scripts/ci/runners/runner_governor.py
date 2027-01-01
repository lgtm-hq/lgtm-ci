#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pick Blacksmith while its free minutes last, else GitHub's runners (#906).

Blacksmith is chosen only while a $0 spend limit that blocks new jobs is in
force, so a late or missed switch fails jobs instead of costing money. See
docs/runner-governor.md.
"""

from __future__ import annotations

import argparse
import http.client
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# python3 -I leaves the folder of the libraries off sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
github_host: Any = importlib.import_module("github_host")

ORG = "lgtm-hq"
VARIABLE = f"orgs/{ORG}/actions/variables/LGTM_CI_RUNNER"
GITHUB_RUNNER = "ubuntu-26.04"
BLACKSMITH_RUNNER = "blacksmith-2vcpu-ubuntu-2604"
FREE_MINUTES = 3000
BUDGET_MINUTES = 2700
CONTRACT = Path(__file__).with_name("usage-contract.json")

Blacksmith = Callable[..., Any]


class GovernorError(Exception):
    """An unavailable or implausible reading; the runner stays as it is."""


def number(value: Any, name: str) -> float:
    """Return a JSON number that is finite and not negative."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GovernorError(f"Invalid {name}")
    try:
        found = float(value)
    except OverflowError as exc:
        raise GovernorError(f"Invalid {name}") from exc
    if not 0 <= found < float("inf"):
        raise GovernorError(f"Invalid {name}")
    return found


def settings(env: Any) -> tuple[str, int]:
    """Return the Blacksmith label and the budget in free minutes."""
    label = env.get("LGTM_CI_RUNNER_BLACKSMITH_LABEL") or BLACKSMITH_RUNNER
    if not re.fullmatch(r"blacksmith-[a-zA-Z0-9_.-]+", label):
        raise GovernorError("Invalid LGTM_CI_RUNNER_BLACKSMITH_LABEL")
    budget = env.get("LGTM_CI_RUNNER_BUDGET_MINUTES") or str(BUDGET_MINUTES)
    if not re.fullmatch(r"[0-9]{1,4}", budget) or int(budget) > FREE_MINUTES:
        raise GovernorError(
            f"LGTM_CI_RUNNER_BUDGET_MINUTES must be 0 to {FREE_MINUTES}",
        )
    return label, int(budget)


def runner_limits(answer: Any) -> list[Any]:
    """Return the spend limits that cover GitHub Actions runners.

    An entry without a readable group stays in, because it could be one of them.
    """
    limits = answer.get("limits") if isinstance(answer, dict) else None
    if not isinstance(limits, list):
        raise GovernorError("Unreadable Blacksmith spend limits")
    groups = [x.get("group") if isinstance(x, dict) else None for x in limits]
    if "runners" not in groups:
        raise GovernorError("No GitHub Actions entry in the Blacksmith spend limits")
    return [
        limit
        for limit, group in zip(limits, groups, strict=True)
        if group == "runners" or not group or not isinstance(group, str)
    ]


def limit_reached(usage: Any) -> bool:
    """Return whether one spend is blocked or above $0."""
    if not isinstance(usage, dict):
        raise GovernorError("Unreadable Blacksmith spend")
    blocked = usage.get("blocked")
    if blocked is True or number(usage.get("spent_usd"), "spend") > 0:
        return True
    if blocked is not False:
        raise GovernorError("Unreadable Blacksmith spend")
    return False


def paid_use_risk(limits: list[Any]) -> str:
    """Say why Blacksmith could cost money or refuse jobs; empty when neither.

    One clear sign is enough: another value that cannot be read must not keep
    the jobs on a runner that could cost money.
    """
    entries = [x for x in limits if isinstance(x, dict)]
    for limit in entries:
        # Name the condition only: the log is public.
        for name, held in (
            ("set", limit.get("set") is True),
            ("enforced", limit.get("enforced") is True),
            ("blocking", limit.get("action") == "block"),
            ("$0", held_at_zero(limit.get("limit_usd"))),
        ):
            if not held:
                return f"the Blacksmith spend limit is not {name}"
    unreadable = [x for x in limits if x not in entries or x.get("group") != "runners"]
    for limit in entries:
        spending = limit.get("usage")
        for usage in spending if isinstance(spending, list) and spending else [None]:
            try:
                if limit_reached(usage):
                    return "the Blacksmith spend limit is reached"
            except GovernorError:
                unreadable.append(limit)
    if unreadable:
        raise GovernorError("Unreadable Blacksmith spend limit")
    return ""


def held_at_zero(value: Any) -> bool:
    """Return whether a limit is the number 0, not a missing or false value."""
    return not isinstance(value, bool) and value == 0


def limit_period(limit: dict[str, Any]) -> tuple[datetime, datetime]:
    """Return the start and the end of the billing period one limit names."""
    try:
        period = limit["period"]
        whole = period["window"] == "billing_period"
        start, end = (
            datetime.fromisoformat(period[key]) for key in ("start", "resets_at")
        )
        if start.utcoffset() is None or end.utcoffset() is None:
            raise GovernorError("Blacksmith billing period without a time zone")
        start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    except (KeyError, OverflowError, TypeError, ValueError) as exc:
        raise GovernorError("Unreadable Blacksmith billing period") from exc
    if not whole:
        raise GovernorError("Blacksmith names another billing period")
    return start, end


def billing_period(limits: list[dict[str, Any]], now: datetime) -> tuple[str, str]:
    """Return the start of the billing period and now, as the CLI takes them."""
    periods = {limit_period(limit) for limit in limits}
    if len(periods) != 1:
        raise GovernorError("Blacksmith spend limits name different billing periods")
    start, end = periods.pop()
    if not start <= now < end:
        raise GovernorError("Blacksmith names another billing period")
    # The CLI takes whole seconds and refuses a range that ends where it starts.
    until = max(now, start + timedelta(seconds=1)).astimezone(timezone.utc)
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    return start.strftime(stamp), until.strftime(stamp)


def free_minutes_used(answer: Any, contract: Any, period: tuple[str, str]) -> float:
    """Convert the period's usage to free (x64, 2 vCPU) minutes.

    The CLI prints 0 for every field its backend leaves out, so a zero counts
    only when the answer names the requested period and no job ran.
    """
    try:
        if contract["verified"] is not True:
            raise GovernorError("Usage contract is not verified")
        total = answer
        for part in contract["blacksmith_total_path"]:
            total = total[part]
        units: float = contract["blacksmith_units_per_free_minute"]
        used = number(total, "usage") / units
        if (answer["window"]["start"], answer["window"]["end"]) != period:
            raise GovernorError("Blacksmith usage is for another period")
        jobs = number(answer["summary"]["jobs"], "job count")
        if not jobs.is_integer():
            raise GovernorError("Invalid job count")
        if used == 0 and jobs:
            raise GovernorError("Blacksmith reports jobs but no minutes")
    except (ArithmeticError, KeyError, TypeError) as exc:
        raise GovernorError("Unreadable Blacksmith usage") from exc
    return used


def decide(blacksmith: Blacksmith, env: Any, now: datetime) -> tuple[str, str]:
    """Return the runner label to use now and the reason."""
    label, budget = settings(env)
    limits = runner_limits(blacksmith("limits", "--group", "runners"))
    if risk := paid_use_risk(limits):
        return GITHUB_RUNNER, risk
    start, end = billing_period(limits, now)
    answer = blacksmith("--start-time", start, "--end-time", end)
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    used = free_minutes_used(answer, contract, (start, end))
    reason = f"{used:.0f} free Blacksmith minutes used, switching at {budget}"
    return (label if used < budget else GITHUB_RUNNER), reason


def run_blacksmith(*arguments: str) -> Any:
    """Run ``blacksmith usage`` signed in from stdin, in a HOME deleted after.

    Its output is never printed: errors could repeat the token.
    """
    token = os.environ.get("BLACKSMITH_ORG_TOKEN")
    if not token:
        raise GovernorError("Missing secret BLACKSMITH_ORG_TOKEN")
    keep = ("PATH", "TMPDIR", "LANG", "SSL_CERT_FILE", "SSL_CERT_DIR")
    env = {key: os.environ[key] for key in keep if key in os.environ}
    env |= {"BLACKSMITH_ORG": ORG, "BLACKSMITH_DISABLE_AUTO_UPDATE": "1"}
    login = ["auth", "login", "--api-token", "-", "--non-interactive"]
    with tempfile.TemporaryDirectory(prefix="runner-governor-") as home:
        env["HOME"] = home
        try:
            for command in (
                [*login, "--organization", ORG],
                ["usage", *arguments, "--format", "json"],
            ):
                result = subprocess.run(
                    ["blacksmith", *command],
                    input=token if command[0] == "auth" else "",
                    text=True,
                    env=env,
                    check=True,
                    capture_output=True,
                    timeout=60,
                )
            return json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise GovernorError(f"'blacksmith {command[0]}' failed") from exc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward the credential to a redirect target."""

    def redirect_request(self, *_args: Any, **_kwargs: Any) -> None:
        """Refuse every redirect."""


def github(method: str = "GET", body: Any = None) -> Any:
    """Read or change the runner variable; errors name no response content."""
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise GovernorError("Missing GH_TOKEN")
    request = urllib.request.Request(
        f"{github_host.api_url()}/{VARIABLE}",
        data=json.dumps(body).encode() if body else None,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=60) as response:
            return json.loads(response.read() or "null")
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise GovernorError(f"GitHub {method} of LGTM_CI_RUNNER failed") from exc


def govern(*, dry_run: bool) -> str:
    """Set the variable to the chosen runner and say what happened."""
    runner, reason = decide(run_blacksmith, os.environ, datetime.now(timezone.utc))
    current = github()
    if not isinstance(current, dict) or "value" not in current:
        raise GovernorError("LGTM_CI_RUNNER does not exist")
    # The way back to GitHub is always open.
    if runner != GITHUB_RUNNER and current.get("visibility") != "selected":
        raise GovernorError("LGTM_CI_RUNNER must be visible to selected repositories")
    if current["value"] == runner:
        return f"Unchanged: {runner} ({reason})"
    change = f"to {runner} ({reason})"
    if dry_run:
        return f"Dry run, nothing changed. Would switch {change}"
    # Only the value: the repository list and visibility belong to a person.
    github("PATCH", {"value": runner})
    return f"Switched {change}"


def main(argv: list[str] | None = None) -> int:
    """Report on stdout and in the step summary; exit 1 when nothing was decided."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", choices=("true", "false"), default="true")
    dry_run = parser.parse_args(argv).dry_run == "true"
    try:
        line, code = govern(dry_run=dry_run), 0
    except GovernorError as exc:
        line, code = f"Failed, the runner was not changed by this run: {exc}", 1
    print(line)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(f"### Runner governor\n\n{line}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
