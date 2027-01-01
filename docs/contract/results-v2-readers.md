# Readers of test results for the record (#2123)

<!-- Begin guidance -->

A reader turns a tool's own result file into the tests of
[the record of a test run](results-v2.md). It counts the test cases itself and uses the
file's own totals only as a check. A file that contradicts itself is refused with its name and
the reason.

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
the same folder (`coverage_read.py`).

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
totals of shards overlap. What is joined depends on the format alone, never on what a single
file seems to prove:

- **LCOV and Cobertura: lines.** A line has its number. A branch or a function there is a
  counter that the tool made up for that one file, so across files both are always left out.
- **JSON of coverage.py, Istanbul and c8, and Go's profile: what their maps identify.** A branch
  of coverage.py is the two lines it joins, a counter of Istanbul is its place in the map of
  the same file, and a block of Go is its place in the source. A metric is left out where a
  file only counts it, where a file does not measure it, and where two files map one source
  file differently. Nothing is guessed.
- **Every other format is refused together:** a summary of Istanbul holds totals only, and a
  JaCoCo report does not say which module a package is in.

### What is shown, and what a threshold gives

One file keeps everything its tool states. This table is the whole rule for the rest, and
`tests/python/test_report_coverage_rule.py` reads it from this page.

| Format                              | Files                                        | Lines    | Branches | Functions | Statements | Lines and branches |
| ----------------------------------- | -------------------------------------------- | -------- | -------- | --------- | ---------- | ------------------ |
| LCOV                                | one                                          | shown    | shown    | shown     | never      | never              |
| LCOV                                | several                                      | joined   | left out | left out  | never      | never              |
| LCOV                                | several, one counts more lines than it names | refused  | refused  | refused   | refused    | refused            |
| Cobertura XML                       | one                                          | shown    | shown    | never     | never      | never              |
| Cobertura XML                       | several                                      | joined   | left out | never     | never      | never              |
| Cobertura XML                       | several, one counts more lines than it names | refused  | refused  | refused   | refused    | refused            |
| coverage.py JSON                    | one                                          | shown    | shown    | never     | never      | shown              |
| coverage.py JSON                    | several                                      | joined   | joined   | never     | never      | joined             |
| coverage.py JSON                    | several, one does not measure branches       | joined   | left out | never     | never      | left out           |
| coverage.py JSON                    | several, one only counts its branches        | joined   | left out | never     | never      | left out           |
| coverage.py JSON                    | several, one only counts its lines           | left out | joined   | never     | never      | left out           |
| Istanbul or c8, coverage-final.json | one                                          | shown    | shown    | shown     | shown      | never              |
| Istanbul or c8, coverage-final.json | several                                      | joined   | joined   | joined    | joined     | never              |
| Istanbul or c8, coverage-final.json | several, branch maps of a file differ        | joined   | left out | joined    | joined     | never              |
| Istanbul or c8, coverage-final.json | several, all maps of a file differ           | refused  | refused  | refused   | refused    | refused            |
| Istanbul, coverage-summary.json     | one                                          | shown    | shown    | shown     | shown      | never              |
| Istanbul, coverage-summary.json     | several                                      | refused  | refused  | refused   | refused    | refused            |
| Go cover profile                    | one                                          | never    | never    | never     | shown      | never              |
| Go cover profile                    | several                                      | never    | never    | never     | joined     | never              |
| JaCoCo XML                          | one                                          | shown    | shown    | shown     | never      | never              |
| JaCoCo XML                          | several                                      | refused  | refused  | refused   | refused    | refused            |

| Word     | The report shows                                  | A threshold on it          | With `ONLY_MEASURED` |
| -------- | ------------------------------------------------- | -------------------------- | -------------------- |
| shown    | the figure the tool states                        | met or missed              | the same             |
| joined   | the figure counted over all files, unit by unit   | met or missed              | the same             |
| left out | no figure, and one sentence that says so          | not measured, which blocks | the same             |
| never    | no figure: the format has none                    | not measured, which blocks | no threshold         |
| refused  | no figure: the files are refused, with the reason | not measured, which blocks | the same             |

- **A threshold never moves and never disappears.** `COVERAGE_THRESHOLD` is for the last column
  wherever that is not `never`, and for the lines otherwise. Where its figure is left out it is
  not measured; it does not go to the lines instead. `ONLY_MEASURED` takes away a threshold
  only where the files were read and their tool never reports that figure.
