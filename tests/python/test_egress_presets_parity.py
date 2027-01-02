# SPDX-License-Identifier: MIT
"""The YAML presets and the Python renderer match the Bash stack byte for byte.

Issue #2278 moves the egress presets from ``scripts/ci/lib/egress/presets.sh``
to ``scripts/ci/egress/presets.yml`` and the renderer from ``render-presets.sh``
to ``presets.py``. Until the Bash files are retired, this suite proves the two
stacks agree:

- every preset's own and effective hosts, the results storage, the hook hosts
  and the shared groups;
- the rendered env block of every preset alone, of every workflow that embeds
  the markers (with the flags the sync script passes it), and of the whole map,
  under ``--json``, ``--without-results-storage``, ``--with-hook-approved`` and
  several wrap widths;
- ``--presets`` parsing and its errors, on the real file and on a small pair of
  equivalent test files;
- the Python loader's validation, which refuses files the Bash stack would
  render silently wrong, and the ``presets.json`` snapshot.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from functools import cache
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
EGRESS = ROOT / "scripts" / "ci" / "egress"
PRESETS_SH = ROOT / "scripts" / "ci" / "lib" / "egress" / "presets.sh"
PRESETS_YML = EGRESS / "presets.yml"
RENDER_SH = EGRESS / "render-presets.sh"
SYNC_SH = EGRESS / "sync-workflow-presets.sh"
PRESETS_PY = EGRESS / "presets.py"
WORKFLOWS = ROOT / ".github" / "workflows"
BEGIN_MARK = "# lgtm-ci-egress-presets:begin"
END_MARK = "# lgtm-ci-egress-presets:end"
SELECTOR = re.compile(r"fromJSON\(env\.LGTM_CI_EGRESS_PRESETS\)\[[^]]*\]")
SEAMS = ("EGRESS_PRESETS_FILE", "EGRESS_RENDER_WRAP_WIDTH")

sys.path.insert(0, str(ROOT / "scripts" / "ci" / "lib"))
egress_presets: ModuleType = import_module("egress_presets")
NAMES = egress_presets.names(PRESETS_YML)


def _marked(path: Path) -> bool:
    """Return whether a workflow carries both egress preset markers."""
    content = path.read_text(encoding="utf-8")
    return BEGIN_MARK in content and END_MARK in content


MARKED = sorted(path.name for path in WORKFLOWS.glob("*.yml") if _marked(path))
RENDER_FLAGS = (
    (),
    ("--without-results-storage",),
    ("--with-hook-approved",),
    ("--json",),
)


def _env(**seams: str) -> dict[str, str]:
    """Return the process environment with only the given test seams set."""
    env = {key: value for key, value in os.environ.items() if key not in SEAMS}
    env.update(seams)
    return env


def run_bash(args: tuple[str, ...], **seams: str) -> subprocess.CompletedProcess[str]:
    """Run ``render-presets.sh`` with the given flags and seams."""
    return subprocess.run(
        ["bash", str(RENDER_SH), *args],
        capture_output=True,
        text=True,
        check=False,
        env=_env(**seams),
    )


def run_python(args: tuple[str, ...], **seams: str) -> subprocess.CompletedProcess[str]:
    """Run ``presets.py`` with the given flags and seams."""
    return subprocess.run(
        [sys.executable, str(PRESETS_PY), *args],
        capture_output=True,
        text=True,
        check=False,
        env=_env(**seams),
    )


@cache
def bash_lines(function: str, *args: str) -> list[str]:
    """Return the lines one ``presets.sh`` function prints."""
    completed = subprocess.run(
        ["bash", "-c", 'source "$1"; shift; "$@"', "presets", str(PRESETS_SH)]
        + [function, *args],
        capture_output=True,
        text=True,
        check=True,
        env=_env(),
    )
    return completed.stdout.splitlines()


def assert_same(args: tuple[str, ...], **seams: str) -> str:
    """Assert both renderers succeed with identical stdout; return it."""
    bash = run_bash(args, **seams)
    python = run_python(args, **seams)
    assert_that(bash.returncode).described_as(bash.stderr).is_equal_to(0)
    assert_that(python.returncode).described_as(python.stderr).is_equal_to(0)
    assert_that(python.stdout).is_equal_to(bash.stdout)
    return python.stdout


def workflow_flags(path: Path) -> tuple[str, ...]:
    """Return the render flags ``sync-workflow-presets.sh`` passes for a workflow."""
    accepted = subprocess.run(
        ["bash", str(SYNC_SH), "--accepted", str(path)],
        capture_output=True,
        text=True,
        check=True,
        env=_env(),
    ).stdout.strip()
    text = path.read_text(encoding="utf-8")
    flags: tuple[str, ...] = ("--presets", accepted)
    if not SELECTOR.search(text.replace("\n", " ")):
        flags += ("--without-results-storage",)
    if "env.LGTM_CI_EGRESS_HOOK_APPROVED" in text:
        flags += ("--with-hook-approved",)
    return flags


def embedded_block(path: Path) -> str:
    """Return the block between a workflow's markers, dedented to the marker."""
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if BEGIN_MARK in line)
    end = next(i for i, line in enumerate(lines) if END_MARK in line)
    indent = len(lines[start]) - len(lines[start].lstrip(" "))
    return "".join(f"{line[indent:]}\n" for line in lines[start + 1 : end])


