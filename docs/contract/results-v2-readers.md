# Readers of test results for the record (#2123)

<!-- Begin guidance -->

A reader turns a tool's own result file into the tests of
[the record of a test run](results-v2.md). It counts the test cases itself and uses the
file's own totals only as a check. A file that contradicts itself is refused with its name and
the reason. No workflow uses the readers yet.

They live in `scripts/ci/lib/report/readers/` and read the JSON reports of pytest, Jest, Vitest
and Playwright, `go test -json`, TAP from BATS and node:test, and JUnit XML from any tool. The
caller names the format. It also passes the tool's exit code when it knows it.

## No failure is hidden

**A file that says anywhere that something failed never comes out as complete without it.** The
failure is among the failed tests or the errors, or the results are partial or unreadable with the
reason. This holds for damaged files too: one that was cut off, a test that lost its end, a total
that counts more than the file has.

Every number a file gives about itself is compared with what was read. A difference makes the
results partial or unreadable, and the reason has both numbers. These differences are known and
harmless:

- **Vitest** counts groups of tests as suites. Two groups with one name look like one in the file,
  so a file with groups may count more suites than can be seen.
- **node:test** counts a test that has tests in it. Its JUnit XML turns such a test into a suite.
- **Jest** counts a broken `afterAll` in a file with a failed test and does not describe it. It is
  among the errors, without a name.
- **JUnit XML** has more, one for each tool: they are listed in `readers/junit_totals.py`.

A tool can say that it failed as a whole although every test passed. Jest does that with
`success: false` when a coverage threshold is missed. With an exit code that is not 0 the tests are
counted, and the exit code says that the tool failed. When the exit code is 0 or unknown, the
results are partial, because the file does not say why the tool failed.

## When a test counts as retried

**A retry that the file marks itself is always a retry.** A test that failed and then passed is
flaky then. Playwright, Jest and Vitest mark it in their JSON reports, `go test -json` by a second
run of the package, Surefire and nextest inside the test case, and pytest by counting the attempts
as one test.

**An equal name alone is no such mark.** gotestsum and Gradle write each attempt into JUnit XML
like a test of its own, and two different tests with one name look the same. They are taken for
attempts of one test only when the run confirms it:

- the tool's exit code is 0, or
- it is not 0, and a test that failed in the end or an error outside a test explains it.

Otherwise each of them counts, and the failed one stays failed. That is so when the exit code is
not 0 and nothing else failed, and when nobody passed the exit code.

## What is a failed test and what is an error

An exception in a test is a failed test, also where JUnit XML has `<error>` for it. Surefire counts
such tests on their own: its "Failures: 1, Errors: 1" are 2 failed tests here.

An error outside a test is a set-up or tear-down that broke, or a file or package that did not
load. JUnit XML has no element for it. It is recognised by pytest's own words, by the names that
tools give to it, or by a test case that bears the name of its file.

The line of a test is the line of the failure if the file holds it, else the line where the test
begins, else there is none. For an error in a helper it is the line of the test that led there, when
the file has it. The rule is the same for every tool.

A test still to be written (`todo`) did not run and counts as skipped.

## What a file does not say

A reader cannot report what its file leaves out. These are the known gaps:

<!-- Begin table of limits: scripts/ci/lib/report/generate.py -->

| Tool and file              | What is missing                                    | What shows it                                              |
| -------------------------- | -------------------------------------------------- | ---------------------------------------------------------- |
| XCTest, JUnit XML          | a skipped test is written as a passed one          | the `.xcresult` bundle of `xcodebuild -resultBundlePath`   |
| bun, JUnit XML             | a file that did not load                           | only the terminal and the exit code                        |
| jest-junit                 | a file that did not load                           | its option `reportTestSuiteErrors: "true"`, or Jest's JSON |
| jest-junit                 | a retry                                            | Jest's JSON report                                         |
| Vitest, JUnit XML          | a retry                                            | Vitest's JSON report                                       |
| Playwright, JUnit XML      | a retry: a flaky test is written as a passed one   | Playwright's JSON report                                   |
| nextest                    | skipped tests                                      | its option `report-skipped`, from 0.9.143                  |
| mocha-junit-reporter       | the names of skipped tests; their number is there  | Mocha's TAP or xunit reporter                              |
| pytest, JUnit XML          | an unexpected pass is written as a passed test     | the JSON report                                            |
| Vitest, JSON and JUnit XML | an expected failure is written as a passed test    | only the terminal                                          |
| Vitest, JSON and JUnit XML | an error that nobody caught; the file says success | the terminal and the exit code                             |

