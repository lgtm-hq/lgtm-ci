# Real result files for the readers of test reports

Files for `scripts/ci/lib/report/readers` (#2123). Every one was written by the real tool; only
the work folder, the home folder and the host name were replaced. They hold what
[tests/fixtures/runners](../runners/README.md) does not have.

- `samples/`: one run per tool with what is hard to read: a retry, two tests with one name, a
  broken set-up, a file that does not load, nested suites. `tests/helpers/report_samples.py` holds
  what each tool said about the run in its own terminal output.
