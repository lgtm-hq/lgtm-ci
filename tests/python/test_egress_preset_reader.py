# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/maintenance/egress_preset_reader.py`` (#2278).

The reader gives the standard-library maintenance checks the host lists of
``scripts/ci/egress/presets.json``. The real snapshot is read as is; every
malformed shape is written to a temporary file.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT_PATH = "scripts/ci/maintenance/egress_preset_reader.py"
ROOT = Path(__file__).resolve().parents[2]
STORAGE_HOST = "productionresultssa0.blob.core.windows.net:443"


@pytest.fixture(name="reader")
def fixture_reader(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the reader module."""
    return load_script(SCRIPT_PATH)


def _snapshot(tmp_path: Path, document: Any) -> Path:
    """Write ``document`` as a presets.json and return its path."""
    path = tmp_path / "presets.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_default_path_is_the_committed_snapshot(reader: ModuleType) -> None:
    """The reader points at scripts/ci/egress/presets.json, beside presets.yml."""
    assert_that(reader.PRESETS).is_equal_to(ROOT / "scripts/ci/egress/presets.json")
    assert_that(reader.PRESETS.is_file()).is_true()
    assert_that(reader.SOURCE).is_equal_to("scripts/ci/egress/presets.yml")
    assert_that(reader.REFRESH).contains("presets.py --write-json")


def test_real_snapshot_lists_match_the_file(reader: ModuleType) -> None:
    """Names, hosts, the storage list and the groups are read in file order."""
    snapshot = json.loads(reader.PRESETS.read_text("utf-8"))

    assert_that(reader.preset_names()).is_equal_to(list(snapshot["presets"]))
    assert_that(reader.preset_names()[0]).is_equal_to("github-minimal")
    assert_that(reader.preset_hosts("github-results")).is_equal_to(
        snapshot["presets"]["github-results"],
    )
    assert_that(reader.results_storage_hosts()).is_equal_to(
        snapshot["results-storage"],
    )
    assert_that(reader.results_storage_hosts()).contains(STORAGE_HOST)
    assert_that(reader.group_hosts("attestation-store")).is_equal_to(
        ["tmaproduction.blob.core.windows.net:443"],
    )


def test_results_storage_is_part_of_each_storage_preset(reader: ModuleType) -> None:
    """The effective hosts of a storage preset end with the storage list."""
    storage = reader.results_storage_hosts()
    snapshot = json.loads(reader.PRESETS.read_text("utf-8"))

    for name in snapshot["results-storage-presets"]:
        hosts = reader.preset_hosts(name)
        assert_that(hosts[-len(storage) :]).described_as(name).is_equal_to(storage)


def test_legacy_function_names_map_to_the_snapshot_lists(reader: ModuleType) -> None:
    """The shell function names the checks used before #2278 still read."""
    storage = reader.preset_function_lines("egress_github_results_storage_endpoints")
    store = reader.preset_function_lines("egress_github_attestation_store_endpoints")

    assert_that(storage).is_equal_to(reader.results_storage_hosts())
    assert_that(store).is_equal_to(reader.group_hosts("attestation-store"))
    assert_that(reader.preset_function_lines).raises(
        reader.PresetReadError,
    ).when_called_with("egress_preset_names", caller="a-check").contains(
        "a-check: no snapshot list for egress_preset_names",
    )


def test_unknown_preset_or_group_is_an_error(reader: ModuleType) -> None:
    """Asking for a name the snapshot lacks raises, never returns an empty list."""
    assert_that(reader.preset_hosts).raises(reader.PresetReadError).when_called_with(
        "no-such-preset",
    ).contains("has no preset no-such-preset")
    assert_that(reader.group_hosts).raises(reader.PresetReadError).when_called_with(
        "no-such-group",
    ).contains("has no group no-such-group")


@pytest.mark.parametrize(
    ("document", "message"),
    [
        pytest.param([], "is not a JSON object", id="list"),
        pytest.param({}, "has no presets", id="no-presets"),
        pytest.param({"presets": {}}, "has no presets", id="empty-presets"),
        pytest.param({"presets": []}, "has no presets", id="presets-list"),
    ],
)
def test_malformed_snapshots_fail_preset_names(
    reader: ModuleType,
    tmp_path: Path,
    document: Any,
    message: str,
) -> None:
    """A snapshot without a presets object is an error."""
    assert_that(reader.preset_names).raises(reader.PresetReadError).when_called_with(
        _snapshot(tmp_path, document),
    ).contains(message)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param([], "is not a non-empty list", id="empty"),
        pytest.param("a.example:443", "is not a non-empty list", id="string"),
        pytest.param(["a.example:443", 7], "lists 7", id="number-entry"),
        pytest.param([""], "lists ''", id="empty-entry"),
    ],
)
def test_malformed_lists_fail_closed(
    reader: ModuleType,
    tmp_path: Path,
    value: Any,
    message: str,
) -> None:
    """A list that is empty, not a list, or holds a non-string is an error."""
    path = _snapshot(
        tmp_path,
        {"presets": {"p": value}, "results-storage": value, "groups": {"g": value}},
    )

    assert_that(reader.preset_hosts).raises(reader.PresetReadError).when_called_with(
        "p", path
    ).contains("preset p", message)
    assert_that(reader.results_storage_hosts).raises(
        reader.PresetReadError,
    ).when_called_with(path).contains("results-storage", message)
    assert_that(reader.group_hosts).raises(reader.PresetReadError).when_called_with(
        "g", path
    ).contains("group g", message)


def test_unreadable_snapshot_fails_closed(reader: ModuleType, tmp_path: Path) -> None:
    """A missing, undecodable or non-JSON file is an error with its path."""
    missing = tmp_path / "missing.json"
    binary = tmp_path / "binary.json"
    binary.write_bytes(b"\xff\xfe{")
    text = tmp_path / "text.json"
    text.write_text("{not json", encoding="utf-8")

    assert_that(reader.read_snapshot).raises(reader.PresetReadError).when_called_with(
        missing,
    ).contains("could not read", str(missing))
    assert_that(reader.read_snapshot).raises(reader.PresetReadError).when_called_with(
        binary,
    ).contains("could not read")
    assert_that(reader.read_snapshot).raises(reader.PresetReadError).when_called_with(
        text,
    ).contains("is not valid JSON")


def test_reader_needs_only_the_standard_library() -> None:
    """The module imports under ``python3 -I`` with no third-party package."""
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import egress_preset_reader as r; print(len(r.preset_names()))",
            str(ROOT / "scripts/ci/maintenance"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert_that(completed.returncode).described_as(completed.stderr).is_equal_to(0)
    assert_that(int(completed.stdout)).is_greater_than(20)
