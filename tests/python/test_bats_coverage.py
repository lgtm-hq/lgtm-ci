# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/actions/bats_coverage.py`` and its join module (#1431).

The process tests run the real script with stand-ins for ``kcov`` and ``bats``
from a temporary folder. They wait for events (files the stand-ins write, the
end of a process), never for an amount of time.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = "scripts/ci/actions/bats_coverage.py"
JOIN = "scripts/ci/actions/bats_coverage_join.py"
# Upper bound for a wait that ends on an event; reached only when a test fails.
GIVE_UP_SECONDS = 120

# Writes the report kcov would: line N of lib.sh is hit by file N alone.
KCOV = """#!/usr/bin/env python3
import os, pathlib, signal, subprocess, sys, time
args = sys.argv[1:]
at = args.index("bats")
out = pathlib.Path(args[at - 1])
pathlib.Path(f"{os.getpid()}.kcov").write_text("\\n".join(args[: at - 1]))
hit = [int("a.bats" in args), int("b.bats" in args)]
if "NO_REPORT" not in os.environ or hit[0]:
    lines = "".join(f'<line number="{n}" hits="{h}"/>' for n, h in enumerate(hit, 1))
    (out / "cov.xml").write_text(
        f'<coverage line-rate="{sum(hit) / 2}" branch-rate="1.0"'
        f' lines-covered="{sum(hit)}" lines-valid="2">'
        '<sources><source>/check &amp; out/</source></sources>'
        f'<class filename="lib.sh"><lines>{lines}</lines></class></coverage>'
    )
killed = os.environ.get("KILLED")
if killed and f"{killed}.bats" in args:
    # Dies as the kernel ends a process without memory; its bats lives on.
    subprocess.Popen(args[at:])
    while not pathlib.Path(f"{killed}.seen").exists():
        time.sleep(0.01)
    os.kill(os.getpid(), signal.SIGKILL)
os.execvp("bats", args[at:])
"""
# Each stand-in for bats runs one file and describes what it was given.
BATS = """#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys, time
args = sys.argv[1:]
files = [a for a in args if a.endswith(".bats")]
name = "-".join(pathlib.Path(f).stem for f in files)
here = pathlib.Path.cwd()
seen = {"files": files, "home": os.environ["HOME"], "tmp": os.environ["TMPDIR"]}
seen["trace"] = sorted(k for k in os.environ if "BASH" in k)
(here / f"{name}.seen").write_text(json.dumps(seen))
if "MEET" in os.environ:
    # Ends only when the other process is running too.
    while len(list(here.glob("*.seen"))) < 2:
        time.sleep(0.01)
if "HANG" in os.environ:
    time.sleep(3600)
if "GIT" in os.environ:
    for number in range(20):
        config = ["git", "config", "--global", f"test.{name}", str(number)]
        subprocess.run(config, check=True)
print("kcov: error: ${LINENO} is not an integer")
tap = [f"1..{len(files)}"]
for n, f in enumerate(files, 1):
    failed = os.environ.get("FAIL") == f
    tap += [f"not ok {n} {f}", f"# why {f}"] if failed else [f"ok {n} {f}"]
print("\\n".join(tap))
if "--output" in args:
    report = pathlib.Path(args[args.index("--output") + 1]) / "report.tap"
    report.write_text("\\n".join(tap) + "\\n")
sys.exit("FAIL" in os.environ and os.environ["FAIL"] in files)
"""


