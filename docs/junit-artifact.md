# Counting from a JUnit report (`junit-artifact`, #1686)

A caller of `reusable-publish-test-summary.yml` that does not use an lgtm-ci test reusable can
hand the workflow its JUnit XML reports instead of three numbers. The workflow downloads the
artifact, counts every test case itself (skipped tests and expected failures included), lists the
expected failures with their reasons, and renders the usual test summary comment.

## Inputs

| Input            | Meaning                                                                                                                                    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `junit-artifact` | Artifact name or glob of the JUnit reports in this run, for example `test-reports` or `test-reports-*`. Each matching artifact is one leg. |
| `junit-path`     | Glob of the JUnit files inside each artifact (below). Empty (default) means `**/*.xml`: every `.xml` file, at any depth.                   |

When `junit-artifact` is set:

- `tests-passed`, `tests-failed`, `tests-total`, `tests-skipped`, `tests-xfailed` and
  `tests-xpassed` are ignored;
- `coverage-percent` (with `coverage-enabled: true`) still applies: a JUnit report carries no
  coverage;
- `results-expected-count`, when set, is the number of artifacts the glob must match;
- `job-result`, `comment-history`, `comment-fields` and the rest behave as before.

`junit-path` is a relative, `/`-separated glob: `*`, `?` and `[...]` match within one name,
`**` matches any number of directories. An empty glob, an absolute one, or one with an empty,
`.` or `..` part fails the job with "invalid junit-path"; a glob that matches only directories
fails it as an artifact without a matching file, saying so.

