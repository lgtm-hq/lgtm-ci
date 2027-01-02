# Migration guides

Read the entries between your current pin and the release you plan to use.
Apply changes starting with the oldest applicable release.

## v0.120 and later

- [v0.137](v0.137.md) — **Breaking.** The title check is red when a `max-length` is set and
  GitHub gives no title. `deploy-pages` stops on a large file, a symbolic link or an unreadable
  directory. Release commits need GitHub's signature on every server, so GitHub Enterprise Server
  needs web commit signing. New `allowed-endpoints` inputs for the site comment and the validation
  report, for GitHub Enterprise Cloud.
- [v0.136](v0.136.md) — **Breaking** for a private repository with a public site: confirm it
  once with `confirm-public: pages`. Pages are no longer published from a pull request or
  while GitHub's API is down. Every other way to Pages is removed: the Python, Node and results
  publishers and the action `publish-test-results`. The pin check is red when GitHub gave no
  answer. Read it when your runners cannot reach GitHub, or you use actions from private
  repositories. The artifact of `reusable-validate.yml` has the marker in its name when you set
  `comment-marker`; read it from the output `report-artifact`.
- [v0.135](v0.135.md) — **Breaking.** One record and one report for every test run. Read
  the new record instead of the old summary files, and drop `coverage-artifact-name`.
- [v0.131](v0.131.md) — **Breaking.** A failure signature counts only when the failed
  job's step shape agrees. Name the step on your custom `signatures`. Grant
  `attestations: read` if you call the recovery plan directly.
- [v0.128](v0.128.md) — **Breaking.** Private SBOM releases use GitHub attestations, not
  public Rekor. Set AI review depth and strictness; check the new summary line.
- [v0.125](v0.125.md) — **Breaking.** Upload signed SBOM pairs and restrict site deployment
  triggers. Check Vitest and LCOV coverage changes.
- [v0.124](v0.124.md) — Identify unexpected pytest passes in results and summary comments.
- [v0.123](v0.123.md) — Update results readers for `unexpected_passes` and the new summary layout.
- [v0.122](v0.122.md) — **Breaking.** Move tracked files out of `.lgtm-ci-tooling`.
- [v0.121](v0.121.md) — Use the `LGTM_CI_EGRESS_POLICY` variable to opt out of blocking.

## v0.100 through v0.119

- [v0.117](v0.117.md) — **Breaking.** Check SBOM filenames and existing release assets.
- [v0.113](v0.113.md) — **Breaking.** Review the eBPF agent opt-in for TLS inspection.
- [v0.112](v0.112.md) — **Breaking.** Upgrade Playwright or allow its legacy mirrors.
- [v0.111](v0.111.md) — **Breaking.** Use accepted egress presets and append extra endpoints.
- [v0.100](v0.100.md) — **Breaking.** Switch multi-ecosystem releases to the version PR workflow.

## Before v0.100

- [v0.97](v0.97.md) — **Breaking.** Switch single npm packages to the package set publisher.
- [v0.95](v0.95.md) — Configure private mirror tokens and digest-checked hook tooling.
- [v0.94](v0.94.md) — **Breaking.** Check the release App's workflow permissions.
- [v0.79](v0.79.md) — Map AI review credentials and select an authentication method.
- [v0.77](v0.77.md) — Update Docker and recovery check names and read-only callers.
- [v0.76](v0.76.md) — Review permissions, egress, runner inputs and artifact names.
