# SPDX-License-Identifier: MIT
"""The script that makes the real runner result files again (#2123).

The tests run it on a made-up tool that needs only ``sh``, in a temporary
repository root, with a stand-in for ``docker`` that runs the container's script
in the mounted folder: no real test tool, no container and no network.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from assertpy import assert_that

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "maintenance"))

import regenerate_runner_fixtures as regenerate  # noqa: E402  pylint: disable=wrong-import-position

RESULT = '<suite tests="1" time="{time}" timestamp="2026-01-0{day}T10:00:00Z"/>'
#: Stand-ins on PATH: ``docker run`` notes its arguments and runs the script
#: with the mounted folder in the place of /work; ``chown`` notes its own.
DOCKER = """#!/bin/sh
printf '%s\\n' "$@" >"$STUB_LOG.docker"
while [ $# -gt 1 ]; do
  [ "$1" = --volume ] && work="${2%:/work}"
  shift
done
cd "$work" && sh -c "$(printf '%s' "$1" | sed "s#/work#$work#g")"
"""
CHOWN = """#!/bin/sh
printf '%s\\n' "$*" >"$STUB_LOG.chown"
"""


@pytest.fixture(name="calls", autouse=True)
def _calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put the stand-ins on PATH and return the stem of the files they note in."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, text in (("docker", DOCKER), ("chown", CHOWN)):
        (stubs / name).write_text(text, encoding="utf-8")
        (stubs / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_LOG", str(stubs / "log"))
    return stubs / "log"


def _tool(root: Path, tests: str = "1", day: str = "1") -> Path:
    """Write a sample project whose "tool" prints a summary and one result file."""
    tool = root / Path(regenerate.FIXTURES) / "sample"
    (tool / "project").mkdir(parents=True, exist_ok=True)
    result = RESULT.format(time=f"0.{day}", day=day).replace(
        'tests="1"', f'tests="{tests}"'
    )
    manifest = {
        "image": "registry.example/tool:1",
        "setup": "true",
        "versions": "echo sample-tool 1.0",
        "cases": {
            "passed": "cat summary.txt; cp result.xml $OUT/r.xml",
        },
    }
    (tool / "project" / "runner.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    (tool / "project" / "result.xml").write_text(result + "\n", encoding="utf-8")
    summary = f"{tests} passed in 0.{day}s\n"
    (tool / "project" / "summary.txt").write_text(summary, encoding="utf-8")
    return tool / "passed"


def _main(root: Path, *flags: str) -> int:
    """Run the script on the temporary root."""
    return int(regenerate.main(["--root", str(root), "--work", str(root), *flags]))


def test_first_run_collects_the_files_and_their_sums(
    tmp_path: Path, calls: Path
) -> None:
    """A case gets the tool's files, its terminal output and the run record."""
    case = _tool(tmp_path)
    assert_that(_main(tmp_path)).is_equal_to(0)
    record = json.loads((case / "run.json").read_text(encoding="utf-8"))
    assert_that(record["versions"]).is_equal_to("sample-tool 1.0")
    assert_that(record["exit_code"]).is_equal_to(0)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).contains('tests="1"')
    terminal = (case / "terminal.txt").read_text(encoding="utf-8")
    assert_that(terminal).is_equal_to("1 passed in 0.1s\n")
    sums = {
        name: hashlib.sha256((case / name).read_bytes()).hexdigest()
        for name in ("r.xml", "terminal.txt")
    }
    assert_that(record["files"]).is_equal_to(sums)
    asked = calls.with_suffix(".docker").read_text(encoding="utf-8").splitlines()
    assert_that(asked[:4]).is_equal_to(["run", "--rm", "--memory", "2g"])
    assert_that(asked).contains("registry.example/tool:1")


