# SPDX-License-Identifier: MIT
"""``presets.yml``, ``presets.py``, ``presets.json`` and the workflows agree (#2278).

``scripts/ci/egress/presets.yml`` is the single source of the egress presets.
This suite proves that what is derived from it stays consistent:

- the library, the ``names``/``hosts`` CLI and the ``presets.json`` snapshot
  list the same presets, hosts, results storage, hook hosts and groups;
- the rendered env block of every workflow that embeds the markers equals the
  committed block, and every rendered block folds back to the ``--json`` map;
- the render flags, the wrap width and ``--presets`` parsing and its errors,
  pinned on a small test file whose output the retired Bash renderer produced;
- the loader's validation, which refuses files that would render a wrong
  allowlist, and the snapshot's write and check modes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from assertpy import assert_that
from egress_preset_support import (
    HOOK_APPROVED_KEY,
    MAP_KEY,
    PRESETS_JSON,
    PRESETS_PY,
    PRESETS_YML,
    STORAGE_KEY,
    STORAGE_PRESETS_KEY,
    egress_presets,
    embedded_block,
    folded_values,
    marked_workflows,
    run_cli,
    sync,
)

PRESETS = egress_presets.load(PRESETS_YML)
NAMES = PRESETS.names()
MARKED = marked_workflows()
STORAGE_LINE = '  ["github-results","npm-publish","release-recover"]'


def run_python(args: tuple[str, ...], **seams: str) -> Any:
    """Run ``presets.py`` with the given flags and seams."""
    return run_cli(PRESETS_PY, *args, **seams)


def rendered(args: tuple[str, ...], **seams: str) -> str:
    """Return ``presets.py`` stdout after asserting it succeeded."""
    completed = run_python(args, **seams)
    assert_that(completed.returncode).described_as(completed.stderr).is_equal_to(0)
    output: str = completed.stdout
    return output


def composed(block: str) -> dict[str, list[str]]:
    """Return each preset's effective hosts as the workflow expression adds them."""
    values = folded_values(block)
    users = json.loads(values.get(STORAGE_PRESETS_KEY, "[]"))
    storage = values.get(STORAGE_KEY, "").split()
    return {
        name: sorted({*hosts.split(), *(storage if name in users else [])})
        for name, hosts in json.loads(values[MAP_KEY]).items()
    }


def sorted_json(text: str) -> dict[str, list[str]]:
    """Return a ``--json`` map with each host list sorted."""
    return {name: sorted(set(v.split())) for name, v in json.loads(text).items()}


def test_names_and_hosts_cli_match_the_library() -> None:
    """``names`` lists render order; ``hosts`` prints each effective list."""
    assert_that(rendered(("names",)).splitlines()).is_equal_to(NAMES)
    assert_that(NAMES[0]).is_equal_to("github-minimal")
    for name in ("github-minimal", "github-results", "sbom-private"):
        assert_that(rendered(("hosts", name)).splitlines()).is_equal_to(
            PRESETS.hosts(name),
        )


def test_shared_lists_are_resolved() -> None:
    """Results storage, its presets, hook hosts and groups resolve from the file."""
    assert_that(egress_presets.results_storage_hosts(PRESETS_YML)).is_length(140)
    assert_that(egress_presets.results_storage_preset_names(PRESETS_YML)).is_equal_to(
        ["github-results", "npm-publish", "release-recover"],
    )
    assert_that(egress_presets.hook_approved_hosts(PRESETS_YML)).is_length(2)
    assert_that(egress_presets.group("attestation-store", PRESETS_YML)).is_equal_to(
        ["tmaproduction.blob.core.windows.net:443"],
    )
    assert_that(egress_presets.own_hosts("github-results", PRESETS_YML)).is_equal_to(
        PRESETS.hosts("github-minimal"),
    )


