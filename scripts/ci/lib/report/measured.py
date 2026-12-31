# SPDX-License-Identifier: MIT
"""The coverage in a results.v2 record: figures and judged thresholds (#2123)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Annotated

from . import figures
from .declare import (
    LONG,
    MAX_COUNT,
    MAX_FILES,
    PERCENT,
    SHORT,
    CoverageState,
    MetricName,
    OnEmpty,
    Say,
    Unmeasured,
    Verdict,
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
    """One coverage figure as the file gives it. A total of 0: the code has none."""

    covered: Annotated[int | None, Say("Covered", max=MAX_COUNT)] = None
    total: Annotated[int | None, Say("Total", max=MAX_COUNT)] = None
    percent: Annotated[
        str | None,
        Say("Percentage in the tool's own digits", max=40, pattern=PERCENT),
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


#: Code without any of these is no code. Of every other metric it may have none.
ALWAYS = (MetricName.LINES, MetricName.LINES_AND_BRANCHES)


@dataclass(frozen=True, kw_only=True)
class Threshold:
    """A threshold of the caller and the verdict of the gate that judged it."""

    metric: Annotated[MetricName, Say("The metric it is for")]
    minimum: Annotated[str, Say("Percentage from 0 to 100", max=40, pattern=PERCENT)]
    verdict: Annotated[Verdict, Say("The gate's verdict")]
    replaces: Annotated[
        str | None,
        Say("The general threshold it took the place of", max=40, pattern=PERCENT),
    ] = None


@dataclass(frozen=True, kw_only=True)
class RawFile:
    """A coverage file of a shard, in the folder ``coverage`` beside the record."""

    name: Annotated[str, Say("Its name in that folder", max=LONG, pattern=r"[^/\\]+")]
    sha256: Annotated[str, Say("Its checksum", max=64, pattern=r"[0-9a-f]{64}")]


@dataclass(frozen=True, kw_only=True)
class NotMeasured:
    """A file of the chosen folders that the figures say nothing true about."""

    file: Annotated[str, Say("Path in the repository", max=LONG)]
    why: Annotated[Unmeasured, Say("Why the tool could not measure it")]


@dataclass(frozen=True, kw_only=True)
class Scope:
    """Which files the figures are about, where the run itself chose them."""

    files: Annotated[int, Say("Files the figures count", max=MAX_COUNT)]
    not_measured: Annotated[
        tuple[NotMeasured, ...],
        Say("Files without a true figure; no lines are counted up", items=MAX_FILES),
    ] = ()

    @property
    def said(self) -> str:
        """Say how many files are not measured, for beside a percentage."""
        number = len(self.not_measured)
        noun = "file" if number == 1 else "files"
        return f"{number} {noun} not measured" if number else ""


@dataclass(frozen=True, kw_only=True)
class Measurement:
    """What is known about the coverage, before anyone asks for a threshold."""

    state: Annotated[CoverageState, Say("What is known about the coverage")]
    reason: Annotated[str | None, Say("Why there is no figure", max=LONG)] = None
    tool: Annotated[Tool | None, Say("Program that measured it")] = None
    format: Annotated[
        str | None, Say("Format of the file, such as lcov", max=SHORT)
    ] = None
    metrics: Annotated[Metrics | None, Say("The figures")] = None
    on_empty: Annotated[
        OnEmpty | None, Say("The caller's coverage-on-empty, where there is one")
    ] = None
    left_out: Annotated[
        tuple[MetricName, ...],
        Say(
            "Metrics the files hold that several files could not join; none "
            "has a figure, and a threshold on one is not measured",
            items=len(MetricName),
        ),
    ] = ()

    def __post_init__(self) -> None:
        """Check the state against the figures."""
        values = [self.figure(name) for name in MetricName]
        state = self.state
        refuse(
            any(map(figures.measured, values)) != (state is CoverageState.MEASURED),
            "the state is measured exactly when there is a figure",
        )
        refuse(
            any(values)
            and state not in (CoverageState.MEASURED, CoverageState.NOTHING_TO_MEASURE),
            f"figures do not go with the state {state}",
        )
        explained = (CoverageState.MISSING, CoverageState.UNREADABLE)
        refuse(state in explained and not self.reason, f"{state} needs a reason")
        refuse(
            any(self.figure(name) for name in self.left_out),
            "a metric that is left out has no figure",
        )

    def figure(self, name: MetricName) -> Metric | None:
        """Return the figure of a metric, if the file holds it."""
        metric: Metric | None = getattr(self.metrics, name.value, None)
        return metric

    def none_of(self, name: MetricName) -> bool:
        """Tell whether the tool says that this code has none, such as no branch.

        A reader hands on a total of 0 only where the tool counts it as complete.
        """
        metric = self.figure(name)
        empty = metric is not None and metric.total == 0
        return empty and name not in ALWAYS and self.state is CoverageState.MEASURED

    def verdict(self, name: MetricName, minimum: str) -> Verdict:
        """Judge a threshold. The one place where a gate gets its verdict.

        Where there is no branch, no branch was missed.
        """
        if self.none_of(name):
            return Verdict.MET
        nothing = self.state is CoverageState.NOTHING_TO_MEASURE
        if nothing and self.on_empty is OnEmpty.NOT_APPLICABLE:
            return Verdict.SKIPPED
        return figures.judge(self.figure(name), minimum)


@dataclass(frozen=True, kw_only=True)
class Coverage(Measurement):
    """The coverage: a state, the figures and the thresholds."""

    thresholds: Annotated[
        tuple[Threshold, ...], Say("Judged thresholds", items=len(MetricName))
    ] = ()
    raw_files: Annotated[
        tuple[RawFile, ...],
        Say(
            "All files a shard's part is in; the job that adds them up needs each",
            items=MAX_FILES,
        ),
    ] = ()
    scope: Annotated[
        Scope | None, Say("The files behind the figures; only shell coverage has it")
    ] = None

    def __post_init__(self) -> None:
        """Check each verdict against its figure too."""
        super().__post_init__()
        names = [threshold.metric for threshold in self.thresholds]
        refuse(len(set(names)) < len(names), "two thresholds for one metric")
        for threshold in self.thresholds:
            verdict = self.verdict(threshold.metric, threshold.minimum)
            refuse(
                verdict is not threshold.verdict,
                f"the verdict on {threshold.metric} contradicts its figure",
            )

    def judged(self, minimums: Mapping[MetricName, str]) -> Coverage:
        """Return this coverage with a verdict on each of the caller's thresholds."""
        thresholds = tuple(
            Threshold(
                metric=name,
                minimum=minimums[name],
                verdict=self.verdict(name, minimums[name]),
            )
            for name in MetricName
            if name in minimums
        )
        return replace(self, thresholds=thresholds)