def test_names_match_bash_render_order() -> None:
    """The YAML lists exactly the Bash preset names, in the same order."""
    assert_that(NAMES).is_equal_to(bash_lines("egress_preset_names"))
    assert_that(run_python(("names",)).stdout.splitlines()).is_equal_to(NAMES)


@pytest.mark.parametrize("name", NAMES)
def test_own_and_effective_hosts_match_bash(name: str) -> None:
    """Each preset's own and effective hosts equal the Bash functions' output."""
    own = bash_lines("egress_preset_own_endpoints", name)
    assert_that(egress_presets.own_hosts(name, PRESETS_YML)).is_equal_to(own)
    effective = bash_lines("egress_preset_endpoints", name)
    assert_that(egress_presets.hosts(name, PRESETS_YML)).is_equal_to(effective)
    python = run_python(("hosts", name))
    assert_that(python.returncode).is_equal_to(0)
    assert_that(python.stdout.splitlines()).is_equal_to(effective)


def test_shared_lists_match_bash() -> None:
    """Results storage, its presets, hook hosts and groups equal the Bash lists."""
    lib = egress_presets
    pairs = {
        "egress_github_results_storage_endpoints": lib.results_storage_hosts,
        "egress_results_storage_preset_names": lib.results_storage_preset_names,
        "egress_hook_approved_endpoints": lib.hook_approved_hosts,
    }
    for function, reader in pairs.items():
        assert_that(reader(PRESETS_YML)).described_as(function).is_equal_to(
            bash_lines(function),
        )
    assert_that(egress_presets.results_storage_hosts(PRESETS_YML)).is_length(140)
    groups = {
        "attestation-store": "egress_github_attestation_store_endpoints",
        "private-sigstore": "egress_github_private_sigstore_endpoints",
    }
    for group, function in groups.items():
        assert_that(egress_presets.group(group, PRESETS_YML)).is_equal_to(
            bash_lines(function),
        )


@pytest.mark.parametrize("flags", RENDER_FLAGS, ids=lambda f: " ".join(f) or "block")
@pytest.mark.parametrize("name", NAMES)
def test_single_preset_renders_identically(name: str, flags: tuple[str, ...]) -> None:
    """One preset alone renders the same block or JSON under every flag."""
    assert_same(("--presets", name, *flags))


@pytest.mark.parametrize("workflow", MARKED)
def test_workflow_block_renders_identically(workflow: str) -> None:
    """Each marker workflow's block renders identically and equals the committed one."""
    path = WORKFLOWS / workflow
    output = assert_same(workflow_flags(path))
    assert_that(output).is_equal_to(embedded_block(path))