@pytest.mark.parametrize("path", MARKED, ids=lambda path: path.name)
def test_workflow_block_renders_as_committed(path: Path) -> None:
    """Each marker workflow's block is what presets.py renders for its flags."""
    accepted = sync.declared_presets(path)
    flags: tuple[str, ...] = ("--presets", accepted)
    text = path.read_text(encoding="utf-8")
    if not sync.selectors(text):
        flags += ("--without-results-storage",)
    if "env.LGTM_CI_EGRESS_HOOK_APPROVED" in text:
        flags += ("--with-hook-approved",)
    assert_that(rendered(flags)).is_equal_to(embedded_block(path))


def test_every_marker_workflow_is_covered() -> None:
    """The workflow parametrisation sees all 78 files that carry the markers."""
    assert_that(MARKED).is_length(78)


def test_json_covers_every_preset_with_its_effective_hosts() -> None:
    """--json is one object: every preset, in order, with its effective hosts."""
    mapping = json.loads(rendered(("--json",)))
    assert_that(list(mapping)).is_equal_to(NAMES)
    for name, hosts in mapping.items():
        assert_that(hosts.split()).described_as(name).is_equal_to(PRESETS.hosts(name))


@pytest.mark.parametrize(
    ("block", "json_args"),
    [
        ((), ("--json",)),
        (("--with-hook-approved",), ("--json",)),
        (
            ("--presets", "quality,npm-publish"),
            ("--json", "--presets", "npm-publish,quality"),
        ),
        (
            ("--presets", "release-recover,github-minimal"),
            ("--json", "--presets", "github-minimal,release-recover"),
        ),
    ],
    ids=lambda args: " ".join(args) or "block",
)
def test_folded_block_composes_to_the_json_map(
    block: tuple[str, ...], json_args: tuple[str, ...]
) -> None:
    """Folding the block and appending storage gives the --json allow-lists."""
    assert_that(composed(rendered(block))).is_equal_to(sorted_json(rendered(json_args)))


def test_results_storage_renders_once_for_presets_that_use_it() -> None:
    """Storage keys appear once, listing only storage presets (#1623)."""
    whole = rendered(())
    assert_that(len(re.findall(r"productionresultssa[0-9]*\.", whole))).is_equal_to(140)
    assert_that(whole.splitlines()).contains(f"{STORAGE_PRESETS_KEY}: >-", STORAGE_LINE)
    for args in (
        ("--presets", "quality,github-minimal"),
        ("--presets", "release-recover", "--without-results-storage"),
    ):
        block = rendered(args)
        assert_that(block).does_not_contain(STORAGE_KEY).does_not_contain(
            "productionresultssa"
        )
    pair = rendered(("--presets", "github-minimal,npm-publish"))
    assert_that(pair.splitlines()).contains('  ["npm-publish"]')


def test_hook_hosts_render_after_the_map_only_on_request() -> None:
    """--with-hook-approved adds the approved hook hosts last (#1753)."""
    block = rendered(("--presets", "release-version-pr", "--with-hook-approved"))
    assert_that(block).contains(
        f"{HOOK_APPROVED_KEY}: >-\n",
        "  registry.npmjs.org:443 release-assets.githubusercontent.com:443\n",
    )
    assert_that(block.endswith("release-assets.githubusercontent.com:443\n")).is_true()
    plain = rendered(("--presets", "release-version-pr"))
    assert_that(plain).does_not_contain(HOOK_APPROVED_KEY)


def test_presets_keeps_render_order() -> None:
    """--presets selects in render order, whatever order it is given in."""
    output = rendered(("--json", "--presets", "quality,github-minimal"))
    assert_that(output).matches(r'^\{"github-minimal":".*","quality":".*"\}\n$')


@pytest.mark.parametrize("width", [1, 20, 60, 100, 119])
def test_lines_wrap_between_hosts_within_the_width(width: int) -> None:
    """No line passes the width unless it holds one host; wrapping keeps every host."""
    block = rendered(("--with-hook-approved",), EGRESS_RENDER_WRAP_WIDTH=str(width))
    for line in block.splitlines():
        body = line.removeprefix("  ")
        if line.startswith("  ") and len(body) > width:
            assert_that(body.strip('{}",').split('":"')[-1]).does_not_contain(" ")
    assert_that(folded_values(block)).is_equal_to(
        folded_values(rendered(("--with-hook-approved",))),
    )