- **A file may hold less than its format can:** LCOV without `BRDA`, coverage.py without branch
  coverage. What a file does not hold is `never` for it. A metric that one of several files
  says it did not measure is left out, also where another file looked for it and found none:
  "none found" is a result, "not measured" is not.
- **llvm-cov sums lines and branches over functions,** so `LF`, `LH`, `BRF` and `BRH` of a Rust,
  C, C++ or Swift report can be larger or smaller than what it names. One report keeps those
  counts: they are the figure of `cargo llvm-cov report`. No file says how they come about.
  Several such reports are therefore joined by their lines only where the totals of each equal
  what it names. Otherwise merge the raw profiles with cargo llvm-cov and export once.
- **coverlet and ReportGenerator count a source file once for each assembly** it is compiled
  into, and so does the report, in LCOV and in Cobertura. Several such files are refused
  together, because a line of them has no place of its own. Let coverlet merge the runs
  (`MergeWith`), or give all its reports to ReportGenerator at once. Two exports of coverlet that
  were put into one LCOV file look like one export and are added up. Two of ReportGenerator are
  refused.
- **Code may have none of a metric.** 0 of 0 where the tool says so is shown as "none in this
  code", and a threshold on it is met.
- **Left out is said once,** in one sentence that names the metrics and what to hand in
  instead: the tool's own merge, as `c8 report` on the raw V8 files of all shards, `nyc merge`,
  `coverage combine` or cargo llvm-cov on the raw profiles. Where nothing is left to join, the
  files are refused with that reason.
- **A threshold is shown with at most two decimals,** cut and never rounded, and with `…` where
  digits were cut. It is compared as it was given.
- **The version of the tool is named where the files give it** and all of them give the same
  one. Where they differ, the report says which versions the shards ran.
- **A file that no test loaded gives way.** c8 with `--all` lists such a file with a function
  and a branch that stand for the whole file, marked `all`. Where another shard loaded the
  file, the listed one is taken away before anything else is looked at: its place, its maps
  and its counts. Where no shard loaded it, it counts as not run.
- JaCoCo's instructions and Go's blocks follow their row; no threshold can be set on
  instructions.

A source file is the same in two files exactly when both paths lead to the same place below
the workspace. That is decided once, on the worker that wrote the file (`coverage_paths.py`):
it knows its workspace and whether a backslash separates folders there. Before a coverage file
is read or leaves its worker, every path in it is written anew:

- **A path into the workspace becomes the path from the workspace,** with `/` between folders.
  The job that joins the files compares these and never looks at its own workspace.
- **Every other path stays one that visibly leads elsewhere:** it starts at a root, at a drive
  or at a share of a network, or it climbs out with `..`. Such a file is the same in two files
  only where every file names it by the same text; else the files are refused, and neither a
  reason nor a report prints the path.
- **The text of a name is kept.** `src` and the same name with a space after it are two
  folders, and LCOV's `SF:` is read to the end of its line.
- **A name alone is not a file.** A Cobertura report names its files below a source folder.
  Folder and name are read together, and only then is `..` taken away: `../util.js` below
  `a/tests` is `a/util.js`. A report with several source folders cannot say below which one a
  name is, so it is no shard.
- **LCOV and coverage.py's JSON give a name and no folder.** A tool that ran inside a package
  must write its names from the workspace, or its reports are handed in one by one.

| Format                                 | Recognised by                       | Metrics it can hold                                         |
| -------------------------------------- | ----------------------------------- | ----------------------------------------------------------- |
| LCOV tracefile                         | text that starts `TN:` or `SF:`     | lines, branches, functions                                  |
| Go cover profile                       | text that starts `mode:`            | statements                                                  |
| coverage.py JSON                       | JSON with `meta` and `totals`       | lines; with branch coverage branches and lines and branches |
| Istanbul, `coverage-final.json`        | JSON with a `statementMap` per file | lines, branches, functions, statements                      |
| Istanbul, `coverage-summary.json`      | JSON with figures under `total`     | lines, branches, functions, statements                      |
| Cobertura XML (coverage.py, kcov, ...) | XML with the root `<coverage>`      | lines, branches                                             |
| JaCoCo XML                             | XML with the root `<report>`        | lines, branches, functions, instructions                    |

- Istanbul's full report has no lines of its own. A line is counted as Istanbul counts it: where
  a statement starts, covered when one of these statements ran.
- Cobertura gives branches as a count per line, and JaCoCo gives instructions and branches so.
  A count does not say which branch ran.
- kcov writes 0 branches of 0 with a rate of 1 into Cobertura. That is no figure: for kcov
  branches are `never`.
