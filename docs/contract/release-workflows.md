# Release workflows (`reusable-release-auto-tag`, `reusable-release-version-pr`)

<!-- Begin guidance -->

See [live release state](release-state.md) for duplicate PRs and recovery,
[release windows](release-window.md) for scheduled runs and
[failure reporting](release-reporting.md) for alerts.

**Existing release tag.** `reusable-release-auto-tag` reuses a tag on the run's
own commit (a re-run). A tag on an ancestor of that commit is already released
(#910) when both the tagged commit and the run's commit resolve to the tag's
version through `version-source`, also when `version` is passed: the job succeeds
with a summary and creates no tag, GitHub release or floating tag. If that
release is missing one of them, re-run the workflow run of the tagged commit. A
tag outside the commit's history, or either commit resolving to another or no
version, fails the job.

With `skip-if-unchanged: true`, a tag on the run's commit or an ancestor is skipped,
unless `version-source` shows that the tagged commit releases another version. That
tag, and one outside the commit's history, fails the job (#2064). A tagged commit
without a readable version is skipped, and so is every ancestor's tag when `version`
is passed: no commit can confirm that input.

**Version in the subject.** With `version-source: commit` (and for the `version`
input), `X.Y.Z` must end the subject or be followed by whitespace. A suffixed
version such as `1.2.3-rc.1` or `1.2.3+build` fails the job; it is never
truncated to `1.2.3`.

**Floating tag.** Release precedence is SemVer 2.0.0
(`1.3.0-rc.1` < `1.3.0-rc.2` < `1.3.0`), judged against the release tags of the
same prefix and major:

| Release being tagged | The floating major tag stays where it is when         |
| -------------------- | ----------------------------------------------------- |
| stable               | a newer stable release exists                         |
| prerelease           | any stable release exists, or a newer prerelease does |

The job then adds a notice and still succeeds, as on a re-run of an older tagged
commit. Prereleases never hold back a stable release: a stable release moves the
floating tag off a prerelease even when that prerelease has the higher version.
Apart from that case, the floating tag does not move backwards between release
tags. A re-run uses the scripts its original run was pinned to, so runs from
before this check are not covered.

`reusable-release-auto-tag` uses **two** lgtm-ci checkouts:

1. **Bootstrap tooling** (before the GitHub App token) — sparse-checkout
   `scripts/ci/` for the tooling-ref resolution and deprecation-warning
   scripts.
2. **Scripts tooling** (after `create-github-app-token` and the full repository
   checkout) — sparse-checkout `scripts/ci/` again with the app installation
   token.

`reusable-release-version-pr` needs no tooling before the App token and
checks out `scripts/ci/` once, after it. (Its former pre-token checkout only
fed the removed egress resolver.)

The version-PR reusable splits on privilege (#849): `prepare` and
`version-pr` mint the App token and run lgtm-ci code only; the caller's
`version-update-script` runs in `version-update-hook` (`contents: read`, no
secrets, no token) and its edits reach `version-pr` as a scope-checked diff
artifact. `version-pr` carries `needs: [prepare, version-update-hook]` with
an `if:` that only propagates dependency failure; its name is static, so a
skipped job still reports `Create Version PR`. Contract:
`tests/bats/integration/test_reusable_release_hook_isolation.bats`. See
[reusable-workflows.md](../guides/version-hook.md#version-update-hook-version-update-script).

The hook job alone may get a Bun or Node toolchain (`hook-bun-version`,
`hook-bun-version-file`, `hook-node-version`: the setup actions pinned in
`reusable-test-node.yml`, cache off, `token: ""`) and approved extra hosts
(`hook-allowed-endpoints`, see [Egress allowlists](egress-allowlists.md#egress-allowlists)). Those
hosts need `hook-allowed-paths`, the exact files the hook may change, which
`version-pr` enforces with the existing scope check before `git apply`,
together with `hook-max-diff-bytes` and `hook-max-diff-files` and a refusal
of binary hunks and copies; a caller that sets none of these inputs keeps the uncapped
check it had (#1753). The
inputs are validated by a generated inline step in `prepare`, before the App
token, and again in the hook job before its checkout; `version-pr` refuses
them, before its token, when no `version-update-script` is set. Contract:
`tests/python/test_release_hook_egress.py`. See
[reusable-workflows.md](../guides/version-hook.md#toolchain-extra-hosts-and-path-list-1753).

**Built-in updaters run no caller code (#1545).** `version-pr` runs
`scripts/ci/release/ecosystems/` (`ecosystems`, `manifests`) with the token
minted and the caller's checkout as the working directory, so no updater may
hand that checkout to an interpreter or package tool:

- `python3 -c` / `python3 -m` (the `tomlkit` probe and `pip install`) run from
  an empty temporary directory, because both put the working directory first
  on `sys.path`, where a committed `tomlkit.py` or `pip.py` would be imported.
  `python3 <lgtm-ci script>` puts the script's own directory first instead.
- `uv.lock`: `ecosystems: python` rewrites only the project's own `version`
  entry with tomlkit and never runs `uv lock`. In the checkout, `uv lock`
  runs a committed `.venv/bin/python` and imports the build backend
  (`backend-path` may point into the checkout) of any member with `dynamic`
  metadata; `--no-build` does not prevent the latter. The entry is chosen by
  source, not name: the one whose `editable`, `virtual`, `directory` or `path`
  source is the project's directory relative to the lock (`"."`, or the
  member path in a workspace). A same-name entry from another source (a lock
  with platform-dependent sources can hold several) is left alone, and
  dependency references that pin the project's entry by version follow it.
  When the entry or such a reference is ambiguous, the job fails and the
  lock is not written. A lock that is stale for other reasons stays stale;
  keep it current with `uv lock --check` in your CI.
- `Gemfile.lock`: `ecosystems: ruby` never runs `bundle lock`, which
  evaluates the `Gemfile` and gemspecs as Ruby. It rewrites only the gem's
  spec under the `PATH` section whose `remote:` is the gem's own directory
  relative to `Gemfile.lock` (`remote: .` for `gemspec` at the root,
  `remote: gems/demo` for `gemspec path: "gems/demo"`; the directory is the
  nearest one above `version-rb` holding `<gem>.gemspec`, else the part of
  `version-rb` before `lib/`), keeping any platform suffix
  (`demo (1.0.0-x86_64-linux)`), plus the checksum-less `CHECKSUMS` line
  Bundler writes for a path gem. Versions use RubyGems syntax
  (`1.0.0.pre.1`); a semver prerelease `NEXT_VERSION` such as `1.2.0-rc.1`
  is locked as `1.2.0.pre.rc.1`, as RubyGems spells it. A same-name spec
  under `GEM` or `GIT` and `DEPENDENCIES` stay untouched; a gem locked only
  from `GEM`, `GIT` or any other `PATH` remote fails the job. Transitive
  dependencies are not re-resolved.
- `Cargo.lock`: `ecosystems: rust` still runs `cargo generate-lockfile`.
  It runs no build script, but whenever the crate has a dependency cargo
  runs `rustc -vV`, and a `.cargo/config.toml` in the checkout can turn that
  into caller code: `build.rustc`, `build.rustc-wrapper` and
  `build.rustc-workspace-wrapper` replace or wrap the compiler, and `[env]`,
  which applies to every process cargo spawns, not only builds, can force
  `PATH` to a checkout directory or set `LD_PRELOAD` /
  `DYLD_INSERT_LIBRARIES` to a library in the checkout. cargo reads
  `.cargo/config.toml` from its working directory and each parent, plus
  `$CARGO_HOME/config.toml`, never from the `--manifest-path` directory. So
  the step runs cargo from an empty temporary directory with
  `--manifest-path`, `CARGO_HOME` set to a fresh empty directory (the
  registry cache is not shared; the sparse index is fetched cold, only the
  entries the lock needs), `RUSTC` set to the toolchain's `rustc` by
  absolute path (`rustup which rustc`), and `RUSTC_WRAPPER=` /
  `RUSTC_WORKSPACE_WRAPPER=`. **Trade-off:** the caller's cargo
  configuration (source replacement, private registries, `[env]`,
  `[resolver]`, registry credentials) is not applied when the release
  regenerates `Cargo.lock`. No registered consumer (Rustume) uses one; a
  crate that needs one can regenerate `Cargo.lock` in a
  `version-update-script` hook instead, which runs without the token. For a
  crate without such a config the lock is the one cargo writes in the
  checkout.
  Which lock: the one cargo uses for `cargo-toml`, at its workspace root
  (#1554). The step always asks cargo for the workspace root with
  `cargo metadata --no-deps --format-version 1 --manifest-path <abs>`,
  isolated exactly like the regeneration (it only parses manifests and runs
  no code from the checkout). For a standalone crate or a workspace root
  manifest that is the manifest's own directory; for a member such as
  `crates/app/Cargo.toml` it is the root above it; for a member whose
  `package.workspace` names a sibling such as `../ws` it is that sibling.
  cargo is given lexical paths (symlinks kept: `cargo-toml`'s directory as
  the job sees it, then the `workspace_root` cargo reports), since cargo
  checks workspace membership on them: a member listed as `alias` where
  `alias -> real`, or `package.workspace = "../alias"` with `alias -> ws`,
  only resolves that way. The physical path (following symlinks) serves only
  the containment checks: the root must be inside the checkout, and a
  `Cargo.lock` there that is a symlink must also resolve inside it. The
  step then runs `cargo generate-lockfile` on the lexical root manifest when
  the root holds a `Cargo.lock`, and skips the lock otherwise. If cargo
  cannot determine the workspace (for example a member the root does not
  list, or a root listing a missing member), the lock it would have used
  could be anywhere, a sibling workspace included, so the job fails with an
  `::error` when the checkout holds any `Cargo.lock` (outside `.git`,
  `./target` and the release tooling's own checkout), and only warns and
  skips the lock when it holds none. If the root or its lock is outside the
  checkout, the job fails with an `::error` and no lock is touched. A
  `cargo-toml` or a reported workspace root holding a newline or other
  control character also fails the job with an `::error`, since shell
  command substitution would strip a trailing newline and point the step at
  another path. These checks do not pin the lock against a symlink swapped
  in after them; that needs a writer already running in the job, which the
  isolated step, working from static repository content, does not provide.
  Without cargo installed, the step fails only when such a
  `Cargo.lock` exists (searched up to the checkout root, never above it)
  and otherwise skips the lock. Afterwards the step checks that the lock
  records the new version for the package `cargo-toml` declares (for a
  virtual root manifest, each member whose version is now the new one), and
  fails with an `::error` if not. Other local packages with the same name,
  such as a path dependency outside the workspace, may keep other versions.
  Behaviour change: when another member requires the released package with
  a version, such as `lib = { path = "../lib", version = "0.1.0" }`,
  bumping `lib` past that requirement makes cargo refuse the lock and the
  job fails (`cargo generate-lockfile failed`). Before #1554 the member's
  lock was not regenerated and the release shipped it stale. Relax the
  requirement (drop `version`, or widen it) or bump it in the same change.
  Inherited versions (#1558): when `cargo-toml` is a member whose
  `[package]` sets `version.workspace = true` (or
  `version = { workspace = true }`, or any other spelling of that key:
  quoted, dotted, `[package.version]`, an inline `package = { ... }`), it
  has no version of its own, so the step leaves it untouched and bumps the
  `[workspace.package] version` of the workspace root instead, which
  releases every member that inherits it. The decision is always made on
  the parsed manifest, never on how its lines look: `cargo-toml` is read by
  `read-cargo-manifest.py` with `python3 -I` (stdlib `tomllib`, from an
  empty directory), so **python3 >= 3.11 is required** and the step fails
  closed without it (see [Python on the runner](python.md#python-on-the-runner)).
  A manifest `tomllib` cannot parse fails the job; there
  is no regex fallback. TOML 1.1 syntax, such as an inline table written
  over several lines (`version = {` / `workspace = true,` / `}`), only parses
  on Python >= 3.15 (newer macOS images ship it; the Ubuntu and Windows
  images do not), and elsewhere it fails with an error naming the syntax and
  that requirement: write such a table on one line so it works on every
  runner.
  The root is the one the isolated `cargo metadata` above reports, with the
  same containment checks; its `Cargo.toml` must also resolve inside the
  checkout. Then cargo is asked again (isolated), every package whose
  manifest inherits the version must resolve to the new one, and the root
  lock is regenerated and must record all of them at it. It fails closed,
  with no manifest changed, when cargo is not installed or cannot determine
  the workspace (even with no `Cargo.lock` in the checkout), when the root
  is outside the checkout, and when the root has no
  `[workspace.package] version`. A member with its own `version`, and a
  virtual root manifest given as `cargo-toml` (such as Rustume's), are
  bumped in `cargo-toml` itself, in every one of `[package]` and
  `[workspace.package]` that sets a string `version`, as before.
  Every version edit (literal or the inherited root) is made the same way:
  the manifest is scanned as TOML, strings included, so a
  `version = "..."` line inside a multiline `description` is never taken
  for the key; only the value is replaced (spacing, a trailing comment,
  CRLF line endings and every other byte kept); the result is parsed again
  and must differ from the original in that value only; and it is written
  to a copy beside the manifest (same mode), renamed over it once checked
  and removed on any failure. A plain `version = "x"` line comes out byte
  for byte as the old line rewrite left it.
  The toolchain checks below now run whenever cargo is installed, with or
  without a `Cargo.lock`: a `path` or custom toolchain fails the release
  even when there is no lock to regenerate, and an official pinned channel
  is installed.
  Toolchain: a committed `rust-toolchain.toml` with `path = ...` would make
  rustup run the checkout's own `cargo`, so the toolchain is always passed as
  `RUSTUP_TOOLCHAIN`. A `channel` in `rust-toolchain.toml` or
  `rust-toolchain` is honoured, since it drives MSRV-aware resolution, when
  it is an official name in rustup's `<channel>[-YYYY-MM-DD][-<host>]`
  form: channel `stable`, `beta`, `nightly` or a version such as `1.94` /
  `1.94.0` / `1.95.0-beta.2`, and host a target triple such as
  `x86_64-unknown-linux-gnu` (rustup refuses to link a custom toolchain
  under such a name); the step installs it with
  `rustup toolchain install --profile minimal` from `static.rust-lang.org`,
  which the `release-version-pr` preset allows. A
  `path` toolchain, any other channel, an unreadable file, or both files at
  once fail the job with an `::error`. No toolchain file means `stable`. A
  `RUSTUP_TOOLCHAIN` set by the job itself wins over the file.
- `node` / `npm`, `raw`, `gemspec`, `swift`, `dart` and `kotlin` edit files
  with `jq`, `sed` and `awk` only; nothing runs `npm`, so no lifecycle script
  can run.

Contract: `tests/bats/unit/release/test_ecosystem_updater_isolation.bats` and
the hostile-caller tests in
`tests/bats/unit/release/test_manifest_kind_updaters.bats`, which share the
fixtures in `tests/fixtures/release/hostile-caller/` (stored as `*.fixture`
so nothing in this repository resolves them). The shell-tests job has no
`tomlkit`, so the bats tests that need it skip there;
`tests/python/test_update_uv_lock_version.py` (the `test` extra installs
`tomlkit`) carries the uv.lock selection cases and an end-to-end `python.sh`
run in a hostile checkout.

Keep `Create GitHub App installation token` before any step that uses
`steps.app-token.outputs` (actionlint enforces step order). Every mint passes
`repositories: ${{ github.event.repository.name }}`.

The version-PR write tokens (#1449) request `contents: write`,
`pull-requests: write` and, by default, `workflows: write`. Signed commits and
branch updates use contents. PR creation, labels, assignment and review
requests use pull requests; auto-merge uses pull requests and contents.
GitHub refuses a push that changes a file under `.github/workflows/` without
`workflows: write`, and a built-in updater can edit such a file (a
`manifests` key or an ecosystem path that points there). An App without
`Workflows: Read and write` fails at `Create GitHub App installation token`.

`request-workflows-permission` (boolean, default `true`) on both reusables
controls the third scope. The mint passes
`permission-workflows: ${{ inputs.request-workflows-permission && 'write' || '' }}`;
`actions/create-github-app-token` skips an empty permission value. Contents
and pull-requests stay literal on purpose: with every `permission-*` value
empty the token would inherit all of the App's permissions. With `false`, the
`Refuse workflow file changes` step runs
`scripts/ci/release/check_workflow_file_changes.py` after the updaters and the
hook diff are applied and before the version PR is published. It fails when
any changed path (modified, staged, untracked, deleted, or either side of a
rename) is under `.github/workflows/`, and names the path. The step does not
run when the input is `true`.

Open risk with `false`, not yet proven either way: a version PR that was
closed without merging leaves its branch behind. If workflow files then change
on the default branch and the next run computes the same version, the branch
is force-moved across that workflow diff, and GitHub may refuse the update for
a token without `workflows: write` even though the version PR itself changes
no workflow file (#698). A live canary run will settle this.

The prepare tokens keep read access, with optional `packages: read` for
container metadata. Auto-tag requests `contents: write` and `workflows: write`
because moving the floating tag can span changes to workflow files (#698).

`runner-governor.yml` is the one mint without `permission-*` keys: the action
has no input for the organisation Variables permission, so that token keeps
the App's own narrow set. `tests/python/test_release_app_token_permissions.py`
pins the permissions of every mint and lists that exception by name.

**The App's registration is the real limit (#1630).** A `permission-*` input
only narrows a token inside what the App was registered and installed with, so
register each App with only what its mints name. The minting action also
requests every `INPUT_PERMISSION-*` variable it finds in its environment, so
an `env:` entry or a `GITHUB_ENV` write could ask for more than the step
names, up to the registration. `scripts/ci/quality/validate-tooling-token.sh`
refuses that for every job here that mints an App token
(`scripts/ci/quality/app_mint_ambient.py`):

- the workflow and job `env:` hold only names on the reviewed `ENV_KEYS` list
  of `scripts/ci/quality/tooling_app_ambient.py`, and the mint has no `env:`;
- neither the workflow nor the job sets `defaults.run`, and the job has no
  `container:` or `services:`;
- each step before the mint, and the mint, is an exact entry of
  `scripts/ci/quality/app_mint_allowed.py`: an action at the repository's one
  commit with only the listed inputs, or a generated block, script or script
  call with exactly the listed `env:` keys. A new one is one reviewed edit;
- each mint sets exactly the `owner` and `repositories` that `MINT_SCOPES` in
  that file lists for its workflow file, job and step id (#2049). `owner`
  without `repositories` covers every repository of the installation, so only
  the two mints that need that list it. A mint that is not listed fails;
- no composite action under `.github/actions/**` mints an App token (a local
  action elsewhere is not scanned);
- a called script comes from a checkout earlier in the job, the tooling's in a
  reusable and the repository's own elsewhere. Neither it nor
  `checkout-and-harden` may name `GITHUB_ENV`. The check does not follow the
  libraries a script sources.

Two limits of that check. It does not read a remote action used after the mint,
although a `runs.pre` hook in one would run before the mint; none of the six in
use has such a hook, so look for one when adding an action there. And it allows
a `GITHUB_PATH` write: `install-blacksmith.sh` and `install-ai-review-cli.sh`
each add the directory of their pinned tool to the `PATH` of later steps.

One App token is minted outside the action, so this check does not see it:
`scripts/ci/maintenance/duplication_scan.py` calls the API from Python to
verify the scan's coverage. Its request names `contents: read` as a literal
and reads no `INPUT_*` variable ([duplication-scan.md](../duplication-scan.md)).

**Egress (#1093):** both version-PR reusables default to
`egress-preset: release-version-pr` — `github-tooling` plus the registries the
ecosystem bump scripts reach under `block`: `pypi.org` /
`files.pythonhosted.org` (`ecosystems: python` and kind `pep621` run
`pip install tomlkit` when the runner lacks it) and `static.rust-lang.org` +
the crates.io hosts (`ecosystems: rust` installs the toolchain and regenerates
`Cargo.lock`). Selecting an ecosystem is therefore enough; the pre-#913 advice
to paste the PyPI hosts into `allowed-endpoints` is obsolete. The workflow
accepts only `release-version-pr` and `github-minimal` as `egress-preset`
(#1623): a caller that still passes `egress-preset: github-tooling` (the
previous starter example) now fails the unknown-preset guard and must drop
the input. Callers
that still pass `allowed-endpoints` in the default `replace` mode substitute
their list for the preset and must carry those registry hosts themselves;
`append`-mode callers merge their list onto `release-version-pr`. A caller
that wants a narrower baseline than `release-version-pr` passes the exact
hosts in `allowed-endpoints` in `replace` mode.

**First release without a `CHANGELOG.md` (#1092):**
`scripts/ci/release/update-changelog.sh` no longer fails when the file is
absent. It seeds a Keep a Changelog header with an empty `## [Unreleased]`
section, registers the file with `git add --intent-to-add` (so
`check-version-files-changed.sh` sees an added path rather than an ignored
`??` entry), and writes the first release section into it; the file lands in
the same version PR as its first entry. Contract:
`tests/bats/integration/test_update_changelog.bats`.

<!-- End guidance -->

<!-- Generated by scripts/ci/docs/render_workflows.py. -->

## Workflow reference

- [`reusable-release-auto-tag`](../reference/reusable-release-auto-tag.md)
- [`reusable-release-version-pr`](../reference/reusable-release-version-pr.md)
- [`reusable-test-node`](../reference/reusable-test-node.md)

[Back to Reusable Workflow Contract](../workflow-contract.md)
