# SPDX-License-Identifier: MIT
"""``junit-artifact`` legs are named after artifacts whatever the match count (#1959).

``actions/download-artifact`` v8.0.2 extracts one artifact matched by pattern
straight into its path and only two or more into one directory each. The
publisher therefore uploads a sentinel artifact and downloads the caller's
pattern and the sentinel's together. These tests run the publisher's real
steps over the layout the pinned action writes (``publisher_run``): one
artifact with its report at the root, one with its reports in folders, several
artifacts, none, and patterns the sentinel would change the meaning of.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from publisher_run import Run, expand_braces, run_direct

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PREPARE = PROJECT_ROOT / "scripts/ci/actions/prepare-junit-download.sh"
RENDER = PROJECT_ROOT / "scripts/ci/actions/render-test-summary.sh"
JUNIT = PROJECT_ROOT / "tests/fixtures/junit"
MIXED = JUNIT / "pytest-mixed.xml"
XFAIL = JUNIT / "pytest-xfail.xml"
BOMB = JUNIT / "reader/entity-bomb.xml"
NOT_MATCHED = "::error title=JUnit artifact missing::no artifact matched junit-artifact"


def _publish(
    tmp_path: Path,
    artifacts: dict[str, dict[str, Path]],
    **given: Any,
) -> Run:
    """Run the publisher as a direct caller with ``junit-artifact`` and ``given``."""
    inputs = {
        "test-suite-name": "Python Tests",
        "job-result": "success",
        "junit-artifact": "test-reports",
    }
    return run_direct(tmp_path, inputs | given, artifacts)


def test_single_artifact_with_the_report_at_its_root(tmp_path: Path) -> None:
    """The documented example: one artifact holding junit.xml renders its counts."""
    run = _publish(tmp_path, {"test-reports": {"junit.xml": MIXED}})
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains("| Passed | 2 |", "| Failed | 3 |")


def test_single_artifact_root_report_leg_is_named_after_it(tmp_path: Path) -> None:
    """The leg of a root-file artifact carries the artifact's name."""
    run = _publish(tmp_path, {"test-reports": {"junit.xml": BOMB}})
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.stderr).contains(
        "::warning title=JUnit report unreadable::test-reports: junit.xml",
    )


def test_single_artifact_with_folders_is_one_leg_named_after_it(tmp_path: Path) -> None:
    """Folders inside one artifact are one leg named after it, not one per folder."""
    artifacts = {
        "test-reports": {"unit/junit.xml": BOMB, "integration/junit.xml": XFAIL},
    }
    run = _publish(tmp_path, artifacts, **{"results-expected-count": "1"})
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.stderr).contains(
        "::warning title=JUnit report unreadable::test-reports: unit/junit.xml",
    ).does_not_contain("unreadable::unit:")


def test_several_artifacts_are_one_leg_each(tmp_path: Path) -> None:
    """Two shard artifacts are two legs, summed, each named after its artifact."""
    artifacts = {
        "test-reports-1": {"reports/junit.xml": MIXED},
        "test-reports-2": {"reports/junit.xml": BOMB},
    }
    run = _publish(
        tmp_path,
        artifacts,
        **{"junit-artifact": "test-reports-*", "results-expected-count": "2"},
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.stderr).contains(
        "::warning title=JUnit report unreadable::test-reports-2: reports/junit.xml",
    )


def test_single_glob_match_is_named_after_the_artifact(tmp_path: Path) -> None:
    """A glob matching one shard names the leg after that shard."""
    run = _publish(
        tmp_path,
        {"test-reports-1": {"junit.xml": BOMB}, "other": {"junit.xml": MIXED}},
        **{"junit-artifact": "test-reports-*"},
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.stderr).contains("unreadable::test-reports-1: junit.xml")


def test_no_matching_artifact_fails(tmp_path: Path) -> None:
    """Only the sentinel matched: the job fails as before and posts nothing."""
    run = _publish(tmp_path, {"other": {"junit.xml": MIXED}})
    assert_that(run.failed).is_true()
    assert_that(run.posted_by).is_empty()
    assert_that(run.stderr).contains(NOT_MATCHED)