- llvm-cov's JSON and Clover are not read yet. They are named in the reason.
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
  `LINE` counter stands for them.
- Cobertura: a line that several classes list is one line of its source file. A root that counts
  it more than once is refused.
- Cobertura: a root with a rate and neither counts nor lines keeps a rate between 0 and 1 as the
  only figure. A rate of exactly 0 or 1 is what tools write for no code and is no figure.
- A total that holds a metric without the lines to check it is refused: a Cobertura or JaCoCo
  report of totals alone cannot be told from a damaged one.
- Cobertura: a `<class>` inside a `<class>` is refused, because its lines could belong to either.

### Where a real tool counts differently

The readers are tried on real files of the tools below (`tests/fixtures/runners` and
`tests/fixtures/coverage-real`), each with figures counted by hand. An allowance has three parts:
the tool, what in the file proves that tool, and the exact range its way of counting can give.
Outside that range the file is refused, and the damage run changes files inside these ranges on
purpose.

| Tool                            | Format    | What proves it                                                                                                                                                                                                          | What its way of counting can give                                                                                                                                                                                                          | What the reader does                                                                                                                                          |
| ------------------------------- | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| llvm-cov                        | LCOV      | the order of its lines: `FN`, `FNDA`, `FNF`, `FNH`, `DA`, `BRDA`, `BRF`, `BRH`, `LF`, `LH`, and no `TN`. geninfo of lcov 1 can write that order too; the order of its first record, which has a `TN`, tells it apart    | `LF` and `LH` are sums over functions; of the copies of a generic function the largest number counts. A function has a line at least, and at most those from where it begins to the last one named. A line ran only in a function that ran | `LF` and `LH` stand as the tool's own figure; several such files join their lines only where the totals of each equal its lines                               |
| llvm-cov                        | LCOV      | the order of its lines: `FN`, `FNDA`, `FNF`, `FNH`, `DA`, `BRDA`, `BRF`, `BRH`, `LF`, `LH`, and no `TN`. geninfo of lcov 1 can write that order too; the order of its first record, which has a `TN`, tells it apart    | `BRF` and `BRH` are such sums too. All branches of a macro call are named once, so only this is certain: none ran if none of those named did                                                                                               | `BRF` and `BRH` stand, and are not joined                                                                                                                     |
| llvm-cov                        | LCOV      | that order, or a function name as rustc writes it                                                                                                                                                                       | functions by line and column: on each line at least one and at most its names, those that ran and the others apart                                                                                                                         | `FNF` and `FNH` stand                                                                                                                                         |
| llvm-cov, lcov 2                | LCOV      | `FNF` and `FNH` are exactly the count by line                                                                                                                                                                           | the names that begin on one line are one function                                                                                                                                                                                          | counts functions by line                                                                                                                                      |
| Istanbul                        | LCOV      | `FNF` and `FNH` are exactly the count by name                                                                                                                                                                           | two functions that begin on one line are two                                                                                                                                                                                               | counts functions by name and line                                                                                                                             |
| cargo-tarpaulin                 | LCOV      | `FNF` without `FNH`; it is the number of `FN` lines, and each name has its `FNDA`                                                                                                                                       | it never says how many functions ran                                                                                                                                                                                                       | counts the functions by name                                                                                                                                  |
| lcov 2                          | LCOV      | `FNL` and `FNA` lines                                                                                                                                                                                                   | names a function by an index                                                                                                                                                                                                               | reads them like `FN` and `FNDA`                                                                                                                               |
| Istanbul: Jest, Vitest, nyc, c8 | Cobertura | `version="0.1"`, which it always writes                                                                                                                                                                                 | a line is named where a statement begins, and the root counts all branches, also those on other lines. So the root has as many branches or more, of those that were taken and of the others                                                | `branches-covered` and `branches-valid` stand                                                                                                                 |
| coverlet                        | Cobertura | the rate is, digit for digit, the binary fraction of its percentage cut to two decimals                                                                                                                                 | `0.5832999999999999` for 7 of 12. It calculates in binary before it cuts, so 57 of 100 become 56.99                                                                                                                                        | reads 58.33. Where the binary cut is below the exact one the counts decide: 57 of 100 meet a threshold of 57, which coverlet itself fails                     |
| coverlet                        | Cobertura | `True` and `False` in the `branch` of its lines, which Microsoft's dotnet-coverage writes as well                                                                                                                       | a method without lines is left out and its branches are counted; a source file counts once for each assembly it is in                                                                                                                      | the root's counts stand, where every line of every class and as many branches or more give them                                                               |
| coverlet                        | LCOV      | a record without `TN` whose last six lines are `LF`, `LH`, `BRF`, `BRH`, `FNF`, `FNH` in this order                                                                                                                     | one record for a source file in each assembly, and its total is the sum of all records. Branches of a method without lines are counted and not named. A function ran when any of its lines did                                             | adds the records up, as coverlet does, so LCOV and Cobertura of one run say the same                                                                          |
| ReportGenerator                 | Cobertura | `version="0"`, and a root that begins with `line-rate`, `branch-rate`, `lines-covered`                                                                                                                                  | a source file counts once for each class and assembly it is in. The root and the packages also count branches on lines that nobody measured, and no such line is written                                                                   | the root's lines stand, as for coverlet. It may have more branches than the lines only where the rate of a package shows it, or where the rate stays the same |
| ReportGenerator                 | LCOV      | one `TN` at the top of the export; in every record `FN`, `FNDA`, `FNF`, `FNH`, `BRDA`, `BRF`, `BRH`, `DA`, `LH`, `LF`; the hits of a function are those of its first line; the branches are numbered through the export | one record for each class and file, and its total is the sum of all records. A function ran when any of its lines did and it was not reported as never called, so at most those ran that begin before the last line that ran               | adds the lines of a source file whose records name a line twice, as in two assemblies; lines of two classes stay as they are listed. `FNH` stands             |
| Istanbul, older                 | Cobertura | `NaN` as a rate                                                                                                                                                                                                         | 0 divided by 0, and only that                                                                                                                                                                                                              | no rate and no figure                                                                                                                                         |
| gcovr                           | Cobertura | the DTD named by its address in Cobertura's repository                                                                                                                                                                  | nothing differs                                                                                                                                                                                                                            | accepts that one address and never fetches it                                                                                                                 |
| coverage.py before 6.5          | JSON      | `meta.version`                                                                                                                                                                                                          | a file counts its branches and lists none                                                                                                                                                                                                  | reads them as totals that must fit the report's totals                                                                                                        |
| coverage.py                     | JSON      | the summary of a file counts as many more branches taken as it counts more branches than the file lists                                                                                                                 | `# pragma: no branch`: a branch that cannot be taken counts as taken and is in no list                                                                                                                                                     | reads the branches of the summary as totals that must fit the report's totals                                                                                 |
| coverage.py up to 7.13          | JSON      | `meta.version`                                                                                                                                                                                                          | the docstring of a module and of each class ran and is no statement, so more lines ran than the summary counts; the missing lines are all of them                                                                                          | the lines of the summary are the figure, as totals                                                                                                            |
| gocover-cobertura               | Cobertura | the rate and the quotient are the same number in 32 bits                                                                                                                                                                | `0.90987533` for 3796 of 4172, which is 0.90987535                                                                                                                                                                                         | takes the counts                                                                                                                                              |
| gocover-cobertura               | Cobertura | nothing needed                                                                                                                                                                                                          | every line a block of Go touches is a line                                                                                                                                                                                                 | reads lines; Go's own profile gives statements                                                                                                                |
| Go with `-coverpkg`             | profile   | nothing needed                                                                                                                                                                                                          | every block once for each package's tests                                                                                                                                                                                                  | a block named again is the same block                                                                                                                         |
| Kotlin with JaCoCo              | JaCoCo    | nothing needed                                                                                                                                                                                                          | a default argument is a method of its own                                                                                                                                                                                                  | counts it, as JaCoCo does                                                                                                                                     |

Nothing differs in the Cobertura reports of PHPUnit, SimpleCov, cargo-tarpaulin and cargo-llvm-cov,
the LCOV files of Deno, Dart and coverage.py, the aggregated JaCoCo report of Gradle, and
coverage.py's combined parallel data with `# pragma: no cover`.

- How often a line, a branch or a block ran may be a number of twenty digits. Only whether it
  ran matters.
- A function of LCOV is its name and its line: one name that begins on two lines is two
  functions, and its hit counts belong to them in the order of the file.
- One file that counts the functions of one source file in two ways, by line in one record
  and by name in another, is refused.
- `gcovr --jacoco` names its lines without saying which of them ran, so its totals cannot be
  checked. The report is refused, with the advice to use gcovr's Cobertura report.
- Deno (1.46 and 2.9) leaves functions without a name out of its report.
- Not tried on a real file: Rust with branch coverage, which needs a nightly compiler; Flutter;
  and Istanbul's `NaN`, which Vitest 5 no longer writes.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

[Back to Reusable Workflow Contract](../workflow-contract.md)