<!-- End table of limits -->

The record names these gaps in `tests.unreported`, but only for a tool the workflow or the
file names, and only what this run leaves open: a tool that ended with 0 had no file that did
not load. When the tool ended with another exit code, that code says whether something else
failed, so files that did not load and errors that nobody caught stand in the details then. They
stand beside the result only when the exit code is not known. The colour of the box stays.

- **Beside the result** stands what makes "passed" mean less: skipped tests, retries, files that
  did not load and errors nobody caught. "All tests passed · XCTest does not say which tests
  were skipped" is an example.
- **In the details** stands the rest, such as Vitest's expected failures, and the better source
  where there is one.

## Coverage files

A coverage reader turns a tool's own coverage file into the coverage of the record. It lives in
the same folder (`coverage_read.py`), and no workflow uses it yet.

- **The content tells the format, never the name.** A caller may name the format too; a file of
  another format is then refused.
- **Covered and total are read or counted as the format defines them.** A metric appears only when
  the file holds it, and none is worked out from another. A percentage the tool wrote is kept
  with its digits, and one that does not fit its own counts is refused.
- **"Lines" are lines.** coverage.py's percentage with branch coverage on is its own figure,
  lines and branches, and is kept apart.
- **A total of 0 is no figure.** A report of no code is "nothing to measure", neither 0% nor 100%.
- **An empty, cut-off, foreign or contradictory file is unreadable.** It gives a reason that
  names the file, never a number.

Several files are the shards of one run. They are merged unit by unit: the same line in two files
is one line, covered when either file covered it. Totals are never added, because the totals of
shards overlap. Where a format gives a metric only as a total, its files are refused together.

Source files are compared by their path. The caller passes the job's workspace (`root`), and
paths below it become relative to it. An absolute path that is not named by every shard is
refused: two machines name one file in two ways, and it would count twice.

| Format                                 | Recognised by                       | Metrics it can hold                                         | Shards can be merged                       |
| -------------------------------------- | ----------------------------------- | ----------------------------------------------------------- | ------------------------------------------ |
| LCOV tracefile                         | text that starts `TN:` or `SF:`     | lines, branches, functions                                  | yes, except a metric a record only counts  |
| Go cover profile                       | text that starts `mode:`            | statements                                                  | yes                                        |
| coverage.py JSON                       | JSON with `meta` and `totals`       | lines; with branch coverage branches and lines and branches | yes, when the report lists its files       |
| Istanbul, `coverage-final.json`        | JSON with a `statementMap` per file | lines, branches, functions, statements                      | yes                                        |
| Istanbul, `coverage-summary.json`      | JSON with figures under `total`     | lines, branches, functions, statements                      | no: it holds totals only                   |
| Cobertura XML (coverage.py, kcov, ...) | XML with the root `<coverage>`      | lines, branches                                             | lines yes; no as soon as it holds branches |
| JaCoCo XML                             | XML with the root `<report>`        | lines, branches, functions, instructions                    | no: merge JaCoCo's `.exec` files instead   |

- LCOV: bun writes the number of functions without naming them, so its functions cannot be merged.
- Istanbul's full report has no lines of its own. A line is counted as Istanbul counts it: where
  a statement starts, covered when one of these statements ran.
- Cobertura gives branches as a count per line, and JaCoCo gives instructions and branches so.
  A count does not say which branch ran, so two of them cannot be merged.
- kcov writes 0 branches of 0 into Cobertura. That is no figure, and such reports can be merged.
- llvm-cov's JSON and Clover are not read yet. They are named in the reason.
- Shards must measure the same: a coverage.py report with branches and one without are refused
  together.
- A report may name 5 million lines, branches and functions. A block of Go counts once, however
  many statements it holds.

### What a coverage file says twice

Every number a file gives about itself is compared with what was read. A difference is a reason,
never a number, and each source file counts once. A foreign `<coverage>` or `<report>` is not a
report of nothing: Cobertura needs its `line-rate`, and a JaCoCo report holds nothing but
JaCoCo's own elements.

