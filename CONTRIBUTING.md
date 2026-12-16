# Contributing to lgtm-ci

Follow the [organization contribution guide](https://github.com/lgtm-hq/.github/blob/main/CONTRIBUTING.md)
and the [local development instructions](docs/README.md#development).

## Workflow documentation

Run `uv sync --extra dev --extra test` before using `uv run`.
Edit `on.workflow_call` in the workflow for inputs, secrets and outputs.
Write caller guidance under [guides](docs/guides/) and shared behavior under
[contract](docs/contract/). Edit only the text between the guidance markers.
Start a new topic with one Markdown title and name the relevant workflows in
the prose or examples. The renderer adds links in both directions.

Run `uv run python scripts/ci/docs/render_workflows.py --write` and commit
the pages together with their sources. The Doc Pins job runs the same command
with `--check` and rejects stale output or pages over 400 lines.

## Python test baseline

Python tests are pytest functions that assert with `assertpy` and say in a
one-line docstring what they prove, enforced by the `🧪 Test Standard` CI job
(`scripts/ci/quality/validate_test_standard.py`). The bare-`assert` rule covers
every file under `tests/` except `tests/fixtures/`, helpers and `conftest.py`
included. Test files that predate the check are listed, with a count per file
and rule, in `scripts/ci/quality/test-standard-baseline.txt` until #1625
converts them. That file only shrinks: on a pull request or merge group the
job also compares it with the copy in `HEAD^1`, the base the merge commit was
built on, and fails on a new line or a raised count; a push skips the
comparison. The job reads that commit from the checkout, so the caller passes
`fetch-depth: 2` to `reusable-validate.yml`. With the default depth of 1 the
script fetches the commit itself, which fails in a private repository because
the checkout does not persist credentials.