def test_a_new_time_is_no_change_and_keeps_the_bytes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Times, durations and dates differ between runs; the meaning does not."""
    case = _tool(tmp_path)
    _main(tmp_path)
    before = {path.name: path.read_bytes() for path in case.iterdir()}
    _tool(tmp_path, day="2")
    assert_that(_main(tmp_path, "--check")).is_equal_to(0)
    assert_that(_main(tmp_path)).is_equal_to(0)
    after = {path.name: path.read_bytes() for path in case.iterdir()}
    assert_that(after).is_equal_to(before)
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
        "sample/passed/r.xml:", '-    "tests": "1"', '+    "tests": "2"'
    )
    assert_that(report).contains("sample/passed/terminal.txt:", "+2 passed in ~")
    assert_that(_main(tmp_path)).is_equal_to(0)
    assert_that((case / "r.xml").read_text(encoding="utf-8")).contains('tests="2"')
    assert_that((case / "expected.json").read_text(encoding="utf-8")).contains("hand")


def test_a_file_the_tool_no_longer_writes_is_removed(tmp_path: Path) -> None:
    """A result file that is gone from the run is gone from the case."""
    case = _tool(tmp_path)
    _main(tmp_path)
    (case / "old.xml").write_text("<old/>", encoding="utf-8")
    gone = regenerate.changes("old.xml", "<old/>", None)
    assert_that(gone).is_equal_to(["no longer written"])
    assert_that(_main(tmp_path, "--check")).is_equal_to(1)
    _main(tmp_path)
    assert_that((case / "old.xml").exists()).is_false()


def test_an_edited_result_file_is_noticed(tmp_path: Path) -> None:
    """A time changed by hand means the same, but its sum is no longer the tool's."""
    case = _tool(tmp_path)
    _main(tmp_path)
    edited = (case / "r.xml").read_text(encoding="utf-8").replace("0.1", "0.7")
    (case / "r.xml").write_text(edited, encoding="utf-8")
    assert_that(_main(tmp_path, "--check")).is_equal_to(1)


def test_a_failing_setup_stops_with_its_output(tmp_path: Path, calls: Path) -> None:
    """A tool that cannot be installed fails the run, and its files go back."""
    case = _tool(tmp_path)
    manifest = case.parent / "project" / "runner.json"
    broken = json.loads(manifest.read_text(encoding="utf-8")) | {
        "setup": "echo no network; false"
    }
    manifest.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(RuntimeError, match="no network"):
        _main(tmp_path, "--tool", "sample")
    returned = calls.with_suffix(".chown").read_text(encoding="utf-8")
    assert_that(returned).starts_with(f"-R {os.getuid()}:{os.getgid()} ")
    assert_that(_main(tmp_path, "--tool", "another")).is_equal_to(0)


