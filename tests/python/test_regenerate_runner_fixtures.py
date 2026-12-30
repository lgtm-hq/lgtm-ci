# SPDX-License-Identifier: MIT
"""The script that makes the real runner result files again (#2123).

The tests run it on a made-up tool that needs only ``sh``, in a temporary
repository root: no real test tool, no container and no network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "maintenance"))

import regenerate_runner_fixtures as regenerate  # noqa: E402  pylint: disable=wrong-import-position

RESULT = '<suite tests="1" time="{time}" timestamp="2026-01-0{day}T10:00:00Z"/>'


def _tool(root: Path, tests: str = "1", day: str = "1") -> Path:
    """Write a sample project whose "tool" prints a summary and one result file."""
    tool = root / Path(regenerate.FIXTURES) / "sample"
    (tool / "project").mkdir(parents=True, exist_ok=True)
    result = RESULT.format(time=f"0.{day}", day=day).replace(
        'tests="1"', f'tests="{tests}"'
    )
    manifest = {
        "needs": ["sh"],
        "image": "unused",
        "setup": "true",
        "versions": "echo sample-tool 1.0",
        "cases": {
            "passed": 'echo "$(cat summary.txt) at $PWD"; cp result.xml $OUT/r.xml'
        },
    }
    (tool / "project" / "runner.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    (tool / "project" / "result.xml").write_text(result + "\n", encoding="utf-8")
    summary = f"{tests} passed in 0.{day}s"
    (tool / "project" / "summary.txt").write_text(summary, encoding="utf-8")
    return tool / "passed"


def _main(root: Path, *flags: str) -> int:
    """Run the script on the temporary root."""
    return int(regenerate.main(["--root", str(root), "--work", str(root), *flags]))


def test_first_run_collects_the_files_and_scrubs_the_work_folder(
    tmp_path: Path,
) -> None:
    """A case gets the tool's files, its terminal output and the run record."""
    case = _tool(tmp_path)
    assert_that(_main(tmp_path)).is_equal_to(0)
    record = json.loads((case / "run.json").read_text(encoding="utf-8"))
    assert_that(record["versions"]).is_equal_to("sample-tool 1.0")
    assert_that(record["exit_code"]).is_equal_to(0)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).contains('tests="1"')
    terminal = (case / "terminal.txt").read_text(encoding="utf-8")
    assert_that(terminal).is_equal_to("1 passed in 0.1s at /work\n")


def test_a_new_time_is_no_change_and_keeps_the_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Times, durations and dates differ between runs; the meaning does not."""
    case = _tool(tmp_path)
    _main(tmp_path)
    before = (case / "r.xml").read_text(encoding="utf-8")
    _tool(tmp_path, day="2")
    assert_that(_main(tmp_path, "--check")).is_equal_to(0)
    assert_that(_main(tmp_path)).is_equal_to(0)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).is_equal_to(before)
    assert_that(capsys.readouterr().out).contains("No result file changed in meaning.")


def test_a_change_in_meaning_is_named_and_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A new count is reported with the lines that changed; the truth is left alone."""
    case = _tool(tmp_path)
    _main(tmp_path)
    (case / "expected.json").write_text('{"by": "hand"}', encoding="utf-8")
    _tool(tmp_path, tests="2")
    capsys.readouterr()
    assert_that(_main(tmp_path, "--check")).is_equal_to(1)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).contains('tests="1"')
    report = capsys.readouterr().out
    assert_that(report).contains(
        "sample/passed/r.xml:", '-<suite tests="1"', '+<suite tests="2"'
    )
    assert_that(report).contains(
        "sample/passed/terminal.txt:", "+2 passed in ~ at /work"
    )
    assert_that(_main(tmp_path)).is_equal_to(0)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).contains('tests="2"')
    assert_that((case / "expected.json").read_text(encoding="utf-8")).contains("hand")


def test_a_file_the_tool_no_longer_writes_is_removed(tmp_path: Path) -> None:
    """A result file that is gone from the run is gone from the case."""
    case = _tool(tmp_path)
    _main(tmp_path)
    (case / "old.xml").write_text("<old/>", encoding="utf-8")
    assert_that(regenerate.changes("<old/>", None)).is_equal_to(["no longer written"])
    assert_that(_main(tmp_path, "--check")).is_equal_to(1)
    _main(tmp_path)
    assert_that((case / "old.xml").exists()).is_false()


def test_a_failing_setup_stops_with_its_output(tmp_path: Path) -> None:
    """A tool that cannot be installed fails the run instead of writing nothing."""
    case = _tool(tmp_path)
    manifest = case.parent / "project" / "runner.json"
    broken = json.loads(manifest.read_text(encoding="utf-8")) | {
        "setup": "echo no network; false"
    }
    manifest.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(RuntimeError, match="no network"):
        _main(tmp_path, "--tool", "sample")
    assert_that(_main(tmp_path, "--tool", "another")).is_equal_to(0)


