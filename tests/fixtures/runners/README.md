# Real result files of real test tools

Each `<tool>/<state>/` folder holds what a real test tool wrote for one run (#2123):

- the tool's result and coverage files, unchanged;
- `terminal.txt`, the tool's own terminal output;
- `run.json`: versions, command, exit code and the SHA-256 of every file above. A test compares
  them, so a result file that is edited, added or lost is noticed;
- `expected.json`, **the truth, written by hand** from the terminal output, the tool's files and
  the sample source. Never generate it from lgtm-ci's own readers: they are what it checks.

`<tool>/project/` is the tiny sample project the files come from. Its `runner.json` pins the tool
and names the command of every state.

## What a truth says

- **Counts.** A test the caller filtered out is not a skipped test, whatever the tool calls it.
- **Failed and flaky tests** with file and line. The line is where the test begins if any file of
  the case, `terminal.txt` included, gives it; else the line of the failure; else there is no
  `line`. It is never a line that no file gives. An excerpt of the source that a tool prints
  around a failure gives no line. When the files differ, the `note` says where the line is from.
- **Duration:** whether a file of the tool, or its terminal output, gives one for the test run.
  The time of a whole build is not one.
- **Coverage:** covered and total for each metric that any file counts.

## Make the files again

```bash
uv run python scripts/ci/maintenance/regenerate_runner_fixtures.py --check --tool pytest
uv run python scripts/ci/maintenance/regenerate_runner_fixtures.py --work "$HOME"
```

Every tool runs in its own container, one at a time with 2 GB, so Docker must run. `--work` names
the parent of the temporary work folder, for a Docker that sees only some folders of the machine.
`--check` writes nothing. The script compares meaning, not bytes: times, durations and dates are
left out, a file that means the same keeps its bytes, and every other file is named with what
changed. When a count, a name or a percentage changes, read `terminal.txt` and correct
`expected.json` by hand.

A few files were first written by the same tool version outside a container, with the names of
that machine replaced by neutral ones; the containers' files mean the same, so they stayed.
