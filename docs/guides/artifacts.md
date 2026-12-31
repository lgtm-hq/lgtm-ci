# Artifact names

<!-- Begin guidance -->

GitHub keeps two artifacts when a name is uploaded twice in a run, although
`actions/upload-artifact` promises `409 Conflict`, and a download by name takes
one of them without a word. Every artifact upload in a reusable workflow
therefore sets `overwrite: true`, so that a job that runs again leaves its latest
one. Only the test records do it another way, see
[below](#calling-a-language-test-reusable-twice-in-one-run-1091).

Report-style convenience artifacts (link reports, validation reports, audit
comment payloads, test-summary coverage payloads, debug Playwright/TAP output)
additionally upload with `continue-on-error: true` and warn, so a storage hiccup
never reddens a job whose actual verdict is green. Artifacts that are a job's
verdict or a downstream job's required input (build outputs, dists, per-matrix
result summaries, Pages coverage bundles, merged reports) keep hard failure.

Sibling reusables that a caller can run in the same run use **distinct default
artifact names**, and expose an input so a caller running one workflow twice can
disambiguate further:

<!-- markdownlint-disable MD013 -->

| Workflow                           | Input                       | Default                      |
| ---------------------------------- | --------------------------- | ---------------------------- |
| `reusable-link-check.yml`          | `link-report-artifact-name` | `lychee-report`              |
| `reusable-site-quality.yml`        | `link-report-artifact-name` | `site-lychee-report`         |
| `reusable-site-quality.yml`        | `artifact-prefix`           | `site-tests`                 |
| `reusable-test-e2e-playwright.yml` | `report-artifact-name`      | `playwright-report-<run_id>` |
| `reusable-test-e2e.yml`            | `report-artifact-name`      | `e2e-report-<run_id>`        |
| `reusable-coverage.yml`            | `coverage-artifact-name`    | `coverage-report`            |

<!-- markdownlint-enable MD013 -->

`pages-coverage-artifact-name` still defaults to `coverage-html` on **both**
`reusable-test-node.yml` and `reusable-test-node-custom.yml`, because that name
is baked into consumers' Pages bundles. A caller that enables
`upload-pages-coverage-html` on both in one run must override one of them.

## Calling a language test reusable twice in one run (#1091)

`overwrite: true` is a rerun safeguard for one logical producer, never a
substitute for namespace isolation (#728, #752). Before #1091 the language
test reusables uploaded flat names, so a caller invoking one of them twice in
a run (two packages, two coverage formats, two Python versions as separate
calls) silently kept only the second call's coverage: the run stayed green and
the summary comment reported whichever leg finished last. They now take the
same `artifact-prefix` input as `reusable-test-e2e-matrix.yml`
(`[A-Za-z0-9_.]+`, validated by `scripts/ci/actions/validate-artifact-prefix.sh`
before any upload uses it: in an upstream job, or as the first step of the
uploading job on `reusable-test-shell.yml`'s single-job path), and every
coverage and result upload name, every download glob, the availability wait
from #803 and the summary-comment handoff are built from it:

<!-- markdownlint-disable MD013 -->

| Workflow                        | Default prefix | Artifacts (`<p>` = prefix)                                                                                               |
| ------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `reusable-test-python.yml`      | `python`       | `<p>-coverage`, `<p>-results-<version>`                                                                                  |
| `reusable-test-node.yml`        | `node`         | `<p>-coverage-<version>`, `<p>-results-<version>`, `<p>-build-<version>`                                                 |
| `reusable-test-node-custom.yml` | `node_custom`  | `<p>-results-<version>`                                                                                                  |
| `reusable-rust-test.yml`        | `rust`         | `<p>-results-<toolchain>`                                                                                                |
| `reusable-test-shell.yml`       | `shell`        | `<p>-results-tests`, `<p>-test-results`, `<p>-coverage`; sharded: `<p>-{test-results,coverage}-<comment-marker>-shard-N` |

<!-- markdownlint-enable MD013 -->

The defaults are the language words, so a caller that invokes a reusable once
keeps today's artifact names byte-for-byte. The one rename is
`reusable-test-node-custom.yml`: its default coverage payload is now
`node_custom-coverage` (was `node-custom-coverage`), because `-` is the
reserved separator between the prefix and the rest of the name. A caller that
invokes the same reusable twice in one run must give the second call its own
prefix:

```yaml
jobs:
  backend:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      # actions: read — the aggregate job's artifact-availability wait (#803)
      actions: read
      contents: read
      pull-requests: write
    with:
      working-directory: backend
      coverage: true
      upload-coverage: true
      artifact-prefix: backend # backend-coverage, backend-results-3.12
  worker:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-python.yml@<sha>
    permissions:
      actions: read
      contents: read
      pull-requests: write
    with:
      working-directory: worker
      coverage: true
      upload-coverage: true
      artifact-prefix: worker # worker-coverage, worker-results-3.12
```

Two calls that keep the same prefix share names. For the test records that is an error: both
results stay, and every job that collects them finds two with one name and is red, also after a re-run
([which results count](../contract/results-v2-accepted.md)). Two calls with one name are only certain
to be found when both leave a result in the same attempt. Give each call its own name, or set
`results-expected-count`. The other artifacts are replaced without a word: isolation
is only as good as the prefixes the caller passes. `pages-coverage-artifact-name`
is not derived from the prefix (its default is a published Pages contract, see
above) and stays a per-call input of its own.

`reusable-test-python-publish.yml` and `reusable-test-node-publish.yml` are
consumers of these artifacts in a separate caller job
(`reusable-test-python-publish.yml` downloads `<artifact-prefix>-coverage`;
`reusable-test-node-publish.yml` downloads `<artifact-prefix>-coverage-*`). They
take
the same `artifact-prefix` input with the same defaults; a caller that sets it
on the test call must pass the same value to the matching publish call.

`tests/bats/integration/test_reusable_artifact_names.bats` asserts, per step
block, that every upload name and download glob in these workflows is built
from the input, that an upstream job validates it, that the default prefix
reproduces the pre-#1091 names, and that two distinct prefixes are mutually
invisible to each other's download globs.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-coverage`](../reference/reusable-coverage.md)
- [`reusable-link-check`](../reference/reusable-link-check.md)
- [`reusable-rust-test`](../reference/reusable-rust-test.md)
- [`reusable-site-quality`](../reference/reusable-site-quality.md)
- [`reusable-test-e2e`](../reference/reusable-test-e2e.md)
- [`reusable-test-e2e-matrix`](../reference/reusable-test-e2e-matrix.md)
- [`reusable-test-e2e-playwright`](../reference/reusable-test-e2e-playwright.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)
- [`reusable-test-node-custom`](../reference/reusable-test-node-custom.md)
- [`reusable-test-node-publish`](../reference/reusable-test-node-publish.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)
- [`reusable-test-python-publish`](../reference/reusable-test-python-publish.md)
- [`reusable-test-shell`](../reference/reusable-test-shell.md)

[Back to Reusable Workflows](../reusable-workflows.md)
