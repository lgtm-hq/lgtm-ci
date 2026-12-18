# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/security/describe_stale_suppressions.py`` (#1940).

The describer writes the cleanup PR's title and its per-advisory table: the
reason category and evidence from the OSV record and the locked versions
from an osv-scanner ``--all-packages`` inventory, with every value escaped.
It never fetches in these tests: ``OSV_RECORDS_FILE`` supplies the records.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/security/describe_stale_suppressions.py"

WITHDRAWN = {
    "id": "GHSA-gcqx-w48m-w2h4",
    "withdrawn": "2026-11-16T18:55:38Z",
    "affected": [{"package": {"ecosystem": "npm", "name": "deepmerge"}}],
}
FIXED = {
    "id": "GHSA-qwgh-2vcv-g2f7",
    "affected": [
        {
            "package": {"ecosystem": "crates.io", "name": "block_buffer"},
            "ranges": [
                {
                    "type": "SEMVER",
                    "events": [{"introduced": "0.11.0"}, {"fixed": "0.12.1"}],
                },
                {"type": "GIT", "events": [{"introduced": "0"}, {"fixed": "a1b2c3d4"}]},
            ],
        },
    ],
}
NO_FIX = {
    "id": "PYSEC-1",
    "affected": [{"package": {"ecosystem": "PyPI", "name": "Foo.Bar"}}],
}


