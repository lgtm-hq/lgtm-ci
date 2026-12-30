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

A pytest file that is skipped as a whole, such as by `pytest.importorskip` at its top, is one
skipped test, as in the last line pytest prints and in its JUnit file. The `summary` of the JSON
report leaves it out: pytest never got to know the tests in the file, so the report has it under
`collectors` only. The record therefore has one more test for each such file than that `summary`.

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
- **"None" is not "not measured".** Code may have no branch or no function. The record says so with
  a total of 0, and only where the tool counts that as complete: Istanbul's 100 for 0 of 0 and its
  empty maps, coverage.py with branch coverage on, and a Cobertura `branch-rate` of 1 in a
  report whose lines say whether they are a branch. LCOV's `BRF:0` and a rate of 0 are also
  written by tools that never looked, so they are no metric. kcov always writes 0 of 0 with a
  rate of 1 and marks no line: it does not measure branches, and a threshold on what a tool
  does not measure is an error that says so, never a pass.
- **An empty, cut-off, foreign or contradictory file is unreadable.** It gives a reason that
  names the file, never a number.
- **That is the limit too.** The readers catch a file that is cut off, broken or contradicts
  itself. A file somebody changed by hand so that it still agrees with itself is reported as
  it reads.

Several files are the shards of one run. They are joined unit by unit: the same line in two
files is one line, covered when either file covered it. Totals are never added, because the
totals of shards overlap.

- **A line has its number; a branch or a function often has none.** Two files join a metric only
  where the files themselves prove that a unit is the same in both. What they cannot join is
  left out and not judged: the lines are, and one sentence in the report says what to hand in
  instead. A threshold on a metric that is left out is an error, never a pass and never a
  failure of the code.
- **Where not even the lines can be joined, the files are refused together:** a summary of
  Istanbul and an older coverage.py report hold them as totals, and a JaCoCo report does not
  say which module a package is in.
- **A file that no test loaded gives way.** c8 with `--all` lists such a file with one made-up
  statement, marked `all`. A shard that loaded the file has its real map, and that one counts,
  in any order, as in the tool's own merge. Where no shard loaded it, it counts as not run.
- **Istanbul numbers what it counts,** and only the maps of the same file say where a number
  is. Shards whose real maps of a source file differ are refused together: instrument every
  shard alike, or merge them with Istanbul's own tools.

A source file is the same in two files exactly when both paths lead to the same place below
the workspace. One place decides that (`coverage_paths.py`), and it runs on the worker that
wrote the file: before a coverage file leaves its worker, every path in it is written from the
workspace, so no folder of a runner reaches a record, a reason or a report.

- **A path is kept as it is written.** `src` and the same name with a space after it are two
  folders. A path starts at a root, at a drive or at a share of a network, with either slash on
  Windows, or it starts nowhere and is then a path below the workspace. The workspace itself is
  a folder like any below it.
- **A name alone is not a file.** A Cobertura report names its files below a source folder, and
  a name is read below that folder: two packages that each hold a `util.py` stay two files. A
  report with several source folders cannot say below which one a name is, so it is no shard.
- **LCOV and coverage.py's JSON give a name and no folder.** A tool that ran inside a package
  must write its names from the workspace, or its reports are handed in one by one.
- **A file outside the workspace has no place.** It is the same file only where every shard
  names it alike; else the files are refused, and the reason does not print the path.

What proves that a branch or a function is the same in two LCOV files:

| What                  | Proven for                                   | Why                                                                              |
| --------------------- | -------------------------------------------- | -------------------------------------------------------------------------------- |
| lines                 | every tool                                   | a line has its number                                                            |
| branches              | coverage.py                                  | it names a branch in words, as `jump to line 7`                                  |
| branches              | no other tool                                | Istanbul, c8, Deno, Node, gcov, lcov and llvm-cov number them anew in every file |
| functions by line     | llvm-cov, lcov 2, and one function to a line | the record counts one function for each line on which one begins                 |
| functions by name     | coverage.py, Deno, gcov, named functions     | the name and the line come from the source                                       |
| functions, not proven | Istanbul and c8 without a name; Bun          | `(anonymous_0)` is a number of that one file; Bun only counts its functions      |

| Format                                 | Recognised by                       | Metrics it can hold                                         | Shards can be merged                                                                                          |
| -------------------------------------- | ----------------------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| LCOV tracefile                         | text that starts `TN:` or `SF:`     | lines, branches, functions                                  | lines yes; branches and functions where the files prove them (see above)                                      |
| Go cover profile                       | text that starts `mode:`            | statements                                                  | yes                                                                                                           |
| coverage.py JSON                       | JSON with `meta` and `totals`       | lines; with branch coverage branches and lines and branches | yes; a metric that a file only counts is left out, and lines that it only counts refuse the files (see below) |
| Istanbul, `coverage-final.json`        | JSON with a `statementMap` per file | lines, branches, functions, statements                      | yes, where every shard that loaded a source file has the same maps of it                                      |
| Istanbul, `coverage-summary.json`      | JSON with figures under `total`     | lines, branches, functions, statements                      | no: it holds totals only                                                                                      |
| Cobertura XML (coverage.py, kcov, ...) | XML with the root `<coverage>`      | lines, branches                                             | lines yes; its branches are left out                                                                          |
| JaCoCo XML                             | XML with the root `<report>`        | lines, branches, functions, instructions                    | no: merge JaCoCo's `.exec` files instead                                                                      |