def test_lines_stay_under_yamllint_limit_once_indented() -> None:
    """The deepest copy (scorecards, six spaces) stays within 120 columns."""
    for line in rendered(("--with-hook-approved",)).splitlines():
        assert_that(len(line) + 6).described_as(line).is_less_than_or_equal_to(120)


@pytest.mark.parametrize(
    ("args", "status"),
    [
        (("--presets", "nope"), 1),
        (("--presets", "quality,typo"), 1),
        (("--presets", ",docker"), 1),
        (("--presets", "docker,,quality"), 1),
        (("--presets", "docker quality"), 1),
        (("--presets", ","), 1),
        (("--presets", ""), 2),
        (("--presets",), 2),
        (("--bogus",), 2),
        (("--json", "extra"), 2),
    ],
    ids=lambda value: " ".join(value) if isinstance(value, tuple) else str(value),
)
def test_argument_errors(args: tuple[str, ...], status: int) -> None:
    """Bad arguments fail with the renderer's exit status and print nothing."""
    python = run_python(args)
    assert_that(python.returncode).is_equal_to(status)
    assert_that(python.stdout).is_empty()
    if status == 1:
        assert_that(python.stderr).starts_with("presets.py: unknown preset '")
    else:
        assert_that(python.stderr).starts_with("usage: presets.py")


FAKE_YML = """\
hook-approved: [hook.example.org:443]
results-storage:
  host: "store{n}.example.net:443"
  shards: ["0-2", "5-5"]
  presets: [derived]
groups:
  pair: [g1.example.dev:443, g2.example.dev:443]
presets:
  base:
    hosts: [a.example.com:443, b.sig.example:443, c.example.com:80]
  derived:
    extends: base
    hosts: [d.example.com:443]
  mixed:
    hosts: [m1.example.com:443, {group: pair}, m2.example.com:443]
  trimmed:
    extends: mixed
    extends-without: "m2."
    hosts: [a.example.com:443, c.example.com:80]
"""


@pytest.fixture(name="fake_file")
def _fake_file(tmp_path: Path) -> Path:
    """Write the small test ``presets.yml``."""
    data = tmp_path / "presets.yml"
    data.write_text(FAKE_YML, encoding="utf-8")
    return data


# What the retired Bash renderer printed for FAKE_YML's shell equivalent,
# captured before #2278 deleted it.
FAKE_BLOCK_40 = """\
LGTM_CI_EGRESS_PRESETS: >-
  {"base":"a.example.com:443
  b.sig.example:443 c.example.com:80",
  "derived":"a.example.com:443
  b.sig.example:443 c.example.com:80
  d.example.com:443",
  "mixed":"m1.example.com:443
  g1.example.dev:443 g2.example.dev:443
  m2.example.com:443",
  "trimmed":"m1.example.com:443
  g1.example.dev:443 g2.example.dev:443
  a.example.com:443 c.example.com:80"}
LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS: >-
  ["derived"]
LGTM_CI_EGRESS_RESULTS_STORAGE: >-
  store0.example.net:443
  store1.example.net:443
  store2.example.net:443
  store5.example.net:443
LGTM_CI_EGRESS_HOOK_APPROVED: >-
  hook.example.org:443
"""
FAKE_BLOCK_12 = """\
LGTM_CI_EGRESS_PRESETS: >-
  {"derived":"a.example.com:443
  b.sig.example:443
  c.example.com:80
  d.example.com:443",
  "trimmed":"m1.example.com:443
  g1.example.dev:443
  g2.example.dev:443
  a.example.com:443
  c.example.com:80"}
"""
FAKE_JSON = (
    '{"base":"a.example.com:443 b.sig.example:443 c.example.com:80",'
    '"derived":"a.example.com:443 b.sig.example:443 c.example.com:80'
    " d.example.com:443 store0.example.net:443 store1.example.net:443"
    ' store2.example.net:443 store5.example.net:443",'
    '"mixed":"m1.example.com:443 g1.example.dev:443 g2.example.dev:443'
    ' m2.example.com:443",'
    '"trimmed":"m1.example.com:443 g1.example.dev:443 g2.example.dev:443'
    ' a.example.com:443 c.example.com:80"}\n'
)


