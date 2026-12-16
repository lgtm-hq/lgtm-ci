# Results contract (`schemas/results.v1.json`, #1080)

<!-- Begin guidance -->

Every test, coverage and audit runner emits one normalized document per leg,
and every publisher reads only those documents. Nothing about test counts
travels through `needs.*.outputs` any more; the public workflow outputs are
derived from the same documents, so existing callers see identical values.

## The document

`schemas/results.v1.json` (JSON Schema 2020-12) describes `results.json`:

```json
{
  "tool": "pytest",
  "status": "passed",
  "counts": { "passed": 10, "failed": 0, "skipped": 1, "total": 11 },
  "duration_ms": 5250,
  "coverage": { "lines": 85.5, "branches": 70.25 },
  "artifacts": [{ "kind": "report", "path": "python/pytest-results.json" }],
  "source": { "runner": "run-pytest", "version": "<lgtm-ci sha>" },
  "matrix": { "key": "python-version", "value": "3.12" },
  "exit_code": 0
}
```

- `tool`, `status`, `counts`, `duration_ms`, `artifacts`, `source` are required;
  `coverage`, `matrix`, `exit_code`, `incomplete`, `tap_plan`,
  `expected_failures`, `unexpected_passes` are optional. Unknown properties
  are rejected.
- `counts.xfailed` and `counts.xpassed` (#1685) are optional non-negative
  integers: expected failures (tests marked to fail that failed) and
  unexpected passes (tests marked to fail that passed without a strict
  marker). Neither is part of `passed`, `failed` or `skipped`; `counts.total`
  includes both. A strict unexpected pass is a failure and counts under
  `failed`. A reader treats a missing field as 0; the aggregate sums them
  across legs and writes each only when some leg has it. A parser writes them
  only when its format states them (below).
- `expected_failures` (#1685) lists the first expected failures with their
  reasons, for the PR comment: `{"tests": [{"id": ..., "reason": ...}],
"omitted": N}`. At most 50 entries in report order; `id` (non-empty) and
  `reason` (empty when the report gives none) are each cut to 500
  characters, a cut one ending in `…`; `omitted` counts the entries left
  out. The builder (`RESULTS_EXPECTED_FAILURES_FILE`) applies those bounds,
  the schema states them (`maxItems`, `maxLength`) and the renderer applies
  them again, showing at most 200 characters of each and staying within a
  20,000-byte block in the comment. The list reaches `jq` and other
  processes only as a file or a pipe, never as a command-line argument
  (one argument is limited to 128 KiB on Linux, #1702). The aggregate joins
  the legs' lists in leg order, drops an entry equal to one already listed
  (the same test on each matrix leg), cuts at 50 again and adds the legs'
  `omitted` to what it cut. Ids and reasons
  are untrusted text: the document keeps them raw and the comment shows them
  only through the sanitiser (`code` and `text` modes,
  [comment-sanitize.md](../comment-sanitize.md)). It is an object, not a bare
  array, so the count of what was left out travels with the list and a later
  optional field can join it without retyping it.
- `unexpected_passes` (#1831) names the first unexpected passes
  (`counts.xpassed`) by test id, for the PR comment's warning:
  `{"tests": [{"id": ...}], "omitted": N}`. The bounds are those of
  `expected_failures`: at most 50 entries in report order, each `id`
  non-empty and at most 500 characters, `omitted` counting the rest. The
  aggregate joins the legs' lists in leg order, drops an id already listed,
  cuts at 50 again and adds the legs' `omitted` to what it cut; it writes
  the property only when some leg has it and never makes one up from
  `counts.xpassed`. The property arrived in two releases, because the schema
  rejects unknown properties and a reader pinned older than the producer
  would refuse the document: from v0.123.0 every reader and validator
  accepts it; from v0.124.0 the pytest parser writes it and the PR comment
  lists the ids under its unexpected-pass warning. Only the pytest JSON
  report names unexpected passes (its tests with outcome `xpassed`), and the
  parser writes the property only when `summary.xpassed` is above 0 and the
  report lists at least one such test; a summary-only report, a count with
  no listed test, and every other parser stay count-only. JUnit never fills
  it: pytest writes a non-strict unexpected pass to JUnit as a plain passing
  test case, so no id is taken from JUnit and none is guessed from a pass.
  Ids are untrusted text, sanitised as `expected_failures` ids are.
- `status` is one of `passed`, `failed`, `no-tests`, `error`. `error` means the
  native report was missing or unparseable, a count was not a whole number of
  at most nine digits (checked as text before any arithmetic, so a 2^64 count
  cannot wrap to 0, #1702), or a sharded run lost a shard
  (`incomplete`); `failed` means a failed count or a non-zero runner exit;
  `no-tests` means a clean run with nothing counted. An audit leg reports its
  findings under `counts.failed` and a clean scan as `passed`.
- `coverage` is present only when coverage was collected. A metric the format
  does not measure (branches in line-only LCOV, functions in Cobertura) is
  omitted, never written as `0`. A report that is unreadable as a whole
  (any metric it holds absent where its format requires it, or not a
  percentage from 0 to 100, #1692) records no `coverage` at all and makes
  the status `error`, so a gate reading `coverage.lines` never passes on the
  metrics that are left. `results-update.sh` makes that change to a saved
  document in one rewrite, and replaces the document only once the new one
  is valid against the schema. Istanbul's blank metric (`"pct": "Unknown"`
  with a total and covered count of 0, an empty coverage map) is not
  measured, as before: no `coverage`, status unchanged.
- `incomplete` (#1531) is a reason string, present only when a sharded shell
  run has a shard with no completion manifest (`shard-complete.json`). Its
  status is `error`, no coverage is merged, and the PR summary reports the
  run as incomplete instead of showing totals or a percentage. The gate is
  GitHub's step state: each shard's "Record shard completion" step runs only
  when the run was not cancelled, the coverage step wrote an `exit-code`
  output other than `124`, and it did not write `interrupted=true`.
  `exit-code` is written only at the end of the coverage step, after kcov
  returns (failing tests included), so a cancel or a job timeout leaves it
  unset; `timeout(1)` reports 124. A step timeout signals the script while
  kcov may still return, so an INT/TERM trap writes `interrupted=true`. The
  writer also refuses an exit of 124 or above and a shard whose Cobertura
  report is missing or has no line counts (an empty shard's `EMPTY_SHARD`
  marker counts).
- `tap_plan` is informational only: present when the counted result lines
  differ from the summed `1..N` plans, as `{planned, reported}`. It never
  changes the status; the bats step summary labels those totals approximate.
  Under kcov the console stream (`bats-output.tap`) also carries xtrace
  output, so no TAP-based rule can prove a run finished.
- Bats counts come from bats' own report file, `bats-report.tap`
  (`--report-formatter tap --output`, #1539), when the installed bats
  supports it. It is free of the kcov console output. Without it, or for an
  artifact that lacks it, `bats-output.tap` is counted as before. A shard is
  counted from one file only.
- The shard manifest records `GITHUB_RUN_ID`, `GITHUB_RUN_ATTEMPT` and
  `GITHUB_SHA`. The aggregate treats a manifest from another run ID or commit
  as missing, but accepts one from an earlier attempt of the same run.
  **Accepted residual:** that manifest proves the shard once finished at this
  commit, so its coverage is genuine. If a later rerun of the same shard is
  cancelled or times out, the earlier manifest may still be found, but that
  attempt's shard job fails and so does the required check. Rejecting
  earlier attempts would mark coverage incomplete on every "Re-run failed
  jobs", because passing shards keep their earlier artifacts.
- **Versioning:** v1 may gain optional properties; it never removes or
  retypes one. A breaking change is a new `results.v2.json` next to v1.

## Layout and artifact names

Each runner writes `results/<runner>/<matrix-key>/results.json` in its job
workspace and uploads that file under the artifact names the typed-name
convention already assigned (#752 / #1091). No existing name changed; the
file replaces the untyped `summary.json` that `<prefix>-results-<version>`
used to carry.

<!-- markdownlint-disable MD013 MD060 -- wide reference table -->

| Reusable                           | Runner / `tool`                       | Document on disk                                     | Artifact                                                             |
| ---------------------------------- | ------------------------------------- | ---------------------------------------------------- | -------------------------------------------------------------------- |
| `reusable-test-python.yml`         | `run-pytest` / `pytest`               | `results/pytest/<python-version>/results.json`       | `<prefix>-results-<python-version>`                                  |
| `reusable-test-node.yml`           | `run-vitest` / `vitest`               | `results/vitest/<node-version>/results.json`         | `<prefix>-results-<node-version>`                                    |
| `reusable-rust-test.yml`           | `run-rust-nextest` / `cargo-nextest`  | `<wd>/results/nextest/<rust-toolchain>/results.json` | `<prefix>-results-<rust-toolchain>`                                  |
| `reusable-test-shell.yml`          | `run-bats-tests` / `bats`             | `<wd>/results/bats/default/results.json`             | `<prefix>-results` (new; single and sharded path)                    |
| `reusable-test-e2e-playwright.yml` | `run-playwright-tests` / `playwright` | `results/playwright/default/results.json`            | `results-artifact-name` (new; default `playwright-results-<run_id>`) |
| `reusable-security-audit.yml`      | `run-lintro-audit` / `osv-scanner`    | `<wd>/results/security-audit/default/results.json`   | `results-artifact-name` (new; default `security-audit-results`)      |
| `reusable-coverage.yml`            | `collect-coverage` / `coverage`       | `results/coverage/default/results.json`              | `<coverage-artifact-name>-results` (new)                             |

<!-- markdownlint-enable MD013 MD060 -->

Inside the artifact the file is `results.json` at the root (upload-artifact
strips the common parent). Downloading `<prefix>-results-*` with
`merge-multiple: false` therefore yields `<name>/results.json` per leg, which is
what the aggregate and the publishers glob with `**/results.json`.

## Parsers and renderers

- `scripts/ci/lib/testing/parse/*.sh` stay the native parsers; each gains a
  pure `*_results_v1` wrapper (native file → document on stdout):
  `pytest_results_v1`, `vitest_results_v1`, `playwright_results_v1`,
  `junit_results_v1` (nextest), `tap_results_v1` (bats), `osv_results_v1`.
  `scripts/ci/lib/testing/results.sh` holds the builder (`results_v1_build`),
  the validator (`results_v1_validate`), `results_v1_github_outputs` (the
  `tests-*` / `coverage-percent` / `status` step outputs, read back from the
  document) and `results_v1_set_status` / `results_v1_set_coverage` for gates
  that run after the parser (`scripts/ci/actions/results-update.sh`).
- `scripts/ci/actions/render-test-summary.sh` (document(s) → PR comment),
  `render-step-summary.sh` (document → job step summary) and
  `render-pages-results.sh` (document(s) → `index.html` + `results.json` for a
  Pages site) read nothing but documents. The comment body still comes from
  `generate-test-summary.sh`, so a comment rendered from `results.json` is
  byte-identical to one rendered from the old job outputs for the same counts
  (`tests/bats/unit/actions/test_results_renderers.bats` asserts this). The
  one visible difference is the **Skipped** row: it now reports the real
  count where the old output chain hard-coded `0`. The step summary and the
  Pages page add **Expected failures** and **Unexpected passes** rows when
  `counts.xfailed` or `counts.xpassed` is above 0 (#1702), so their rows
  add up to the total; documents without them render as before.
- `aggregate-results.sh` validates every leg before summing, fails on a leg
  count that disagrees with the matrix, reports `status` in the precedence
  order `error`, `failed`, `no-tests`, `passed` (one empty leg is not a
  passing matrix; `passed` means every leg passed), and can write the merged
  document (`AGGREGATE_OUTPUT`) for the publishers. A single leg's coverage
  literal is passed through verbatim; several legs are averaged to two
  decimals, as before.
- A gate that fails after the parser ran (coverage threshold, Node's
  `post-test-command`) is recorded into the document by
  `results-update.sh` before the upload, so the artifact never carries a
  `passed` the job did not earn.
- `passed` (aggregate output, `reusable-required-check` document gate) keeps
  its pre-contract meaning: no leg failed. A `no-tests` leg (vitest
  `passWithNoTests`, nextest `--no-tests=pass`) is not a failure, while the
  aggregate `status` still reports `no-tests`.
- The shell reusable's `tests-passed` no longer counts `# skip` directives
  (bats prints them as `ok`); they are reported under `tests-skipped`.
- Expected failures and unexpected passes (#1685), per parser:
  - **pytest** (pytest-json-report): `summary.xfailed` and `summary.xpassed`,
    always written (0 included). The list and its reasons come from the
    per-test entries, with the marker reasons of a JUnit report of the same
    run when there is one; the sources and their order are in
    [Expected-failure reasons from pytest](pytest-reasons.md#expected-failure-reasons-from-pytest).
    The unexpected passes are named in `unexpected_passes` (#1831) from the
    per-test entries with outcome `xpassed`, from the JSON report only.
    A summary-only report (`--json-report-summary`) gives counts and no list.
  - **JUnit**: pytest's `<skipped type="pytest.xfail">` elements move from
    skipped to `xfailed`. Only real elements count: CDATA sections (captured
    `<system-out>`) and comments are removed before counting, so a test log
    that quotes the tag does not turn a real skip into an expected failure
    (#1702). A non-strict unexpected pass is written as a plain passing test
    case, so JUnit gives no `xpassed` and no `unexpected_passes`. Other producers (cargo-nextest) write
    neither, and their documents are unchanged. pytest writes an expected
    failure raised in teardown (`pytest.xfail()` after a fixture's `yield`)
    as one more `<skipped type="pytest.xfail">`, the last child of the
    test's own `<testcase>`, and counts it as a test of its own in the
    suite's `tests`. The JUnit reader (`junit_cases.py`) accepts a `tests`
    that exceeds the test cases by at most the number of such test cases
    and at least the number where that child follows another outcome, in
    a suite whose `failures`, `errors` and `skipped` count child elements,
    and no other mismatch (#1832). The test keeps one outcome: a passing
    call is an expected failure, a failed call stays failed. The accepted
    shape is in
    [junit-artifact.md](../junit-artifact.md#totals-must-agree-with-the-test-cases).
    A `pytest.skip()` raised in a fixture's teardown is **not** accepted:
    pytest counts it as one more test too, but the excess would equal the
    number of skipped tests, so a report missing that many passing tests
    would pass. That report stays unreadable (`status: error`, no counts).
    Only the refusal's wording changes (#1853): when the excess fits the
    shape, the reason adds that a `pytest.skip()` in teardown makes pytest
    count a test twice, names up to five test ids (`and N more` after
    them; ids are cut to the safe character set, 60 characters each) and
    says to move the skip out of teardown. The reason is not part of
    results.v1 (no property is added or changed). `render-test-summary.sh`
    carries it in-process from the JUnit reader to the job log (the
    `JUnit report unreadable` warning), the job summary (`GITHUB_STEP_SUMMARY`,
    one line per unreadable artifact, ten at most) and, when commenting is
    on, the test summary comment (the first reason and a count of the
    others, in place of `No test counts were parsed`; sanitised like any
    untrusted comment text). See
    [junit-artifact.md](../junit-artifact.md#a-pytestskip-in-teardown-is-refused-and-named).
  - **Playwright**: a `test.fail()` test that failed as declared
    (`expectedStatus: "failed"`, `status: "expected"`) moves from passed to
    `xfailed`. One that passed is `unexpected` and stays failed (Playwright
    has no non-strict mode), so there is no `xpassed`; `flaky` stays failed.
    A stats-only report cannot tell them apart and is unchanged. The split
    is made in `parse_playwright_json` (#1702), so the results document,
    `run-playwright`'s outputs and the e2e merge (`total-passed`,
    `total-xfailed`) report the same counts. The status predicates are
    unchanged, so the merge's shard check still matches the suites against
    `stats.expected`, which keeps Playwright's meaning. The Playwright PR
    comment (`generate-playwright-comment.sh`) reports Playwright's own
    `stats` and is unchanged.
  - **Vitest**: not filled. `todo` tests are placeholders, not expected
    failures, and stay skipped; the JSON reporter counts a `test.fails` test
    that failed as passed with no field to tell it apart.
  - **TAP (bats)**: not filled. bats writes no `# TODO` directive, and
    reading `not ok ... # TODO` from a test name's text could turn a failed
    count into a passing one.
  - Lighthouse and OSV are audits; the counts do not apply.
- Rust's public `tests-total` output has always been `passed + failed`
  (skipped tests excluded). That stays: the rust aggregate runs with
  `TESTS_TOTAL_EXCLUDES_SKIPPED=true` and its publisher call sets
  `tests-total-excludes-skipped: true`, while `counts.total` in the document
  is the inclusive count. The PR comment's Total row is the sum of the rows
  it shows (#1831), so a Rust comment with skipped tests counts them in its
  Total.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-required-check`](../reference/reusable-required-check.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-security-audit`](../reference/reusable-security-audit.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
