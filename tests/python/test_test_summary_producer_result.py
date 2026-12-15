# SPDX-License-Identifier: MIT
"""The test facades hand the publisher their producer's own result (#1787).

Each facade's comment job passes ``reusable-publish-test-summary.yml`` a
``job-result``. These tests evaluate each comment job's ``if:`` and
``job-result`` from the workflow itself over every producer state, mixed
states included: an actual test failure wins over a cancelled or skipped
aggregate, a cancelled or never-started producer wins over the aggregate
failure its missing results cause, and a shell run with shards never reads the
unused single test job. Every job those expressions read must be a direct
dependency of the comment job, so removing that wiring fails here. The
publisher's own steps run in ``test_test_summary_publisher_runs.py``.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import (
    PUBLISHER,
    WORKFLOWS,
    admitted,
    facade_context,
    load,
    publisher_job,
    render,
    string,
)

RESULTS_OF = ("success", "failure", "cancelled", "skipped")
NEEDS = re.compile(r"\bneeds\.([A-Za-z0-9_-]+)\.")


def _needs(**results: str) -> dict[str, str]:
    """Bind ``needs.<job>.result`` for each keyword (underscores read as -)."""
    return {
        f"needs.{job.replace('_', '-')}.result": result
        for job, result in results.items()
    }


AGGREGATE_PASSED = {"needs.aggregate.outputs.passed": "true"}
NODE_PASSED = {"needs.aggregate-tests.outputs.passed": "true"}
# (facade, scenario, needs, expected job-result or None when not admitted)
SCENARIOS: list[tuple[str, str, dict[str, str], str | None]] = []
for _facade in ("reusable-test-python.yml", "reusable-rust-test.yml"):
    SCENARIOS += [
        (
            _facade,
            "passed",
            _needs(prepare="success", test="success", aggregate="success")
            | AGGREGATE_PASSED,
            "success",
        ),
        (
            _facade,
            "tests-failed",
            _needs(prepare="success", test="failure", aggregate="failure"),
            "failure",
        ),
        (
            _facade,
            "red-after-passed",
            _needs(prepare="success", test="success", aggregate="failure")
            | AGGREGATE_PASSED,
            "failure",
        ),
        (
            _facade,
            "tests-failed-aggregate-cancelled",
            _needs(prepare="success", test="failure", aggregate="cancelled"),
            None,
        ),
        (
            _facade,
            "prepare-failed",
            _needs(prepare="failure", test="skipped", aggregate="failure"),
            None,
        ),
        (
            _facade,
            "test-cancelled",
            _needs(prepare="success", test="cancelled", aggregate="failure"),
            None,
        ),
    ]
for _facade, _test in (
    ("reusable-test-node.yml", "test_vitest"),
    ("reusable-test-node-custom.yml", "test"),
):
    SCENARIOS += [
        (
            _facade,
            "passed",
            _needs(prepare="success", aggregate_tests="success", **{_test: "success"})
            | NODE_PASSED,
            "success",
        ),
        (
            _facade,
            "tests-failed",
            _needs(prepare="success", aggregate_tests="failure", **{_test: "failure"}),
            "failure",
        ),
        (
            _facade,
            "tests-failed-aggregate-cancelled",
            _needs(
                prepare="success", aggregate_tests="cancelled", **{_test: "failure"}
            ),
            "failure",
        ),
        (
            _facade,
            "tests-failed-aggregate-skipped",
            _needs(prepare="success", aggregate_tests="skipped", **{_test: "failure"}),
            None,
        ),
        (
            _facade,
            "red-after-passed",
            _needs(prepare="success", aggregate_tests="failure", **{_test: "success"})
            | NODE_PASSED,
            "failure",
        ),
        (
            _facade,
            "prepare-failed",
            _needs(prepare="failure", aggregate_tests="failure", **{_test: "skipped"}),
            "failure",
        ),
        (
            _facade,
            "prepare-cancelled",
            _needs(
                prepare="cancelled", aggregate_tests="failure", **{_test: "skipped"}
            ),
            "cancelled",
        ),
        (
            _facade,
            "test-cancelled",
            _needs(
                prepare="success", aggregate_tests="failure", **{_test: "cancelled"}
            ),
            "cancelled",
        ),
        (
            _facade,
            "test-never-started",
            _needs(prepare="success", aggregate_tests="failure", **{_test: "skipped"}),
            "skipped",
        ),
        (
            _facade,
            "aggregate-cancelled",
            _needs(
                prepare="success", aggregate_tests="cancelled", **{_test: "success"}
            ),
            "cancelled",
        ),
        (
            _facade,
            "draft-skip",
            _needs(prepare="success", aggregate_tests="skipped", **{_test: "skipped"}),
            None,
        ),
    ]
_UNSHARDED = {
    "shard_setup": "skipped",
    "test_sharded": "skipped",
    "aggregate": "skipped",
}
SCENARIOS += [
    (
        "reusable-test-shell.yml",
        f"single-{result}",
        _needs(test=result, **_UNSHARDED),
        result,
    )
    for result in RESULTS_OF
]
_SHARDED = {"test": "skipped", "shard_setup": "success"}
SCENARIOS += [
    (
        "reusable-test-shell.yml",
        "sharded-passed",
        _needs(**_SHARDED, test_sharded="success", aggregate="success"),
        "success",
    ),
    (
        "reusable-test-shell.yml",
        "sharded-failed",
        _needs(**_SHARDED, test_sharded="failure", aggregate="failure"),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-failed-aggregate-cancelled",
        _needs(**_SHARDED, test_sharded="failure", aggregate="cancelled"),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-failed-aggregate-skipped",
        _needs(**_SHARDED, test_sharded="failure", aggregate="skipped"),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-cancelled",
        _needs(**_SHARDED, test_sharded="cancelled", aggregate="failure"),
        "cancelled",
    ),
    (
        "reusable-test-shell.yml",
        "active-shards-skipped",
        _needs(**_SHARDED, test_sharded="skipped", aggregate="failure"),
        "skipped",
    ),
    (
        "reusable-test-shell.yml",
        "aggregate-cancelled",
        _needs(**_SHARDED, test_sharded="success", aggregate="cancelled"),
        "cancelled",
    ),
    (
        "reusable-test-shell.yml",
        "aggregate-skipped",
        _needs(**_SHARDED, test_sharded="success", aggregate="skipped"),
        "skipped",
    ),
    (
        "reusable-test-shell.yml",
        "shard-setup-failed",
        _needs(
            test="skipped",
            shard_setup="failure",
            test_sharded="skipped",
            aggregate="skipped",
        ),
        "failure",
    ),
    (
        "reusable-test-shell.yml",
        "shard-setup-cancelled",
        _needs(
            test="skipped",
            shard_setup="cancelled",
            test_sharded="skipped",
            aggregate="skipped",
        ),
        "cancelled",
    ),
]
for _facade, _job in (
    ("reusable-test-e2e-playwright.yml", "test"),
    ("reusable-coverage.yml", "coverage"),
):
    _passed = {f"needs.{_job}.outputs.passed": "true"}
    SCENARIOS += [
        (_facade, "passed", _needs(**{_job: "success"}) | _passed, "success"),
        (_facade, "red-after-passed", _needs(**{_job: "failure"}) | _passed, "failure"),
        (_facade, "not-passed", _needs(**{_job: "success"}), "failure"),
        (_facade, "cancelled", _needs(**{_job: "cancelled"}), "cancelled"),
        (_facade, "skipped", _needs(**{_job: "skipped"}), "skipped"),
    ]
SCENARIOS += [
    ("reusable-site-quality.yml", result, _needs(site_test=result), result)
    for result in RESULTS_OF
]


@pytest.mark.parametrize(
    ("facade", "needs", "expected"),
    [
        pytest.param(facade, needs, expected, id=f"{facade}:{scenario}")
        for facade, scenario, needs, expected in SCENARIOS
    ],
)
def test_comment_job_passes_the_producer_result(
    facade: str,
    needs: dict[str, str],
    expected: str | None,
) -> None:
    """Admitted states carry the producer's result; the rest post no comment."""
    job = publisher_job(facade)
    # Site quality comments only with a Vitest report path set.
    requested = {
        "inputs.publish-test-summary": True,
        "inputs.vitest-json-path": "site/vitest.json",
    }
    context = facade_context(facade, requested | needs)
    assert_that(admitted(job["if"], context)).described_as("admitted").is_equal_to(
        expected is not None,
    )
    if expected is None:
        return
    job_result = string(render(job["with"]["job-result"], context))
    assert_that(job_result).is_equal_to(expected)