@pytest.mark.parametrize(
    ("args", "width", "expected"),
    [
        (("--with-hook-approved",), "40", FAKE_BLOCK_40),
        (
            ("--presets", "trimmed,derived", "--without-results-storage"),
            "12",
            FAKE_BLOCK_12,
        ),
        (("--json",), "12", FAKE_JSON),
    ],
    ids=["block-40", "selected-12", "json"],
)
def test_test_file_renders_the_pinned_output(
    fake_file: Path, args: tuple[str, ...], width: str, expected: str
) -> None:
    """EGRESS_PRESETS_FILE renders extends, groups, storage and widths as pinned."""
    output = rendered(
        args, EGRESS_PRESETS_FILE=str(fake_file), EGRESS_RENDER_WRAP_WIDTH=width
    )
    assert_that(output).is_equal_to(expected)


def test_empty_preset_fails_before_printing(tmp_path: Path) -> None:
    """A preset with no host fails instead of rendering an empty allowlist."""
    data = tmp_path / "presets.yml"
    data.write_text(
        "hook-approved: [h.example:443]\n"
        "results-storage: {host: 's{n}.example:443', shards: ['0-0'], presets: []}\n"
        "presets:\n  base: {}\n",
        encoding="utf-8",
    )
    python = run_python(("--presets", "base"), EGRESS_PRESETS_FILE=str(data))
    assert_that(python.returncode).is_equal_to(1)
    assert_that(python.stdout).is_empty()
    assert_that(python.stderr).contains("preset 'base': lists no host")


VALID = {
    "hook-approved": ["h.example:443"],
    "results-storage": {"host": "s{n}.example:443", "shards": ["0-1"], "presets": []},
    "groups": {"pair": ["g1.example:443", "g2.example:443"]},
    "presets": {"base": {"hosts": ["a.example:443"]}},
}


def _variant(path: tuple[str, ...], value: Any) -> dict[str, Any]:
    """Return a deep copy of ``VALID`` with one nested key replaced."""
    document: dict[str, Any] = json.loads(json.dumps(VALID))
    node = document
    for key in path[:-1]:
        node = node.setdefault(key, {})
    node[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("presets", "x"), {"extends": "ghost"}, "unknown extends 'ghost'"),
        (("presets", "base"), {"extends": "base"}, "extends cycle base -> base"),
        (("presets", "x"), {"hosts": []}, "preset 'x': lists no host"),
        (
            ("presets", "x"),
            {"extends": "base", "extends-without": "a."},
            "lists no host",
        ),
        (
            ("presets", "x"),
            {"extends": "base", "hosts": ["a.example:443"]},
            "lists host 'a.example:443' more than once",
        ),
        (
            ("presets", "x"),
            {"hosts": ["g1.example:443", {"group": "pair"}]},
            "lists host 'g1.example:443' more than once",
        ),
        (("presets", "x"), {"hosts": [{"group": "ghost"}]}, "unknown group 'ghost'"),
        (("presets", "x"), {"hosts": ["a b:443"]}, "is not one host:port entry"),
        (("presets", "x"), {"host": ["a.example:443"]}, "unknown key 'host'"),
        (("presets", "x"), {"extends-without": "a"}, "extends-without needs extends"),
        (("presets", "Bad_Name"), {"hosts": ["a:443"]}, "is not a valid name"),
        (("results-storage", "presets"), ["ghost"], "unknown preset 'ghost'"),
        (("results-storage", "shards"), ["9-1"], "is not a range"),
        (("results-storage", "host"), "fixed.example:443", "must contain '{n}'"),
        (("hook-approved",), [], "hook-approved: lists no host"),
        (("extra",), 1, "unknown key 'extra'"),
        (("presets",), {}, "must be a non-empty mapping"),
    ],
)
def test_loader_rejects_invalid_files(
    tmp_path: Path,
    path: tuple[str, ...],
    value: Any,
    message: str,
) -> None:
    """The loader refuses each file a renderer would turn into a wrong allowlist."""
    data = tmp_path / "presets.yml"
    data.write_text(json.dumps(_variant(path, value)), encoding="utf-8")
    with pytest.raises(egress_presets.PresetError, match=re.escape(message)):
        egress_presets.load(data)
    python = run_python((), EGRESS_PRESETS_FILE=str(data))
    assert_that(python.returncode).is_equal_to(1)
    assert_that(python.stdout).is_empty()
    assert_that(python.stderr).starts_with(f"presets.py: {data}: ")


