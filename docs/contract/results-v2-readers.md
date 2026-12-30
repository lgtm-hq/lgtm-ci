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

| Tool and file              | What is missing                                    | What shows it                                              |
| -------------------------- | -------------------------------------------------- | ---------------------------------------------------------- |
| XCTest, JUnit XML          | a skipped test is written as a passed one          | the `.xcresult` bundle of `xcodebuild -resultBundlePath`   |
| bun, JUnit XML             | a file that did not load                           | only the terminal and the exit code                        |
| jest-junit                 | a file that did not load                           | its option `reportTestSuiteErrors: "true"`, or Jest's JSON |
| jest-junit, Vitest JUnit   | a retry                                            | the JSON report                                            |
| Playwright, JUnit XML      | a retry: a flaky test is written as a passed one   | the JSON report                                            |
| nextest                    | skipped tests                                      | its option `report-skipped`, from 0.9.143                  |
| mocha-junit-reporter       | the names of skipped tests; their number is there  | Mocha's TAP or xunit reporter                              |
| pytest, JUnit XML          | an unexpected pass is written as a passed test     | the JSON report                                            |
| Vitest, JSON and JUnit XML | an expected failure is written as a passed test    | only the terminal                                          |
| Vitest, JSON and JUnit XML | an error that nobody caught; the file says success | the terminal and the exit code                             |

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
