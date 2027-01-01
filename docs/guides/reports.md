# A site with reports

<!-- Begin guidance -->

```yaml
deploy-site:
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-deploy-site-with-reports.yml@<sha>
  permissions:
    contents: read
    pages: write
    id-token: write
    actions: read # finds and downloads the reports
  with:
    site-root: apps/site/dist
    build-command: bun run build
    package-manager: bun
    bundle-manifest: examples/bundle-manifest-turbo-themes.json
    commit-sha: ${{ github.event.workflow_run.head_sha }}
    fallback-ref: main
```

**A small project** publishes its coverage with the results of the same run. This is a job of the
workflow that runs the tests, and it needs no manifest file and no site:

```yaml
coverage-page:
  # test runs reusable-test-python.yml with coverage: true,
  # coverage-format: html, upload-coverage: true
  needs: test
  if: github.ref == 'refs/heads/main' && github.event_name == 'push'
  uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-deploy-site-with-reports.yml@<sha>
  permissions:
    contents: read
    pages: write
    id-token: write
    actions: read
  with:
    site-root: report-site # a folder of its own: everything in it goes online
    bundle-manifest: '{"strict": true, "bundles": [{"artifact": "python-coverage", "dest": "coverage"}]}'
```

**Take a `site-root` that your repository does not have** when reports are all you publish. Files that
are in the folder already go online with them, and the default is `dist`.

The Node.js report is `node-coverage-<version>`, and its pages are in the folder `coverage` of it.
The pages show your source code; [who can read the site](../pages-publishing.md#who-can-read-the-site)
says what happens in a private repository.

The workflow refuses, before its checkout, a trigger that is not `push`,
`workflow_dispatch`, `schedule` or a `workflow_run` from this repository
started by one of those; see
[Triggers the deployer accepts](../pages-publishing.md#triggers-the-deployer-accepts).
See [pages-publishing.md](../pages-publishing.md) for manifest schema, egress
allowlist, and `workflow_run` caller patterns.

See [python-release-publish.md](../python-release-publish.md) for a full production
tag-push layout (quality, SBOM, split publish, release assets).

## Artifact download preview comment (`reusable-publish-artifact-preview.yml`)

Posts (or updates) one **sticky PR comment** with a direct **download link** to a
named build artifact, optionally prefixed with a short build summary. Use it when
a PR uploads an artifact (a generated static site, a rendered report, a built
bundle) and reviewers want to grab it in one click instead of hunting through the
run page.

The link is the `artifact-url` output of `actions/upload-artifact` v4+
(`https://github.com/<owner>/<repo>/actions/runs/<run_id>/artifacts/<artifact_id>`).

> **Constraint (honest):** the link downloads a **`.zip`** and requires the viewer
> to be **signed in to GitHub with access to the repository**. It is a reviewer
> convenience, not a public preview URL.

Re-running on the same PR **updates** the existing comment (marker upsert — no
duplicates). A missing/empty `artifact-url` degrades gracefully: a warning is
emitted, and a comment of an earlier run says that this run has no preview
([when the problem is gone](comment-history.md#when-the-problem-is-gone)).
Fork PRs are skipped (they cannot receive workflow comments).

```yaml
jobs:
  build-site:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    outputs:
      artifact-url: ${{ steps.upload.outputs.artifact-url }}
    steps:
      # ... build the site into ./dist ...
      - id: upload
        uses: actions/upload-artifact@<sha> # v4+
        with:
          name: site-preview
          path: dist

  preview-comment:
    needs: build-site
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-artifact-preview.yml@<sha>
    permissions:
      contents: read
      pull-requests: write
    with:
      artifact-name: site-preview
      artifact-url: ${{ needs.build-site.outputs.artifact-url }}
      marker: site-preview
      summary: "Rendered landing site from this PR's formulae."
```

<!-- markdownlint-disable MD013 -- input reference table -->

| Input                   | Purpose                                                     |
| ----------------------- | ----------------------------------------------------------- |
| `artifact-name`         | Name shown in the "⬇ Download …" link text                  |
| `artifact-url`          | `upload-artifact` v4 `artifact-url` output (empty degrades) |
| `marker`                | Sticky-comment upsert identity                              |
| `summary`               | Inline markdown prepended to the comment                    |
| `summary-file`          | Markdown file (wins over `summary` when non-empty)          |
| `title`                 | Comment heading                                             |
| `upstream-result`       | `success`/`failure`/`cancelled`/`skipped` status line       |
| `job-name`              | Job display name                                            |
| `comment-history`       | Keep earlier runs in a "Previous runs" archive (#1346)      |
| `comment-history-limit` | Earlier runs kept (`0` = unlimited within the size budget)  |

<!-- markdownlint-enable MD013 -->

Plus the standard contract inputs (`tooling-ref`, `egress-policy`,
`egress-preset`, `allowed-endpoints`, `allowed-endpoints-mode`, `runner-image`,
`timeout-minutes`). Unlike `reusable-publish-artifact-report.yml` (which posts
the **contents** of a markdown file from inside a downloaded artifact), this
workflow does not download the artifact — it only links to it.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-deploy-site-with-reports`](../reference/reusable-deploy-site-with-reports.md)
- [`reusable-publish-artifact-preview`](../reference/reusable-publish-artifact-preview.md)
- [`reusable-publish-artifact-report`](../reference/reusable-publish-artifact-report.md)
- [`reusable-test-python`](../reference/reusable-test-python.md)

[Back to Reusable Workflows](../reusable-workflows.md)