@pytest.fixture(name="describer", scope="module")
def fixture_describer(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the describer once per module."""
    return load_script(SCRIPT)


def inventory(*packages: tuple[str, str, str]) -> dict[tuple[str, str], set[str]]:
    """Return an inventory map as ``read_inventory`` builds it."""
    found: dict[tuple[str, str], set[str]] = {}
    for eco, name, version in packages:
        found.setdefault((eco, name), set()).add(version)
    return found


@pytest.mark.parametrize(
    ("record", "locked", "expected"),
    [
        (
            WITHDRAWN,
            inventory(("npm", "deepmerge", "4.3.1")),
            (
                "deepmerge (npm)",
                "deepmerge 4.3.1",
                "withdrawn",
                "OSV marks it withdrawn on 2026-11-16",
            ),
        ),
        (
            FIXED,
            inventory(("crates.io", "block-buffer", "0.12.1")),
            (
                "block_buffer (crates.io)",
                "block_buffer 0.12.1",
                "fixed",
                "block_buffer 0.12.1 is at or above the fix 0.12.1",
            ),
        ),
        (
            FIXED,
            inventory(("crates.io", "block-buffer", "0.10.4")),
            (
                "block_buffer (crates.io)",
                "block_buffer 0.10.4",
                "not-returned",
                "the affected range (from 0.11.0) no longer covers block_buffer 0.10.4",
            ),
        ),
        (
            FIXED,
            inventory(
                ("crates.io", "block-buffer", "0.10.4"),
                ("crates.io", "block-buffer", "0.12.1"),
            ),
            (
                "block_buffer (crates.io)",
                "block_buffer 0.10.4, 0.12.1",
                "not-returned",
                "the affected range (from 0.11.0) no longer covers "
                "block_buffer 0.10.4; "
                "block_buffer 0.12.1 is at or above the fix 0.12.1",
            ),
        ),
        (
            NO_FIX,
            inventory(("pypi", "foo-bar", "2.0")),
            (
                "Foo.Bar (PyPI)",
                "Foo.Bar 2.0",
                "not-returned",
                "OSV no longer lists Foo.Bar 2.0 as affected",
            ),
        ),
        (
            NO_FIX,
            inventory(),
            (
                "Foo.Bar (PyPI)",
                "not locked",
                "not-returned",
                "Foo.Bar is in no scanned lockfile",
            ),
        ),
        (
            NO_FIX,
            None,
            (
                "Foo.Bar (PyPI)",
                "unknown",
                "not-returned",
                "osv-scanner no longer reports it here",
            ),
        ),
        (
            None,
            inventory(),
            (
                "unknown",
                "unknown",
                "not-returned",
                "osv-scanner no longer reports it here; "
                "the OSV record could not be read",
            ),
        ),
    ],
    ids=[
        "withdrawn",
        "fixed",
        "below-range",
        "mixed",
        "no-fix",
        "not-locked",
        "no-inventory",
        "no-record",
    ],
)
def test_categorise(
    describer: ModuleType,
    record: dict[str, Any] | None,
    locked: dict[tuple[str, str], set[str]] | None,
    expected: tuple[str, str, str, str],
) -> None:
    """Each category carries its evidence; names match per ecosystem."""
    assert_that(tuple(describer.categorise(record, locked))).is_equal_to(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a | b", "a &#124; b"),
        ("<script>@team</script>", "&#60;script&#62;@\u200bteam&#60;/script&#62;"),
        ("see www.example.com", "see www\u200b.example.com"),
        (
            "`x` ::warning:: ##[error]",
            "&#96;x&#96; &#58;&#58;warning&#58;&#58; &#35;&#35;&#91;error&#93;",
        ),
        ("line\none\ttab", "line one tab"),
        ("&#64;", "&#38;&#35;64;"),
    ],
    ids=["pipe", "html-mention", "www-autolink", "commands", "whitespace", "entity"],
)
def test_cell_is_inert_markdown(
    describer: ModuleType, text: str, expected: str
) -> None:
    """No table break, HTML, code span or runner command survives.

    GitHub decodes entities before it links ``@`` mentions and ``www.``
    addresses, so those carry a zero-width space instead of an entity.
    """
    assert_that(describer.cell(text)).is_equal_to(expected)


def test_cell_is_cut(describer: ModuleType) -> None:
    """A long value is cut before escaping, so entities stay whole."""
    assert_that(describer.cell("x" * 400, limit=10)).is_equal_to("xxxxxxx...")


@pytest.mark.parametrize(
    ("vuln_id", "expected"),
    [
        (
            "GHSA-gcqx-w48m-w2h4",
            "[`GHSA-gcqx-w48m-w2h4`](https://github.com/advisories/GHSA-gcqx-w48m-w2h4)",
        ),
        (
            "RUSTSEC-2024-0001",
            "[`RUSTSEC-2024-0001`](https://osv.dev/vulnerability/RUSTSEC-2024-0001)",
        ),
        ("A`|b", '`"A\\u0060\\u007cb"`'),
    ],
)
def test_advisory_link(describer: ModuleType, vuln_id: str, expected: str) -> None:
    """Plain IDs link to their advisory; any other ID is only shown, escaped."""
    assert_that(describer.advisory_link(vuln_id)).is_equal_to(expected)


@pytest.mark.parametrize(
    ("stale", "expected"),
    [
        (
            ["GHSA-a"],
            "chore(security): remove 1 stale vulnerability suppression (GHSA-a)",
        ),
        (
            ["A", "B", "C", "D", "E"],
            "chore(security): remove 5 stale vulnerability suppressions "
            "(A, B, C, +2 more)",
        ),
        (
            ["GHSA-gcqx-w48m-w2h4"],
            "chore(security): remove 1 stale vulnerability suppression "
            "(GHSA-gcqx-w48m-w2h4)",
        ),
        (
            ["GHSA-gcqx-w48m-w2h4", "GHSA-qwgh-2vcv-g2f7"],
            "chore(security): remove 2 stale suppressions "
            "(GHSA-gcqx-w48m-w2h4, +1 more)",
        ),
        (
            ["X" * 90],
            "chore(security): remove 1 stale vulnerability suppression",
        ),
    ],
    ids=["one", "five", "ghsa", "two-ghsa", "too-long"],
)
def test_title(describer: ModuleType, stale: list[str], expected: str) -> None:
    """The title gives the count and as many IDs as fit the budget."""
    text = describer.title(stale)

    assert_that(text).is_equal_to(expected)
    assert_that(len(text)).is_less_than_or_equal_to(describer.TITLE_BUDGET)


def test_main_writes_title_and_table(
    describer: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end: removed rows with the original reason, expired rows apart."""
    config = tmp_path / "osv.toml"
    config.write_text(
        '[[IgnoredVulns]]\nid = "GHSA-gcqx-w48m-w2h4"\nreason = "build only | dev"\n\n'
        '[[IgnoredVulns]]\nid = "GHSA-old"\nignoreUntil = 2020-01-01\n'
        'reason = "past"\n',
        encoding="utf-8",
    )
    ids = tmp_path / "ids.json"
    ids.write_text('["GHSA-gcqx-w48m-w2h4"]', encoding="utf-8")
    classification = tmp_path / "classification.json"
    classification.write_text(
        json.dumps(
            {"expired": ["GHSA-old"], "expired_until": {"GHSA-old": "2020-01-01"}}
        ),
        encoding="utf-8",
    )
    records = tmp_path / "records.json"
    records.write_text(json.dumps({"GHSA-gcqx-w48m-w2h4": WITHDRAWN}), encoding="utf-8")
    scan = tmp_path / "inventory.json"
    scan.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "packages": [
                            {
                                "package": {
                                    "ecosystem": "npm",
                                    "name": "deepmerge",
                                    "version": "4.3.1",
                                }
                            }
                        ]
                    },
                ],
            },
        ),
        encoding="utf-8",
    )
    for name, value in {
        "CONFIG_PATH": config,
        "REMOVE_IDS_FILE": ids,
        "CLASSIFICATION_FILE": classification,
        "OSV_RECORDS_FILE": records,
        "INVENTORY_FILE": scan,
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr("sys.argv", [SCRIPT, str(tmp_path)])
    monkeypatch.setattr(describer.advisory, "fetch", pytest.fail)

    describer.main()

    assert_that((tmp_path / "title.txt").read_text(encoding="utf-8")).is_equal_to(
        "chore(security): remove 1 stale vulnerability suppression "
        "(GHSA-gcqx-w48m-w2h4)\n",
    )
    table = (tmp_path / "table.md").read_text(encoding="utf-8")
    assert_that(table).contains(
        "| deepmerge (npm) | deepmerge 4.3.1 | withdrawn "
        "| OSV marks it withdrawn on 2026-11-16 "
        "| build only &#124; dev |",
    )
    assert_that(table).contains("### Expired suppressions left in place")
    assert_that(table).contains(
        "| expired | timebox ended 2020-01-01; "
        "left in place, renew or remediate | past |",
    )


def _ranged(ecosystem: str, *ranges: tuple[str, str]) -> dict[str, Any]:
    """Return a record with one affected package and ``(introduced, fixed)`` ranges."""
    return {
        "affected": [
            {"package": {"ecosystem": ecosystem, "name": "pkg"}},
            {
                "package": {"ecosystem": ecosystem, "name": "pkg"},
                "ranges": [
                    {"type": "ECOSYSTEM", "events": [{"introduced": i}, {"fixed": f}]}
                    for i, f in ranges
                ],
            },
        ],
    }


@pytest.mark.parametrize(
    ("ecosystem", "ranges", "locked", "expected"),
    [
        (
            "npm",
            [("0", "1.5.0"), ("2.0.0", "2.3.0")],
            "2.4.0",
            ("fixed", "pkg 2.4.0 is at or above the fix 2.3.0"),
        ),
        (
            "npm",
            [("1.0.0-rc.1", "1.0.0-rc.10")],
            "1.0.0-rc.9",
            ("not-returned", "OSV no longer lists pkg 1.0.0-rc.9 as affected"),
        ),
        (
            "npm",
            [("1.0.0-rc.1", "1.0.0-rc.10")],
            "1.0.0-rc.10",
            ("fixed", "pkg 1.0.0-rc.10 is at or above the fix 1.0.0-rc.10"),
        ),
        (
            "PyPI",
            [("0.5", "1.0")],
            "1.0.dev1",
            ("not-returned", "OSV no longer lists pkg 1.0.dev1 as affected"),
        ),
        (
            "PyPI",
            [("0.5", "1.0")],
            "1.0.post1",
            ("fixed", "pkg 1.0.post1 is at or above the fix 1.0"),
        ),
        (
            "Debian:12",
            [("0", "1:10.0")],
            "1:2.0",
            ("not-returned", "OSV no longer lists pkg 1:2.0 as affected"),
        ),
        (
            "Debian:12",
            [("0", "1:2.0")],
            "1:10.0",
            ("not-returned", "OSV no longer lists pkg 1:10.0 as affected"),
        ),
    ],
    ids=[
        "covering-range-fix",
        "semver-rc-below",
        "semver-rc-equal",
        "pep440-dev-below",
        "pep440-post",
        "unknown-ecosystem-below",
        "unknown-ecosystem-never-fixed",
    ],
)
def test_fixed_follows_ecosystem_rules(
    describer: ModuleType,
    ecosystem: str,
    ranges: list[tuple[str, str]],
    locked: str,
    expected: tuple[str, str],
) -> None:
    """``fixed`` needs the covering range's fix by the ecosystem's rules."""
    found = describer.categorise(
        _ranged(ecosystem, *ranges),
        inventory((ecosystem.split(":")[0].casefold(), "pkg", locked)),
    )

    assert_that((found.category, found.evidence)).is_equal_to(expected)


def test_expired_rows_that_do_not_fit_are_counted(describer: ModuleType) -> None:
    """With the row budget spent on removals, expired entries still show."""
    text = describer.render([], [], 0, 3)

    assert_that(text).contains("### Expired suppressions left in place")
    assert_that(text).contains("3 more expired suppression(s) are listed")


def test_unreadable_inventory_is_unknown(describer: ModuleType, tmp_path: Path) -> None:
    """A scan that printed nothing usable leaves the locked column unknown."""
    scan = tmp_path / "inventory.json"
    scan.write_text("not json", encoding="utf-8")

    assert_that(describer.read_inventory(str(scan))).is_none()
    assert_that(describer.read_inventory(None)).is_none()
    scan.write_text('{"results": []}', encoding="utf-8")
    assert_that(describer.read_inventory(str(scan))).is_none()