@pytest.mark.parametrize(
    ("pattern", "reason"),
    [
        ("!test-reports", "must not start with ! or #"),
        ("#x", "must not start with ! or #"),
        ("..", "must not match a name starting with ."),
        ("{a,.x}", "must not match a name starting with ."),
        ("{a,b", "has unbalanced braces"),
        ("a}b", "has unbalanced braces"),
        ("reports\\", "ends with a backslash"),
        ("a\nb", "holds a control character"),
        ("  \t ", "is empty"),
    ],
)
def test_refused_patterns_fail_before_any_download(
    tmp_path: Path, pattern: str, reason: str
) -> None:
    """A pattern the sentinel would change, or one naming a dot directory, fails."""
    run = _publish(
        tmp_path,
        {"test-reports": {"junit.xml": MIXED}},
        **{
            "junit-artifact": pattern,
        },
    )
    assert_that(run.failed).is_true()
    assert_that(run.posted_by).is_empty()
    assert_that(run.ran).does_not_contain("Download JUnit reports")
    assert_that(run.stderr).contains(
        f"::error title=invalid junit-artifact::junit-artifact {reason}"
    )


def _prepare(tmp_path: Path, pattern: str) -> dict[str, str]:
    """Run prepare-junit-download.sh for ``pattern``; return its outputs."""
    outputs = tmp_path / "outputs"
    subprocess.run(
        ["bash", str(PREPARE)],
        env={
            "PATH": os.environ["PATH"],
            "JUNIT_ARTIFACT": pattern,
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(outputs),
            "GITHUB_RUN_ID": "42",
            "GITHUB_RUN_ATTEMPT": "2",
        },
        check=True,
        capture_output=True,
        text=True,
    )
    return dict(
        line.split("=", 1) for line in outputs.read_text(encoding="utf-8").splitlines()
    )


@pytest.mark.parametrize(
    ("pattern", "expanded"),
    [
        ("test-reports", ["test-reports"]),
        ("reports-*", ["reports-*"]),
        ("{unit,e2e}-reports", ["unit-reports", "e2e-reports"]),
        ("a,b", ["a,b"]),
        ("x{a,{b,c}}", ["xa", "xb", "xc"]),
    ],
)
def test_composed_pattern_keeps_the_callers_meaning(
    tmp_path: Path, pattern: str, expanded: list[str]
) -> None:
    """The caller's alternatives are unchanged; the sentinel is one more."""
    outputs = _prepare(tmp_path, pattern)
    assert_that(outputs["name"]).matches(r"^lgtm-ci-junit-sentinel-42-2-[0-9a-f]{32}$")
    assert_that(Path(outputs["path"]).read_text(encoding="utf-8").strip()).is_equal_to(
        outputs["name"],
    )
    assert_that(expand_braces(outputs["pattern"])).is_equal_to(
        [*expanded, outputs["name"]],
    )


def test_sentinel_names_are_unique(tmp_path: Path) -> None:
    """Two publishes in one run attempt never share a sentinel name."""
    names = set()
    for attempt in ("1", "2"):
        (tmp_path / attempt).mkdir()
        names.add(_prepare(tmp_path / attempt, "x")["name"])
    assert_that(names).is_length(2)


def _render(
    tmp_path: Path, download: Path, sentinel_name: str
) -> subprocess.CompletedProcess[str]:
    """Run the renderer over ``download`` with ``JUNIT_SENTINEL=sentinel_name``."""
    return subprocess.run(
        ["bash", str(RENDER)],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "JUNIT_DIR": str(download),
            "JUNIT_SENTINEL": sentinel_name,
            "COMMENT_OUTPUT": str(tmp_path / "comment.md"),
            "GITHUB_OUTPUT": str(tmp_path / "github-output"),
        },
        capture_output=True,
        text=True,
        check=False,
    )


SENTINEL = "lgtm-ci-junit-sentinel-1-1-" + "0" * 32


