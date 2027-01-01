# CI source standard

## Which language new logic belongs in

New logic is Python. Logic is anything that parses, calls an API or decides: 3.11 or newer,
standard library only at run time, started from a thin shell entry point. The scripts that run on
the runner's own older Python are the exception:
[Python version and `python3 -I`](#python-version-and-python3--i).

Bash is for glue: set up the environment, run a command, pass its result on. Existing Bash that
holds logic stays until it is ported.

New tests are pytest and run in parallel: temporary directories only, no fixed ports, no shared
files, no dependence on order. BATS stays for the Bash that stays.

**Every Bash file under `scripts/ci`, libraries in `scripts/ci/lib` included, is tested or listed
with a reason.** It counts as tested when one of these holds:

- it is named `.sh` and a `.bats` file names it, with as many folders as it takes to tell it from
  every other file, as in `cargo/version.sh`;
- a pytest module declares the script it runs, with exactly this line:
  `BASH_UNDER_TEST = "scripts/ci/actions/example.sh"`. `tests/helpers/bash_script.py` runs it.

The list is the register, `scripts/ci/quality/script-test-coverage-allowlist.txt`. Each line is a
path relative to `scripts/ci`, then `#`, then a one-line reason:

```text
actions/example.sh # runs one command and decides nothing
```

Only glue belongs there. A listed file fails the check when it has a test, is gone, is over 50
lines, or mentions `jq`, awk or Python. All lines count toward the 50, comments and blank lines
too. Only the search for `jq`, awk and Python skips comment lines, unless they hold a `$(`, which
runs inside a heredoc. Three plain forms are allowed: `python3 file.py` (also with `-I`),
`awk -f file.awk` and `command -v tool >/dev/null`.
Test the script and remove the entry, or move the logic to Python.

The Python test jobs run the check. Run it alone with:

```bash
uv run python scripts/ci/quality/validate_bash_register.py
```

What happens to each `.sh` file (port, merge, keep or glue) is in the
[Bash audit](internal/bash-audit.md). A new script needs a row with a decision there.

### The amount of Bash does not grow

The `📉 Bash Growth` job (`.github/workflows/bash-growth.yml`) fails a pull request that adds net
Bash code under `scripts/`. It compares the pull request with the commit it is built on, so there
is no number to update and a smaller total is the next baseline by itself.

- **What counts:** lines of code in files that end in `.sh`, `.bash`, `.zsh` or `.ksh`, also before
  `.in`. Any other file counts when its first line is a shell's `#!` line, whatever its ending is. A
  file without a known ending also counts when the comments at its start hold a `# shellcheck shell=`
  line. Comments and blank lines do not count, so write as many as the reader needs. A moved file is
  no growth.
- **Generated Bash counts twice:** a template and the script generated from it both count, because
  nothing proves that two files belong together.
- **Outside the check:** Bash outside `scripts/`, and Bash inside files of another language.
- **Lines, not logic:** a wrapped line, a here-document or a revert can need the label too.
- **The way out is Python:** move the logic, or remove as much Bash elsewhere.
- **The exception is the label `bash-growth-approved`.** Whether growth is acceptable is a decision
  of the owner or a maintainer. An agent never sets the label for its own pull request; it asks.
  GitHub lets everyone with triage access set a label, so this is a rule, not a lock. After setting
  it, re-run the failed job: the job reads the labels as they are then. A new run would not clear
  the failed one in the all-checks gate. Removing the label takes effect with the next run.
- **Permission:** the job has `pull-requests: read`, because in a private repository GitHub refuses
  to show the labels of a pull request to a job that has only `contents: read`.
- **Not judged:** a push to `main` and a merge group, because the pull request already was. The job
  summary on `main` shows the total and the change.
- **It fails with a reason** when the base commit is not in the checkout or the labels of a pull
  request with growth cannot be read.
- **Known gap:** two open pull requests that remove the same Bash lines and each add as many new
  ones both pass, and Git merges the second without a conflict, so the total grows. The next pull
  request is compared with that larger total. The summary on `main` shows the change.

A private copy of this repository gets the job with its files, under any repository name. Create
the label there. A pull request that brings in an upstream version usually adds Bash: give it the
label. In a ruleset, do not make this job a required check by itself: after an edited title it
shows as skipped, which counts as passed. Require the all-checks gate instead.

To do without the check, switch the workflow off; that changes no file, so later updates merge
cleanly:

```bash
gh workflow disable "Bash Growth"
```

Compare your own commits with the base before pushing:

```bash
uv run python scripts/ci/quality/validate_bash_growth.py --base-ref origin/main
```

## Shell logging and workflow commands

In CI shell scripts and sources of generated inline blocks, the source standard rejects
`echo -e` (including paths such as `/bin/echo` and combined flags such as `-ne`),
`shopt -s xpg_echo` and `printf '%b'` applied to a variable. It skips quoted examples,
comments and heredoc bodies and cannot see through `eval` or an option held in a variable.

Use `log_info "$message"` or the appropriate level. Each call prints one line, showing carriage
returns and line feeds as `\r` and `\n`. Backslashes stay literal. For a multi-line message,
make one call per line.

Use a fixed format such as `printf '%s\n' "$value"` for literal file output. Even plain
`echo` can interpret backslashes when Bash enables `xpg_echo`. Use `set_github_output` for a
single line, `set_github_output_multiline` for multiple lines and `set_github_env` for either.
Single-line outputs strip trailing CR from Windows command output and reject interior CR or any LF.

Use `github_annotation "::warning::$message"` from `scripts/ci/lib/annotation.sh` for workflow
commands. It escapes percent signs before CR and LF so the runner decodes the data only once.
Keep the command name fixed. For a variable title, use
`github_annotation --title "$title" warning "$message"` so the property encoder also escapes
colons and commas without changing them in the message.

Replay a tool's captured output, when it can quote caller or repository text, with
`github_replay_untrusted <label> <"$log"` from the same file. It prints the text to stderr
between `::stop-commands::` and a random resume token, on a line of its own.

## Messages have one structure

What people read comes from `scripts/ci/lib/report` (#2209):

- **Facts.** A small dataclass for the topic, such as `Facts` in `pr_title.py`.
- **Message.** The topic decides and fills a `Message` (`message.py`): the result, one sentence,
  facts, steps to take, and more rows. It holds plain values; `Value` says whether one is code, a
  change or a link. No part of it is Markdown.
- **Places.** `place.send` writes the page of the run, the file for the comment, the log and the
  error line. Page and comment are the same bytes, but for the last line break, which the poster
  drops. `put` in `safe.py` escapes each text for where it stands: at the start of a line, inside
  one, in a cell or in a fold.
- **Last look.** A finished body is read once more. It never has more bytes than GitHub takes, and
  when something in it would still act, its words are shown as one block of code.

## Variables of the caller's job

GitHub gives every step of a composite action the variables of the caller's job. A job with
`WORKING_DIRECTORY` or `DRY_RUN` for its own use would change what our scripts do. So:

**A step of an action sets every name that its script reads.** For a name that the action has no
input for, the script reads our own one first and the plain one behind it, and the step sets ours to
the default of the script:

```bash
: "${LGTM_CI_MARKERS=${MARKERS:-}}"
```

```yaml
LGTM_CI_MARKERS: ""
```

So a `MARKERS` of the caller's job does not reach the script. It stays as it is for the caller's own
tests, builds and hooks, because the step adds no plain name and takes none away. Workflows and
people who call a script directly go on with the plain name. A script never writes to a plain name
that it reads in this way, because its children would see the change. A library under
`scripts/ci/lib/` writes `-` instead of the first `=`, so that it reads the name again at every
call.

Free are the names of the runner, the shell and the system, and those that start with `LGTM_CI_`,
which nobody else uses.

`tests/python/test_action_inputs.py` checks every step. It reads the script, what the script
sources, calls and starts, and says which name is missing. It reads text, so it is a help and no
proof: look yourself when a script puts the name of a variable together, or is started in an unusual
way, and when Python reads from a copy of `os.environ`. It compares the value in the step with the
default only where that stands in the script itself in the form above. A default that depends on
the folder a script runs in, such as `$(pwd)`, stays in the script, and the step sets `""`.

The report command `results_report.py` keeps its plain names. Each step that starts it names its
inputs with `--inputs`. Beside them it reads only what the runner and the system say, such as
`GITHUB_OUTPUT` and `HOME` ([the commands](contract/results-v2-commands.md#name-the-inputs-of-a-step)).
`tests/python/test_report_inputs.py` checks that list.

A caller can set these for a whole job on purpose:

- **Ours:** `COSIGN_SIGN_MAX_ATTEMPTS`, `COSIGN_SIGN_MAX_DELAY`,
  `PLAYWRIGHT_INSTALL_BUDGET_SECONDS`, `PLAYWRIGHT_INSTALL_KILL_GRACE_SECONDS`,
  `PLAYWRIGHT_INSTALL_TIMEOUT_SECONDS`, `PYTHON`, and `VERBOSE` for more lines in the log.
- **How often and how long a notification is tried**
  ([details](actions/notifications.md#retry-and-delivery-behavior)): `NOTIFY_MAX_ATTEMPTS`,
  `NOTIFY_RETRY_BACKOFF`, `NOTIFY_RETRY_MAX_DELAY`, `NOTIFY_CONNECT_TIMEOUT`, `NOTIFY_MAX_TIME`.
- **Which file of a pinned tool is fetched:** `CARGO_BINSTALL_VERSION`,
  `SYFT_DOWNLOAD_ATTEMPTS`, `SYFT_DOWNLOAD_BASE_URL`, `SYFT_VERSION`. What is checked then is in
  [supplier pins](contract/supplier-pins.md).
- **Of the tools we start:** `CARGO_HOME`, `GH_TOKEN`, `GH_ENTERPRISE_TOKEN`,
  `PLAYWRIGHT_BROWSERS_PATH`, `PYTEST_ADDOPTS`, `SEMGREP_ENABLE_VERSION_CHECK`, `UV_LINK_MODE`.

## Enforced: the `🐍 Source Standard` job

`scripts/ci/quality/validate_source_standard.py` reads every `*.py` file under `scripts/ci` and
fails on:

- **A missing docstring.** Every module, class and function needs a Google-style docstring:
  private and nested functions and dunder methods included. One line is enough when it says what
  the function does. `__init__` is the exception: its class docstring documents it, and pydoclint
  (`DOC301`, run by lintro) rejects a docstring on it. There is no baseline: the tree has none
  left.
- **A script that starts `gh` by itself.** It would ask github.com with the token of another
  server. Every script goes through `lib/github/run-gh`, and a fixed `https://api.github.com` is
  refused; `api_url()` of `lib/github_host.py` has the right one. So is `git` with a login or a
  repository of the run on a fixed github.com. The rule is `github-host`. It
  finds what is written without thinking of another server, not what is hidden
  ([why](guides/other-github-servers.md)).
- **A module over 400 lines** that `scripts/ci/quality/module-length-exceptions.txt` does not
  list. Each entry there is `path reason`. The list only shrinks:
  - an entry whose module is now within 400 lines, or gone, fails until it is deleted;
  - on a pull request or merge group the check compares the list with the copy in `HEAD^1`, the
    base the merge commit was built on, and fails on a new entry. Split a new long module instead
    of listing it. A push skips this comparison. The CI job passes `fetch-depth: 2` to
    `reusable-validate.yml` so that commit is in the checkout; renaming a listed module counts as
    a new entry and needs a maintainer override.

- **A new file that writes a message by itself** (#2209): to the page of the run, a comment, an
  error line, an issue or a chat. `scripts/ci/quality/message-writers.txt` lists the files that
  do so today, and only shrinks in the same way.

Run it locally:

```bash
uv run python scripts/ci/quality/validate_source_standard.py --summary
uv run python scripts/ci/quality/validate_source_standard.py --base-ref origin/main
```

ruff's `D1` rules were not used for the docstring rule: they skip private and nested functions,
which the standard covers, and the repository's single ruff configuration would apply them to
`tests/` as well. Module length has no ruff rule.

## Python version and `python3 -I`

Some scripts run as `python3 -I` from the tooling checkout. Isolated mode leaves the script's
directory off `sys.path`, but it does not bind a script to one file: a split module loads through a
`sys.path` fallback. `scripts/ci/lib/apt_helper.py` puts its own directory on `sys.path` when it is
missing, then imports `apt_failover.py`, `apt_lag.py`, `apt_mirrors.py`, `apt_record.py`,
`apt_sources.py` and `apt_stream.py` from there (the imports carry `noqa: E402` and pylint's
`wrong-import-position` disable). It also loads `workflow_command.py` through `importlib`.
`apt_lag.py` loads `apt_mirrors.py` and `apt_stream.py`,
`apt_mirrors.py` loads `apt_failover.py` and `apt_sources.py`, `apt_record.py` loads
`apt_failover.py`, and `apt_failover.py` loads `apt_sources.py`, through a
`try`/`except ImportError` fallback that inserts the same directory. No module under
`scripts/ci` is bound to a single file today.

`apt_helper.py` and the modules it loads (`apt_stream.py`, `apt_sources.py`, `apt_mirrors.py`,
`apt_failover.py`, `apt_record.py`, `apt_lag.py`, `workflow_command.py`) run on the runner's
`python3`, which is 3.10 on `ubuntu-22.04`. They stay standard-library only and 3.10-compatible.
The two enumerations (`_Mode`, `_End`) use `Enum` with `auto()` because `StrEnum` needs Python 3.11.
Only identity comparisons use these members. Their values are never read.

## Keyword arguments

The standard asks for explicit keyword arguments when a call passes more than one argument.

No ruff rule available through lintro enforces that. The nearest rules are partial:

- `FBT001`, `FBT002` and `FBT003` cover boolean positional parameters and boolean positional values
  only (31 findings under `scripts/ci` on 2026-11-18);
- `PLR0917` limits positional parameters in a definition (more than five), not positional arguments
  at a call.

Decision (#1626): no linter rule is enabled for this. Calls to this repository's own functions that
pass two or more positional arguments are changed to keyword arguments in a later slice of #1626,
module by module, and new code writes them with keywords. Calls into the standard library and
third-party packages are left alone: many of their parameters are positional-only.