def test_a_large_result_file_is_refused(tmp_path: Path) -> None:
    """The collection stays small: an oversized file fails the run."""
    case = _tool(tmp_path)
    manifest = case.parent / "project" / "runner.json"
    big = f"head -c {regenerate.MAX_BYTES + 1} /dev/zero | tr '\\\\0' x >$OUT/big.txt"
    huge = json.loads(manifest.read_text(encoding="utf-8")) | {"cases": {"passed": big}}
    manifest.write_text(json.dumps(huge), encoding="utf-8")
    with pytest.raises(RuntimeError, match="big.txt is larger"):
        _main(tmp_path)


def test_a_missing_command_sends_the_tool_to_its_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the local tool the run goes to one container with 2 GB."""
    calls = []

    def fake(command: list[str], **_: object) -> object:
        """Record the command and report that the setup failed."""
        calls.append(command)
        return type("Done", (), {"returncode": 90})()

    monkeypatch.setattr(regenerate.subprocess, "run", fake)
    manifest = {"needs": ["no-such-command"], "image": "registry.example/tool:1"}
    with pytest.raises(RuntimeError, match="setup failed"):
        regenerate.run(manifest, tmp_path, "true", container=False)
    assert_that(calls[0][:5]).is_equal_to(["docker", "run", "--rm", "--memory", "2g"])
    assert_that(calls[0]).contains("registry.example/tool:1", f"{tmp_path}:/work")


@pytest.mark.parametrize(
    ("line", "other"),
    [
        (
            'time="0.031" timestamp="2026-12-30T08:29:34.9+01:00"',
            'time="1.5" timestamp="x"',
        ),
        (
            '{"duration": 0.0233, "startTime": 1798615931090}',
            '{"duration": 7, "startTime": 1}',
        ),
        ("2 passed in 0.03s", "2 passed in 1.42s"),
        ("ok 1 adds # in 21 ms", "ok 1 adds # in 7 ms"),
        ("(node:82496) Warning", "(node:17) Warning"),
        (
            "run 68297a28-85c2-449d-a147-ce315afa94e0",
            "run 00000000-0000-4000-8000-000000000001",
        ),
        ("go1.27.4 linux/arm64", "go1.27.4 linux/amd64"),
        ("  ✓ divides (1 ms)", "  ✓ divides"),
        ("# duration_ms 49.864911", "# duration_ms 63.476224"),
        ("Start at  07:46:36", "Start at  08:20:33"),
        (
            "Duration  174ms (transform 51%, tests 11%)",
            "Duration  1s (tests 4%, transform 57%)",
        ),
        (
            "booter-20261230074123871_3.jar 2026-12-30T07-41-20_347-jvmRun1",
            "booter-20261230081846393_3.jar 2026-12-30T08-18-44_979-jvmRun1",
        ),
        (
            '<sessioninfo id="host-a99511fd" start="1798616490194"/>',
            '<sessioninfo id="host-335b0c11" start="1798616486347"/>',
        ),
    ],
)
def test_meaning_leaves_out_what_differs_between_runs(line: str, other: str) -> None:
    """A second run with other times, ids or machine type means the same."""
    assert_that(regenerate.changes(line, other)).is_empty()


def test_meaning_keeps_counts_and_names() -> None:
    """A count, a name or a percentage is meaning and is compared."""
    assert_that(
        regenerate.changes('tests="2" name="a"', 'tests="3" name="a"')
    ).is_length(2)
    assert_that(regenerate.changes("LH:6", "LH:7")).is_equal_to(["-LH:6", "+LH:7"])
    assert_that(regenerate.changes(None, "x")).is_equal_to(["new file"])
    assert_that(regenerate.changes("test a\ntest b", "test b\ntest a")).is_empty()
    long = regenerate.changes("a" * 300 + "X" + "b" * 9, "a" * 300 + "Y" + "b" * 9)
    assert_that(long).is_equal_to(
        ["-…" + "a" * 40 + "Xbbbbbbbbb", "+…" + "a" * 40 + "Ybbbbbbbbb"]
    )
    assert_that(regenerate.changes('"start_line": 4', '"start_line": 5')).is_length(2)


def test_scrub_replaces_private_names_and_keeps_generic_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A user or host name goes; a name every machine has stays, also in other words."""
    monkeypatch.setattr(regenerate.getpass, "getuser", lambda: "alex")
    monkeypatch.setattr(regenerate.socket, "gethostname", lambda: "box-7.example")
    text = f"{tmp_path}/a.xml by alex on box-7.example (box-7), rootdir: /work"
    scrubbed = regenerate.scrub(text, tmp_path)
    assert_that(scrubbed).is_equal_to(
        "/work/a.xml by runner on host (host), rootdir: /work"
    )
    monkeypatch.setattr(regenerate.getpass, "getuser", lambda: "root")
    monkeypatch.setattr(regenerate.socket, "gethostname", lambda: "localhost")
    kept = "rootdir: /work on localhost"
    assert_that(regenerate.scrub(kept, tmp_path)).is_equal_to(kept)
