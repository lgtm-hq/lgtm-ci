"""Model GitHub's scheduling of the docs Pages deploy (#1918) on the real workflow.

The deploy job's admission ``if:`` and the stale-retry job's ``if:`` are read
from ``.github/workflows/deploy-pages.yml`` and evaluated the way GitHub does
for each schedule:

* "Re-run failed jobs" reruns failed jobs and the jobs that need them, and
  reuses the outputs of every successful job, the gate included;
* a concurrency group runs one job and keeps one pending one; a newly queued
  one replaces the pending one, which is cancelled.

Freshness inside the group is the reusable's ``Check the commit is still
current`` step (scripts/ci/actions/check-pages-commit-current.sh, exercised
in ``tests/bats/unit/actions/test_check_pages_commit_current.bats``).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[1].parent
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict[str, Any]:
    """Load one workflow file.

    Args:
        name: File name under .github/workflows.

    Returns:
        The parsed workflow.
    """
    loaded: dict[str, Any] = yaml.safe_load((WORKFLOWS / name).read_text())
    return loaded


def _evaluate(expression: str, needs: dict[str, Any], run_attempt: int) -> bool:
    """Evaluate the subset of GitHub expression syntax the deploy guards use.

    Args:
        expression: An ``if:`` value without ``${{ }}``.
        needs: Job results and outputs, as GitHub exposes them.
        run_attempt: ``github.run_attempt`` of the evaluating attempt.

    Returns:
        The expression's truth value.
    """
    text = " ".join(expression.split())
    if "||" in text or "!(" in text:
        raise ValueError(f"unsupported expression: {text}")
    return all(_term(term.strip(), needs, run_attempt) for term in text.split("&&"))


TERM = re.compile(r"^(?P<lhs>.+?) (?P<op>==|!=) (?P<rhs>.+)$")
OUTPUT = re.compile(r"^needs\.([\w-]+)\.outputs\.([\w-]+)$")
RESULT = re.compile(r"^needs\.([\w-]+)\.result$")


def _term(term: str, needs: dict[str, Any], run_attempt: int) -> bool:
    """Evaluate one ``&&`` operand: ``always()`` or a comparison.

    Args:
        term: The operand.
        needs: Job results and outputs.
        run_attempt: ``github.run_attempt``.

    Returns:
        The operand's truth value.

    Raises:
        ValueError: The operand is not a form the guards use.
    """
    if term == "always()":
        return True
    match = TERM.match(term)
    if not match:
        raise ValueError(f"unsupported operand: {term}")
    lhs = _value(match["lhs"], needs, run_attempt)
    rhs = _value(match["rhs"], needs, run_attempt)
    return lhs == rhs if match["op"] == "==" else lhs != rhs


def _value(operand: str, needs: dict[str, Any], run_attempt: int) -> str:
    """Resolve one comparison operand to the string GitHub would compare.

    Args:
        operand: A quoted literal, a needs output or result, or the formatted attempt.
        needs: Job results and outputs.
        run_attempt: ``github.run_attempt``.

    Returns:
        The operand's value.

    Raises:
        ValueError: The operand is not a form the guards use.
    """
    if operand == "format('{0}', github.run_attempt)":
        return str(run_attempt)
    if len(operand) >= 2 and operand[0] == operand[-1] == "'":
        return operand[1:-1]
    output = OUTPUT.match(operand)
    if output:
        return str(needs[output[1]]["outputs"].get(output[2], ""))
    result = RESULT.match(operand)
    if result:
        return str(needs[result[1]]["result"])
    raise ValueError(f"unsupported operand: {operand}")


@dataclass
class Group:
    """One concurrency group: one running job, at most one pending."""

    running: str | None = None
    pending: str | None = None
    cancelled: list[str] = field(default_factory=list)

    def admit(self, run: str) -> None:
        """Queue a run the way GitHub does.

        Args:
            run: The run entering the group.
        """
        if self.running is None:
            self.running = run
        else:
            if self.pending is not None:
                self.cancelled.append(self.pending)
            self.pending = run

    def finish(self) -> None:
        """Finish the running job and start the pending one."""
        self.running, self.pending = self.pending, None


DEPLOY = _workflow("deploy-pages.yml")["jobs"]
ADMIT = DEPLOY["deploy"]["if"]
REFUSE = DEPLOY["refuse-stale-retry"]["if"]


def _gate(attempt: int, publish: str = "true") -> dict[str, Any]:
    """Needs context with one successful gate decision.

    Args:
        attempt: The run attempt the gate decided in.
        publish: The gate's publish output.

    Returns:
        A ``needs`` mapping for the deploy and stale-retry jobs.
    """
    gate = {
        "result": "success",
        "outputs": {"publish": publish, "attempt": str(attempt)},
    }
    return {
        "gate": gate,
        "build": {"result": "success", "outputs": {}},
        "deploy": {"result": "skipped"},
    }


def test_a_fresh_gate_admits_its_own_attempt() -> None:
    """A normal run: the gate decided in this attempt, so the deploy is admitted."""
    assert_that(_evaluate(ADMIT, _gate(1), run_attempt=1)).is_true()
    assert_that(_evaluate(REFUSE, _gate(1), run_attempt=1)).is_false()
    # "Re-run all jobs" reruns the gate too, which decides again in attempt 2.
    assert_that(_evaluate(ADMIT, _gate(2), run_attempt=2)).is_true()


def test_superseded_gate_is_never_admitted() -> None:
    """publish=false keeps the deploy out of the group and is not a failure."""
    assert_that(_evaluate(ADMIT, _gate(1, publish="false"), run_attempt=1)).is_false()
    assert_that(_evaluate(REFUSE, _gate(1, publish="false"), run_attempt=1)).is_false()


def test_schedule_a_failed_deploy_retried_after_newer_docs_published() -> None:
    """A passes its gate, its deploy fails, B publishes, then A reruns failed jobs."""
    pages = Group()
    published: list[str] = []
    # Attempt 1 of A: gate passes, the deploy is admitted and fails.
    assert_that(_evaluate(ADMIT, _gate(1), run_attempt=1)).is_true()
    pages.admit("A")
    pages.finish()  # A's deploy failed: nothing published.
    # B changes the docs, passes its own gate and publishes.
    assert_that(_evaluate(ADMIT, _gate(1), run_attempt=1)).is_true()
    pages.admit("B")
    published.append(pages.running or "")
    pages.finish()
    # "Re-run failed jobs" on A: the deploy and the job that needs it rerun in
    # attempt 2; the gate's attempt-1 outputs are reused.
    retry = _gate(1)
    retry["deploy"]["result"] = "skipped"
    admitted = _evaluate(ADMIT, retry, run_attempt=2)
    if admitted:
        pages.admit("A-retry")
        published.append(pages.running or "")
    assert_that(admitted).is_false()
    assert_that(_evaluate(REFUSE, retry, run_attempt=2)).is_true()
    assert_that(published).is_equal_to(["B"])
    assert_that(pages.cancelled).is_empty()


def test_schedule_b_retry_while_a_deploy_runs_and_newer_b_is_pending() -> None:
    """A retries while C holds the Pages group and newer B waits: B is not evicted."""
    pages = Group()
    pages.admit("C")
    pages.admit("B")
    retry = _gate(1)
    if _evaluate(ADMIT, retry, run_attempt=2):
        pages.admit("A-retry")
    assert_that(pages.pending).is_equal_to("B")
    assert_that(pages.cancelled).is_empty()
    pages.finish()
    assert_that(pages.running).is_equal_to("B")
    assert_that(_evaluate(REFUSE, retry, run_attempt=2)).is_true()


def test_admission_without_the_attempt_check_would_reuse_a_stale_gate() -> None:
    """Why the attempt check exists: the publish output alone survives a retry."""
    assert_that(
        _evaluate("needs.gate.outputs.publish == 'true'", _gate(1), run_attempt=2)
    ).is_true()
    assert_that(ADMIT).contains(
        "needs.gate.outputs.attempt == format('{0}', github.run_attempt)"
    )


def test_a_delayed_candidate_is_rechecked_inside_the_group_before_publishing() -> None:
    """A run admitted late is judged again, inside the group, before deploy-pages."""
    deploy_with = DEPLOY["deploy"]["with"]
    assert_that(deploy_with["current-commit"]).is_equal_to(
        "${{ needs.build.outputs.candidate }}"
    )
    assert_that(deploy_with["current-paths"]).is_equal_to(
        "${{ needs.gate.outputs.paths }}"
    )
    assert_that(deploy_with["current-branch"]).is_equal_to("main")
    reusable = _workflow("reusable-deploy-pages.yml")
    concurrency = reusable["concurrency"]
    assert_that(concurrency["group"]).is_equal_to(
        "pages-${{ github.repository }}-${{ github.ref }}"
    )
    steps = reusable["jobs"]["deploy"]["steps"]
    names = [step.get("name") for step in steps]
    check = names.index("Check the commit is still current")
    publish = names.index("Deploy to GitHub Pages")
    assert_that(check).is_less_than(publish)
    step = steps[check]
    assert_that(step["if"]).is_equal_to("inputs.current-commit != ''")
    assert_that(step["env"]["MODE"]).is_equal_to("enforce")
    assert_that(step["run"]).ends_with(
        "scripts/ci/actions/check-pages-commit-current.sh"
    )
    # Between the check and the publish GitHub is only asked who can read the site,
    # the last answer before it goes out (#2203), and the agent is rechecked.
    between = names[check + 1 : publish]
    assert_that(between).is_equal_to(
        [
            "Look who could read the site",
            "Recheck harden-runner agent before Deploy to GitHub Pages",
        ]
    )
