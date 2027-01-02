# GitHub Pages Publishing

lgtm-ci uses a single deployment model: **GitHub Actions OIDC** via
`actions/upload-pages-artifact` and `actions/deploy-pages`. Third-party branch-push actions (for example
`peaceiris/actions-gh-pages`) are not supported and are blocked by org policy.

## The two ways

| You have                                    | Call                                | It takes                                             |
| ------------------------------------------- | ----------------------------------- | ---------------------------------------------------- |
| A site your own job has built               | `reusable-deploy-pages`             | the artifact your job has uploaded                   |
| Reports, with a site of your own or without | `reusable-deploy-site-with-reports` | what `bundle-manifest` names, and `site-root` if any |

The second one builds the site, lays each report into its folder and hands the result to the first
one. Nothing else in this library publishes to Pages (#2203).

Each deployment uploads a **full site** and replaces the one before. So give all reports of a project
to one call; two calls erase each other's pages.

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
[deploy-pages-private.yml](../examples/deploy-pages-private.yml). Its egress baseline is
`github-minimal`; on GitHub Enterprise Cloud add your hosts with `allowed-endpoints` and
`allowed-endpoints-mode: append` (since v0.137.0).

There is no preview to open in the browser. It would share its address with the real site, so
scripts of a change nobody has reviewed could read what the real site keeps in a visitor's browser
([#2203](https://github.com/lgtm-hq/lgtm-ci/issues/2203)).

## Example with reports of other workflows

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
  actions: read # finds and downloads the reports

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

The calling job needs:

```yaml
permissions:
  contents: read
  pages: write
  id-token: write
  actions: read # with reports only: finds and downloads them
```

A call that still grants `actions: write` works. Each attempt of a run uploads a package with a name
of its own, so a retry has nothing to delete (#2203). Who uploads the package with the action
`deploy-pages` under one name for all attempts still needs `actions: write` in that job (#415).

The job that runs your build command has no Pages permission. The publisher is a workflow of its own,
called after it. A repository without Pages enabled therefore fails after the build; a private one is
told how to enable it.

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

Every deployment of this library waits in one group per ref:

```text
pages-${{ github.repository }}-${{ github.ref }}
```

This serializes deployments to the same site on the same ref. A site with reports has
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

`cancel-in-progress` is `false`, so a deployment that runs is never cut off.
