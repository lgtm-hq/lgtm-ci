# Composite actions

Reusable GitHub Actions for consistent CI/CD setup across repositories.
Full usage, inputs, and outputs live in the focused docs below; this page
is the index. Prefer [reusable workflows](../workflows/README.md) when you
want a drop-in job without wiring these composites by hand.

## Index

<!-- markdownlint-disable MD013 -- action catalog table -->

| Action                        | Doc                                                       | Description                                                  |
| ----------------------------- | --------------------------------------------------------- | ------------------------------------------------------------ |
| `setup-env`                   | [setup](setup.md#setup-env)                               | Unified CI environment variables and PATH                    |
| `setup-python`                | [setup](setup.md#setup-python)                            | Python + uv setup with caching                               |
| `setup-node`                  | [setup](setup.md#setup-node)                              | Node.js + Bun setup with caching                             |
| `setup-rust`                  | [setup](setup.md#setup-rust)                              | Rust toolchain setup with cargo caching                      |
| `setup-ruby`                  | [setup](setup.md#setup-ruby)                              | Ruby + Bundler setup with gem caching                        |
| `checkout-and-harden`         | [security](security.md#checkout-and-harden)               | Tooling checkout for reusable workflows (no egress role)     |
| `secure-checkout`             | [security](security.md#secure-checkout)                   | Hardened git checkout                                        |
| `egress-audit`                | [security](security.md#egress-audit)                      | Network egress monitoring and reporting                      |
| `validate-runner-policy`      | [security](security.md#validate-runner-policy)            | Tiered egress policy enforcement                             |
| `validate-action-pinning`     | [security](security.md#validate-action-pinning)           | GitHub Action SHA pinning validation                         |
| `generate-sbom`               | [security](security.md#generate-sbom)                     | SBOM generation with Syft                                    |
| `scan-vulnerabilities`        | [security](security.md#scan-vulnerabilities)              | Vulnerability scanning with Grype                            |
| `attest-build`                | [security](security.md#attest-build)                      | Build attestation with Sigstore                              |
| `verify-attestation`          | [security](security.md#verify-attestation)                | Attestation verification                                     |
| `sign-artifact`               | [security](security.md#sign-artifact)                     | Artifact signing (Cosign)                                    |
| `verify-signature`            | [security](security.md#verify-signature)                  | Signature verification                                       |
| `detect-changes`              | [testing](testing.md#detect-changes)                      | dorny/paths-filter wrapper (required-check-safe, fail-open)  |
| `run-quality`                 | [testing](testing.md#run-quality)                         | Lintro via full py-lintro Docker image                       |
| `run-tests`                   | [testing](testing.md#run-tests)                           | Generic test runner (auto-detect)                            |
| `run-pytest`                  | [testing](testing.md#run-pytest)                          | Pytest execution                                             |
| `pytest-results`              | [testing](testing.md#pytest-results)                      | test record from a pytest JSON report your job wrote         |
| `run-vitest`                  | [testing](testing.md#run-vitest)                          | Vitest execution                                             |
| `run-playwright`              | [testing](testing.md#run-playwright)                      | Playwright E2E execution                                     |
| `install-playwright-browsers` | [testing](testing.md#install-playwright-browsers)         | Playwright browsers and system packages via any launcher     |
| `merge-playwright-reports`    | [testing](testing.md#merge-playwright-reports)            | Merge sharded Playwright reports                             |
| `upload-test-record`          | [testing](testing.md#upload-test-record)                  | Upload a test record under a name of its own                 |
| `collect-coverage`            | [coverage](coverage.md#collect-coverage)                  | Aggregate coverage across formats                            |
| `check-coverage-threshold`    | [coverage](coverage.md#check-coverage-threshold)          | Coverage threshold validation                                |
| `generate-coverage-badge`     | [coverage](coverage.md#generate-coverage-badge)           | Coverage badge SVG/JSON                                      |
| `publish-test-results`        | [coverage](coverage.md#publish-test-results)              | Publish test/coverage to Pages                               |
| `post-pr-comment`             | [pr-comments](pr-comments.md#post-pr-comment)             | Marker-based PR comment transport                            |
| `run-lighthouse`              | [pr-comments](pr-comments.md#run-lighthouse)              | Lighthouse CI audits                                         |
| `generate-lighthouse-comment` | [pr-comments](pr-comments.md#generate-lighthouse-comment) | Lighthouse result PR comment                                 |
| `generate-playwright-comment` | [pr-comments](pr-comments.md#generate-playwright-comment) | Playwright result PR comment                                 |
| `generate-coverage-comment`   | [pr-comments](pr-comments.md#generate-coverage-comment)   | Coverage result PR comment                                   |
| `build-python-package`        | [publishing](publishing.md#build-python-package)          | Build Python sdist/wheel                                     |
| `prepare-pypi-upload`         | [publishing](publishing.md#prepare-pypi-upload)           | Validate + expose dist metadata for PyPI upload              |
| `publish-npm`                 | [publishing](publishing.md#publish-npm)                   | npm package publishing                                       |
| `publish-gem`                 | [publishing](publishing.md#publish-gem)                   | RubyGems publishing                                          |
| `trigger-homebrew-update`     | [publishing](publishing.md#trigger-homebrew-update)       | Dispatch Homebrew formula updates                            |
| `validate-package`            | [publishing](publishing.md#validate-package)              | Package metadata validation                                  |
| `wait-for-package`            | [publishing](publishing.md#wait-for-package)              | Package availability polling                                 |
| `build-docker`                | [publishing](publishing.md#build-docker)                  | Docker image building                                        |
| `docker-login`                | [publishing](publishing.md#docker-login)                  | GHCR/Docker Hub login                                        |
| `docker-auth`                 | [publishing](publishing.md#docker-auth)                   | Registry validate + login for the docker workflow family     |
| `deploy-pages`                | [publishing](publishing.md#deploy-pages)                  | GitHub Pages deployment (OIDC)                               |
| `bundle-workflow-artifacts`   | [publishing](publishing.md#bundle-workflow-artifacts)     | Bundle report artifacts before Pages deploy                  |
| `notify-slack`                | [notifications](notifications.md#notify-slack)            | Slack webhook notification (Block Kit, status colors)        |
| `notify-discord`              | [notifications](notifications.md#notify-discord)          | Discord webhook notification (embeds, status colors)         |
| `calculate-version`           | [release](release.md#calculate-version)                   | Semantic version calculation                                 |
| `generate-changelog`          | [release](release.md#generate-changelog)                  | Changelog generation                                         |
| `create-release-tag`          | [release](release.md#create-release-tag)                  | Release tag creation                                         |
| `create-github-release`       | [release](release.md#create-github-release)               | GitHub release creation                                      |
| `create-signed-commit`        | [release](release.md#create-signed-commit)                | GitHub-signed bot commits via GraphQL `createCommitOnBranch` |

<!-- markdownlint-enable MD013 -->

## Usage example

Caller-owned workflow: pin each action to a **commit SHA** (not a branch).
Invoke `step-security/harden-runner` as a **direct** step with an allowlist from
**inputs or literals** (available at job start). Do not pass
`steps.*.outputs` into harden-runner — `pre` runs before step outputs exist.

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: step-security/harden-runner@2729a7c62761011636927c1fdd6ae297c79cf96c # v2.24.1
        with:
          egress-policy: block
          allowed-endpoints: |
            github.com:443
            api.github.com:443
            codeload.github.com:443
            objects.githubusercontent.com:443
            raw.githubusercontent.com:443
            pypi.org:443
            files.pythonhosted.org:443

      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1

      - uses: lgtm-hq/lgtm-ci/.github/actions/secure-checkout@<sha> # vX.Y.Z
      - uses: lgtm-hq/lgtm-ci/.github/actions/setup-env@<sha> # vX.Y.Z
      - uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
        with:
          python-version: "3.12"

      - name: Run tests
        run: uv run pytest
```

## Pinning versions

Pin to the full commit SHA of a release, with its version as a comment:

```yaml
- uses: lgtm-hq/lgtm-ci/.github/actions/setup-python@<sha> # vX.Y.Z
```

Tags (`@vX.Y.Z`, the floating `@v0`) and `@main` are not pins. See
[governance.md](../governance.md#pinning) for the rules and
[getting-started.md](../getting-started.md#pinning) for the versioning model.
