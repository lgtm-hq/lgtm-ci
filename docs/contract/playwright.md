# Playwright E2E (`reusable-test-e2e-playwright`)

<!-- Begin guidance -->

`reusable-test-e2e-playwright.yml` is the consumer-facing Playwright E2E reusable
for smoke / a11y / full suites as thin callers with distinct `job-name` values
(turbo-themes 🎭/🔥/♿, holy-grail 🎭 E2E). Prefer this over hand-rolled
Playwright jobs; do not migrate consumers until org rulesets are updated in
lockstep (#514).

Single always-run job uses `name: ${{ inputs.job-name }}`. Browser binaries are
cached in Playwright's browser directory under one exact key (#1433):
`playwright-browsers-<os>-<arch>-<version>-<mode>-<browsers>`, where `<os>`
carries the Linux distribution release (Playwright ships a build per release),
`<version>` is the installed `@playwright/test` version (a `package.json` range
keys nothing) and `<mode>` is `browser-install-mode`. There is no
`restore-keys` prefix, so a cache never restores another version's browsers;
when any part is unknown the cache is skipped.

Browser cache writes (#1659). The cache is split into `actions/cache/restore`
and `actions/cache/save` (same pinned SHA). Every event restores; these steps
save only on a push to the default branch. That stops pull requests and
other events (`pull_request_target`, `merge_group`, schedules, dispatches) in
workflows that use these steps from writing the key through them. It does
not stop other code that runs in a default-branch job holding the Actions
runtime token, such as a compromised dependency, from writing a cache entry
under the same key: the runtime token carries the cache-write right whether
or not these steps run. That threat is residual and unresolved here. The
completeness check below (`INSTALLATION_COMPLETE` markers, the dry-run
artifact list) catches staleness and breakage, not tampering.

"Save Playwright browsers" runs only when all of these hold:

- "Check for a default-branch push" (`scripts/ci/actions/default-branch-push.sh`)
  output `default-branch-push=true`: `GITHUB_EVENT_NAME` is exactly `push`
  and `GITHUB_REF` is exactly `refs/heads/<default branch>`, compared
  case-sensitively in the script, because expression `==` ignores case and
  would let a push to a branch `Main` pass for a default branch `main`. The
  default branch comes from `github.event.repository.default_branch` through
  `env:`, never interpolated into `run:`; an empty value, a control
  character or any other doubt gives `false`.
- The key is non-empty, the restore step's `outcome` is `success` and it
  missed (`cache-hit` is not `true`).
- The install step output `browsers-ready=true`: immediately before the
  install, in the same step, the browser directory was absent or empty, and
  after the install the same completeness check a hit relies on passed,
  inside the install budget.

A failed or timed-out restore does not fail the job: the restore has
`continue-on-error: true`, and the save never runs after it. Nothing in this
path removes a browser or cache directory. The clean-state check reads the
absolute path `playwright_browsers.py cache-path` resolves in the install
step's own working directory (the path the install uses; a relative
`INIT_CWD` resolves against that directory too), requires it to equal the
key step's `cache-path`, and is taken in the same step just before the
install. Files a failed or partial restore left, a directory filled earlier
(by the runner image, a cache step of the caller or a background process), a
symlink, a relative or different path, or no Python all give
`browsers-ready=false`: the install proceeds as before, and nothing is saved.

Known limit: Playwright's own installer, like the completeness check, takes
an artifact directory that holds its `INSTALLATION_COMPLETE` marker as
installed. A partial restore that extracted the marker but not every file
is therefore neither repaired nor detected, and can make that one run fail;
such a run never saves, so it cannot spread through the cache. Anything a
process of the caller writes into the directory while the install runs is
not detected either; that is code the caller's own job runs.

The save comes right after the install, before the tests, so a failing test
still saves good browsers. It is a main step rather than a `post:` hook, so
it runs inside the harden-runner window, and it has `continue-on-error:
true` because a lost race with another job saving the same key must not fail
the run. The reusable gives the restore and save `timeout-minutes: 5`. The
`run-playwright` action follows the same rules, but a composite step cannot
carry `timeout-minutes`; the caller's step that `uses:` the action can, and
that (or the job's timeout) is the only bound on a hung restore or save
inside it. For adopters: pull request runs restore what the default branch
saved, and GitHub scopes caches per branch, so a pull request opened before
any default-branch push with the same key runs cold and leaves nothing
behind.

`scripts/ci/lib/playwright_browsers.py` composes the key and the path for this
workflow and the `run-playwright` action alike; the path is resolved in the
install's working directory, as Playwright resolves a relative
`PLAYWRIGHT_BROWSERS_PATH` (against `INIT_CWD`, else the current directory).
A missing or failing Python skips the cache; the step still succeeds. On an
exact hit the download is skipped only when every artifact that
`playwright install --dry-run <same arguments>` lists (the browser, chromium's
headless shell, FFmpeg, at the revisions this Playwright expects for the
host) holds Playwright's `INSTALLATION_COMPLETE` marker and sits directly in
that browser directory. `scripts/ci/lib/playwright_dry_run.py` reads the dry
run's stdout in both released formats (`browser: <name> ...` up to Playwright
1.57, `<Title> ... (playwright <name> v<revision>)` from 1.58) and all or
nothing: one line it does not recognise, a record without a location, an
orphan location or a directory that does not belong to its artifact makes the
whole list unknown, which counts as not present and, for the probe, as
"cannot decide". With
`system-deps: if-missing` the browsers are downloaded first when needed and
`ldd` checks every ELF file of every listed artifact
(`scripts/ci/lib/playwright_ldd.py`); the system packages below install only
when a library is missing or the check cannot decide (WebKit, which loads
system libraries with `dlopen`; no `ldd`; an artifact missing; an `ldd` error
or timeout; no time left). Chromium and Firefox are checked with `ldd`
alone, as Playwright's own host check does. `ldd` does not see fonts or
`xvfb`; `system-deps: always` (default) installs the packages on every run.
When the browsers are already on disk, an unrecognised dependency dry run
falls back to one bounded `playwright install-deps`, never a second download.
`browser-install-mode: headless-shell` adds `--only-shell`. On Linux, when
the system packages install, the packages that
`npx playwright install-deps --dry-run <browsers>` reports are installed
through the shared apt helper (`scripts/ci/lib/apt_helper.py`: apt timeouts,
retries, third-party sources left out, #1432; Ubuntu archive sources pointed
at archive hosts egress allows instead of the image's mirror list, #1661), then
`npx playwright install <browsers>` runs without `--with-deps`. An
unrecognised dry run falls back to `install --with-deps` with a warning.
Each browser download attempt is bounded: TERM after 300s by default
(`PLAYWRIGHT_INSTALL_TIMEOUT_SECONDS`), then KILL 10s later
(`PLAYWRIGHT_INSTALL_KILL_GRACE_SECONDS`). Where a coreutils `timeout` is on
`PATH` (the Ubuntu images) it enforces the deadline; elsewhere (the hosted
macOS images ship no coreutils `timeout`) a watchdog in bash does, running
the attempt in its own process group (perl `setpgrp`, or bash job control
without perl) and signalling the whole group. A failed or timed-out attempt
is retried once; when both fail the step ends with one `::error::`:
`Playwright browser install timed out twice (<N>s per attempt)` only when
both attempts really ran into the deadline (an attempt that exits 124 by
itself, or is killed early, counts as an error), otherwise `Playwright
browser install failed twice (timeout or error)`. Two attempts take at most
about 620s, so a hung download no longer uses up the job budget (#1563). In
the `install --with-deps` fallback (dry run not recognised) apt runs inside
the same per-attempt deadline; a TERM in the middle of dpkg makes
the second attempt fail with the generic message, which is not retried.

Every `apt-get` call the helper makes (`update` and `install`, on this path
and for every other caller) also has a wall-clock deadline, and every helper
run a wall-clock budget (#1571). apt's connection timeouts
(`LGTM_CI_APT_TIMEOUT_SECONDS`) never fire when a mirror stalls
mid-transfer: in fixture run 43581374963 `apt-get update` printed nothing
for 24 minutes until the job was cancelled. Each attempt is stopped after
`LGTM_CI_APT_CALL_TIMEOUT_SECONDS` (default 100, 1 to 3600): its process
group gets SIGTERM, then SIGKILL 10s later, so stopping takes up to 20s, and
the echoed output gets 1s more to drain (21s in all). The expiry counts as a
failed attempt and is retried like a DNS or network failure
(`LGTM_CI_APT_ATTEMPTS`, default 3, with backoff
`LGTM_CI_APT_BACKOFF_SECONDS`), but only within the run's budget
`LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS` (default 300, 30 to 3600): an attempt's
deadline is cut to the budget left after reserving those 21s, and no attempt
starts with less than 5s. Real apt calls take at most about 45s (`update`
43s, the Playwright system packages 34s), so with the defaults a call that
keeps stalling gets two full 100s attempts and a 22s third
(100 + 21 + 5 + 100 + 21 + 10 + 22 + 21 = 300s), and when `install` runs its
own `update` first, a stalled `update` still leaves the `install` a full
attempt. When the call's last attempt timed out, or no
attempt fit, the helper exits 124 with one
`::error::apt-get <update|install> timed out (<call>s per attempt, <total>s per helper run)`.
When earlier calls of the same run used up the budget before a call could
start, the message begins
`apt-get <update|install> did not start: the run timed out`.
One helper run therefore ends, with that message, within its budget (plus
interpreter start-up, and at most 2s for the message itself when stdout is
not being read). The Playwright path runs the helper twice (`update`,
then `install --no-update`) with a 300s budget each
(`PLAYWRIGHT_APT_TIMEOUT_DEFAULT` in `scripts/ci/lib/testing/playwright_runner.sh`;
a caller's `LGTM_CI_APT_TOTAL_TIMEOUT_SECONDS` wins). Every bounded stage of
the install (both apt runs, the two download attempts, the dry runs, the
`ldd` probe and the `install-deps` fallback) shares one budget,
`PLAYWRIGHT_INSTALL_BUDGET_DEFAULT` (1380s; `PLAYWRIGHT_INSTALL_BUDGET_SECONDS`
overrides it), and is cut to what is left of it (#1433); a stage with less
than 30s left fails with one `::error::` instead of starting. The longest
paths (`if-missing` on a cold cache when the probe fails: up to 1400s
configured) are cut to 1380s, and the `timeout-minutes: 25` backstop (1500s)
leaves 120s for start-up. `tests/python/test_playwright_install_bound.py`
pins the configured worst case of every path against both.
A stalled `install` killed in the middle of dpkg can leave dpkg interrupted,
so its retry may fail with a plain (non-network) error instead.

An Ubuntu archive host can list a new package version in its index before
it serves the `.deb` (#1801): the install fails with
`E: Failed to fetch http://security.ubuntu.com/ubuntu/pool/.../<package>.deb  404  Not Found`,
and the same URL answers 200 a little later. apt's own `Acquire::Retries`
never retries a 404, so the helper treats this as its own class, mirror lag
(`scripts/ci/lib/apt_lag.py`). It counts only for a failed `apt-get install`
attempt that was not stopped by a signal or at its deadline, whose every
`E:` line other than apt's `E: Unable to fetch some archives, ...` trailer
(either exact wording: `maybe run apt-get update or try with --fix-missing?`,
or `maybe run apt update or try with --fix-missing?` from Ubuntu 26.04's apt)
is exactly `E: Failed to fetch <URI>  404  Not Found` (with apt's optional
`[IP: ...]`) for an `http` or `https` URI on an Ubuntu archive host
(`archive.ubuntu.com`, `security.ubuntu.com` or a `*.archive.ubuntu.com`
mirror) with a `/pool/` path ending in `.deb`. Any other `E:` line (other
hosts, status codes and paths, a `mirror+file:` URI, `Hash Sum mismatch`,
`Unable to locate package`) keeps the failure final, and a DNS or network
signature in the same output wins. This version does not treat
`ports.ubuntu.com` (the arm64 runners' archive) or `mirror+file:` sources
as mirror lag. Output longer than the helper's 8 MiB capture is never
mirror lag either. On mirror lag
the helper waits 15s, refreshes the package lists with a real `apt-get
update` (the update record is forgotten first, so `install --no-update`
cannot skip it) and installs again; a second recovery waits 30s. There are
at most two recoveries (one with `LGTM_CI_APT_ATTEMPTS=2`, none with 1),
and each one starts only when the run's budget still has room after its
wait for both an update and an install attempt. With the default 300s
budget and the longest real call times the first recovery fits with room
to spare and the second still gets a shortened install attempt. An update
that fails during a recovery, including one that exits 0 with indexes left
stale (which also fails `apt_helper.py update`), ends the run with that
update's own annotation. A recovery call with an attempt that ran for the
full per-call deadline (`LGTM_CI_APT_CALL_TIMEOUT_SECONDS`) and hit it is a
real stall: it keeps the timeout annotation and exit 124, even when no
budget is left. When the last install attempt is still mirror lag, or the
budget runs out during a recovery (its update or install never started, or
timed out only on deadlines the budget had shortened), the helper prints
exactly one `::error::` with the fixed text of `MIRROR_LAG_ERROR_MESSAGE`
(`scripts/ci/lib/apt_lag.py`; it begins `apt could not fetch a package that the
Ubuntu archive index lists`) and exits with the last mirror-lag install's
exit code. That message is not a canary signature.

See [apt mirrors and update records](apt.md) for package installation details.

Reporters are passed as
**exactly one** `--reporter=` flag (`reporters`, default
`list,json,junit,html`); Playwright keeps only the last flag, so repeating it
used to drop the HTML report while the job stayed green (#804). The flag
replaces the consumer's `playwright.config` reporters, so add custom ones to
`reporters` rather than to the config. Output locations are pinned:
`playwright-results.json` (read for the test record), `playwright-results.xml`,
`playwright-report/`. A missing `playwright-report/` after the run **fails the
job**, even when every test passed. HTML/JUnit/blob reports upload when
`upload-report: true`, on failure by default (`upload-report-when: failure`) or
on every run (`always`). Default `egress-preset: playwright` (CDN + apt
mirrors); the workflow default `allowed-endpoints` mirrors that full baseline
under replace semantics (#512).

<!-- markdownlint-disable MD013 MD060 -- wide input reference table -->

| Input                | Notes                                                  |
| -------------------- | ------------------------------------------------------ |
| `job-name`           | Check name / summary suite title                       |
| `test-command`       | Base CLI; `project` / `grep` append                    |
| `project`            | `--project=` filter                                    |
| `grep`               | `--grep=` filter (e.g. `@smoke`)                       |
| `node-version`       | setup-node                                             |
| `browsers`           | install-deps and install list or `all`                 |
| `reporters`          | One `--reporter=` flag; must include `json` and `html` |
| `upload-report`      | HTML/JUnit/blob artifact                               |
| `upload-report-when` | `failure` (non-zero exit only) or `always`             |
| `base-url`           | `BASE_URL` + `PLAYWRIGHT_BASE_URL`                     |
| `web-server`         | `PLAYWRIGHT_WEB_SERVER` for consumer config            |
| `package-manager`    | `npm` / `bun` / `pnpm`                                 |

<!-- markdownlint-enable MD013 MD060 -->

Plus standard contract inputs (`tooling-ref`, egress, `runner-image`,
`timeout-minutes`, `draft-pr-skip`, `publish-test-summary`, `comment-marker`).
Caller permissions: `contents: read` (add `pull-requests: write` when publishing
summaries). merge_group-safe: tests run; PR summary gated to `pull_request`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