**Precedence.** `junit-artifact` and `results-artifact-pattern` are two sources of the same counts,
so setting both fails the job before any artifact (coverage, results or JUnit) is downloaded, with
the error "junit-artifact and results-artifact-pattern cannot both be set".
`prebuilt-test-summary-file` takes precedence over both. A successful `rich-coverage-comment` decides
what is posted, but the reports are still downloaded and checked beside it (#1787): see
[Test summary without results](reusable-workflows.md#test-summary-without-results-1787).

Each matching artifact becomes one results.v1 document (`tool: junit`, `source.runner:
junit-artifact`, `matrix: {key: artifact, value: <artifact name>}`), and the documents are summed as
matrix legs are (see [workflow-contract.md](workflow-contract.md)): counts added, the
expected-failure lists joined in artifact order without repeats and cut at 50 entries, with the rest
counted as omitted (the reader itself lists at most 100 per artifact and counts the rest). Several
files inside one artifact are summed into its leg; several `<testsuite>` elements, and `<testsuite>`
elements nested in `<testsuites>`, are summed within a file.

**Failures.** No artifact matching `junit-artifact`, or an artifact without a file matching
`junit-path`, fails the job and names the artifact. A file that cannot be read safely (below) does
not fail the job: its leg has status `error`, and the comment says no test counts were parsed;
the reader never counts such a file as passed. The comment's Build line still follows the
caller's `job-result`, as it does for `results-artifact-pattern`.

## Mapping

Per `<testcase>`, by its direct children:

| Child                                       | Counted as                                               |
| ------------------------------------------- | -------------------------------------------------------- |
| none (or only output, properties)           | passed                                                   |
| one or more `<failure>` or `<error>`        | failed (pytest writes a strict unexpected pass this way) |
| `<skipped type="pytest.xfail" message="…">` | expected failure, with `message` as its reason           |
| any other `<skipped>`                       | skipped                                                  |

A test case with several of these counts once, as the first row of this order that applies: failed,
expected failure, skipped. So a googletest case with one `<failure>` per failed assertion, or a case
with both a `<failure>` and an `<error>`, is one failed test. The test id in the expected-failure
list is `<classname>::<name>` (`<name>` alone without a `classname`), for example
`tests.test_api.TestLogin::test_expired[admin]`.

pytest writes a test that failed in its call and then errored in teardown as two `<testcase>`
elements with the same id: the first with a `<failure>`, the second, directly after it, with only
an `<error>`. That exact pair is one failed test, unless the suite's `tests` attribute counts
both elements (pytest 9 does), in which case both are counted, as the report says. Any other
repeated id, adjacent or not, and any empty id, is another test.

JUnit has no element for a non-strict unexpected pass: pytest writes it as a plain passing test
case, so it is counted as passed and the comment has no "Unexpected passes" row. Other runners map
the same way where their JUnit output uses these elements.

### Totals must agree with the test cases

Where a `<testsuite>` or `<testsuites>` element carries `tests`, `failures`, `errors` or `skipped`,
each must equal what its test cases add up to: `tests` the number of tests (with pytest's pair
merged) or of `<testcase>` elements; `failures`, `errors` and `skipped` either the number of test
cases with such a child or the number of those child elements. A file whose totals disagree, or
whose total is not a whole number of at most nine digits, is unreadable. So is a file where a
nested suite without its own `tests` holds pytest's pair and an enclosing element's `tests` counts
both halves: the two readings disagree on the number of failures.

pytest counts an expected failure raised in teardown (`pytest.xfail()` after a fixture's `yield`)
as one more test in `tests`, but writes it as one more `<skipped type="pytest.xfail">` inside the
test's own `<testcase>`, as its last child. So a suite's `tests` may exceed its test cases (pytest's
pair not merged) by at most the number of test cases whose last `<failure>`, `<error>` or
`<skipped>` child is a `<skipped type="pytest.xfail">`, and by at least the number of those where
that child follows another outcome child (which only a teardown expected failure produces). The
count cannot be exact: pytest writes a passing call's teardown expected failure exactly like a
plain expected failure. The suite holding those test cases must carry `tests`, `failures`, `errors`
and `skipped`, each counting child elements, as pytest's always do, and an enclosing element's
`tests`, where present, must count the same extra tests.
The test still counts once: a passing call with a teardown expected failure is an expected failure,
listed with the first `pytest.xfail` element's `message` (the marker's reason when the test is
marked), and a failed call stays failed. Any other difference is unreadable. A report that carries
totals without its test cases cannot be counted from: list the test cases in it.

### A `pytest.skip()` in teardown is refused and named

A fixture that calls `pytest.skip()` after its `yield` makes pytest count the test twice: the
`<testcase>` gains a `<skipped type="pytest.skip">` as its last child, and the suite's `tests`
counts the teardown report as one more test. For a passing test, a failing test and an
expected-failure test, each with such a fixture, pytest 9.2 writes `tests="6" skipped="4"
failures="1"` over three test cases. The report is **refused**, unlike the teardown expected failure
above: the slack would equal the number of skipped tests, and a suite can have dozens, so a report
missing dozens of passing tests would be accepted. The JSON report is no guide either:
`pytest-json-report` labels all three tests `skipped`, including the one whose call failed. Which
reports are readable does not change.

What changes is the reason. When `tests` exceeds the test cases and either some case's last child is
a `pytest.skip` after another outcome child (which only a teardown skip produces), or the excess
matches all cases ending in `pytest.skip` alone or together with those ending in
`pytest.xfail`, the reason names only the skips and adds:

```text
r.xml: tests=6 but the report holds 3 test(s). Likely cause: a pytest.skip() raised in fixture
teardown (after a yield) makes pytest count a test twice, so tests counts one more test than the
report holds. Test cases concerned: a::test_pass, a::test_fail, a::test_xfail. Move the skip out of
teardown, to the test or to fixture setup
```

At most five ids are named, then `and N more`. When the shape names fewer cases than the excess
(a plain skip looks like a passing call with a teardown skip), the list reads `Test cases concerned
(at least)`. Each id is cut to the same safe character set as the file name (any other character,
a line break included, becomes `?`) and to 60 characters. Nothing else about the report changes:
no counts are read, and the leg is an `error` leg, as for any unreadable report.

The reason is shown where an unreadable report already is, and is never written into `results.v1`:

| Where                | What it shows                                                                       |
| -------------------- | ----------------------------------------------------------------------------------- |
| Job log              | the `JUnit report unreadable` warning, with the whole reason                        |
| Job summary          | one line per unreadable artifact (ten at most), when `GITHUB_STEP_SUMMARY` is set   |
| Test summary comment | the first reason and a count of the others, instead of `No test counts were parsed` |

The job summary and the comment take the text through the shared sanitiser
([comment-sanitize.md](comment-sanitize.md)). Any other unreadable reason is shown the same way.

## Limits and untrusted XML

A JUnit report is written by the code under test, so the reader treats it as hostile. It is
`scripts/ci/lib/testing/junit_reader.py` (the artifact walk) with
`scripts/ci/lib/testing/junit_cases.py` (one file), standard-library scripts run as
`python3 -I`.

| Limit                                 | Value                        |
| ------------------------------------- | ---------------------------- |
| One file                              | 16 MiB                       |
| All files of one artifact             | 64 MiB                       |
| Files per artifact                    | 1,000                        |
| Entries walked per artifact           | 20,000 files and directories |
| Test cases per artifact               | 50,000                       |
| Element nesting                       | 32 levels                    |
| Test id or reason kept                | 500 characters (`…`)         |
| Expected failures listed per artifact | 100 (the rest counted)       |

Over any limit, the leg is unreadable; the walk stops as soon as it passes the entry or file
limit, so a huge artifact is never listed in full. The reader also refuses, in two independent
layers:

- **before parsing, anything but UTF-8 text**: invalid UTF-8 bytes, any NUL byte (so UTF-16 and
  UTF-32, with or without a byte-order mark, never reach the parser), or an XML declaration
  naming another encoding; and **any markup declaration in the prolog**, such as a DOCTYPE or an
  entity, found by a scan that skips whitespace, comments and processing instructions up to the
  root element. This keeps entity expansion ("billion laughs") and external entities (a
  `SYSTEM` entity naming a file or a URL) out: without a DOCTYPE no entity can be declared, and a
  reference to an undeclared entity is a parse error;
- **while parsing, the same declarations again**: the parser is expat, the one
  `xml.etree.ElementTree` uses, called directly so that handlers stop it the moment it sees a
  DOCTYPE, an entity declaration or an external entity reference, with parameter entities off.
  Either layer alone refuses every such file; nothing is ever fetched or read besides the report;
- **a file that is not well-formed** (truncated, for example), whose root is not `<testsuite>` or
  `<testsuites>`, or that places a test case outside a `<testsuite>`;
- **a symbolic link anywhere in the artifact**, to a file or a directory, matched or not.
  `actions/upload-artifact` stores the files a link points to, never the link, so a link in a
  downloaded artifact is unexpected; refusing all of them keeps the walk inside the artifact.

Test ids and reasons reach the comment only through the shared sanitiser
([comment-sanitize.md](comment-sanitize.md)), as every expected-failure reason does. The reason
in the job-log warning for an unreadable file is the reader's own text: file names and test ids
have any character outside a small safe set replaced by `?`, and its own sentences hold no line
break.

No permission or egress host is added: the artifact download uses the pinned
`actions/download-artifact` the workflow already uses for `results-artifact-pattern`, under the
same `contents: read` and `pull-requests: write`.

**One directory per artifact (#1959).** `actions/download-artifact` puts each matched artifact in
a directory named after it only when two or more match; a single match lands straight in the
download path, which would lose its name and turn its folders into legs. So before the download
the workflow uploads a one-file sentinel artifact with a random name
(`lgtm-ci-junit-sentinel-<run>-<attempt>-<random>`, kept for one day) and downloads
`{<junit-artifact>,<sentinel>}`. Every artifact of yours then has its own directory and is one leg
named after it, whether one or several match, and the sentinel alone means none matched. A
broad pattern such as `*` also matches the sentinels other publishes in the same run uploaded;
every directory that is a genuine sentinel (that name shape, holding only the one marker file
with that name in it) is left out of the legs, and anything else stays a leg. The upload uses
the same artifact service as the download, so this too adds no permission or host. Leading and
trailing blanks of your pattern are trimmed, as `actions/download-artifact` trims its own inputs,
and your pattern keeps its meaning inside the braces. A pattern that would not is refused with
"invalid junit-artifact": one starting with `!` or `#`, with unbalanced braces, ending in a
backslash, holding a control character, or with an alternative starting with `.`.

## Example: replacing a counting script

Before, a caller ran its tests, turned the report into numbers with its own script, and passed
those numbers on. Its script decided what got lost; here, skipped tests and expected failures:

```yaml
jobs:
  test:
    runs-on: ubuntu-26.04
    permissions:
      contents: read
    outputs:
      passed: ${{ steps.count.outputs.passed }}
      failed: ${{ steps.count.outputs.failed }}
      total: ${{ steps.count.outputs.total }}
    steps:
      # … checkout, setup …
      - run: uv run pytest --junitxml=reports/junit.xml
      - id: count
        run: bash scripts/count-junit.sh reports/junit.xml

  test-summary:
    needs: test
    if: ${{ !cancelled() && github.event_name == 'pull_request' }}
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-summary.yml@<sha> # vX.Y.Z
    permissions:
      contents: read
      pull-requests: write
    with:
      test-suite-name: Python Tests
      comment-marker: python-test-results
      tests-passed: ${{ needs.test.outputs.passed }}
      tests-failed: ${{ needs.test.outputs.failed }}
      tests-total: ${{ needs.test.outputs.total }}
      job-result: ${{ needs.test.result }}
```

After, the test job uploads the report and the summary counts it:

```yaml
jobs:
  test:
    runs-on: ubuntu-26.04
    permissions:
      contents: read
    steps:
      # … checkout, setup …
      - run: uv run pytest --junitxml=reports/junit.xml
      - if: ${{ !cancelled() }}
        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2
        with:
          name: test-reports
          path: reports/junit.xml
          if-no-files-found: error

  test-summary:
    needs: test
    if: ${{ !cancelled() && github.event_name == 'pull_request' }}
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-summary.yml@<sha> # vX.Y.Z
    permissions:
      contents: read
      pull-requests: write
    with:
      test-suite-name: Python Tests
      comment-marker: python-test-results
      junit-artifact: test-reports
      job-result: ${{ needs.test.result }}
```

A sharded or matrix test job uploads one artifact per leg (`test-reports-${{ matrix.shard }}`)
and passes `junit-artifact: test-reports-*`, with `results-expected-count` set to the number of
legs so a lost leg fails the comment job.

## The Python reusable

`reusable-test-python.yml` counts from the pytest-json-report file, which does not record the
`reason=` of `@pytest.mark.xfail`: for a marked test that raised, the reason shown is the
exception. pytest's own JUnit output does record it. `pytest_results_v1` (in
`scripts/ci/lib/testing/parse/pytest.sh`) and the parse step of `run-pytest.sh` (`JUNIT_FILE`)
take the marker reasons from a JUnit report of the same run when one is given, matching each
JSON test id to pytest's JUnit `classname` and `name`; ids and counts are unchanged. The
reusable and the `run-pytest` action write that report and pass it on (#1833) when nothing in
the caller's arguments or pytest configuration mentions JUnit settings; otherwise they add none,
and read the caller's own report only when its path is a plain option. The rules and the order of
the reason sources are in
[workflow-contract.md](workflow-contract.md#expected-failure-reasons-from-pytest).