def test_a_docker_that_fails_is_not_called_a_failing_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docker's own failure, such as missing credentials, is named as Docker's."""
    _tool(tmp_path)
    folder = tmp_path / "bin"
    folder.mkdir()
    docker = folder / "docker"
    docker.write_text("#!/bin/sh\nexit 125\n", encoding="utf-8")
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(RuntimeError, match=r"Docker could not run .* \(exit 125\)"):
        _main(tmp_path, "--tool", "sample")


def test_a_large_result_file_is_refused(tmp_path: Path) -> None:
    """The collection stays small: an oversized file fails the run."""
    case = _tool(tmp_path)
    manifest = case.parent / "project" / "runner.json"
    big = f"head -c {regenerate.MAX_BYTES + 1} /dev/zero | tr '\\\\0' x >$OUT/big.txt"
    huge = json.loads(manifest.read_text(encoding="utf-8")) | {"cases": {"passed": big}}
    manifest.write_text(json.dumps(huge), encoding="utf-8")
    with pytest.raises(RuntimeError, match="big.txt is larger"):
        _main(tmp_path)


@pytest.mark.parametrize(
    ("line", "other"),
    [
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
    ],
)
def test_text_leaves_out_what_differs_between_runs(line: str, other: str) -> None:
    """A second run with other times, ids or machine type means the same."""
    assert_that(regenerate.changes("terminal.txt", line, other)).is_empty()


def test_text_keeps_counts_names_and_the_order_of_lines() -> None:
    """A count, a name, a percentage and the order of the lines are meaning."""
    lcov = regenerate.changes("lcov.info", "LH:6", "LH:7")
    assert_that(lcov).is_equal_to(["-LH:6", "+LH:7"])
    assert_that(regenerate.changes("a.txt", None, "x")).is_equal_to(["new file"])
    swapped = regenerate.changes("a.txt", "test a\ntest b", "test b\ntest a")
    assert_that(swapped).is_not_empty()
    long = regenerate.changes(
        "a.txt", "a" * 300 + "X" + "b" * 9, "a" * 300 + "Y" + "b" * 9
    )
    assert_that(long).is_equal_to(
        ["-…" + "a" * 40 + "Xbbbbbbbbb", "+…" + "a" * 40 + "Ybbbbbbbbb"]
    )


XML = (
    '<s time="0.4"><t name="a" time="0.031"><skipped/></t>'
    '<t name="b" time="0"/><!-- pass 2 --></s>'
)
RETRY = (
    '{"startTime": 1798615931090, "results": ['
    '{"retry": 0, "status": "failed", "duration": 0.02},'
    '{"retry": 1, "status": "passed", "duration": null}], "hits": [0, 1]}'
)
EVENTS = """{"Time":"2026-12-30T08:36:04.4+01:00","Action":"run","Test":"A"}
{"Action":"fail","Test":"A","Elapsed":0.01}
{"Action":"run","Test":"A"}
{"Action":"pass","Test":"A","Elapsed":0}
{"Action":"pass","Test":"B","Elapsed":0}"""


@pytest.mark.parametrize(
    ("name", "text", "old", "new"),
    [
        ("r.xml", XML, 'time="0.031"', 'time="1.5e-05"'),
        ("r.xml", XML, 'time="0"', 'time="0.002"'),
        ("r.xml", XML, '<t name="b" time="0"/><!-- pass 2 -->', ""),
        ("r.xml", '<info id="host-a99511fd" start="17986"/>', "a99511fd", "335b0c1"),
        ("r.json", RETRY, "1798615931090", "1"),
        ("r.json", RETRY, "0.02", "7"),
        ("e.json", EVENTS, "0.01", "3"),
        ("e.json", EVENTS, "08:36:04.4+01:00", "07:36:04Z"),
    ],
)
def test_trees_leave_out_times_and_the_order_of_children(
    name: str, text: str, old: str, new: str
) -> None:
    """Another time, or the same children in another order, means the same."""
    other = text.replace(old, new)
    if not new:
        other = other.replace("<t ", old + "<t ", 1)
    assert_that(other).is_not_equal_to(text)
    assert_that(regenerate.changes(name, text, other)).is_empty()


@pytest.mark.parametrize(
    ("name", "text", "pairs"),
    [
        # The skip moves to the other test.
        ("r.xml", XML, [("<skipped/></t>", "</t>"), ('"0"/>', '"0"><skipped/></t>')]),
        # An empty or a missing time is not a time.
        ("r.xml", XML, [('time="0.031"', 'time=""')]),
        ("r.xml", XML, [(' time="0.031"', "")]),
        ("r.xml", XML, [("pass 2", "pass 1")]),
        ("r.json", RETRY, [("null", "0.01")]),
        # The first attempt passed and the retry failed.
        ("r.json", RETRY, [("failed", "?"), ("passed", "failed"), ("?", "passed")]),
        # The other branch was taken.
        ("r.json", RETRY, [("[0, 1]", "[1, 0]")]),
        (
            "e.json",
            EVENTS,
            [("fail", "?"), ('pass","Test":"A', 'fail","Test":"A'), ("?", "pass")],
        ),
        # Not JSON any more.
        ("r.json", RETRY, [("}", "")]),
    ],
)
def test_trees_keep_what_belongs_together(
    name: str, text: str, pairs: list[tuple[str, str]]
) -> None:
    """The same words at another place in the tree mean something else."""
    other = text
    for old, new in pairs:
        other = other.replace(old, new)
    assert_that(other).is_not_equal_to(text)
    assert_that(regenerate.changes(name, text, other)).is_not_empty()


def test_events_of_two_tests_may_come_in_any_order() -> None:
    """Tests that run side by side mix their events; each keeps its own order."""
    lines = EVENTS.splitlines()
    mixed = "\n".join([lines[-1], *lines[:-1]])
    assert_that(regenerate.changes("e.json", EVENTS, mixed)).is_empty()