- Istanbul's full report has no lines of its own. A line is counted as Istanbul counts it: where
  a statement starts, covered when one of these statements ran.
- Cobertura gives branches as a count per line, and JaCoCo gives instructions and branches so.
  A count does not say which branch ran, so two of them cannot be merged.
- kcov writes 0 branches of 0 with a rate of 1 into Cobertura. That is no figure, and such reports
  can be merged.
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
figures counted by hand. An allowance has three parts: the tool, what in the file proves that
tool, and the exact range its way of counting can give. Outside that range the file is refused,
and the damage run changes files inside these ranges on purpose.

| Tool                   | Format    | What proves it                                                                                          | What its way of counting can give                                                                                                                                                                                                                                    | What the reader does                                                                                                              |
| ---------------------- | --------- | ------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| llvm-cov               | LCOV      | a function name as rustc writes it                                                                      | `LF` and `LH` count a line once for every function it lies in. Real files show where: on the first and the last line of a closure, when the function around it has code there too. So two more counts for every nested function, as lines that ran only where it ran | the lines named are the figure                                                                                                    |
| llvm-cov               | LCOV      | a function name as rustc writes it                                                                      | functions by line and column: on each line at least one and at most its names, those that ran and the others apart                                                                                                                                                   | `FNF` and `FNH` stand; shards cannot be merged for functions                                                                      |
| llvm-cov, lcov 2       | LCOV      | `FNF` and `FNH` are exactly the count by line                                                           | the names that begin on one line are one function                                                                                                                                                                                                                    | counts functions by line                                                                                                          |
| Istanbul               | LCOV      | `FNF` and `FNH` are exactly the count by name                                                           | two functions that begin on one line are two                                                                                                                                                                                                                         | counts functions by name and line                                                                                                 |
| lcov 2                 | LCOV      | `FNL` and `FNA` lines                                                                                   | names a function by an index                                                                                                                                                                                                                                         | reads them like `FN` and `FNDA`                                                                                                   |
| coverlet               | Cobertura | the rate is, digit for digit, the binary fraction of its percentage cut to two decimals                 | `0.5832999999999999` for 7 of 12                                                                                                                                                                                                                                     | reads 58.33                                                                                                                       |
| Istanbul, older        | Cobertura | `NaN` as a rate                                                                                         | 0 divided by 0, and only that                                                                                                                                                                                                                                        | no rate and no figure                                                                                                             |
| gcovr                  | Cobertura | the DTD named by its address in Cobertura's repository                                                  | nothing differs                                                                                                                                                                                                                                                      | accepts that one address and never fetches it                                                                                     |
| coverage.py before 6.5 | JSON      | `meta.version`                                                                                          | a file counts its branches and lists none                                                                                                                                                                                                                            | reads them as totals that must fit the report's totals; shards join their lines and leave the branches out                        |
| coverage.py            | JSON      | the summary of a file counts as many more branches taken as it counts more branches than the file lists | `# pragma: no branch`: a branch that cannot be taken counts as taken and is in no list                                                                                                                                                                               | reads the branches of the summary as totals that must fit the report's totals; shards join their lines and leave the branches out |
| coverage.py up to 7.13 | JSON      | `meta.version`                                                                                          | the docstring of a module and of each class ran and is no statement, so more lines ran than the summary counts; the missing lines are all of them                                                                                                                    | the lines of the summary are the figure, as totals; shards cannot be merged                                                       |
| gocover-cobertura      | Cobertura | nothing needed                                                                                          | every line a block of Go touches is a line                                                                                                                                                                                                                           | reads lines; Go's own profile gives statements                                                                                    |
| Go with `-coverpkg`    | profile   | nothing needed                                                                                          | every block once for each package's tests                                                                                                                                                                                                                            | a block named again is the same block                                                                                             |
| Kotlin with JaCoCo     | JaCoCo    | nothing needed                                                                                          | a default argument is a method of its own                                                                                                                                                                                                                            | counts it, as JaCoCo does                                                                                                         |

Nothing differs in the Cobertura reports of PHPUnit, Istanbul, SimpleCov and cargo-llvm-cov,
the LCOV files of Deno, Dart and coverage.py, the aggregated JaCoCo report of Gradle, and
coverage.py's combined parallel data with `# pragma: no cover`.

- How often a line, a branch or a block ran may be a number of twenty digits. Only whether it
  ran matters.
- A function of LCOV is its name and its line: one name that begins on two lines is two
  functions, and its hit counts belong to them in the order of the file.
- Two shards that name the functions of one source file in two ways, by line and by name, are
  refused together.
- `gcovr --jacoco` names its lines without saying which of them ran, so its totals cannot be
  checked. The report is refused, with the advice to use gcovr's Cobertura report.
- Deno (1.46 and 2.9) leaves functions without a name out of its report.
- Not tried on a real file: llvm-cov on C, C++ or Swift, whose names prove nothing, so a record
  that counts more lines than it names is refused there; llvm-cov with branch coverage;
  Flutter; and Istanbul's `NaN`, which Vitest 5 no longer writes.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
