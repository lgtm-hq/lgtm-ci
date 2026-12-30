# SPDX-License-Identifier: MIT
"""The shard scripts read Cobertura through the validated reader (#1720).

``merge-cobertura.py`` and ``shard-completion.py`` refuse a malformed shard
report and name the file; the results for real kcov reports do not change.

``tests/fixtures/coverage/kcov-shards`` holds two shard reports of this
repository's own CI, cut to three classes each with the root counts and rate
recomputed. ``merged-*.xml`` is what the merge wrote for them before #1720.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

SHARDS = Path(__file__).resolve().parents[1] / "fixtures" / "coverage" / "kcov-shards"
ROOT = (
    '<coverage line-rate="0.500" lines-covered="1" lines-valid="2" '
    'branch-rate="1.0" branches-covered="0" branches-valid="0">'
)
LINES = '<line number="1" hits="3"/><line number="2" hits="0"/>'
CLASS = f'<class filename="a.sh"><lines>{LINES}</lines></class>'
REPORT = f"{ROOT}{CLASS}</coverage>"

#: Each case replaces a part of REPORT; the last value is the reason given.
MALFORMED = {
    "truncated": ("</coverage>", "", "not well-formed XML"),
    "bad-branch-rate": ('"1.0"', '"nan"', "invalid branch-rate"),
    "rate-against-counts": ("0.500", "0.900", "disagrees with lines"),
    "no-count": (' lines-valid="2"', "", "missing or invalid lines-valid"),
    "no-rate": (' line-rate="0.500"', "", "missing or invalid line-rate"),
    "other-root": ("coverage", "report", "is not <coverage>"),
    "entity": (
        ROOT,
        f'<!DOCTYPE coverage [<!ENTITY e SYSTEM "file:///dev/null">]>{ROOT}',
        "DOCTYPE",
    ),
    "bad-hits": ('hits="0"', 'hits="-1"', "no whole-number number/hits"),
    "endless-hits": ('hits="0"', f'hits="{"9" * 5000}"', "no whole-number number/hits"),
    "no-line-number": (' number="2"', "", "no whole-number number/hits"),
    "no-filename": (' filename="a.sh"', "", "<class> has no filename"),
    "stray-line": (
        "</coverage>",
        '<line number="3" hits="0"/></coverage>',
        "outside a <class>",
    ),
    "nested-class": (LINES, f"{LINES}{CLASS}", "inside another <class>"),
}


@pytest.fixture(name="malformed", params=MALFORMED)
def fixture_malformed(request: pytest.FixtureRequest) -> tuple[str, str]:
    """Return one malformed report and the reason it is refused with."""
    old, new, reason = MALFORMED[request.param]
    return REPORT.replace(old, new), reason


@pytest.fixture(name="merge")
def fixture_merge(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
) -> ModuleType:
    """Load the merge script, away from the job's own outputs and policy."""
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("COVERAGE_ON_EMPTY", raising=False)
    return load_script("scripts/ci/actions/merge-cobertura.py")


