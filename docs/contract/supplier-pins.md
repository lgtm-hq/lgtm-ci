# Supplier tool pins and digests

<!-- Begin guidance -->

Every tool that a script under `scripts/ci` installs (osv-scanner, syft,
cargo-nextest, cargo-llvm-cov, cross, cargo-xwin, cargo-binstall, bats-core and
its helper libraries, kcov, the Claude Code / Codex / Cursor review CLIs,
lintro) is
pinned in exactly one place, `scripts/ci/versions.env` (Pipenv and Poetry,
below, in their own hash-locked requirements files), and every direct
download or clone is verified against a value committed next to that pin
(#1096). Block-mode egress constrains where bytes come from; the committed
digest decides what they are.

<!-- markdownlint-disable MD013 MD060 -- wide pin reference table -->

| Tool                                                                                | Pin                                               | Content check at install time                                                       |
| ----------------------------------------------------------------------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------- |
| osv-scanner, syft, cargo-nextest, cargo-llvm-cov, cross, cargo-xwin, cargo-binstall | `DEFAULT_<TOOL>_VERSION`                          | release asset sha256 equals `DEFAULT_<TOOL>_SHA256_<PLATFORM>`                      |
| bats-core, bats-support, bats-assert, bats-file, kcov                               | `DEFAULT_<TOOL>_VERSION`                          | clone `HEAD` equals `DEFAULT_<TOOL>_COMMIT`                                         |
| Claude Code, Codex                                                                  | `DEFAULT_<TOOL>_VERSION`                          | `npm ci` from `scripts/ci/ai-review-cli/<cli>/package-lock.json` (integrity-pinned) |
| Cursor agent                                                                        | `DEFAULT_CURSOR_AGENT_VERSION`                    | tarball sha256 equals `DEFAULT_CURSOR_AGENT_SHA256_<ARCH>`                          |
| lintro                                                                              | `DEFAULT_LINTRO_VERSION`                          | PyPI version pin; registry-side hashes (allowlisted, see below)                     |
| Pipenv (`package-manager: pipenv`)                                                  | `scripts/ci/python-tools/pipenv/requirements.txt` | `--require-hashes --only-binary :all:` against the committed sha256 of every wheel  |
| Poetry (`package-manager: poetry`)                                                  | `scripts/ci/python-tools/poetry/requirements.txt` | `--require-hashes --only-binary :all:` against the committed sha256 of every wheel  |

<!-- markdownlint-enable MD013 MD060 -->

Pipenv and Poetry are the tools pinned outside `versions.env`, because their
dependencies need pins too (#1972). Each has a directory under
`scripts/ci/python-tools/`: `requirements.in` names the tool version and
`--only-binary :all:`; `requirements.txt` beside it is compiled
from it with `uv pip compile --generate-hashes` (the exact command is in its
header, in the `--option=value` form Renovate can parse) and pins the tool and
every dependency to one version with sha256 hashes.
`scripts/ci/lib/python/pm.sh` installs each with
`--require-hashes --only-binary :all:` into a directory named after the
lock's sha256, inside a private per-job directory it makes with `mktemp -d`
under `RUNNER_TEMP`. A changed or unlisted wheel fails the install, no source
build runs, and no pre-existing file at a predictable path is ever run. There
is no caller input for another Pipenv or Poetry version. Renovate's
`pip-compile` manager bumps the pin and recompiles the hashes in one pull
request, and `tests/python/test_python_tool_requirements.py` fails on any
unhashed or unpinned line and on a header Renovate cannot parse.

Verification is implemented once, in `scripts/ci/lib/supply_chain.sh`, and
fails closed:

- A digest or commit **mismatch** always fails the job. It is never retried
  and never downgraded.
- A **missing** committed digest, a missing `sha256sum`/`shasum`, or a
  version override that was not paired with the matching
  `<TOOL>_SHA256_<PLATFORM>` / `<TOOL>_COMMIT` value is also an error, unless
  the caller sets `LGTM_CI_ALLOW_UNVERIFIED=1`. With that escape set the gap
  is reported as a `::warning` and the install continues unverified.
  lgtm-ci's own workflows never set it; it exists for callers that
  deliberately pin a version lgtm-ci has no digest for and accept the risk.
- A cached build is not re-cloned or re-checked against the pin: the kcov
  build cache in `reusable-test-shell` (#886) keys on `DEFAULT_KCOV_COMMIT`
  (or the `KCOV_COMMIT` override), the patch digest and the build recipe
  digest, so a pin change misses the cache and the next build checks the
  clone again. A restore checks only for staleness and breakage, not
  tampering. The cache steps save only on a push to the default branch
  (compared case-sensitively by `default-branch-push.sh`, #1659); that does
  not stop other code in a default-branch job holding the Actions runtime
  token, such as a compromised dependency, from writing a cache entry, a
  residual threat this does not resolve.
- Version overrides therefore need the matching digest: `bats-version` on
  `reusable-test-shell` takes it through the companion `bats-commit` input;
  `osv-version` on `reusable-vuln-suppression-check` through a caller
  `install-script` that exports `OSV_SCANNER_SHA256_<PLATFORM>`;
  `CARGO_NEXTEST_VERSION` / `CARGO_LLVM_COV_VERSION` through a caller
  `setup-script` that exports `CARGO_<TOOL>_SHA256_<TARGET>`. Caller `env:`
  does not cross the `workflow_call` boundary, so those are the only routes.
- Hosts with no committed archive digest (cargo-nextest, cargo-llvm-cov,
  cross and cargo-xwin outside the targets listed in `versions.env`) fall back to
  `cargo install --locked`, where crates.io is the trust root: registry-side
  checksums and the crate's own lockfile. Each such line carries an
  `# unverified-fallback: <reason>` marker so the contract test can see it;
  it is not an escape-hatch path.
- A binary already on `PATH` at the pinned version is reused without a digest
  check. The setup-rust action restores `~/.cargo/bin` from the Actions
  cache, which is scoped to the consumer repository and ref, so that shortcut
  trusts the consumer's own prior job rather than a fresh download. Accepted.

Upstream signatures are checked when a pin is created or refreshed, not on
every run: `scripts/ci/maintenance/refresh-tool-digests.sh --check` downloads
every pinned asset, verifies osv-scanner's SLSA provenance with
`slsa-verifier` and syft's checksum manifest with `cosign`, cross-checks the
nextest and cargo-xwin `.sha256` files, resolves every clone tag to its commit, and compares
all of it with `versions.env` (`--write` rewrites the values). Both verifiers
are hard prerequisites of that script; the same `LGTM_CI_ALLOW_UNVERIFIED=1`
escape downgrades a missing verifier, never a failed verification. The old
install-time `cosign` and `git verify-tag` paths that logged a warning and
continued are gone.

Renovate reads `versions.env` through one regex manager. A version line bumps
the version; each digest line is its own dependency on the
`github-release-attachments` (asset sha256) or `github-tags` (tag commit)
datasource, carrying the release tag as a trailing comment so Renovate can map
the asset into the next release. The version line and its digest lines share a
branch, so one PR carries both. A digest-only update means an upstream asset
or tag was replaced in place; `renovate.json` never automerges those.
`tests/bats/unit/renovate/test_tool_pins.bats` proves every line is
regex-visible, every digest-line tag matches its version, the npm lockfiles
equal `versions.env`, and every YAML copy that cannot read a file (`uv`, `bun`,
`grype`) equals its annotated source.

`tests/bats/unit/renovate/test_installer_verification.bats` enumerates every
installer-shaped command line under `scripts/ci` (`git clone`,
`cargo install`/`binstall`, `npm install`/`ci`, `bun add`, `pip install`,
`uv tool install`, `go install`, `pipx`/`gem install`, `download_with_retries`,
`curl -o`/`-O`, `wget`; image pulls are pinned by their `@sha256` reference and
`npx`/`bunx` only run consumer-installed packages). Each line must be followed
within a few lines by a `supply_chain_verify_sha256` /
`supply_chain_verify_commit` / `sha256sum -c` call that is not a comment, or
carry an explicit `# unverified-fallback: <reason>` or `# verified-by: <reason>`
marker, or live in a file listed in
`scripts/ci/maintenance/unverified-installers.allowlist` with a reason. The test
pins the exact set of paths the allowlist may contain, so the list can only
shrink; a new installer fails the test by default, and the test proves that with
planted fixtures.

Catalog note (#1079): until the catalog lands, treat every reusable listed in
the table above as "installs `<tool> <version>`, digest-verified". Rows for
tools delegated to a SHA-pinned action (`uv`, `bun`, `grype`) should read
"version-pinned, verified inside the action", and anything in the allowlist
should read "version-pinned, not digest-verified" rather than imply parity
with the SHA-pinned `uses:` lines.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-test-shell`](../reference/reusable-test-shell.md)
- [`reusable-vuln-suppression-check`](../reference/reusable-vuln-suppression-check.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
