# GitHub Pages Publishing

lgtm-ci uses a single deployment model: **GitHub Actions OIDC** via
`actions/configure-pages`, `actions/upload-pages-artifact`, and
`actions/deploy-pages`. Third-party branch-push actions (for example
`peaceiris/actions-gh-pages`) are not supported and are blocked by org policy.

## Model A vs Model B

<!-- Wide table kept to compare the two Pages deployment models side by side. -->
<!-- markdownlint-disable MD013 -->

| Model                  | Use when                          | Entry point                         |
| ---------------------- | --------------------------------- | ----------------------------------- |
| **A — report subtree** | Single-report repos (py-lintro)   | `publish-test-results`              |
| **B — bundled site**   | Docs site + CI HTML on one origin | `reusable-deploy-site-with-reports` |

<!-- markdownlint-enable MD013 -->

**Model A** uploads one subtree (`python/`, `vitest/`, …) per job. Each deploy
replaces the **entire** published site.

**Model B** builds (or reuses) a static site tree, downloads HTML artifacts from
other workflows via a manifest, copies them into configured destinations under
`site-root`, then deploys once. Prefer Model B over parallel Model A publishers
when you need `/coverage/`, `/playwright/`, and a docs site on one `github.io`
origin.

Issue [#225](https://github.com/lgtm-hq/lgtm-ci/issues/225) (merge existing live
site on deploy) is a fallback for legacy multi-publisher Model A setups. New
monorepos should use Model B ([#226](https://github.com/lgtm-hq/lgtm-ci/issues/226))
instead.

## Entry points

<!-- Wide table kept to compare page-publishing entry points and output paths. -->
<!-- markdownlint-disable MD013 -->

| Workflow / action                     | Content                            | `target-dir` / `site-root`  |
| ------------------------------------- | ---------------------------------- | --------------------------- |
| `publish-test-results`                | Coverage, badges, test HTML        | configurable (`target-dir`) |
| `reusable-publish-test-results-pages` | A report artifact from another job | `pages-target-dir`          |
| `reusable-deploy-pages` (deploy-only) | Caller-built static sites          | caller-uploaded artifact    |
| `reusable-deploy-site-with-reports`   | Site + CI HTML bundles             | `site-root`                 |

<!-- markdownlint-enable MD013 -->

Typical `publish-test-results` directories include `python`, `vitest`,
`coverage`, and `playwright`.

Typical Model B destinations include `coverage`, `playwright`, `lighthouse`,
`playwright-examples`, and language-specific coverage folders.

Both paths upload a **full site artifact** per deployment. Each deploy replaces
the entire published site with that artifact.

## Who can read the site

A repository that is not public can have a site that everybody reads: on GitHub's Pro and Team
plans it always is. So `reusable-deploy-pages` asks GitHub as the last thing before it publishes
(#2175):

| Repository          | Site                           | What happens                                         |
| ------------------- | ------------------------------ | ---------------------------------------------------- |
| public              | public                         | it is published, as always                           |
| private or internal | only for people with access    | it is published                                      |
| private or internal | public, or GitHub does not say | it stops, until the call has `confirm-public: pages` |

Only a clear "not public" from GitHub counts as such. No answer, or no site yet, stops too, each
with a message of its own. Whether the repository is public is asked as well, on every attempt and
up to three times within half a minute: what the run was told when it began can be old. So while
GitHub's API is down **a public site is not published either**; run the job again later. With
`confirm-public: pages` it goes out without that answer, because anyone may read it then, and so does
a site that GitHub calls limited to people with access.

Two gaps remain. GitHub can change who reads a site in the seconds between the answer and the
deployment; the message after it asks again and warns. And a run that is pinned to a version before
v0.136.0 has no safeguard, also when it is started again.

**Only events that need write access publish:** `push`, `workflow_dispatch`, `schedule`, `release`,
`create`, `delete`, `repository_dispatch`, `registry_package`, `page_build`, `public`,
`branch_protection_rule`, and `workflow_run` after one of them in this repository. Any other stops
with `deploy trigger refused`, because a pull request or a comment can cause it. So does
`deployment`: a preview service makes one for the commit of a pull request. The workflow that also
builds takes [fewer](#triggers-the-deployer-accepts).

**On a pull request** the same workflow looks and publishes nothing. It says what is on the site,
who will be able to read it and where the built site can be downloaded, and it is red there
already when the confirmation is missing. The action `deploy-pages` uploads an ordinary ZIP for 7
days then. Call the workflow without an `if:` for that. GitHub compares the rights of every job
with those of the call when a run starts, so the call keeps `pages: write` and `id-token: write`;
the job that runs on a pull request has neither.

`reusable-deploy-site-with-reports` publishes through this workflow, so all of this holds for it
too, and `confirm-public` is an input of it. It refuses a pull request before it builds anything.

**As a comment** the same text comes from `reusable-publish-site-comment`, a small workflow of its
own, so that only a caller who wants it grants `pull-requests: write`. Give it the output
`site-facts` of the publishing job. It is the number of an artifact with facts and no text, so no
other job can post words with it. After the merge the same comment says "Published". Nothing is
posted when the pull request is closed or has a newer commit, or when it is not clear which one was
merged: a run that no push has started needs `current-commit` for that. A public repository has no
such message. A whole example for a private project:
[deploy-pages-private.yml](../examples/deploy-pages-private.yml).

There is no preview to open in the browser. It would share its address with the real site, so
scripts of a change nobody has reviewed could read what the real site keeps in a visitor's browser
([#2203](https://github.com/lgtm-hq/lgtm-ci/issues/2203)).

> [!WARNING]
> **These do not ask yet** and publish as before: the action `publish-test-results`, and the workflows
> that use it: `reusable-publish-test-results-pages`, `reusable-test-python-publish` and
> `reusable-test-node-publish`.

## Migrating off the in-workflow publish jobs (#770)

`reusable-coverage.yml` and `reusable-test-e2e-matrix.yml` used to carry their
own `publish` job, gated on `publish-pages` / `publish-results`. A reusable
workflow's `permissions:` request is validated **statically**, before any job
`if:` is evaluated, so that job's `pages: write`, `id-token: write` and
`actions: write` were part of the union every caller had to grant — including
callers that had publishing switched off. #737 confirmed all three scopes were
genuinely used by the job, which left moving the job as the only lever. #770
moved it, into the shared `reusable-publish-test-results-pages.yml`.

One publisher, not one per producer: both jobs wrapped the same
`publish-test-results` action with the same scopes, the same
`pages-<repo>-<ref>` concurrency group and the same `github-pages` environment,
which moved with the job. Only the action's path inputs differed.

Its `results-path`, `coverage-path` and `badge-path` are relative to the
**downloaded artifact's root**: `.` means the root itself and the empty string
means "this artifact has no content of that kind". `artifact-name` and
`pages-target-dir` are required — the Pages directory is URL-visible, and
defaulting it would publish a half-migrated caller's report over the site root.

<!-- markdownlint-disable MD013 -- migration table; columns exceed default line length -->

| Old call                                                    | New publisher job                                                                                                                                                                                         |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `reusable-coverage.yml` with `publish-pages: true`          | `artifact-name: <coverage-artifact-name>`, `pages-target-dir: coverage`, `coverage-path: <working-directory>` (`.` at the repo root), `badge-path: <working-directory>/coverage` (`coverage` at the root) |
| `reusable-test-e2e-matrix.yml` with `publish-results: true` | `artifact-name: <artifact-prefix>-merged-report`, `pages-target-dir: <the pages-target-dir that call passed>`, `results-path: "."`                                                                        |

<!-- markdownlint-enable MD013 -->

```yaml
jobs:
  e2e-matrix:
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-test-e2e-matrix.yml@<sha>
    permissions:
      actions: read
      contents: read

  publish-e2e:
    needs: e2e-matrix
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-publish-test-results-pages.yml@<sha>
    permissions:
      contents: read
      pages: write
      id-token: write
      actions: write
    with:
      artifact-name: playwright-merged-report
      pages-target-dir: playwright
      results-path: "."
```

The old inputs stay **accepted and inert** for a release or two, warning when
set to a non-default value: a reusable workflow rejects an unknown input with a
hard `startup_failure`, so deleting them outright would break every pinned
caller at parse time rather than letting it migrate. The `pages-url` /
`report-url` outputs of the producers are kept for the same reason and are
always empty — read `pages-url` off the publisher job instead.

## Model B caller example

Deploy when a CI workflow finishes on `main` (`workflow_run`), bundling
turbo-themes-equivalent reports:

```yaml
name: Deploy site with reports

on:
  workflow_run:
    workflows:
      - Quality Check - CI Pipeline
      - Quality Check - E2E Tests
    types: [completed]
    branches: [main]

permissions:
  contents: read
  pages: write
  id-token: write
  actions: write # download workflow artifacts + prune stale same-run Pages artifacts on rerun

jobs:
  deploy:
    # A branch name and a conclusion do not say where a run came from: a fork
    # can call its branch main. Require this repository and a push as well.
    if: >-
      github.event.workflow_run.conclusion == 'success'
      && github.event.workflow_run.head_branch == 'main'
      && github.event.workflow_run.head_repository.full_name == github.repository
      && github.event.workflow_run.event == 'push'
    uses: lgtm-hq/lgtm-ci/.github/workflows/reusable-deploy-site-with-reports.yml@<sha>
    with:
      site-root: apps/site/dist
      build-command: bun run build
      package-manager: bun
      bundle-manifest: examples/bundle-manifest-turbo-themes.json
      commit-sha: ${{ github.event.workflow_run.head_sha }}
      fallback-ref: main # optional; omit for strict commit-only resolution
      tooling-ref: "<sha>"
      egress-policy: block
      allowed-endpoints: >
        github.com:443
        api.github.com:443
        pipelines.actions.githubusercontent.com:443
        codeload.github.com:443
        objects.githubusercontent.com:443
```

See `examples/bundle-manifest-turbo-themes.json` for a manifest that mirrors
turbo-themes report destinations. Workflow fields match workflow **display names**
or file stems (for example `quality-ci-main` matches `.github/workflows/quality-ci-main.yml`).

`workflow_run` fires once for **each** listed workflow that completes. It does
not wait for all of them. With the two workflows above, one push to `main`
starts two deploy runs, and the first one starts while the other workflow may
still be running, so that workflow's artifacts for the commit may not exist
yet. What a bundle does then is set by `strict`, `fallback-ref` and
`require_success` (below). The shared concurrency group runs the deploys one
at a time, and each one replaces the whole site.

### Triggers the deployer accepts

`reusable-deploy-site-with-reports` checks out the commit it is given and runs
the caller's build command. A `workflow_run` workflow always runs from the
default branch, with the repository's own token, while the run that triggered
it may have built a fork's pull request. So the reusable judges the trigger
itself, in the step `Refuse an untrusted deploy trigger`, before its checkout
(#1739):

<!-- Wide table kept so each event's conditions stay on one row. -->
<!-- markdownlint-disable MD013 -->

| Caller's event                          | Accepted when                                                                                                                                                                                                                                                              |
| --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `push`, `workflow_dispatch`, `schedule` | Always. `commit-sha` is the caller's own choice and is not judged.                                                                                                                                                                                                         |
| `workflow_run`                          | The triggering run's head repository is this repository (same full name and same id), the triggering run was started by `push`, `workflow_dispatch` or `schedule`, and `commit-sha` is empty or exactly `github.event.workflow_run.head_sha`.                              |
| Any other event                         | Never. This includes `pull_request`, `pull_request_target`, `release` and a `workflow_run` whose triggering run was started by a pull request event or by another `workflow_run`. A missing or malformed repository name, repository id or head commit is refused as well. |

<!-- markdownlint-enable MD013 -->

A refused trigger fails the build job with the error
`deploy trigger refused`, which names the reason. Nothing is checked out or
built, and the publisher, which waits for the build job, does not start.

For `workflow_run`, checkout and artifact lookup use the triggering run's
head commit even when `commit-sha` is empty. Keep the example's branch and
success conditions. The origin check alone allows a failed push run from
the same repository, including one on another branch.

### Bundle manifest schema

```json
{
  "strict": false,
  "bundles": [
    {
      "id": "vitest-coverage",
      "workflow": "quality-ci-main",
      "artifact": "coverage-html",
      "dest": "coverage",
      "require_success": true
    }
  ]
}
```

- **Without `workflow`** the artifact is one of the same run. The job that calls
  the workflow then waits for the job that uploads it, with `needs:`, and
  `require_success` and `fallback-ref` have no meaning. No site is needed either:
  leave `build-command` out, and the reports are the site (#2203).
- **Nothing is replaced.** Two entries with the same `dest` are an error, and so is
  a report with a file that the site or another report has already, also when the
  bundle is not strict.
- `strict: true` (manifest or `strict-bundle` input) fails the step when any
  entry is missing.
- `fallback-ref` (for example `main`) retries lookup on a branch when no run
  exists for `commit-sha`. Default is strict (no fallback).
- A report comes only from a run that this repository started on its own code, by
  `push`, `workflow_dispatch` or `schedule`, in this order, and only while its
  artifact has not expired. When the newest run does not have it, the next one is
  asked, up to 100 runs for each event, for the commit and again for
  `fallback-ref`. So the workflow that **makes** a report has
  to run on one of these three: one that runs only on `pull_request`,
  `workflow_run`, `release` or `merge_group` gives the site no report, also with
  `fallback-ref`. What starts the workflow that deploys the site is another matter.
- `require_success: false` includes failed, cancelled, and timed-out runs
  (artifacts uploaded with `if: always()`).

## Caller permissions

Publish jobs require:

```yaml
permissions:
  contents: read
  pages: write
  id-token: write
  actions: write # delete stale same-run Pages artifacts so reruns self-heal
```

`actions: write` lets the publish path delete any pre-existing `github-pages`
artifact on the current run before uploading a fresh one. Without it, re-running
a failed Pages deploy uploads a second artifact and `actions/deploy-pages`
hard-fails with "Artifact count is 2", so the run can never self-heal (#415).

For Model B (`reusable-deploy-site-with-reports`) `actions: read` is enough: the
bundle step lists other workflow runs and downloads their artifacts. Each
attempt of a run uploads a package with a name of its own, so a retry has
nothing to delete (#2203). A call that still grants `actions: write` works.

Its build job has no Pages permission, because it runs the caller's build
command. The publisher is a workflow of its own, called after it. A repository
without Pages enabled therefore fails after the build; a private one is told how
to enable it.

Do **not** grant `contents: write` for Pages publish; branch-push deploy is no
longer used.

When `egress-policy: block`, allow artifact upload and GitHub API access. The
OIDC token request needs no entry: the harden-runner agent always allows
`*.actions.githubusercontent.com`. Never list the bare
`actions.githubusercontent.com`: it has no DNS record, and an allowed host that
does not resolve makes the agent revert and leave the job unhardened (#1203).

```yaml
allowed-endpoints: >
  github.com:443
  api.github.com:443
  pipelines.actions.githubusercontent.com:443
  codeload.github.com:443
  objects.githubusercontent.com:443
```

## Concurrency

`reusable-deploy-pages`, which Model B (`reusable-deploy-site-with-reports`)
calls, and the Model A publishers (the coverage and test publish workflows)
share a per-ref group:

```text
pages-${{ github.repository }}-${{ github.ref }}
```

This serializes deployments to the same site on the same ref. Model B has
another group around it, `site-with-reports-…`, in which whole runs wait for each
other. Two workflows of a project that both publish a site share only the first
group: the last deployment wins.

**An older build does not replace a newer site**, as far as the runs of the same
workflow show it. The publisher writes the commit it has published into the name of a
step, `Published <sha>`, and GitHub keeps that with the run. Before it builds,
`reusable-deploy-site-with-reports` asks:

| The commit of this run                                         | What happens                                                 |
| -------------------------------------------------------------- | ------------------------------------------------------------ |
| is the tip of its branch                                       | it is published                                              |
| is part of the commit that is published                        | the run is overtaken: green, one line, nothing is built      |
| is newer than the published one, on another line, or the first | it is published, also when newer commits are waiting         |
| cannot be compared, because nobody can tell                    | nothing is published, the run stays green with a yellow line |

That a newer commit exists is no reason to stop, because it may never start a
deployment.

**When nobody can tell:** Start a new deployment for the latest commit on this
branch. If no run exists for it, use Run workflow on the branch or trigger the
workflow that builds the site. To run the newest one again is not always enough:
with a path filter it can be for an older commit.

- **Once after the update to v0.136.0** nobody can tell, because the deployment before
  it has no such name. The tip is published all the same, so only an overtaken run
  sees the yellow line.
- A retry of the publisher alone cannot ask. At the tip of the branch it publishes;
  else it stays red, and "Re-run all jobs" asks again.
- Not asked are a tag, a run by hand that builds another commit with `commit-sha`,
  and a `workflow_run` on another branch than the default one.
- **Not seen** are sites that another workflow publishes, or a run on another branch
  or tag, also while this run builds.
- The question takes about six requests, and 30 at most. When these, or the last
  1,000 runs of the branch, do not show for certain what is published, nobody can
  tell.
- With `reusable-deploy-pages` alone, pass `current-commit`.

`cancel-in-progress` is `false`. Sharing one group (rather than the canonical
`pages` group from GitHub's official example) ensures a deploy-only run and any
Model A report/coverage publisher for the same repo and ref are serialized
against each other, so two complete Pages artifacts cannot race and overwrite
each other's content.

## Multi-publisher limitation (Model A)

If a repository runs **more than one** Model A publish workflow to the same GitHub Pages
site in the same pipeline (for example `reusable-test-python-publish` deploying
`python/` and `reusable-test-node-publish` deploying `vitest/` on one push),
the shared concurrency group
`pages-${{ github.repository }}-${{ github.ref }}` **queues** those jobs—but
**does not merge** their artifacts. Each `upload-pages-artifact` +
`deploy-pages` run replaces the **entire** site. The **last** job wins and
**removes** subtrees from earlier jobs (for example only `vitest/` remains if
node publish runs after python publish).

The old `peaceiris/actions-gh-pages` model pushed to one branch with
`keep_files: true`, so `python/` and `vitest/` could coexist. The official
artifact model cannot do that without an explicit merge step.

<!-- Wide table kept to compare mitigation choices and selection criteria. -->
<!-- markdownlint-disable MD013 -->

| Mitigation                | When                                                                                                                                                            |
| ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| One publish job per event | One `publish-test-results` with combined subtrees                                                                                                               |
| Model B site bundle       | Monorepos — `reusable-deploy-site-with-reports` [226]                                                                                                           |
| Optional live-site merge  | Legacy Model A multi-publisher fallback [225] — set `merge-existing-site: true` on `publish-test-results` (and optionally `base-site-path` to skip HTTP mirror) |

<!-- markdownlint-enable MD013 -->

[225]: https://github.com/lgtm-hq/lgtm-ci/issues/225
[226]: https://github.com/lgtm-hq/lgtm-ci/issues/226

### Optional Model A merge (`merge-existing-site`)

`reusable-test-python-publish` and `reusable-test-node-publish` do not pass
`merge-existing-site` and have no input for it. The merge is available only to
a job that calls the `publish-test-results` action itself.

When a repository must keep **separate** Model A publish jobs (for example python
then node on the same ref), enable merge on each such job after the first:

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/publish-test-results@<sha>
  with:
    target-dir: vitest
    coverage-path: coverage/
    merge-existing-site: "true"
    # Optional: copy a local tree instead of mirroring the public Pages URL
    # base-site-path: /path/to/previous/site
```

By default the prepare step mirrors `https://<owner>.github.io/<repo>/` with
`wget`. That mirror can be **stale** (CDN/cache) and is unsuitable for private
Pages without supplying `base-site-path`. Prefer **Model B**
(`reusable-deploy-site-with-reports`) for monorepos that own the full site tree.

## Isolated publish jobs

`reusable-test-python-publish` and `reusable-test-node-publish` run in a fresh
workspace. Checkout order must be: harden runner → caller repo → lgtm-ci tooling.
See [workflow-contract.md](workflow-contract.md).