@pytest.fixture(name="completion")
def fixture_completion(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the completion script."""
    return load_script("scripts/ci/actions/shard-completion.py")


def _shard(root: Path, index: int, report: str) -> Path:
    """Write one shard's report as its downloaded artifact holds it."""
    path = root / f"cov-shard-{index}" / "cov.xml"
    path.parent.mkdir(parents=True)
    path.write_text(report, encoding="utf-8")
    return path


def _write_args(coverage_dir: Path) -> list[str]:
    """Return the ``write`` arguments of shard 1 of 2 that ran to its end."""
    args = ["write", "--coverage-dir", str(coverage_dir), "--exit-code", "0"]
    return [*args, "--shard-index", "1", "--shard-total", "2"]


@pytest.mark.parametrize(
    "golden",
    [
        pytest.param((["shard-1.xml"], "merged-1.xml", "53"), id="single"),
        pytest.param(
            (["shard-1.xml", "shard-4.xml"], "merged-1-4.xml", "62"), id="two"
        ),
    ],
)
def test_real_kcov_reports_merge_byte_for_byte_as_before(
    merge: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    golden: tuple[list[str], str, str],
) -> None:
    """The merged file and the percentage equal those of the old reader."""
    shards, expected, percent = golden
    output = tmp_path / "merged.xml"
    status = merge.main(["--output", str(output), *(str(SHARDS / s) for s in shards)])
    assert_that(status).is_zero()
    assert_that(output.read_bytes()).is_equal_to((SHARDS / expected).read_bytes())
    assert_that(capsys.readouterr().out).is_equal_to(f"{percent}\n")


def test_a_real_kcov_report_gives_the_same_manifest_counts(
    completion: ModuleType,
    tmp_path: Path,
) -> None:
    """The manifest holds the counts of the report's root, as before."""
    report = (SHARDS / "shard-4.xml").read_text(encoding="utf-8")
    coverage_dir = _shard(tmp_path, 1, report).parent
    assert_that(completion.main(_write_args(coverage_dir))).is_zero()
    manifest = json.loads((coverage_dir / "shard-complete.json").read_text("utf-8"))
    assert_that(manifest).contains_entry({"lines_covered": 24}, {"lines_valid": 47})


def test_the_merge_refuses_one_malformed_shard_and_names_it(
    merge: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    malformed: tuple[str, str],
) -> None:
    """One bad input beside a good one: no merged file and no percentage."""
    outputs = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    good = _shard(tmp_path, 0, REPORT)
    bad = _shard(tmp_path, 1, malformed[0])
    merged = tmp_path / "merged.xml"
    status = merge.main(["--output", str(merged), str(good), str(bad)])
    assert_that(status).is_equal_to(1)
    captured = capsys.readouterr()
    assert_that(captured.out).is_empty()
    assert_that(captured.err).contains(str(bad), malformed[1]).does_not_contain(
        str(good)
    )
    assert_that(merged.exists() or outputs.exists()).is_false()


def test_a_shard_with_a_malformed_report_is_not_complete(
    completion: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    malformed: tuple[str, str],
) -> None:
    """No manifest is written, and the warning names the report."""
    bad = _shard(tmp_path, 1, malformed[0])
    assert_that(completion.main(_write_args(bad.parent))).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("::warning::", str(bad), malformed[1])
    assert_that((bad.parent / "shard-complete.json").exists()).is_false()


def test_the_completion_check_names_the_unreadable_report(
    completion: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The aggregate says which report was unreadable, not only which shard."""
    run = ["--run-id", "42", "--sha", "abc"]
    good = _shard(tmp_path, 1, REPORT)
    assert_that(completion.main([*_write_args(good.parent), *run])).is_zero()
    _shard(tmp_path, 0, REPORT.replace("0.500", "0.900"))
    capsys.readouterr()
    check = ["check", "--dir", str(tmp_path), "--expected", "2", *run]
    assert_that(completion.main(check)).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains(
        "shard(s) 0 did not finish",
        "; unreadable: cov-shard-0/cov.xml (rate disagrees with lines counts)",
    ).does_not_contain("cov-shard-1")


def test_markup_inside_a_comment_is_not_coverage(
    merge: ModuleType,
    completion: ModuleType,
    tmp_path: Path,
) -> None:
    """A commented-out root or class adds no counts and no lines."""
    decoy = '<!-- <coverage lines-covered="9" lines-valid="9"> -->'
    hidden = f"<!-- {CLASS.replace('a.sh', 'b.sh')} -->"
    report = f"{decoy}{REPORT}".replace(CLASS, f"{hidden}{CLASS}")
    path = _shard(tmp_path, 0, report)
    assert_that(merge.merge_line_hits([path])).is_equal_to({"a.sh": {1: 3, 2: 0}})
    assert_that(completion.cobertura_lines(path)).is_equal_to((1, 2))