def test_every_marker_workflow_is_covered() -> None:
    """The workflow parametrisation sees all 78 files that carry the markers."""
    assert_that(MARKED).is_length(78)


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--json",),
        ("--without-results-storage",),
        ("--with-hook-approved",),
        ("--without-results-storage", "--with-hook-approved"),
        ("--json", "--without-results-storage", "--with-hook-approved"),
        ("--presets", "release-recover,github-minimal,npm-publish"),
        ("--presets", "docker,docker,github-results", "--with-hook-approved"),
        ("--presets", "docker,"),
        ("--presets", "quality", "--presets", "github-results"),
        ("--json", "--presets", "npm-publish,sbom-private"),
    ],
    ids=lambda args: " ".join(args) or "block",
)
def test_whole_map_renders_identically(args: tuple[str, ...]) -> None:
    """The full map and its flag combinations render identically."""
    assert_same(args)


@pytest.mark.parametrize("width", ["1", "20", "60", "100", "119", "1000"])
def test_wrap_width_matches(width: str) -> None:
    """EGRESS_RENDER_WRAP_WIDTH wraps both renderers at the same host boundaries."""
    assert_same(("--with-hook-approved",), EGRESS_RENDER_WRAP_WIDTH=width)


@pytest.mark.parametrize(
    ("args", "status"),
    [
        (("--presets", "nope"), 1),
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
def test_argument_errors_match(args: tuple[str, ...], status: int) -> None:
    """Bad arguments fail with the Bash exit status and print nothing."""
    bash = run_bash(args)
    python = run_python(args)
    assert_that(bash.returncode).is_equal_to(status)
    assert_that(python.returncode).is_equal_to(status)
    assert_that(python.stdout).is_equal_to(bash.stdout).is_empty()
    if status == 1:
        assert_that(python.stderr).starts_with("presets.py: unknown preset '")
    else:
        assert_that(python.stderr).starts_with("usage: presets.py")


FAKE_SH = """\
egress_preset_names() { printf '%s\\n' base derived mixed trimmed; }
egress_results_storage_preset_names() { printf '%s\\n' derived; }
egress_preset_uses_results_storage() { [[ "$1" == derived ]]; }
egress_github_results_storage_endpoints() {
\tprintf 'store%s.example.net:443\\n' 0 1 2 5
}
egress_hook_approved_endpoints() { printf '%s\\n' hook.example.org:443; }
_group() { printf '%s\\n' g1.example.dev:443 g2.example.dev:443; }
egress_preset_endpoints() {
\tegress_preset_own_endpoints "$1" || return 1
\tif egress_preset_uses_results_storage "$1"; then
\t\tegress_github_results_storage_endpoints
\tfi
}
egress_preset_own_endpoints() {
\tcase "$1" in
\tbase) printf '%s\\n' a.example.com:443 b.sig.example:443 c.example.com:80 ;;
\tderived) egress_preset_own_endpoints base; echo d.example.com:443 ;;
\tmixed) echo m1.example.com:443; _group; echo m2.example.com:443 ;;
\ttrimmed)
\t\tegress_preset_own_endpoints mixed | grep -v 'm2\\.'
\t\tegress_preset_own_endpoints base | grep -v '\\.sig\\.example:'
\t\t;;
\t*) echo "unknown egress preset: $1" >&2; return 1 ;;
\tesac
}
"""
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


@pytest.fixture(name="fake_pair")
def _fake_pair(tmp_path: Path) -> tuple[Path, Path]:
    """Write an equivalent small ``presets.sh`` and ``presets.yml``."""
    shell = tmp_path / "presets.sh"
    shell.write_text(FAKE_SH, encoding="utf-8")
    data = tmp_path / "presets.yml"
    data.write_text(FAKE_YML, encoding="utf-8")
    return shell, data


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--json",),
        ("--with-hook-approved",),
        ("--without-results-storage",),
        ("--presets", "mixed,trimmed"),
        ("--presets", "derived", "--with-hook-approved"),
    ],
    ids=lambda args: " ".join(args) or "block",
)
@pytest.mark.parametrize("width", ["12", "40", "100"])
def test_test_files_render_identically(
    fake_pair: tuple[Path, Path],
    args: tuple[str, ...],
    width: str,
) -> None:
    """EGRESS_PRESETS_FILE points each renderer at an equivalent test file."""
    shell, data = fake_pair
    bash = run_bash(
        args, EGRESS_PRESETS_FILE=str(shell), EGRESS_RENDER_WRAP_WIDTH=width
    )
    python = run_python(
        args,
        EGRESS_PRESETS_FILE=str(data),
        EGRESS_RENDER_WRAP_WIDTH=width,
    )
    assert_that(bash.returncode).described_as(bash.stderr).is_equal_to(0)
    assert_that(python.returncode).described_as(python.stderr).is_equal_to(0)
    assert_that(python.stdout).is_equal_to(bash.stdout)


