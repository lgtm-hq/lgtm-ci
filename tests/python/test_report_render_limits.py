# SPDX-License-Identifier: MIT
"""The one renderer on untrusted text and on too much to show (#2123)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import fields, is_dataclass, replace
from functools import partial
from typing import Any, cast, get_args, get_type_hints

import pytest
import report_build as sample
from assertpy import assert_that
from report import codec, declare, markup, measured, model, render, tested, view
from report_rules import faults

Options = view.Options


def shown(*records: Any, **options: Any) -> str:
    """Return the report of records."""
    text: str = render.render(view.line_up(records), Options(**options))
    return text


# --- text that wants to act ----------------------------------------------------

PAYLOADS = {
    "html": "</code></summary></details><img src=x onerror=alert(1)><!-- c -->",
    "mention": "@org/team @user #12 GH-3 o/r#4 o/r/issues/5",
    "link": "[x](https://evil.example) https://evil.example/pull/1 www.evil.example",
    "code": "`` ` ``` a`b",
    "pipe": "a|b\\|c\\\\|d | | |",
    "lines": "a\n\n## Title\n> [!TIP]\n> **✅ fine**\n```\n| x |\r---",
    "marker": "<!-- lgtm-ci:python-test-results -->",
    "hidden": "\u202egnp.exe\u2066 a\u200bb \x1b[31mred\x1b[0m",
    "right-to-left": "שלום עולם مرحبا",
    "style": "*b* _i_ ~~s~~ $m$ ![i](https://evil.example/i.png) &lt;b&gt;",
    "long": "W" * 2000,
}


def free_texts(kind: Any) -> dict[str, Any]:
    """Return the fields of a class of the model that hold free text."""
    hints = get_type_hints(kind, include_extras=True)
    found = {}
    for item in fields(kind):
        inner, says = get_args(hints[item.name])
        text = str in (inner, *get_args(inner))
        if text and not says.pattern and item.name not in ("cut", "hidden"):
            found[item.name] = says
    return found


def poisoned(value: Any, text: str, seen: set[str] | None = None) -> Any:
    """Return a value of the model with the text in every field that is free text."""
    if isinstance(value, tuple):
        return tuple(poisoned(part, text, seen) for part in value)
    if not is_dataclass(value) or isinstance(value, type):
        return value
    free = free_texts(type(value))
    changes: dict[str, Any] = {}
    for item in fields(value):
        old = getattr(value, item.name)
        if item.name in free and old:
            most = free[item.name].max
            changes[item.name] = (
                f"{old[:1]}{text}"[:most]
                if isinstance(old, str)
                else tuple(f"{part[:1]}{text}"[:most] for part in old)
            )
            if seen is not None:
                seen.add(f"{type(value).__name__}.{item.name}")
        else:
            changes[item.name] = poisoned(old, text, seen)
    result: Any = replace(value, **changes)
    return result


def every_free_text(kind: Any, found: set[str]) -> set[str]:
    """Return Class.field for each free text a record can hold."""
    for says in get_type_hints(kind, include_extras=True).values():
        inner = get_args(says)[0]
        for part in (inner, *get_args(inner)):
            if isinstance(part, type) and is_dataclass(part):
                every_free_text(part, found)
    found |= {f"{kind.__name__}.{name}" for name in free_texts(kind)}
    return found


def full_record(place: Any = None) -> Any:
    """Return a record in which every part has something to say."""
    test = tested.Test(
        id="i", file="f", line=1, message="m", suite="s", name="n", variant="v",
        reason="r", attempts=2,
    )  # fmt: skip
    named = tested.Named(tests=(test,), omitted=0)
    kinds = ("failed", "skipped", "flaky", "expected_failures", "unexpected_passes")
    lists: dict[str, Any] = dict.fromkeys(kinds, named)
    tests = tested.Tests(
        state=declare.TestsState.PARTIAL,
        reason="r",
        counts=tested.Counts(passed=1, **dict.fromkeys(kinds, 1)),
        errors=tested.Errors(
            tests=(tested.Entry(id="e", file="f", message="m"),), omitted=0, counted=0
        ),
        **lists,
    )
    claim = model.Claim(source="s", value="v")
    tool = measured.Tool(name="t", version="1")
    return sample.record(
        tests,
        tool=tool,
        runtime=tool,
        package_manager=tool,
        leg=place,
        run=model.Run(id=1, attempt=2, head_commit=sample.COMMIT),
        failed_step=model.FailedStep(name="s", exit_code=1),
        coverage=measured.Coverage(
            state=declare.CoverageState.UNREADABLE,
            reason="r",
            tool=tool,
            format="f",
            scope=measured.Scope(
                files=1,
                not_measured=(
                    measured.NotMeasured(file="f", why=declare.Unmeasured.UNSEEN),
                ),
            ),
        ),
        artifacts=tuple(
            model.Artifact(
                kind="trace", name="n", path="p", url=f"https://x.example/{n}"
            )
            for n in (1, 2)
        ),
        disagreements=(model.Disagreement(about="a", claims=(claim, claim)),),
    )


def test_every_free_text_of_a_record_is_tried() -> None:
    """A field added later is not left out of the test below."""
    place = model.Leg(
        leg_id="1", group=declare.Group.MATRIX, members=("1", "2"),
        key="k", group_name="g", artifact="n",
    )  # fmt: skip
    measures = model.Timing(duration_ms=1, reported="1")
    seen: set[str] = set()
    poisoned(replace(full_record(place), timing=measures), "x", seen)
    assert_that(seen).is_equal_to(every_free_text(model.Record, set()))


@pytest.mark.parametrize("kind", PAYLOADS)
def test_text_of_a_run_neither_acts_nor_breaks_the_report(kind: str) -> None:
    """Every free text of a record at once, alone and among several jobs."""
    text = PAYLOADS[kind]
    options = Options(
        title=text,
        footer=text,
        comment_fields=f"{text[:20]}: {text[:300]}",
        comment_extras=f"skipped,{text}",
    )
    places = [
        model.Leg(leg_id=n, group=declare.Group.MATRIX, members=("1", "2"))
        for n in "12"
    ]
    alone = view.line_up([poisoned(full_record(), text)])
    among = view.line_up([poisoned(full_record(place), text) for place in places])
    for entries in (alone, among):
        report = render.render(entries, options)
        first = cast("model.Record", entries[0].record)
        codec.dumps(first)  # such a record can really arrive
        assert_that(faults(report)).described_as(report).is_empty()
        assert_that(report).does_not_contain("<!-- lgtm-ci")


# --- size ----------------------------------------------------------------------


def large(members: tuple[str, ...], size: int = 1500) -> list[Any]:
    """Return a matrix in which each job has its own long failures."""
    return [
        sample.leg(
            name,
            members,
            sample.failing(*(f"{name}-{n}" for n in range(50)), message=name * size),
            coverage=sample.coverage(lines=measured.Metric(covered=1, total=2)),
        )
        for name in members
    ]


def test_a_report_that_fits_is_not_shortened() -> None:
    """The note is there only when something is missing."""
    assert_that(shown(large(("a",))[0], comment_extras="skipped")).does_not_contain(
        "✂️"
    )


@pytest.mark.parametrize("limit", [30_000, 20_000, 6_000, 1_500])
def test_a_long_report_is_shortened_in_a_fixed_order(limit: int) -> None:
    """It stays whole, keeps the result, and names what was shortened."""
    entries = view.line_up(large(tuple(f"job-{n:03}" for n in range(256)), 200))
    report = render.render(entries, limit=limit)
    assert_that(faults(report, limit)).is_empty()
    assert_that(report).contains("**❌ Failed in all 256 jobs**")
    note = "✂️ **Shortened to fit into a comment:** "
    names = report.partition(note)[2].partition("\n")[0].split(", ")
    order = list(dict.fromkeys(name for name, *_ in render.STEPS))
    assert_that(names).is_equal_to([name for name in order if name in names])
    assert_that(names[0]).is_equal_to("failed tests")


def test_shortening_keeps_true_counts_and_the_worst_jobs() -> None:
    """Jobs that failed stay in the table longer than those that passed."""
    names = tuple(f"job-{n:03}" for n in range(60))
    jobs = [sample.leg(name, names, sample.counted(1)) for name in names[:-1]]
    entries = view.line_up([*jobs, sample.leg(names[-1], names, sample.counted(1, 1))])
    report = render.render(entries, limit=2_500)
    assert_that(report).contains("**job-059** | ❌ 1 failed")
    assert_that(report).contains("**and 35 more jobs**")
    assert_that(faults(report, 2_500)).is_empty()


@pytest.mark.parametrize("length", [20, 300, 2000])
def test_a_thousand_skipped_tests_are_counted_to_the_last(length: int) -> None:
    """What is shown, folded away and not in the record adds up."""
    tests = tuple(
        tested.Test(id=f"{n:04}{'x' * length}", reason=f"reason {n % 3}")
        for n in range(1000)
    )
    named = tested.Named(tests=tests, omitted=234)
    record = sample.record(replace(sample.counted(1, 0, 1234), skipped=named))
    report = shown(record, comment_extras="skipped")
    assert_that(faults(report)).is_empty()
    counts = re.findall(r"^\| reason \d \| (\d+) \|$", report, re.MULTILINE)
    assert_that(sum(map(int, counts))).is_equal_to(1000)
    assert_that(report).contains("**and 234 more skipped tests**")
    listed = len(re.findall(r"^- `\d{4}x", report, re.MULTILINE))
    left = re.findall(r"^\*\*and (\d+) more tests\*\*$", report, re.MULTILINE)
    if listed:
        assert_that(listed + sum(map(int, left))).is_equal_to(1000)
    note = "Shortened to fit into a comment:** skipped tests\n"
    assert_that(note in report).is_equal_to(listed < 1000)


def test_more_reasons_than_fit_are_counted() -> None:
    """A run with a reason for each test keeps a short table."""
    tests = tuple(tested.Test(id=str(n), reason=f"r{n}") for n in range(60))
    named = tested.Named(tests=tests, omitted=0)
    record = sample.record(replace(sample.counted(1, 0, 60), skipped=named))
    report = shown(record, comment_extras="skipped")
    assert_that(report).contains("**and 10 more reasons** for 10 tests")
    assert_that(faults(report)).is_empty()


def test_the_largest_texts_still_fit() -> None:
    """Even a run whose every text is as long and as awkward as it can be."""
    text = "@" * 2000
    record = poisoned(full_record(), text)
    tests = record.tests
    many = tested.Named(tests=tests.failed.tests * 50, omitted=0)
    record = replace(
        record,
        tests=replace(tests, counts=replace(tests.counts, failed=50), failed=many),
    )
    options = Options(title=text, footer=text, comment_fields="a: " + "@" * 500)
    report = render.render(view.line_up([record]), options)
    assert_that(faults(report)).is_empty()
    assert_that(report).contains("50 tests failed")


# --- work ----------------------------------------------------------------------


def at_the_limits(names: tuple[str, ...]) -> list[Any]:
    """Return jobs in which every list is long and every text its own."""
    jobs = []
    for name in names:
        kinds = {"failed": 20, "flaky": 20, "expected_failures": 20, "skipped": 100}
        lists = {
            kind: tuple(
                tested.Test(
                    id=f"{name} {kind} {n}",
                    message=f"{name} {n}",
                    reason=f"{name} because {n}",
                )
                for n in range(number)
            )
            for kind, number in kinds.items()
        }
        tests = replace(
            sample.counted(1, **kinds),
            **{k: tested.Named(tests=own, omitted=0) for k, own in lists.items()},
        )
        claims = tuple(model.Claim(source="s", value=f"{name} {n}") for n in range(5))
        jobs.append(
            sample.leg(
                name,
                names,
                tests,
                coverage=sample.coverage(lines=measured.Metric(covered=1, total=2)),
                disagreements=(model.Disagreement(about="a", claims=claims),) * 20,
                artifacts=tuple(
                    model.Artifact(kind="log", url=f"https://x.example/{name}/{n}")
                    for n in range(50)
                ),
            )
        )
    return jobs


def cleaned(jobs: int, monkeypatch: pytest.MonkeyPatch) -> Counter[Any]:
    """Return how often each text is cleaned for a report about so many jobs."""
    calls: Counter[Any] = Counter()
    entries = view.line_up(at_the_limits(tuple(f"j{n}" for n in range(jobs))))
    with monkeypatch.context() as patch:
        for name in ("cell", "html", "code", "cell_code", "fence"):
            clean = getattr(markup.comment_sanitize, name)
            if name == "cell_code":  # it cleans by way of code
                clean = partial(_cell_code, clean, calls)

            def count(
                value: str, *, name: str = name, clean: Any = clean, **more: Any
            ) -> Any:
                """Count one call and pass it on."""
                calls[name, value, more.get("max_chars")] += 1
                return clean(value, **more)

            patch.setattr(markup.comment_sanitize, name, count)
        strip = markup.comment_sanitize.strip_invisible

        def stripped(value: str, *, keep_tabs: bool) -> Any:
            """Count every text that is gone through letter by letter."""
            calls["strip", value, None] = 1
            return strip(value, keep_tabs=keep_tabs)

        patch.setattr(markup.comment_sanitize, "strip_invisible", stripped)
        render.render(entries, Options(comment_extras="skipped"), limit=3_000)
    return calls


def _cell_code(clean: Any, calls: Counter[Any], value: str, **more: Any) -> Any:
    """Clean a cell without counting the call it makes itself."""
    before = calls["code", value, more.get("max_chars")]
    done = clean(value, **more)
    calls["code", value, more.get("max_chars")] = before
    return done


def test_each_text_is_cleaned_once_and_only_when_it_is_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The work grows with what is shown, not with what the records hold."""
    calls = cleaned(40, monkeypatch)
    assert_that(max(calls.values())).is_equal_to(1)
    lists = Counter(value.split(" ")[1] for _, value, _ in calls if " " in value)
    # 40 jobs name 800 tests of each kind, 4,000 skipped ones and 4,000 claims.
    # Each of them has a reason of its own.
    reasons = {value for _, value, _ in calls if " because " in value}
    assert_that(len(reasons)).is_between(1, 1000)
    for kind, most in (("flaky", 200), ("expected_failures", 200), ("skipped", 2000)):
        assert_that(lists[kind]).described_as(kind).is_between(1, most)
    few = sum(cleaned(20, monkeypatch).values())
    assert_that(sum(calls.values())).is_less_than(2 * few)
