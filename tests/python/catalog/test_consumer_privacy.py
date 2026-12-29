# SPDX-License-Identifier: MIT
"""Privacy boundaries for consumer scans, tracked files and removal evidence."""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

import pytest
import yaml
from assertpy import assert_that


def answer(name: str, status: int = 200, visibility: str = "public") -> Mock:
    """Shape curl's output: the response body, then the HTTP status."""
    body = json.dumps({"full_name": name, "visibility": visibility})
    return Mock(stdout=f"{body}\n{status}")


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("status_code", [404, 301, 403, None])
def test_scan_refuses_nonpublic_names_before_output(
    deprecations: ModuleType,
    catalog_tree: Path,
    capsys: pytest.CaptureFixture[str],
    existing: bool,
    status_code: int | None,
) -> None:
    """Check even unselected rows and never echo GitHub errors or a stale report."""
    scan = deprecations.consumer_scan
    name = "example/hidden-demo"
    path = catalog_tree / "catalog/consumers.yml"
    if existing:
        path.write_text(
            yaml.safe_dump(
                {
                    "consumers": [
                        {
                            "repository": name,
                            "pins": ["main"],
                            "last-verified": "2026-09-01",
                            "uses": [],
                            "tracking-issues": [],
                            "deprecated-in-use": [],
                        }
                    ]
                },
                explicit_start=True,
            )
        )
    before = path.read_bytes()

    listing = Mock(return_value=answer(name=name, status=status_code or 200))
    if status_code is None:
        listing.side_effect = OSError(f"unknown visibility for {name}")
    with (
        patch("subprocess.run", listing),
        patch("time.sleep"),
        patch.object(scan, "scan_repository", return_value=scan.Usage()),
    ):
        status = deprecations.main(
            [
                "scan",
                "--write",
                "--repo-root",
                str(catalog_tree),
                "--repository",
                "example/open-demo" if existing else name,
            ],
        )
    output = capsys.readouterr()
    assert_that(output.out + output.err).does_not_contain("hidden-demo")
    assert_that(status).is_equal_to(1)
    assert_that(path.read_bytes()).is_equal_to(before)