@pytest.fixture(name="mod")
def fixture_mod(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the script as a module."""
    return load_script(SCRIPT)


@pytest.fixture(name="join")
def fixture_join(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the join module."""
    return load_script(JOIN)


@pytest.fixture(name="job")
def fixture_job(tmp_path: Path) -> Path:
    """Create a job's working directory with two test files and the stand-ins."""
    for folder in ("bin", "home", "coverage", "report", "tmp"):
        (tmp_path / folder).mkdir()
    for name, text in (("kcov", KCOV), ("bats", BATS)):
        (tmp_path / "bin" / name).write_text(text, encoding="utf-8")
        (tmp_path / "bin" / name).chmod(0o755)
    for name in ("a.bats", "b.bats"):
        (tmp_path / name).write_text('@test "x" { true; }\n', encoding="utf-8")
    (tmp_path / "files.txt").write_text("a.bats\nb.bats\n", encoding="utf-8")
    return tmp_path


def _start(job: Path, processes: int, *more: str, **env: str) -> subprocess.Popen[str]:
    """Start the script in ``job`` with the stand-ins first on ``PATH``."""
    return subprocess.Popen(
        [
            *(sys.executable, "-I", str(PROJECT_ROOT / SCRIPT)),
            *("--files", "files.txt", "--coverage-dir", str(job / "coverage")),
            *("--tap-file", "console.tap", "--report-dir", str(job / "report")),
            *more,
            *(
                "--processes",
                str(processes),
                "--kcov-arg=--cobertura",
                "--bats-arg=--tap",
            ),
        ],
        cwd=job,
        env={
            "PATH": f"{job / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(job / "home"),
            "TMPDIR": str(job / "tmp"),
            **env,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _run(job: Path, processes: int, **env: str) -> tuple[int, str]:
    """Run the script to its end; return its exit status and output."""
    with _start(job, processes, **env) as process:
        output, _ = process.communicate(timeout=GIVE_UP_SECONDS)
    return process.returncode, output


def _seen(job: Path, name: str) -> dict[str, str]:
    """Return what one stand-in for bats was given."""
    seen: dict[str, str] = json.loads((job / f"{name}.seen").read_text("utf-8"))
    return seen


def test_processes_run_at_the_same_time_with_folders_of_their_own(job: Path) -> None:
    """Each stand-in ends only once it sees the other, so a serial run would hang."""
    status, output = _run(job, 2, MEET="1")

    assert_that(status).described_as(output).is_equal_to(0)
    first, second = _seen(job, "a"), _seen(job, "b")
    for key in ("home", "tmp"):
        assert_that({first[key], second[key], str(job / key)}).is_length(3)
    assert_that(list((job / "tmp").iterdir())).is_empty()


def test_results_have_the_form_of_one_process(job: Path) -> None:
    """One coverage file, one plan, continuous numbers, and the matching file list."""
    status, output = _run(job, 2)

    assert_that(status).described_as(output).is_equal_to(0)
    coverage = (job / "coverage" / "cov.xml").read_text("utf-8")
    assert_that(coverage).contains(
        'lines-covered="2" lines-valid="2"',
        "<source>/check &amp; out/</source>",
    )
    report = (job / "report" / "report.tap").read_text("utf-8")
    assert_that(report).is_equal_to("1..2\nok 1 a.bats\nok 2 b.bats\n")
    assert_that((job / "files.txt").read_text("utf-8")).is_equal_to("a.bats\nb.bats\n")
    assert_that(output).does_not_contain("LINENO")
    console = (job / "console.tap").read_text("utf-8")
    assert_that(console.count("1..1\n")).is_equal_to(2)


def test_one_process_uses_the_job_folders_directly(job: Path) -> None:
    """``parallel: 1`` is one kcov with the job's own home and coverage folder."""
    status, output = _run(job, 1)

    assert_that(status).described_as(output).is_equal_to(0)
    seen = _seen(job, "a-b")
    assert_that(seen["home"]).is_equal_to(str(job / "home"))
    assert_that(seen["tmp"]).is_equal_to(str(job / "tmp"))
    assert_that((job / "coverage" / "cov.xml").read_text("utf-8")).contains(
        'line-rate="1.0" branch-rate="1.0"',
    )


def test_a_failing_test_fails_the_run_and_keeps_its_diagnostics(job: Path) -> None:
    """The other process still finishes and the coverage is still joined."""
    status, output = _run(job, 2, FAIL="b.bats")

    assert_that(status).is_equal_to(1)
    assert_that(output).contains("ok 1 a.bats\n", "not ok 1 b.bats\n# why b.bats\n")
    assert_that((job / "coverage" / "cov.xml").is_file()).is_true()


def test_a_lost_coverage_report_fails_the_run(job: Path) -> None:
    """Joining the rest would publish a percentage for a part of the tests."""
    status, output = _run(job, 2, NO_REPORT="1")

    assert_that(status).is_equal_to(1)
    assert_that(output).contains("coverage not merged: 1 of 2 reports are missing")
    assert_that((job / "coverage" / "cov.xml").exists()).is_false()


def test_no_coverage_report_at_all_fails_the_run(
    join: ModuleType, tmp_path: Path
) -> None:
    """Every process lost its report: nothing was measured, which is never green."""
    folders = [tmp_path / "0", tmp_path / "1"]
    for folder in folders:
        folder.mkdir()
    target = tmp_path / "cov.xml"
    assert_that(join.merge_reports(folders=folders, target=target)).is_false()
    assert_that(target.exists()).is_false()


@pytest.mark.parametrize("processes", [1, 2])
def test_every_process_gets_the_same_list_of_scripts(job: Path, processes: int) -> None:
    """What none of them measured is written beside the one report."""
    lib = job / "lib"
    lib.mkdir()
    (lib / "missed.bash").write_text("f() {\n  echo one\n}\n", encoding="utf-8")
    script, zsh = str(lib / "missed.bash"), str(lib / "a.zsh")
    scope = {"places": [str(lib)], "scripts": {script: "bash"}, "others": [zsh]}
    (job / "scope.json").write_text(json.dumps(scope), encoding="utf-8")
    left = job / "coverage/not-measured.json"
    left.write_text("of an earlier run", encoding="utf-8")
    with _start(
        job, processes, "--scope", "scope.json", GITHUB_WORKSPACE=str(job)
    ) as process:
        output, _ = process.communicate(timeout=GIVE_UP_SECONDS)

    assert_that(process.returncode).described_as(output).is_equal_to(0)
    given = [path.read_text("utf-8") for path in job.glob("*.kcov")]
    assert_that(given).is_length(processes)
    assert_that(set(given)).is_length(1)
    assert_that(given[0].splitlines()).contains(f"--include-path={script}")
    assert_that(json.loads(left.read_text("utf-8"))["not_measured"]).is_equal_to(
        [
            {"file": "lib/a.zsh", "why": "other-shell"},
            {"file": "lib/missed.bash", "why": "unseen"},
        ]
    )
    assert_that(output).contains("1 Bash scripts, 2 files not measured")


@pytest.mark.parametrize("processes", [1, 2])
def test_the_tracing_of_an_outer_kcov_is_not_passed_on(
    job: Path, processes: int
) -> None:
    """Its descriptor is closed here, so shells would trace into their own output."""
    outer = {"BASH_XTRACEFD": "782", "KCOV_BASH_XTRACEFD": "782"}

    status, output = _run(job, processes, BASH_ENV="/outer/helper.sh", **outer)

    assert_that(status).described_as(output).is_equal_to(0)
    name = "a-b" if processes == 1 else "a"
    assert_that(_seen(job, name)["trace"]).is_empty()


def test_a_callers_bash_env_is_kept(job: Path) -> None:
    """Without an outer kcov the setting is the caller's own."""
    _run(job, 2, BASH_ENV="/caller/env.sh")

    assert_that(_seen(job, "a")["trace"]).is_equal_to(["BASH_ENV"])


def test_global_git_settings_do_not_collide(job: Path) -> None:
    """Both processes write global settings; neither touches the job's own file."""
    settings = "[user]\n\tname = Sample\n"
    (job / "home" / ".gitconfig").write_text(settings, encoding="utf-8")

    status, output = _run(job, 2, GIT="1", MEET="1")

    assert_that(status).described_as(output).is_equal_to(0)
    assert_that((job / "home" / ".gitconfig").read_text("utf-8")).is_equal_to(settings)


@pytest.mark.parametrize("killed", ["a", "b"])
def test_a_killed_kcov_ends_the_run_at_once(job: Path, killed: str) -> None:
    """Both bats would sleep for an hour, whichever kcov the system ends."""
    status, output = _run(job, 2, KILLED=killed, MEET="1", HANG="1")

    assert_that(status).is_equal_to(128 + signal.SIGKILL)
    assert_that(output).contains("ended by signal 9 (out of memory?)")


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_ends_every_process(job: Path, signum: signal.Signals) -> None:
    """The pipe closes only when no process holds it, so the read proves the end."""
    with _start(job, 2, MEET="1", HANG="1") as process:
        while len(list(job.glob("*.seen"))) < 2 and process.poll() is None:
            time.sleep(0.01)
        process.send_signal(signum)
        output, _ = process.communicate(timeout=GIVE_UP_SECONDS)

    assert_that(process.returncode).described_as(output).is_equal_to(128 + signum)
    assert_that((job / "coverage" / "cov.xml").exists()).is_false()


@pytest.mark.parametrize(
    ("requested", "files", "expected"),
    [(3, 10, 3), (8, 2, 2), (1, 5, 1)],
    ids=["as asked", "one per file at most", "one"],
)
def test_process_count(
    mod: ModuleType, requested: int, files: int, expected: int
) -> None:
    """A caller's number wins, up to the number of files."""
    assert_that(mod.plan.process_count(requested, files)).is_equal_to(expected)


def test_process_count_follows_the_usable_cores(
    mod: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cores the job may not use do not count."""
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 3, 5}, raising=False)

    assert_that(mod.plan.process_count(0, 100)).is_equal_to(3)


def _suite(root: Path, tests: dict[str, int]) -> list[str]:
    """Write test files with the given number of tests; return their paths."""
    for name, count in tests.items():
        (root / name).write_text('@test "x" { true; }\n' * count, encoding="utf-8")
    return list(tests)


def test_split_spreads_the_recorded_seconds(
    mod: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The long file gets a process alone although it has the fewest tests."""
    (tmp_path / "pkg").mkdir()
    monkeypatch.chdir(tmp_path / "pkg")
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))
    files = _suite(tmp_path / "pkg", {"a.bats": 9, "b.bats": 9, "long.bats": 1})
    seconds = {"pkg/a.bats": 2, "pkg/b.bats": 3.5, "pkg/long.bats": 60}
    (tmp_path / "seconds.json").write_text(
        json.dumps({"durations": seconds}),
        encoding="utf-8",
    )

    parts = mod.plan.split(files=files, count=2, durations="seconds.json")

    assert_that(parts).is_equal_to([["long.bats"], ["a.bats", "b.bats"]])


@pytest.mark.parametrize(
    "snapshot",
    [None, "not json", "[]", '{"durations": []}', '{"durations": {"many.bats": "x"}}'],
    ids=["none", "no JSON", "a list", "durations a list", "no number"],
)
def test_split_without_usable_seconds_goes_by_the_number_of_tests(
    mod: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snapshot: str | None,
) -> None:
    """A bad record never stops the run and never loses a file."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    files = _suite(tmp_path, {"a.bats": 2, "b.bats": 2, "many.bats": 9})
    if snapshot is not None:
        (tmp_path / "seconds.json").write_text(snapshot, encoding="utf-8")

    parts = mod.plan.split(files=files, count=2, durations="seconds.json")

    assert_that(parts).is_equal_to([["many.bats"], ["a.bats", "b.bats"]])


def test_private_home_links_the_tools_and_copies_the_git_settings(
    mod: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tool installed below the real home stays reachable."""
    real = tmp_path / "real"
    (real / ".tool" / "bin").mkdir(parents=True)
    (real / ".gitconfig").write_text("[a]\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(real))

    home = mod.private_home(tmp_path / "home")

    assert_that((home / ".tool" / "bin").is_dir()).is_true()
    assert_that((home / ".gitconfig").is_symlink()).is_false()
    assert_that((home / ".gitconfig").read_text("utf-8")).is_equal_to("[a]\n")


def test_join_taps_keeps_the_number_of_a_test_that_never_ran(join: ModuleType) -> None:
    """A cut-short first process leaves a gap instead of shifting the second."""
    joined = join.join_taps([b"1..3\nok 1 a\n", b"1..1\nnot ok 1 b\n# why\n"])

    assert_that(joined).is_equal_to(b"1..4\nok 1 a\nnot ok 4 b\n# why\n")


def test_join_taps_without_a_plan_gives_nothing(join: ModuleType) -> None:
    """The console stream is counted instead, as for a bats without a report."""
    assert_that(join.join_taps([b"", b"1..1\nok 1 b\n"])).is_none()


def test_merge_reports_refuses_a_broken_report(
    join: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An unreadable part is named and no coverage file is left behind."""
    (tmp_path / "cov.xml").write_text("<coverage", encoding="utf-8")

    merged = join.merge_reports(folders=[tmp_path], target=tmp_path / "out.xml")

    assert_that(merged).is_false()
    assert_that(capsys.readouterr().out).contains("coverage not merged: cannot parse")
    assert_that((tmp_path / "out.xml").exists()).is_false()


def _kcov_report(folder: Path, source: str, files: dict[str, list[int]]) -> None:
    """Write what kcov does: names relative to the folder that holds all it saw."""
    hits = [count for counts in files.values() for count in counts]
    covered = sum(1 for count in hits if count)
    classes = "".join(
        f'<class filename="{name}"><lines>'
        + "".join(f'<line number="{n}" hits="{h}"/>' for n, h in enumerate(counts, 1))
        + "</lines></class>"
        for name, counts in files.items()
    )
    folder.mkdir()
    (folder / "cov.xml").write_text(
        f'<coverage line-rate="{covered / len(hits)}" branch-rate="1.0"'
        f' lines-covered="{covered}" lines-valid="{len(hits)}">'
        f"<sources><source>{source}</source></sources>{classes}</coverage>",
        encoding="utf-8",
    )


def test_one_file_with_two_names_is_counted_once(
    join: ModuleType, tmp_path: Path
) -> None:
    """Counted twice, three of four covered lines became five of six."""
    _kcov_report(tmp_path / "a", "/w/lib/core/", {"a.sh": [1], "b.sh": [1]})
    _kcov_report(
        tmp_path / "b",
        "/w/lib/",
        {"core/a.sh": [1], "core/b.sh": [1], "extra/feature.bash": [1, 0]},
    )

    merged = join.merge_reports(
        folders=[tmp_path / "a", tmp_path / "b"], target=tmp_path / "out.xml"
    )

    assert_that(merged).is_true()
    report = (tmp_path / "out.xml").read_text("utf-8")
    assert_that(report).contains(
        'lines-covered="3" lines-valid="4"',
        "<source>/w/lib/</source>",
        'filename="core/a.sh"',
        'filename="extra/feature.bash"',
    )


def test_an_only_file_has_the_name_kcov_gives_it(
    join: ModuleType,
    tmp_path: Path,
) -> None:
    """A shard with one process and one with several name an only file alike.

    kcov 44 writes the full path then, and shards are joined by name.
    """
    library = str(tmp_path / "lib/only.sh")
    folders = [tmp_path / "0", tmp_path / "1"]
    for folder, hits in zip(folders, ([1, 0], [0, 0]), strict=True):
        _kcov_report(folder, source="/", files={library: hits})
    target = tmp_path / "joined/cov.xml"
    assert_that(join.merge_reports(folders=folders, target=target)).is_true()
    serial = tmp_path / "serial"
    _kcov_report(serial, source="/", files={library: [0, 1]})
    whole = join.merger.merge_line_hits([target, join.find_cobertura(serial)])
    assert_that(whole).is_equal_to({library: {1: 1, 2: 1}})


def test_a_setup_for_the_whole_suite_keeps_one_process(job: Path) -> None:
    """The process without that file would skip or fail tests that need it."""
    (job / "setup_suite.bash").write_text("setup_suite() { :; }\n", encoding="utf-8")
    status, output = _run(job, 2)

    assert_that(status).described_as(output).is_equal_to(0)
    assert_that(output).contains("because of setup_suite.bash", "files=[2]")


def test_join_taps_ends_a_line_that_was_cut_off(join: ModuleType) -> None:
    """The next result would otherwise become part of the diagnostic."""
    joined = join.join_taps([b"1..1\nnot ok 1 a\n# cut", b"1..1\nok 1 b\n"])
    assert_that(joined).is_equal_to(b"1..2\nnot ok 1 a\n# cut\nok 2 b\n")