@pytest.mark.parametrize(
    ("layout", "error"),
    [
        ({"junit.xml": MIXED}, "not one directory per artifact"),
        ({f"{SENTINEL}/lgtm-ci-junit-sentinel": MIXED, "junit.xml": MIXED}, "not one"),
        ({"test-reports/junit.xml": MIXED}, "not one directory per artifact"),
    ],
)
def test_unexpected_layout_fails_instead_of_guessing(
    tmp_path: Path, layout: dict[str, Path], error: str
) -> None:
    """Without the sentinel's directory, or with a loose file, no leg is guessed."""
    download = tmp_path / "junit-download"
    for relative, source in layout.items():
        (download / relative).parent.mkdir(parents=True, exist_ok=True)
        (download / relative).write_bytes(source.read_bytes())
    completed = _render(tmp_path, download, SENTINEL)
    assert_that(completed.returncode).is_equal_to(1)
    assert_that(completed.stderr).contains(error)


def test_malformed_sentinel_name_fails(tmp_path: Path) -> None:
    """A sentinel name that is not the script's shape is refused."""
    download = tmp_path / "junit-download"
    (download / "x").mkdir(parents=True)
    completed = _render(tmp_path, download, "../x")
    assert_that(completed.returncode).is_equal_to(1)
    assert_that(completed.stderr).contains("JUNIT_SENTINEL is malformed")


SIBLING = "lgtm-ci-junit-sentinel-7-1-" + "a" * 32


def _sentinel_artifact(
    tmp_path: Path, name: str, content: str | None = None
) -> dict[str, dict[str, Path]]:
    """Return a sentinel artifact ``name`` as prepare-junit-download.sh writes it.

    ``content`` replaces the marker's contents (default: the name and a newline).
    """
    marker = tmp_path / "sibling-sentinel" / name / "lgtm-ci-junit-sentinel"
    marker.parent.mkdir(parents=True)
    marker.write_text(f"{name}\n" if content is None else content, encoding="utf-8")
    return {name: {"lgtm-ci-junit-sentinel": marker}}


def test_sibling_publisher_sentinel_is_not_a_leg(tmp_path: Path) -> None:
    """Another publish's sentinel in the same run matched by ``*`` is left out."""
    artifacts = {
        "test-reports-1": {"junit.xml": BOMB},
        **_sentinel_artifact(tmp_path, SIBLING),
    }
    run = _publish(
        tmp_path,
        artifacts,
        **{"junit-artifact": "*", "results-expected-count": "1"},
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.stderr).contains(
        "::warning title=JUnit report unreadable::test-reports-1: junit.xml",
    ).does_not_contain("JUnit report missing")


def test_sibling_publisher_sentinel_alone_still_fails(tmp_path: Path) -> None:
    """With only another publish's sentinel matched, no artifact matched."""
    run = _publish(
        tmp_path,
        _sentinel_artifact(tmp_path, SIBLING),
        **{"junit-artifact": "*"},
    )
    assert_that(run.failed).is_true()
    assert_that(run.posted_by).is_empty()
    assert_that(run.stderr).contains(NOT_MATCHED)


@pytest.mark.parametrize(
    "content",
    ["something else\n", f"{SIBLING}\nextra\n", SIBLING, f"{SIBLING}\x00"],
)
def test_lookalike_sentinel_is_still_a_leg(tmp_path: Path, content: str) -> None:
    """An artifact named like a sentinel whose marker differs is never dropped."""
    run = _publish(
        tmp_path,
        _sentinel_artifact(tmp_path, SIBLING, content),
        **{"junit-artifact": "*"},
    )
    assert_that(run.failed).is_true()
    assert_that(run.stderr).contains(
        f"::error title=JUnit report missing::artifact {SIBLING} has no file",
    )


def test_surrounding_whitespace_is_trimmed(tmp_path: Path) -> None:
    """``' reports-* '`` matches as ``reports-*`` did through download-artifact."""
    artifacts = {
        "reports-a": {"junit.xml": MIXED},
        "reports-b": {"junit.xml": MIXED},
    }
    run = _publish(
        tmp_path,
        artifacts,
        **{"junit-artifact": " reports-* ", "results-expected-count": "2"},
    )
    assert_that(run.failed).described_as(run.stderr).is_false()
    assert_that(run.comment).contains("| Passed | 4 |", "| Failed | 6 |")
