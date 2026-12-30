# SPDX-License-Identifier: MIT
"""The coverage in a results.v2 document: figures and judged thresholds (#2123)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from . import figures
from .declare import (
    LONG,
    MAX_COUNT,
    PERCENT,
    SHORT,
    CoverageState,
    MetricName,
    Say,
    refuse,
)


@dataclass(frozen=True, kw_only=True)
class Tool:
    """A program and its version."""

    name: Annotated[str, Say("Name, such as pytest", max=SHORT)]
    version: Annotated[
        str | None, Say("Version as the program gives it", max=SHORT)
    ] = None


@dataclass(frozen=True, kw_only=True)
class Metric:
    """One coverage figure as the file gives it. A total of 0: not measured."""

    covered: Annotated[int | None, Say("Covered", max=MAX_COUNT)] = None
    total: Annotated[int | None, Say("Total", max=MAX_COUNT)] = None
    percent: Annotated[
        str | None,
        Say("Percentage exactly as the tool wrote it", max=30, pattern=PERCENT),
    ] = None

    def __post_init__(self) -> None:
        """Check that the figure is complete and possible."""
        covered, total = self.covered, self.total
        refuse((covered is None) != (total is None), "covered needs total")
        refuse(total is None and self.percent is None, "the metric has no value")
        refuse((covered or 0) > (total or 0), "more covered than there is")


@dataclass(frozen=True, kw_only=True)
class Metrics:
    """The metrics the file holds, in the order every report shows them."""

    lines: Annotated[Metric | None, Say("Lines")] = None
    branches: Annotated[Metric | None, Say("Branches")] = None
    functions: Annotated[Metric | None, Say("Functions or methods")] = None
    statements: Annotated[Metric | None, Say("Statements")] = None
    regions: Annotated[Metric | None, Say("Regions (LLVM)")] = None
    instructions: Annotated[Metric | None, Say("Instructions (JaCoCo)")] = None
    lines_and_branches: Annotated[
        Metric | None, Say("coverage.py's combined figure")
    ] = None


@dataclass(frozen=True, kw_only=True)
class Threshold:
    """A threshold of the caller and the verdict of the gate that judged it."""

    metric: Annotated[MetricName, Say("The metric it is for")]
    minimum: Annotated[str, Say("As the caller wrote it", max=30, pattern=PERCENT)]
    verdict: Annotated[figures.Verdict, Say("The gate's verdict")]


@dataclass(frozen=True, kw_only=True)
class Coverage:
    """The coverage: a state, the figures and the thresholds."""

    state: Annotated[CoverageState, Say("What is known about the coverage")]
    reason: Annotated[str | None, Say("Why there is no figure", max=LONG)] = None
    tool: Annotated[Tool | None, Say("Program that measured it")] = None
    format: Annotated[
        str | None, Say("Format of the file, such as lcov", max=SHORT)
    ] = None
    metrics: Annotated[Metrics | None, Say("The figures")] = None
    thresholds: Annotated[
        tuple[Threshold, ...], Say("Judged thresholds", items=len(MetricName))
    ] = ()

    def __post_init__(self) -> None:
        """Check the state against the figures, and each verdict against its figure."""
        values = [getattr(self.metrics, name, None) for name in MetricName]
        measured = any(value and figures.measured(value) for value in values)
        state = self.state
        refuse(
            measured != (state is CoverageState.MEASURED),
            "the state is measured exactly when there is a figure",
        )
        refuse(
            any(values)
            and state not in (CoverageState.MEASURED, CoverageState.NOTHING_TO_MEASURE),
            f"figures do not go with the state {state}",
        )
        explained = (CoverageState.MISSING, CoverageState.UNREADABLE)
        refuse(state in explained and not self.reason, f"{state} needs a reason")
        names = [threshold.metric for threshold in self.thresholds]
        refuse(len(set(names)) < len(names), "two thresholds for one metric")
        for threshold in self.thresholds:
            value = getattr(self.metrics, threshold.metric, None)
            refuse(
                figures.judge(value, threshold.minimum) is not threshold.verdict,
                f"the verdict on {threshold.metric} contradicts its figure",
            )
