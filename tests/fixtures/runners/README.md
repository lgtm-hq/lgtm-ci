# Real result files of real test tools

Each `<tool>/<state>/` folder holds what a real test tool wrote for one run (#2123):

- the tool's result and coverage files, unchanged except that the work folder, the home folder,
  the user and the host name are replaced by neutral ones;
- `terminal.txt`, the tool's own terminal output, and `run.json` (versions, command, exit code);
- `expected.json`, **the truth, written by hand** from the terminal output: counts, the failed and
  flaky tests with file and line, whether a duration was reported, covered and total per coverage
  metric. Never generate it from lgtm-ci's own readers: they are what it checks.

`<tool>/project/` is the tiny sample project the files come from. Its `runner.json` pins the tool
and names the command of every state.

## Make the files again

```bash
uv run python scripts/ci/maintenance/regenerate_runner_fixtures.py --tool pytest
uv run python scripts/ci/maintenance/regenerate_runner_fixtures.py --container --work "$HOME"
```

A tool runs locally when its commands are installed and in its container otherwise (`--container`
forces the container; one at a time, 2 GB). Nothing is installed outside the temporary work
folder. The script compares meaning, not bytes: times, durations, dates and line order are left
out, a file that means the same keeps its bytes, and every other file is named with the lines
that changed. When a count, a name or a percentage changes, read `terminal.txt` and correct
`expected.json` by hand.

The checked-in files were made in the containers.
