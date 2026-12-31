# Counting from a JUnit report (`junit-artifact`, #1686)

A caller of `reusable-publish-test-summary.yml` that does not use an lgtm-ci test reusable can
hand the workflow its JUnit XML reports instead of three numbers. The workflow downloads the
artifact, counts every test case itself (skipped tests and expected failures included), names what
failed, and posts the usual report.

## Inputs

| Input            | Meaning                                                                                                                                    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `junit-artifact` | Artifact name or glob of the JUnit reports in this run, for example `test-reports` or `test-reports-*`. Each matching artifact is one leg. |
| `junit-path`     | Glob of the JUnit files inside each artifact (below). Empty (default) means `**/*.xml`: every `.xml` file, at any depth.                   |

When `junit-artifact` is set:

- `tests-passed`, `tests-failed`, `tests-total`, `tests-skipped`, `tests-xfailed` and
  `tests-xpassed` are ignored;
- `coverage-file` and `coverage-percent` still apply: a JUnit report carries no coverage;
- `results-expected-count`, when set, is the number of artifacts the glob must match; a missing
  one is shown as a job without a report, and the run is red;
- `job-result`, `comment-history`, `comment-fields` and the rest behave as before.

`junit-path` is a relative, `/`-separated glob: `*`, `?` and `[...]` match within one name,
`**` matches any number of directories. An empty glob, an absolute one, or one with an empty,
`.` or `..` part fails the job with "invalid junit-path"; a glob that matches only directories
fails it as an artifact without a matching file, saying so.

**Precedence.** `junit-artifact` and `results-artifact-pattern` are two sources of the same counts,
so setting both fails the job before any artifact is downloaded. `prebuilt-test-summary-file` takes
precedence over both.

Each artifact is one job with a row of its own, named after the artifact. Several files inside one
artifact are one run, and so are several `<testsuite>` elements in one file.

**Failures.** When no artifact matches `junit-artifact`, or one holds no file that matches
`junit-path`, the comment names it and the run is red. So is a file that cannot be read safely
(below): it has no counts, and the comment gives the reason. A failed test makes the comment red
whatever `job-result` says.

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

The comment, the page of the run and the job log show the reason. The text passes through the shared
sanitiser ([comment-sanitize.md](comment-sanitize.md)), like every text of a report.

## Limits and untrusted XML

A JUnit report is written by the code under test, so the reader treats it as hostile. It is
`scripts/ci/lib/report/readers/junit.py`, the same that reads the JUnit files of the test workflows,
with `scripts/ci/lib/testing/junit_cases.py` for the safety of the XML. Both use the standard library
and run as `python3 -I`.

| Limit                      | Value                        |
| -------------------------- | ---------------------------- |
| One file                   | 16 MiB                       |
| Files per artifact         | 1,000                        |
| Entries looked at          | 20,000 files and directories |
| Element nesting            | 32 levels                    |
| Test id, message or reason | 2,000 characters             |
| Tests named in one list    | 50, 1,000 for skipped tests  |

A file over a limit is unreadable, and what a list leaves out is counted. The reader also refuses,
in two independent layers:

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
- **a symbolic link that leads out of the artifact**, to a file or a directory. Only files that lie
  in the artifact are read.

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
      actions: read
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
      actions: read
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
`reason=` of `@pytest.mark.xfail`: for a marked test that raised, the reason would be the exception.
pytest's own JUnit output does record it. The reusable and the `run-pytest` action write that report
beside the other (#1833) when nothing in the caller's arguments or pytest configuration mentions
JUnit settings, and the record takes the reasons from it. Otherwise they add none, and read the
caller's own report only when its path is a plain option. The rules and the order of the sources are
in [workflow-contract.md](workflow-contract.md#expected-failure-reasons-from-pytest).