def test_loader_rejects_duplicate_preset_name(tmp_path: Path) -> None:
    """A preset name given twice fails instead of the last one winning."""
    data = tmp_path / "presets.yml"
    data.write_text(
        FAKE_YML + "  base:\n    hosts: [z.example.com:443]\n",
        encoding="utf-8",
    )
    with pytest.raises(egress_presets.PresetError, match="key 'base' is given more"):
        egress_presets.load(data)


@pytest.mark.parametrize(
    ("text", "message"),
    [("presets: [unclosed\n", "not valid YAML"), ("- a\n", "must be a mapping")],
)
def test_loader_rejects_unparsable_files(
    tmp_path: Path, text: str, message: str
) -> None:
    """Broken YAML and a non-mapping document fail with the file named."""
    data = tmp_path / "presets.yml"
    data.write_text(text, encoding="utf-8")
    with pytest.raises(egress_presets.PresetError, match=message):
        egress_presets.load(data)
    with pytest.raises(egress_presets.PresetError, match="cannot read"):
        egress_presets.load(tmp_path / "missing.yml")


def test_unknown_names_fail() -> None:
    """Unknown preset and group names raise, and the CLI exits 1 on them."""
    with pytest.raises(egress_presets.PresetError, match="unknown egress preset: x"):
        egress_presets.hosts("x", PRESETS_YML)
    with pytest.raises(egress_presets.PresetError, match="unknown host group: x"):
        egress_presets.group("x", PRESETS_YML)
    python = run_python(("hosts", "x"))
    assert_that(python.returncode).is_equal_to(1)
    assert_that(python.stderr).is_equal_to("presets.py: unknown egress preset: x\n")
    for args in (("hosts",), ("names", "x"), ("--check-json", "x")):
        assert_that(run_python(args).returncode).is_equal_to(2)


def test_invalid_wrap_width_fails() -> None:
    """A wrap width that is not a positive integer fails instead of rendering."""
    python = run_python((), EGRESS_RENDER_WRAP_WIDTH="wide")
    assert_that(python.returncode).is_equal_to(1)
    assert_that(python.stderr).contains("EGRESS_RENDER_WRAP_WIDTH='wide'")