def test_empty_preset_fails_in_both(tmp_path: Path) -> None:
    """A preset with no host fails both renderers; Python fails before printing."""
    shell = tmp_path / "presets.sh"
    base = "base) printf '%s\\n' a.example.com:443 b.sig.example:443 c.example.com:80"
    shell.write_text(FAKE_SH.replace(base, "base) true"), encoding="utf-8")
    data = tmp_path / "presets.yml"
    data.write_text(
        "hook-approved: [h.example:443]\n"
        "results-storage: {host: 's{n}.example:443', shards: ['0-0'], presets: []}\n"
        "presets:\n  base: {}\n",
        encoding="utf-8",
    )
    bash = run_bash(("--presets", "base"), EGRESS_PRESETS_FILE=str(shell))
    python = run_python(("--presets", "base"), EGRESS_PRESETS_FILE=str(data))
    assert_that(bash.returncode).is_equal_to(1)
    assert_that(bash.stderr).contains("rendered empty")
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
    fake_pair: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """EGRESS_PRESETS_FILE redirects the library; unset, it reads the canonical file."""
    _, data = fake_pair
    monkeypatch.setenv("EGRESS_PRESETS_FILE", str(data))
    assert_that(egress_presets.names()).is_equal_to(
        ["base", "derived", "mixed", "trimmed"]
    )
    monkeypatch.delenv("EGRESS_PRESETS_FILE")
    assert_that(egress_presets.resolve_path()).is_equal_to(PRESETS_YML)


def test_committed_snapshot_is_current() -> None:
    """presets.json is fresh and carries the Bash effective map and shared lists."""
    checked = run_python(("--check-json",))
    assert_that(checked.returncode).described_as(checked.stderr).is_equal_to(0)
    snapshot = json.loads((EGRESS / "presets.json").read_text(encoding="utf-8"))
    effective = json.loads(run_bash(("--json",)).stdout)
    assert_that(list(snapshot["presets"])).is_equal_to(list(effective))
    for name, hosts in snapshot["presets"].items():
        assert_that(" ".join(hosts)).described_as(name).is_equal_to(effective[name])
    assert_that(snapshot["results-storage"]).is_equal_to(
        bash_lines("egress_github_results_storage_endpoints"),
    )
    assert_that(snapshot["results-storage-presets"]).is_equal_to(
        bash_lines("egress_results_storage_preset_names"),
    )
    assert_that(snapshot["hook-approved"]).is_equal_to(
        bash_lines("egress_hook_approved_endpoints"),
    )
    assert_that(snapshot["groups"]["attestation-store"]).is_equal_to(
        bash_lines("egress_github_attestation_store_endpoints"),
    )


def test_snapshot_write_and_check(fake_pair: tuple[Path, Path]) -> None:
    """--write-json writes once, keeps a reformatted file; --check-json sees drift."""
    _, data = fake_pair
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