def test_scan_preserves_private_group(
    deprecations: ModuleType,
    catalog_tree: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A public refresh keeps the group's original evidence and verification date."""
    scan = deprecations.consumer_scan
    group = {
        "private-count": 2,
        "last-verified": "2026-09-01",
        "tracking-issues": [9],
        "uses": ["reusable-demo"],
        "pins": ["abc"],
        "deprecated-in-use": ["reusable-demo:input:old"],
        "review-auth-findings": ["unverified"],
    }
    path = catalog_tree / "catalog/consumers.yml"
    path.write_text(yaml.safe_dump({"consumers": [group]}, explicit_start=True))
    monkeypatch.setattr(
        scan.consumer_privacy,
        "is_public",
        lambda name: True if name == "example/open-demo" else None,
    )
    monkeypatch.setattr(scan, "scan_repository", lambda repository: scan.Usage())
    status = deprecations.main(
        [
            "scan",
            "--write",
            "--repo-root",
            str(catalog_tree),
            "--repository",
            "example/open-demo",
        ],
    )
    assert_that(status).is_zero()
    rows = yaml.safe_load(path.read_text())["consumers"]
    assert_that(rows[-1]).is_equal_to(group)
    assert_that(rows[0]["repository"]).is_equal_to("example/open-demo")
    assert_that("\n".join(deprecations.deprecation_report(catalog_tree))).contains(
        "private group (2 repositories): reusable-demo",
    )


@pytest.mark.parametrize("prefix", ["home", "Users"])
def test_guard_checks_tracked_text_without_echoing_it(
    consumer_scan: ModuleType,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    prefix: str,
) -> None:
    """Fail on a personal directory even in a tracked file outside the docs."""
    guard = consumer_scan.consumer_privacy
    path = repo / "catalog/catalog.yml"
    with path.open("a", encoding="utf-8") as stream:
        stream.write(f"# /{prefix}/sample-user/work\n")
    assert_that(guard.main(repo)).is_equal_to(1)
    error = capsys.readouterr().err
    assert_that(error).contains("catalog/catalog.yml").does_not_contain("sample-user")


def test_guard_accepts_shared_homes_urls_and_relative_paths(
    consumer_scan: ModuleType,
    repo: Path,
) -> None:
    """Runner and container accounts, links and folders named home are fine."""
    guard = consumer_scan.consumer_privacy
    lines = [
        "https://example.com/home/docs",
        "docs/home/overview.md",
        "/home/runner/.cache/uv",
        "/home/runner/work",
        "/Users/runner/work/repo",
        "/home/agent/agent.log",
        "/home/node/app",
    ]
    with (repo / "catalog/catalog.yml").open("a", encoding="utf-8") as stream:
        stream.writelines(f"# {line}\n" for line in lines)
    assert_that(guard.check_tracked_paths(repo)).is_none()


@pytest.mark.parametrize("folder", ["ab", "runner-two"])
@pytest.mark.parametrize("prefix", ["file:///", '"/', "=/"])
def test_guard_finds_personal_homes_in_any_context(
    consumer_scan: ModuleType,
    prefix: str,
    folder: str,
) -> None:
    """A quoted, linked or look-alike personal directory still counts."""
    pattern = consumer_scan.consumer_privacy.HOME_PATH
    assert_that(bool(pattern.search(f"{prefix}home/{folder}/x"))).is_true()


@pytest.mark.parametrize("count", [0, -1, True, "2", None])
def test_private_group_requires_positive_count(
    governance: ModuleType,
    count: object,
) -> None:
    """Reject empty or malformed group counts."""
    report = governance.catalog_lib.Report()
    governance.check_consumer(
        report=report,
        row={"private-count": count},
        ids=set(),
        covered=set(),
    )
    assert_that(" ".join(report.errors)).contains("positive integer")


def test_group_cannot_erase_base_usage_or_reset_its_age(
    deprecations: ModuleType,
) -> None:
    """A count change cannot clear existing evidence in the same removal PR."""
    base = {
        "private-count": 2,
        "last-verified": "2026-09-01",
        "deprecated-in-use": ["demo:input:old"],
    }
    head = {"private-count": 3, "last-verified": "2026-10-01", "uses": ["demo"]}
    rows = deprecations.merged_consumers(base=[base], head=[head])
    assert_that(rows).is_length(1)
    assert_that(rows[0]["last-verified"]).is_equal_to(base["last-verified"])
    for key in ["demo:entry", "demo:input:old"]:
        assert_that(deprecations.users_of(key=key, consumers=rows)).is_equal_to(
            ["private group (3 repositories)"],
        )


def run_ci_guard(guard: ModuleType, root: Path, lookup: Mock, new: str = "") -> int:
    """Supply the fetched base locally and capture every external request."""
    base = "consumers:\n  - repository: example/known-demo\n"
    extra = f"  - repository: {new}\n" if new else ""
    (root / "catalog/consumers.yml").write_text(base + extra)
    with (
        patch.object(
            guard.catalog_lib,
            "git",
            side_effect=lambda _root, command, *_args: Mock(
                returncode=0, stdout=base if command == "show" else ""
            ),
        ) as git,
        patch("subprocess.run", lookup),
        patch("time.sleep"),
    ):
        status: int = guard.main(root)
    git.assert_any_call(root, "show", "origin/main:catalog/consumers.yml")
    return status


def test_ci_unchanged_registry_is_offline(
    consumer_scan: ModuleType,
    catalog_tree: Path,
) -> None:
    """No visibility lookup is needed when all names already exist on main."""
    lookup = Mock(side_effect=OSError("offline"))
    status = run_ci_guard(
        guard=consumer_scan.consumer_privacy, root=catalog_tree, lookup=lookup
    )
    assert_that(status).is_zero()
    assert_that(lookup.call_count).is_zero()


@pytest.mark.parametrize("transient", [False, True])
def test_ci_checks_only_new_name_and_retries(
    consumer_scan: ModuleType,
    catalog_tree: Path,
    transient: bool,
) -> None:
    """A public addition passes even after a short-lived network error."""
    name = "example/new-demo"
    result = answer(name=name)
    lookup = Mock(side_effect=[OSError(name), result] if transient else [result])
    status = run_ci_guard(
        guard=consumer_scan.consumer_privacy,
        root=catalog_tree,
        lookup=lookup,
        new=name,
    )
    assert_that(status).is_zero()
    assert_that(lookup.call_count).is_equal_to(2 if transient else 1)
    for call in lookup.call_args_list:
        assert_that(call.args[0]).contains(
            "curl", f"https://api.github.com/repos/{name}"
        )


@pytest.mark.parametrize(
    "case",
    [
        (404, "public", "is not public", 1),
        (301, "public", "is not public", 1),
        (200, "private", "is not public", 1),
        (200, "internal", "is not public", 1),
        (403, "public", "could not be verified", 2),
        (503, "public", "could not be verified", 2),
    ],
)
def test_ci_rejects_nonpublic_additions_without_echoing_names(
    consumer_scan: ModuleType,
    catalog_tree: Path,
    capsys: pytest.CaptureFixture[str],
    case: tuple[int, str, str, int],
) -> None:
    """A hidden repository and an unclear answer get distinct, safe messages."""
    status_code, visibility, message, calls = case
    name = "example/secret-demo"
    lookup = Mock(
        return_value=answer(name=name, status=status_code, visibility=visibility)
    )
    status = run_ci_guard(
        guard=consumer_scan.consumer_privacy,
        root=catalog_tree,
        lookup=lookup,
        new=name,
    )
    output = capsys.readouterr()
    assert_that(status).is_equal_to(1)
    assert_that(output.out + output.err).does_not_contain("secret-demo")
    assert_that(output.err).contains(message)
    assert_that(lookup.call_count).is_equal_to(calls)