| Format           | What is compared                                                                                                       | Known limits: not compared                                       |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| LCOV             | the counts of each record with its lines, branches and functions                                                       | a record that only counts; it may stand once for a source file   |
| Go cover profile | the size of a block wherever it is named again                                                                         | the profile has no totals                                        |
| coverage.py JSON | totals and each file's `summary` with the lines and branches of the files; the three percentages of `totals`           | percentages of single files; the parts for functions and classes |
| Istanbul summary | `total` with the sum of the files; every percentage with its counts                                                    | `skipped` and `branchesTrue`                                     |
| Istanbul full    | `statementMap`, `fnMap` and `branchMap` with `s`, `f` and `b`; the arms of a branch with its locations                 | the report has no totals                                         |
| Cobertura XML    | the root's lines with the lines of the classes; its branches with their `condition-coverage`; rates with counts        | counts and rates of packages and classes; lines under methods    |
| JaCoCo XML       | the report's instructions, branches and methods with the counters of the methods; its lines with the `<line>` elements | counters of groups, packages, classes and source files           |

- JaCoCo: a class compiled without the name of its source file has no `<line>` elements. Its own
  `LINE` counter stands for them, so such a report is read and cannot be merged.
- Cobertura: a line that several classes list is one line of its source file. A root that counts
  it more than once is refused.
- Cobertura: a root with a rate and neither counts nor lines keeps a rate between 0 and 1 as the
  only figure. A rate of exactly 0 or 1 is what tools write for no code and is no figure.
- A total that holds a metric without the lines to check it is refused: a Cobertura or JaCoCo
  report of totals alone cannot be told from a damaged one.
- Cobertura: a `<class>` inside a `<class>` is refused, because its lines could belong to either.

### Where a real tool counts differently

The readers are tried on real files of the tools below (`tests/fixtures/runners`), each with
figures counted by hand. Where a tool counts differently from its own lines, exactly that
difference is accepted and nothing else.

| Tool                   | Format    | What the tool does                                                                         | What the reader does                                                                                       |
| ---------------------- | --------- | ------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| cargo-llvm-cov         | LCOV      | counts a line in `LF` and `LH` once for every function it lies in: a closure's lines twice | the lines named are the figure; `LF` and `LH` may be larger, by no more hit lines than lines               |
| cargo-llvm-cov, lcov 2 | LCOV      | names one function once for each test binary, each type it is used with, each alias        | counts functions by the line they begin on, where the record's `FNF` and `FNH` say so                      |
| Istanbul               | LCOV      | counts two functions that begin on one line as two                                         | counts functions by name, where the record's counts say so                                                 |
| cargo-llvm-cov         | LCOV      | does both in one record: two closures begin on one line, each with a name per test binary  | no count of names fits, so the record's count stands when it lies between the two; shards cannot be merged |
| lcov 2                 | LCOV      | names functions by `FNL` and `FNA`                                                         | reads them like `FN` and `FNDA`                                                                            |
| gcovr                  | Cobertura | names the DTD by its address in Cobertura's repository                                     | accepts that one address beside Cobertura's own, and never fetches it                                      |
| coverlet               | Cobertura | cuts its rate to four decimals and writes the binary fraction, `0.5832999999999999`        | drops the digits past the fifteenth where the rate does not fit as written: 58.33                          |
| gocover-cobertura      | Cobertura | counts every line a block of Go touches                                                    | reads lines; Go's own profile gives statements                                                             |
| Go with `-coverpkg`    | profile   | names every block once for each package's tests                                            | a block named again is the same block                                                                      |
| Kotlin with JaCoCo     | JaCoCo    | compiles a default argument into a method of its own                                       | counts it, as JaCoCo does                                                                                  |

Nothing differs in the Cobertura reports of PHPUnit, Istanbul, SimpleCov and cargo-llvm-cov,
the LCOV files of Deno, Dart and coverage.py, the aggregated JaCoCo report of Gradle, and
coverage.py's combined parallel data with `# pragma: no cover`.

- Two shards that name the functions of one source file in two ways, by line and by name, are
  refused together.
- Not tried on a real file: llvm-cov with branch coverage, and Flutter.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
