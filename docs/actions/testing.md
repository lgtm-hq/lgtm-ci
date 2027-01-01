# Testing and quality actions

Test runners, quality checks, and change detection. For reusable
per-language test workflows, see [workflows/testing.md](../workflows/testing.md).

The runner action `run-pytest` sets up Python and uv with the same steps as
its `setup-python` sibling, inlined rather than nested, so it works from a
plain `uses: lgtm-hq/lgtm-ci/.github/actions/<name>@<sha>` with only your own
repository checked out — no lgtm-ci checkout or `tooling-ref` is needed
(#1075) — including on GitHub Enterprise Server and on self-hosted runners
older than 2.336.0 (#1469). See
[the workflow contract](../workflow-contract.md#composite-actions-calling-sibling-lgtm-ci-actions).
The Node runners `run-vitest`, `run-playwright`, and `run-lighthouse` pin
their toolchain actions directly and take a required `package-manager`
(`bun` / `npm` / `pnpm`) that is never inferred from lockfiles — see
[the Node package-manager contract](../workflow-contract.md#node-package-manager-contract-1077).
`install-playwright-browsers` sets up nothing: it installs Playwright's
browsers through the launcher you pass, for example `pipenv run playwright`.
`pytest-results` sets up nothing either: it turns the pytest JSON report your
own job wrote into a test record.

## detect-changes

Maps changed paths to named filters so conditional jobs **always run and
early-exit green** when their paths didn't change — the required-check-safe
replacement for `on.<event>.paths` filters, which deadlock required checks.

Thin SHA-pinned wrapper around
[`dorny/paths-filter`](https://github.com/dorny/paths-filter) (v4.0.2+), which
resolves `pull_request`, `merge_group`, and `push` diffs (including merge-queue
`base`/`ref` defaults). The wrapper keeps the org contract: public outputs stay
`changes` (JSON name→bool) + `any-changed`, and an empty or unresolvable base
**fails open** (all filters true, logged) so required checks run full jobs
instead of silently early-exiting. Checkout with `fetch-depth: 0` so dorny's git
mode has history.

```yaml
jobs:
  changes:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      # dorny/paths-filter reads the PR files API on pull_request events (#669)
      pull-requests: read
    outputs:
      changes: ${{ steps.detect.outputs.changes }}
    steps:
      - uses: actions/checkout@<sha> # vX.Y.Z
        with:
          fetch-depth: 0
      - uses: lgtm-hq/lgtm-ci/.github/actions/detect-changes@<sha> # vX.Y.Z
        id: detect
        with:
          filters: |
            examples:
              - 'examples/**'
              - 'packages/**'
            docs:
              - 'docs/**'
              - '*.md'
```

**Filters:** dorny-native YAML (inline or path to a filters file). Picomatch
globs — use `**` to cross directories. Legacy `name=glob …` line format from the
pre-dorny action is rejected; migrate to the YAML shape above (e.g.
`examples=examples/* packages/*` → `examples:` with `- 'examples/**'` /
`- 'packages/**'`).

**Outputs:** `changes` (JSON object of filter name → boolean), `any-changed`.
Keep the downstream job name static — it is the required check's identity.

## run-quality

Runs **lintro inside the full [`py-lintro`](https://github.com/lgtm-hq/py-lintro)
Docker image** (`docker pull` + `docker run` with the repo mounted at
`/code`), so every bundled CLI matches upstream docs — not `uv run lintro` on
the runner. Callers need `permissions: packages: read`.

```yaml
permissions:
  contents: read
  packages: read

jobs:
  quality:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@…
      - uses: lgtm-hq/lgtm-ci/.github/actions/run-quality@<sha> # vX.Y.Z
        with:
          lintro-image: ghcr.io/lgtm-hq/py-lintro@sha256:...
          tools: "" # optional, comma-separated (empty = all)
          mode: "check" # 'check' or 'format'
          fail-on-error: "true" # optional
```

**Outputs:** `exit-code`, `status` ("passed" or "failed").

## What the test actions share

`run-tests`, `run-pytest`, `run-vitest`, `run-playwright` and `pytest-results` write
[a test record](../contract/results-v2.md) and show its report on the page of the run.

- `flaky-tests`: `pass` (default) or `fail`, for a test that passed only on a retry.
- `job-summary`: `false` leaves the report off the page, for a caller who writes one itself.
  `merge-playwright-reports` and `collect-coverage` have it too.

## run-tests

Generic test runner that auto-detects and delegates to language-specific
runners.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/run-tests@<sha> # vX.Y.Z
  with:
    runner: "auto" # 'pytest', 'vitest', 'playwright', or 'auto'
    package-manager: npm # 'bun', 'npm', 'pnpm'; required when vitest/playwright run
    python-package-manager: uv # optional: 'uv' (default), 'pipenv' or 'poetry' for pytest
    coverage: "true" # optional
    coverage-format: "json" # 'xml', 'json', 'lcov', 'html' (pages, and json for the figures)
```

**Outputs:** `exit-code`, `runner`, `tests-passed`, `tests-failed`,
`tests-skipped`, `tests-total`, `tests-xfailed`, `tests-xpassed`,
`coverage-file`. `tests-xfailed` and `tests-xpassed` (#1702) count expected
failures and unexpected passes, which are not in `tests-passed` or
`tests-skipped`; a runner whose format has none writes `0`. Node callers must set `package-manager`
whenever the vitest or playwright runner is selected (or auto-detected) — the
runner fails with `package-manager is required for execution actions`
otherwise; pytest ignores it. `python-package-manager` picks how pytest runs:
`uv run --frozen` with `uv`, or the Pipenv or Poetry environment `setup-python`
made for the same `working-directory` with `pipenv` or `poetry`. Any other
value fails before the
tests run. This action installs no toolchain or dependencies itself.

## run-pytest

Run Python tests with pytest and optional coverage.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/run-pytest@<sha> # vX.Y.Z
  with:
    python-version: "3.12" # optional
    test-path: "tests" # optional
    coverage: "true" # optional
    coverage-format: "json" # 'xml', 'json', 'lcov', 'html' (pages, and json for the figures)
    markers: "not slow" # optional
    junit-reasons: "true" # optional, default "true"
    package-manager: "uv" # optional, uv (default), pipenv or poetry
    install-extras: "postgres" # optional, extras of the project (uv, poetry)
```

`install-extras` reaches the install as it does in
[`setup-python`](setup.md#poetry): `uv sync --extra` or
`poetry sync --extras`, one per name, each name checked before any download;
with `pipenv` a non-empty value fails (#2004).

With `package-manager: pipenv` or `poetry` the setup steps install the
project as [`setup-python`](setup.md#pipenv) does. pytest, pytest-json-report
and, with coverage, pytest-cov must then be in `Pipfile.lock` or
`poetry.lock` (dev packages or a non-optional group): the action fails naming
a missing one and never installs it, and `coverage` must be `true` or
`false`.

**Outputs:** `exit-code`, `tests-passed`, `tests-failed`, `tests-skipped`,
`tests-total`, `tests-xfailed`, `tests-xpassed`, `coverage-file`,
`coverage-percent`. pytest's `xfailed` and `xpassed` are their own outputs
(#1702), not part of `tests-passed`.

**Expected-failure reasons (`junit-reasons`, #1833).** By default the action
adds `--junitxml=<file under RUNNER_TEMP> -o junit_family=xunit1` so expected
failures show the `reason=` of their marker, and logs one line saying so. It
adds nothing when the pytest arguments, `PYTEST_ADDOPTS`, an argfile or a
pytest configuration file mention JUnit settings; a plain `--junitxml` of your
own is read instead. The one case it cannot see is a plugin of yours that adds
`--junitxml` while pytest starts: set `junit-reasons: "false"` there. Details in
[the workflow contract](../workflow-contract.md#expected-failure-reasons-from-pytest).

## pytest-results

Turn a pytest JSON report that your own job wrote into
[a test record](../contract/results-v2.md), for a project that
cannot use `run-pytest` or `reusable-test-python.yml`, such as one with
services that must start before pytest (#1834). It sets up no Python,
installs nothing and runs no test. The report also goes on the page of the run.

```yaml
- name: Run pytest
  id: pytest
  # pytest-json-report must be among the project's test dependencies.
  run: bash scripts/run-tests.sh # writes reports/pytest.json and exit-code
- id: results
  # After failing tests too, but not when pytest never ran.
  if: ${{ !cancelled() && steps.pytest.outcome != 'skipped' }}
  uses: lgtm-hq/lgtm-ci/.github/actions/pytest-results@<sha> # vX.Y.Z
  with:
    report: reports/pytest.json # required: --json-report-file of the run
    junit: reports/junit.xml # optional: marker reasons of expected failures
    coverage: coverage.json # optional: coverage.py JSON, Cobertura XML or LCOV
    exit-code: ${{ steps.pytest.outputs.exit-code }} # optional
    matrix-key: python-version # optional, with matrix-value
    matrix-value: "3.12"
- if: ${{ !cancelled() && steps.results.outcome == 'success' }}
  uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
  with:
    name: pytest-results # a constant name, whatever the outcome
    path: results/pytest # the folder, see Publishing below
    if-no-files-found: error
```

Leave `continue-on-error` off the pytest step, and have your test script exit
with pytest's own exit code after it writes the `exit-code` output (as
[`scripts/examples/pytest-pipenv.sh`](../../scripts/examples/pytest-pipenv.sh)
does). Failing tests then fail the job, the steps above still write and
upload the record, and the publisher's `job-result` is the real result.

**Outputs:** `results-json` (workspace-relative path of the record,
`results/pytest/<matrix-value or default>/results.v2.json`), `status`,
`tests-passed`, `tests-failed`, `tests-skipped`, `tests-total`,
`tests-xfailed`, `tests-xpassed`, `coverage-percent`.

**Fails closed.** These fail the action with an error that names the file:

- a missing report, or one that is not exactly one pytest-json-report
  document: no `summary` object, no summary `total`, counts that are not
  whole numbers, or a `total` that is not the sum of the outcome counts
  (or of the `tests` listed). A run of no tests (`{"total": 0, ...}`),
  deselected tests and retries of pytest-rerunfailures are fine;
- a `junit` file that is missing or that the JUnit reader cannot read whole,
  checked on every run, not only when expected failures need its reasons;
- a `coverage` file that is missing or cannot be read;
- a `report`, `junit` or `coverage` path with a line break in it;
- an `exit-code` outside 0 to 255 or with leading zeros (`00`), or an unsafe
  `matrix-value`;
- a report `exitcode` that is not a whole number from 0 to 255, or
  `collectors` that is not a list;
- a report that lists a collector whose outcome is `failed` (a collection
  error) but records `exitcode` 0, 5 or none, and no `exit-code` input;
  `exit-code: 0` or `exit-code: 5` with a failed collector or a failing report `exitcode`; and
  exit code 5 from either source with tests in the `total`.

**Exit code and collection errors.** pytest reports a collection error with
exit code 2 (1 with `--continue-on-collection-errors`), a collector whose
outcome is `failed`, and counts that hold no failure: zero tests, or only the
tests that did run. So the status cannot come from the counts alone. `exit-code`
is recorded, or without it the report's own `exitcode`. Exit code 5 (pytest collected
no test) leaves a run of no tests as `no-tests`. A collection error is listed as an
error outside a test, and no count is added for it.

A valid report of a failing run does not fail the action: the record has status `failed` and
the action succeeds, so the job can still publish it; the failed pytest step
fails the job.

**Publishing.** The action uploads nothing. Upload the folder `results/pytest` and call
`reusable-publish-test-summary.yml` from a job that needs the test job, with
`results-artifact-pattern` set to the artifact name and `job-result` set to
the test job's result:

```yaml
test-summary:
  needs: test
  # !cancelled() is required: without a status function GitHub implies
  # success() and skips this job whenever the test job failed.
  if: ${{ !cancelled() && github.event_name == 'pull_request' }}
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-summary.yml@<sha> # vX.Y.Z
  permissions:
    actions: read
    contents: read
    pull-requests: write
  with:
    test-suite-name: Python Tests
    results-artifact-pattern: pytest-results
    job-result: ${{ needs.test.result }}
```

The folder holds the record, its coverage and a digest of the report the action wrote on the page
of the run. With the digest the publisher leaves the very same report out of its own page. Who
uploads `results-json` alone loses nothing, but can see the same report on two pages.

With the conditions above, the comment shows:

| The test job                                 | Artifact | Comment                                 |
| -------------------------------------------- | -------- | --------------------------------------- |
| passed                                       | uploaded | green, with the counts                  |
| failed tests with a valid report             | uploaded | red, with the counts and what failed    |
| failed before pytest ran (install, services) | none     | the job failed, there is no test report |
| wrote no report, or one the action refuses   | none     | the job failed, there is no test report |

A job that succeeded without uploading the record fails the publisher, and so does one whose
`job-result` nobody gave. In a matrix, pass `matrix-key` and `matrix-value`, upload each record as
`pytest-results-<value>` and use `results-artifact-pattern: pytest-results-*`: the comment then has
a row for each job. Only `results-expected-count` can tell that a job left no record at all. Upload
with `overwrite: ${{ github.run_attempt > 1 }}`: a job that runs again then replaces its own record,
and a name that two jobs use fails the second one. A whole job:
[examples/pytest-pipenv.yml](../../examples/pytest-pipenv.yml).

Like `prepare-pypi-upload`, it copies `.github/actions`, `scripts` and
`schemas` of its own repository into `.lgtm-ci-tooling` in the workspace,
replacing a directory already there
([the workflow contract](../workflow-contract.md#composite-actions-calling-sibling-lgtm-ci-actions)).
It reads every file with the runner's `python3` (3.10 or newer).

## run-vitest

Run JavaScript/TypeScript tests with vitest and optional coverage.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/run-vitest@<sha> # vX.Y.Z
  with:
    package-manager: npm # required: 'bun', 'npm', 'pnpm'
    node-version: "22" # optional
    coverage: "true" # optional
    coverage-format: "json" # 'json', 'lcov', 'html'
```

**Outputs:** `exit-code`, `tests-passed`, `tests-failed`, `tests-skipped`,
`tests-total`, `tests-xfailed`, `tests-xpassed` (always `0`: vitest's JSON
report has no expected-failure count), `coverage-file`, `coverage-percent`.
Runs a frozen-lockfile
install with the selected manager (`install-dependencies: "false"` to skip)
and executes `vitest` through it; `vitest` and, with coverage,
`@vitest/coverage-v8` (or `-istanbul`) must already be devDependencies —
nothing is installed into the project (#1077). `bun-version` is an exact,
Renovate-managed pin used only when `package-manager: bun`.

## run-playwright

Run E2E tests using Playwright with browser automation.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/run-playwright@<sha> # vX.Y.Z
  with:
    package-manager: pnpm # required: 'bun', 'npm', 'pnpm'
    node-version: "22" # optional
    browser: "chromium" # 'chromium', 'firefox', 'webkit', 'all'
    reporter: "html" # 'json', 'html', 'junit'
    shard: "1/3" # optional, for parallel execution
    upload-report: "true" # optional: 'false' when the caller uploads the HTML report
    cache-browsers: "true" # optional, exact-key browser cache (#1433)
    system-deps: "always" # optional: 'always', 'if-missing'
    browser-install-mode: "full" # optional: 'full', 'headless-shell'
```

**Outputs:** `exit-code`, `tests-passed`, `tests-failed`, `tests-skipped`,
`tests-total`, `tests-xfailed`, `tests-xpassed`, `report-path`. A `test.fail()`
test that failed as declared is counted in `tests-xfailed`, not
`tests-passed` (#1702); `tests-xpassed` is always `0`. `@playwright/test` must
be a devDependency;
browsers are installed through the selected manager, the package never is
(#1077). On Linux the system packages that `playwright install-deps --dry-run`
reports are installed through the shared apt helper
(`scripts/ci/lib/apt_helper.py`, #1432; each `apt-get` attempt is stopped after
`LGTM_CI_APT_CALL_TIMEOUT_SECONDS`, default 100, and retried, and each helper
run ends within `LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS`, default 300, #1571), then
`playwright install` runs without
`--with-deps`; an unrecognised dry run falls back to `install --with-deps` with
a warning. macOS and Windows keep `playwright install --with-deps`.

**Linux apt mirrors.** If your job intentionally runs without harden-runner,
the helper keeps the runner's default apt mirrors and prints a short note
on each invocation. To silence it, set `LGTM_CI_APT_KEEP_MIRRORS=true` in
the job or step environment for `run-playwright` or `install-playwright-browsers`.
This skips the mirror check and disables mirror rewrites even in block mode.

Browser cache and install (#1433): with `cache-browsers: "true"` (default) the
action caches the browser directory under one exact key (OS and its release,
architecture, the installed Playwright version, `browser-install-mode`,
browsers; no `restore-keys`). The directory is the one Playwright uses: a
relative `PLAYWRIGHT_BROWSERS_PATH` resolves against `INIT_CWD`, else the
`working-directory`. The key and path come from Python (`python3`, else
`python`, 3.10+); without one, or when it fails, the cache is skipped and the
install runs as before.

Cache writes (#1659): every event restores the cache
(`actions/cache/restore`); these steps save only on a push to the default
branch (`actions/cache/save`, right after the install, when the restore ran
cleanly and missed and the installed browsers pass the completeness check
below). The push check is case-sensitive (`scripts/ci/actions/default-branch-push.sh`).
That stops pull requests and other events in workflows that use this action
from writing the key through it. It does not stop other code that runs in a
default-branch job holding the Actions runtime token, such as a compromised
dependency, from writing a cache entry; that threat is residual and
unresolved. The completeness check catches staleness and breakage, not
tampering. On a miss the save also needs the browser directory to have been
absent or empty immediately before the install; files a failed or partial
restore left, or any directory already there, keep the save off, and nothing
is ever removed. Known limit: Playwright skips a browser whose
`INSTALLATION_COMPLETE` marker exists, so a partial restore that got the
marker can still make that one run fail, but such a run never saves. Pull
request runs restore the default branch's cache, so a pull request before
any default-branch push with the same key runs cold. A composite step cannot
carry `timeout-minutes`; set it on your step that `uses:` this action, which
is the only bound on a hung restore or save inside it.

On an exact hit the download is skipped only when every artifact
`playwright install --dry-run` lists for the same arguments is installed
completely: the browser, chromium's headless shell, FFmpeg, each at the
revision this Playwright version expects. Anything less installs. The dry run
is read all or nothing, in both formats Playwright has released (up to 1.57,
and from 1.58); any line it does not recognise means "not complete". On a hit,
Linux still installs the system packages as `system-deps` says; Windows still
runs Playwright's own dependency step, `playwright install-deps <browser>`;
macOS has none, so a hit there runs only the dry run.

With `system-deps: if-missing` the browsers are downloaded first when needed,
then `ldd` checks every listed artifact; apt runs only when a library is
missing or the check cannot decide. WebKit always installs the packages: it
loads system libraries with `dlopen`, which `ldd` cannot see. Chromium and
Firefox are checked with `ldd` alone, as Playwright's own host check does.
`ldd` does not see fonts or `xvfb` either: keep `system-deps: always`
(default) for suites that need Playwright's font packages (for example
screenshots of non-Latin text). With the browsers already on disk, an
unrecognised dependency dry run falls back to one bounded
`playwright install-deps`, never to a second download.

`browser-install-mode: headless-shell` installs chromium's headless shell only
(`--only-shell`). The whole install shares one budget (1380s by default,
`PLAYWRIGHT_INSTALL_BUDGET_SECONDS`): each download, apt run, dry run and the
probe is cut to what is left. The log line `Playwright install: browsers ...;
system packages ... (Ns)` records what ran and how long it took.

## install-playwright-browsers

Install Playwright browsers and their Linux system packages through any
launcher (#1800), for a project that runs Playwright from Python (the
`playwright` PyPI package) or that sets up its own toolchain. It installs
browsers and system packages only: no toolchain setup, no project dependency
install and no test run. Install Playwright first, then run your own tests.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/install-playwright-browsers@<sha> # vX.Y.Z
  timeout-minutes: 10 # bounds the cache steps too
  with:
    launcher: pipenv run playwright # required: the command that runs the Playwright CLI
    install-budget-seconds: "540" # leave a minute for the other steps
    apt-call-timeout-seconds: "60"
    apt-total-timeout-seconds: "180"
    browsers: "chromium" # optional: names separated by spaces or newlines, or 'all'
    install-mode: "full" # optional: 'full', 'headless-shell'
    system-deps: "always" # optional: 'always', 'if-missing'
    cache-browsers: "true" # optional, exact-key browser cache
    working-directory: "." # optional: where the launcher runs
```

Set `install-budget-seconds` slightly below the calling step's
`timeout-minutes` converted to seconds. For example, 540 seconds in a
10-minute step leaves a minute for version checks, cache operations and
diagnostics before the runner sends `SIGTERM`. Allow more time for a large
cache. The browser install and system dependency phases log the remaining
shared budget as they start. Downloads, retries, probes and apt runs all
spend that budget. A stage fails early if it cannot fit its minimum time.

Each optional input overrides the corresponding environment variable.
Omitting it or passing an empty string uses the environment, then the
default. Use decimal integers without spaces, signs or leading zeros.

| Input                       | Environment variable                | Range (seconds) | Default |
| --------------------------- | ----------------------------------- | --------------- | ------- |
| `install-budget-seconds`    | `PLAYWRIGHT_INSTALL_BUDGET_SECONDS` | 1–21600         | 1380    |
| `apt-call-timeout-seconds`  | `LGTM_CI_APT_CALL_TIMEOUT_SECONDS`  | 1–3600          | 100     |
| `apt-total-timeout-seconds` | `LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS` | 30–3600         | 300     |

The per-attempt apt timeout must fit within the total after applying
overrides and defaults. Each Linux apt helper run (update or install)
gets its own total including retries, capped by the remaining install
budget. If Playwright installs packages itself after an unrecognised dry
run, only the Playwright limits apply.

**Launcher:** `pipenv run playwright`, `uv run playwright`,
`python -m playwright`, `.venv/bin/playwright` or `npx playwright`. It is split
on spaces into a command and its arguments with no shell: no quoting,
variables, globs or command substitution. Any character outside letters,
digits, spaces and `_ . / : = @ + , % -` (so every shell metacharacter, quote,
glob, tab and newline) fails the action before anything runs.
The action also fails before the launcher runs when `PLAYWRIGHT_BROWSERS_PATH`
holds a control character; any other environment the launcher reads (such as
`HOME` or `XDG_CACHE_HOME`) is the caller's responsibility.

**Outputs:** `cache-hit`; `deps-fell-back`: `0` when the Linux system packages
went through the shared apt helper, `1` (`playwright install --with-deps`) or
`2` (`playwright install-deps`) after an unrecognised dry run, empty when no
system package step ran (off Linux, or `if-missing` found every library).

The install is the one [`run-playwright`](#run-playwright) uses, in the same
script functions (`scripts/ci/lib/testing/playwright_install_step.sh`): the
version comes from the `Version X.Y.Z` line of `<launcher> --version` (the
PyPI package prints it as the npm package does; a launcher whose `--version`
exits non-zero fails the install) and feeds the browser cache key and the
Ubuntu 26.04 minimum (1.61) check; on Linux the packages
`playwright install-deps --dry-run` reports install through
`scripts/ci/lib/apt_helper.py`; the install budget
(`PLAYWRIGHT_INSTALL_BUDGET_SECONDS`, 1380s by default) and the browser cache
rules (restore on every event, save only from a default-branch push, #1659)
are the same as described there. `install-mode` and `system-deps` match
`run-playwright`'s `browser-install-mode` and `system-deps`. The cache and
system package checks need Python 3.10 or newer on `PATH`. The action carries
no harden-runner step; set egress in the calling job (the `playwright` preset's
hosts plus your package index).
If your job runs without harden-runner, see the
[apt mirror opt-out](#run-playwright) to silence the helper's notice.

Proven on hosted `ubuntu-24.04` and `ubuntu-26.04` runners by
`.github/workflows/playwright-python-self-test.yml` (pip-installed `playwright`
launched as `python -m playwright`). A pipenv job:
[examples/playwright-pipenv.yml](../../examples/playwright-pipenv.yml).

## merge-playwright-reports

Merge multiple Playwright reports from sharded or matrix test runs.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/merge-playwright-reports@<sha> # vX.Y.Z
  with:
    input-dir: "playwright-reports" # default
    output-dir: "merged-report" # default
    report-format: "html" # 'json' or 'html', default 'html'
    expected-matrix: "" # matrix JSON {suite, browser, shard}; default '' (unchecked)
    artifact-prefix: "playwright" # default
    test-result: ${{ needs.test.result }} # default 'success'
```

Download the shard artifacts with `merge-multiple: false`, so each lands in its
own subdirectory of `input-dir`: every shard writes the same
`playwright-results.json`, and a flattened download keeps only the last one.

With `expected-matrix`, the merge fails with an `::error::` unless every
`<artifact-prefix>-<suite>-<browser>-<shard>` directory holds exactly one
results file, that file is a Playwright JSON report, and no results file sits
elsewhere (`playwright-report/` directories and a previous
`merged-results.json` are ignored). The check runs before the
merge path is chosen, and the merge is then the JSON merge of exactly those
reports: blob zips are ignored with a `::warning::`. Without `expected-matrix`
the check is skipped with a `::warning::`. Either way a report that is truncated or contradicts its
own statistics fails the action, and the page of the run names it.

Pass the shard job's result as `test-result` when the merge runs under
`if: always()`. When it is not `success`, a leg that died before Playwright
wrote results already explains its missing report: a shard with no results
file is a `::warning::`, and the merge still fails, printing that it is
incomplete because the test job ended `<result>`, but adds no `::error::` of
its own for it. A malformed, inconsistent, duplicate or surplus report, an
invalid `expected-matrix` and a totals mismatch stay `::error::` either way.

**Outputs:** `merged-path`, `report-count`, `total-passed`, `total-failed`,
`total-skipped`, `total-xfailed`, `shard-counts` (JSON array of per-report
`passed`, `failed`, `skipped` and `xfailed`; empty after a blob merge). A
`test.fail()` test that failed as declared is counted in `total-xfailed`, not
`total-passed` (#1702). A test that passed on a retry is counted in `total-passed`.

## upload-test-record

Upload the record that `results_report.py write` left in `lgtm-ci-record` in the runner's temporary
folder. The test workflows of this repository use it; its name is the identity of the result.

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/upload-test-record@<sha> # vX.Y.Z
  with:
    name: python-results-3.13 # the name of the call, then its job
```

A job that runs again replaces its own result of an earlier attempt. A result of the same attempt with
this name is another call's: both stay, and the job that collects them is red
([which results count](../contract/results-v2-accepted.md)).