def test_env_seam_selects_the_file(
    fake_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EGRESS_PRESETS_FILE redirects the library; unset, it reads the canonical file."""
    data = fake_file
    monkeypatch.setenv("EGRESS_PRESETS_FILE", str(data))
    assert_that(egress_presets.names()).is_equal_to(
        ["base", "derived", "mixed", "trimmed"]
    )
    monkeypatch.delenv("EGRESS_PRESETS_FILE")
    assert_that(egress_presets.resolve_path()).is_equal_to(PRESETS_YML)


def test_committed_snapshot_is_current() -> None:
    """presets.json is fresh and carries the effective map and shared lists."""
    checked = run_python(("--check-json",))
    assert_that(checked.returncode).described_as(checked.stderr).is_equal_to(0)
    snapshot = json.loads(PRESETS_JSON.read_text(encoding="utf-8"))
    effective = json.loads(rendered(("--json",)))
    assert_that(list(snapshot["presets"])).is_equal_to(list(effective))
    for name, hosts in snapshot["presets"].items():
        assert_that(" ".join(hosts)).described_as(name).is_equal_to(effective[name])
    assert_that(snapshot["results-storage"]).is_equal_to(list(PRESETS.storage_hosts))
    assert_that(snapshot["results-storage-presets"]).is_equal_to(
        list(PRESETS.storage_presets),
    )
    assert_that(snapshot["hook-approved"]).is_equal_to(list(PRESETS.hook_approved))
    assert_that(snapshot["groups"]).is_equal_to(
        {name: list(hosts) for name, hosts in PRESETS.groups.items()},
    )


def test_snapshot_write_and_check(fake_file: Path) -> None:
    """--write-json writes once, keeps a reformatted file; --check-json sees drift."""
    data = fake_file
    seam = {"EGRESS_PRESETS_FILE": str(data)}
    snapshot = data.with_suffix(".json")
    assert_that(run_python(("--check-json",), **seam).returncode).is_equal_to(1)
    assert_that(run_python(("--write-json",), **seam).stdout).is_equal_to(
        "updated presets.json\n",
    )
    assert_that(run_python(("--check-json",), **seam).returncode).is_equal_to(0)
    compact = json.dumps(json.loads(snapshot.read_text(encoding="utf-8")))
    snapshot.write_text(compact, encoding="utf-8")
    assert_that(run_python(("--write-json",), **seam).stdout).is_empty()
    assert_that(snapshot.read_text(encoding="utf-8")).is_equal_to(compact)
    data.write_text(
        FAKE_YML.replace("d.example.com", "e.example.com"), encoding="utf-8"
    )
    stale = run_python(("--check-json",), **seam)
    assert_that(stale.returncode).is_equal_to(1)
    assert_that(stale.stderr).contains("presets.json differs from presets.yml")

    # Reordered preset or top-level keys fail --check-json and --write-json fixes them.
    data.write_text(FAKE_YML, encoding="utf-8")
    assert_that(run_python(("--write-json",), **seam).returncode).is_equal_to(0)
    parsed = json.loads(snapshot.read_text(encoding="utf-8"))
    for mutated in (
        {**parsed, "presets": dict(reversed(list(parsed["presets"].items())))},
        dict(reversed(list(parsed.items()))),
    ):
        snapshot.write_text(json.dumps(mutated, indent=2) + "\n", encoding="utf-8")
        assert_that(run_python(("--check-json",), **seam).returncode).is_equal_to(1)
        assert_that(run_python(("--write-json",), **seam).stdout).is_equal_to(
            "updated presets.json\n",
        )
        assert_that(run_python(("--check-json",), **seam).returncode).is_equal_to(0)


@pytest.mark.parametrize(
    ("bad_yml", "message"),
    [
        (
            FAKE_YML.replace("a.example.com:443", "a.example.com"),
            "is not one host:port entry",
        ),
        (
            FAKE_YML.replace("a.example.com:443", "a.example.com:70000"),
            "is not one host:port entry",
        ),
        (
            FAKE_YML.replace("a.example.com:443", "a.example.com:4\uff143"),
            "is not one host:port entry",
        ),
        (
            FAKE_YML.replace("a.example.com:443", '"*.example.com:443"'),
            "is not one host:port entry",
        ),
        (
            FAKE_YML.replace("a.example.com:443", '"a.example.com:443\\n"'),
            "is not one host:port entry",
        ),
        (
            FAKE_YML.replace('extends-without: "m2."', "extends-without: null"),
            "extends-without must be non-empty text",
        ),
        (
            FAKE_YML.replace("d.example.com:443", "store0.example.net:443"),
            "with results-storage: lists host 'store0.example.net:443' more than once",
        ),
    ],
)
def test_strict_host_null_and_storage_duplicate_validation(
    tmp_path: Path, bad_yml: str, message: str
) -> None:
    """Strict host:port, non-null extends-without, and storage-overlap rules fail."""
    bad = tmp_path / "bad.yml"
    bad.write_text(bad_yml, encoding="utf-8")
    with pytest.raises(egress_presets.PresetError, match=message):
        egress_presets.load(bad)
