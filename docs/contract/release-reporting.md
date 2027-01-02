# Release failure reporting

<!-- Begin guidance -->

What a release must guarantee before and after its first irreversible publish,
and how a partial release is recovered, is defined by the
[release security policy](../release-security-policy.md); this section covers how
a failure is reported.

Both release reusables include an optional `report-release-failure` follow-up job
that runs when the primary job fails (`needs.<job>.result == 'failure'`). The
job starts from the `github-minimal` egress baseline and honours the caller's
`allowed-endpoints` and `allowed-endpoints-mode` overrides (#2287); it declares
its own `actions: read`, `contents: read`, and `issues: write` permissions.
Callers must grant at least `actions: read` and `issues: write` on the
reusable-workflow call job (in addition to the
[release permissions](release-workflows.md)) or GitHub rejects the workflow at
startup.

<!-- markdownlint-disable MD013 -->

| Input                   | Purpose                                       |
| ----------------------- | --------------------------------------------- |
| `report-failures`       | Opt out when the repo handles alerting itself |
| `failure-issue-labels`  | Labels on auto-opened failure issues          |
| `failure-target-branch` | Branch filter for issue notifications         |

<!-- markdownlint-enable MD013 -->

Failure issues deduplicate by deterministic issue title
(`fix(release): release automation failed on <branch> (<workflow-key>)`), then
fall back to a visible tracking key footer
(`release-automation-failure:<workflow-key>:<branch>`). A hidden HTML comment
marker is retained for backward compatibility. Recurring failures add comments
to the same open issue.

A search hit alone is never enough: an issue is commented on or closed only when
`github-actions[bot]` opened it and its title or its tracking key line matches
exactly (#2051). A listing that is not exactly one JSON array counts as a failed
search. When neither search finds one, the newest 100 open issues are listed
without the search index, so index lag does not hide an issue filed minutes
earlier (#1712). Job and step names go through the shared
[comment sanitiser](../comment-sanitize.md).

## Tag publish failure reporting (release mode)

Every workflow performing an irreversible publish from a tag MUST end with the
release-mode notifier, `reusable-release-failure-notifier.yml`
(`## Closes #964`). The branch-keyed reporting above is silent on tag runs:
`GITHUB_REF_NAME` is the tag, so the branch gate never matches. The
release-mode notifier bypasses the gate and deduplicates by tag instead. Wire
one call with `needs` covering every publish job and `if: always()` (see
`examples/publish-python-release.yml`); the job grants itself only
`actions: read`, `contents: read`, and `issues: write` — publish jobs keep
their least-privilege sets.

<!-- markdownlint-disable MD013 -->

| Input                  | Purpose                                                       |
| ---------------------- | ------------------------------------------------------------- |
| `workflow-key`         | Stable key namespacing the dedup marker and issue title       |
| `tag`                  | Tag whose publish is reported (usually `github.ref_name`)     |
| `channels`             | JSON of publish-job results; `toJson(needs)` works directly   |
| `max-reruns`           | Opt-in; match the auto-rerun input only when it is wired      |
| `signatures`           | Extra infra signatures; pass the auto-rerun reusable's value  |
| `failure-issue-labels` | Labels on auto-opened failure issues (missing labels skipped) |

<!-- markdownlint-enable MD013 -->

`tag` must match `^[A-Za-z0-9][A-Za-z0-9._+/-]{0,127}$` (#1768): it reaches the
issue title, the body and a search query. Tags such as `v1.2.3`,
`v1.2.3-rc.1+build.5` and `crate/v1.2.3` pass; a quote, backtick, `@`, `#` or
space does not, so a scoped package tag such as `@scope/name@1.0.0` is refused.
A refused tag fails the notifier job before any API call and no issue is filed,
updated or closed, so the failed run is the only report.

A `channels` value that is not exactly one JSON document of an accepted shape is
filed as a failure, never read as success (#2051). The parse is strict RFC 8259:
`NaN`, `Infinity`, a number such as `01`, a repeated object name and a lone
surrogate in any name or string value all count as invalid.

Behavior: every channel `success`/`skipped` comments on and closes the tag's
issue; a failed channel files or updates, at once, one issue titled
`fix(release): tag publish failed: <tag> (<workflow-key>)` with tracking key
`release-failure:<workflow-key>:<tag>` and a channel/result/job-link/probe
table (a channel without a job URL links to the run). A failure on an
attempt within `max-reruns` whose failed-job logs match an infra signature
(the same classifier as the auto-rerun reusable) files too, saying an
automatic re-run may follow (#1710): the key has no attempt in it, so the
re-run's notifier closes the issue when every channel publishes and updates it
when the re-run fails. With the default `max-reruns: 0` that sentence never
appears. The log fetch behind the classification is bounded
(`GH_CMD_TIMEOUT`, `LOG_FETCH_DEADLINE`, as in the auto-rerun script) and an
unclassifiable failure files with a `reason` that the issue summary states.
The issue body names the recovery tier per the
[release security policy](../release-security-policy.md); a later successful
attempt or recovery run closes it.

## Cargo auto-tag contract

`reusable-release-auto-tag.yml` supports Rust monorepos that tag from
`Cargo.toml` workspace versions instead of parsing `chore(release): version`
from the commit subject.

<!-- markdownlint-disable MD013 MD060 -->

| Input               | Purpose                                               |
| ------------------- | ----------------------------------------------------- |
| `version-source`    | `commit` (default) or `cargo`                         |
| `version-file`      | Manifest path for workspace/package version           |
| `skip-if-unchanged` | Skip when version matches the latest `tag-prefix` tag |

<!-- markdownlint-enable MD013 MD060 -->

Flow when `version-source: cargo`:

1. `guard-release-commit` — common; proceed only on `chore(release):` commits
2. `read-cargo-version.sh` — cargo-specific; read semver from `version-file`
3. `detect-previous-tag-version.sh` — conditional (`skip-if-unchanged: true`);
   read latest `tag-prefix` version
4. `check-version-unchanged.sh` — conditional (`skip-if-unchanged: true`);
   skip tagging when the tag exists; fail when it is proven to be another
   release or is outside this history
5. `create-tag.sh` — common; create and push the annotated tag

Callers should filter `on.push.paths` to the manifest (for example `Cargo.toml`)
and set `create-release: false` when release assets are published separately.

## Multi-ecosystem release contract

`reusable-release-version-pr.yml` bumps **explicit file paths** across
ecosystems in one version PR through the optional inputs below, next to its
`ecosystems` updaters, with a file→kind manifests runner under
`scripts/ci/release/ecosystems/`. They came from
`reusable-release-multi-ecosystem.yml`, a sibling workflow that was removed in
v0.100.0 (#1356); its callers migrate as described in
[migration/v0.100.md](../migration/v0.100.md). The defaults keep version-pr's own
behaviour (#1546); see [reusable-workflows.md](../guides/release.md#release).

<!-- markdownlint-disable MD013 MD060 -->

| Input            | Purpose                                                           |
| ---------------- | ----------------------------------------------------------------- |
| `manifests`      | JSON object: file path → kind (`npm`, `raw`, `gemspec`, `pep621`) |
| `bump`           | Or `explicit` with `version`                                      |
| `version`        | Semver when `bump=explicit` (optional `v` prefix)                 |
| `prerelease-tag` | Appended as `-<tag>` (e.g. `rc.1` → `1.2.3-rc.1`)                 |
| `changelog`      | Generate/update `CHANGELOG.md` via existing release scripts       |

<!-- markdownlint-enable MD013 MD060 -->

An empty `manifests` skips the manifest update. With no `ecosystems` and no
`version-update-script` either, the job expects no version file to change and
opens a changelog-only version PR; a caller that relies on the manifest update
must therefore never pass an empty value.

**Runner policy:** GitHub-hosted Linux under `egress-policy: block` with
`egress-preset: release-version-pr` by default. Failure reporting uses
workflow key `release-version-pr` and the shared `report-release-failure` job
(see [Release failure reporting](#release-failure-reporting)). Artifact names
and the `version-pr` concurrency group are version-pr's; two calls in one
workflow run need different `tag-prefix` values so their artifacts stay
apart.

Kinds update only the listed path: `npm` → `package.json` `.version`; `raw` →
plain-text `VERSION`; `gemspec` → literal `.version = "..."` in a `.gemspec`
(constant-backed gemspecs need `version-update-script` / `version.rb`);
`pep621` → `[project].version` only (no `__init__.py` / `uv.lock`).
`pep621` installs `tomlkit` from PyPI when the runner lacks it; the default
`release-version-pr` preset already allows `pypi.org:443` and
`files.pythonhosted.org:443`, so no caller allowlist is needed (#1093).
Callers that pass their own `allowed-endpoints` in `replace` mode must include
those two hosts themselves.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-failure-notifier`](../reference/reusable-release-failure-notifier.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