def _callers() -> set[str]:
    """Every reusable workflow that calls the publisher."""
    return {
        path.name
        for path in WORKFLOWS.glob("reusable-*.yml")
        if path.name != PUBLISHER
        and any(
            str(job.get("uses", "")).endswith(PUBLISHER)
            for job in (load(path.name).get("jobs") or {}).values()
        )
    }


def test_every_test_facade_is_covered() -> None:
    """A new facade that calls the publisher needs its own scenarios here."""
    assert_that({facade for facade, *_ in SCENARIOS}).is_equal_to(_callers())


@pytest.mark.parametrize("facade", sorted(_callers()))
def test_comment_job_depends_on_every_job_it_reads(facade: str) -> None:
    """A job job-result or if: reads is in needs:, or GitHub reads it as null."""
    job = publisher_job(facade)
    needs = job["needs"]
    listed = {needs} if isinstance(needs, str) else set(needs)
    read = set(NEEDS.findall(f"{job['if']} {job['with']['job-result']}"))
    assert_that(listed).described_as(facade).contains(*sorted(read))


@pytest.mark.parametrize(
    ("facade", "test_job"),
    [
        ("reusable-test-node.yml", "test-vitest"),
        ("reusable-test-node-custom.yml", "test"),
        ("reusable-test-shell.yml", "test-sharded"),
    ],
)
def test_comment_job_reads_the_test_job_directly(facade: str, test_job: str) -> None:
    """The test job's result comes from needs:, never through an aggregate output."""
    job = publisher_job(facade)
    assert_that(job["needs"]).contains(test_job)
    job_result: Any = job["with"]["job-result"]
    assert_that(job_result).contains(f"needs.{test_job}.result == 'failure'")
    assert_that(job_result).does_not_contain("outputs.test-result")
