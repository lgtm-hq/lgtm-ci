# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [0.138.1] - 2027-01-02

### Fixed

- **ai-review**: accept Lintro Codex project isolation flags safely (#2293) (f94df3b)

## [0.138.0] - 2027-01-02

### Added

- **egress**: wire allowed-endpoints inputs on remaining 14 Enterprise Cloud jobs
  (#2290) (7b816bb)

### Fixed

- **workflows**: forward runner and egress inputs across all 10 nested callers (#2288)
  (cf964ab)

## [0.137.0] - 2027-01-02

### Changed

- **security**: fail closed on PR titles, Pages validation, and release signatures;
  support Enterprise egress (#2280) (a4cdabe)
- **egress**: switch workflow sync to Python and retire Bash preset stack (#2285)
  (f2d55f0)
- **ci**: enforce nested forwarding, Enterprise egress coverage, and example pin
  integrity (#2284) (036bd25)
- **egress**: read presets.json in site and maintenance checks (#2283) (d42c3c4)
- **egress**: add declarative presets data, Python renderer, and Bash parity tests
  (#2282) (eb854ad)

### Fixed

- **ci**: reconcile coverage staging, validation forwarding, and renamed-copy pin checks
  (#2275) (063a2c5)

## [0.136.0] - 2027-01-01

### Added

- **reports**: route AI review notices and superseded PR links through shared poster
  (#2273) (eed7c05)
- **reports**: settle outdated comments and keep preview history safe (#2271) (66e23c7)
- **reports**: keep earlier runs in each pull request comment by default (#2262)
  (628e175)
- **catalog**: say for every action and workflow whether the test project runs it
  (#2249) (b6a3cef)
- **title**: say what is wrong with this very title and show a right one (#2234)
  (bb6dc6b)
- **catalog**: `reusable-publish-site-comment` added as `preview`

### Changed

- **validate**: settle passing validation comments and isolate report artifacts (#2272)
  (f055a5c)
- **pages**: one way to publish a site (#2270) (ff72d46)
- **pages**: remove the Python and Node publishers (#2269) (f48164a)
- **pages**: put reports of the same run on the site (#2266) (a74d910)
- **pages**: publish the site with reports through the one publisher (#2265) (c765eb6)
- **pages**: stop before a private repository publishes a public site (#2263) (18f0b77)
- **security**: the pin check is red when GitHub gave no answer (#2260) (ad5bbf4)
- **catalog**: name the outside test of 34 more actions (#2250) (7768e4d)
- **reports**: add the subject "Site" and its decision table (#2252) (c583f60)
- **ci**: ask GitHub less often in the trial and stop at the limit (#2242) (59285e2)
- **security**: check all pinned actions with one or two requests (#2238) (90bf19e)
- **reports**: give every message one structure (#2233) (1e41d37)

### Deprecated

- **catalog**: input `deploy-job-name` on
  `reusable-deploy-site-with-reports` (#2203): Remove it; the check is
  called `Publish / Deploy to GitHub Pages`
- **catalog**: input `tooling-ref` on `reusable-publish-site-comment`
  (#995): Delete the input; the tooling checkout follows the workflow
  pin (`job.workflow_sha`), and a diverging value now fails unless
  `tooling-ref-allow-divergence` is true (#1368)

### Removed

- **catalog**: `publish-test-results` removed (was `preview`)
- **catalog**: `reusable-publish-test-results-pages` removed (was
  `preview`)
- **catalog**: `reusable-test-node-publish` removed (was `preview`)
- **catalog**: `reusable-test-python-publish` removed (was `preview`)

### Fixed

- **pages**: harden coverage staging, bundle collisions, and publish ordering (#2268)
  (fec0a54)
- **security**: keep the test results out of the coverage artifact (#2264) (af9016b)
- **security**: say why a pinned version could not be checked (#2259) (8dcc714)
- **release**: publish every version PR from the commit that was checked (#2258)
  (4128eaf)
- **canary**: start again by itself when GitHub fails to start a trial (#2257) (0f44888)
- **actions**: repair three actions that failed in the test project (#2255) (7594334)
- **docker**: ask the registry again when it wrongly says "not found" (#2251) (ded67ac)
- **reports**: read only the inputs a step names (#2248) (04945e8)
- **reports**: read the LCOV of ReportGenerator (#2247) (3dbd4fd)
- **actions**: a variable of the caller's job must not change what an action does
  (#2246) (c4f25b5)
- **ruby**: setup-ruby names the version of Bundler 4 too (#2245) (e8b699b)
- **docker**: docker-login finds its script in every project (#2236) (79db208)
- **reports**: make the comment and the page of the run one text (#2237) (ce083de)
- **enterprise**: ask the GitHub server of the run, with its own token (#2228) (fc001d0)

## [0.135.2] - 2027-01-01

### Fixed

- **reports**: read the coverage files that real projects write (#2226) (0a7d3cb)
- **pages**: respect require_success: false in a bundle manifest (#2229) (94f56ee)
- **security**: take the reports of a site from trusted runs alone (#2227) (34a1a26)
- **security**: let only documented names loosen a check (#2217) (a9229d2)
- **reports**: read every coverage file that llvm-cov can write (#2218) (fa31984)
- **node**: write Vitest's coverage where the workflow reads it (#2215) (ca33b58)
- **coverage**: count only the coverage.py files that are named (#2210) (5ad9d9a)

## [0.135.1] - 2026-12-31

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 403da43 (#2194)
  (6211f08)
- **reports**: accept green runs of pytest-results and of Vitest with type tests (#2205)
  (b5d91f6)

## [0.135.0] - 2026-12-31

### Added

- **reports**: add the coverage readers and the commands (#2198) (2775ed3)
- **reports**: add the readers of test tools and the report (#2195) (dab5e44)
- **catalog**: `upload-test-record` added as `preview`

### Changed

- **reports**: make every report, output and gate from one record (#2199) (a6d1b6a)
- **reports**: describe the switched reports and play them in tests (#2201) (9551e13)
- **reports**: remove the parsers and renderers nobody calls (#2202) (d7851be)

### Removed

- **catalog**: input `coverage-artifact-name` removed from
  `reusable-test-node`, `reusable-test-node-custom`,
  `reusable-test-node-run`; not deprecated first
- **catalog**: input `coverage-enabled` removed from
  `reusable-publish-test-summary`; not deprecated first
- **catalog**: input `coverage-format` removed from
  `check-coverage-threshold`, `reusable-publish-test-summary`; not
  deprecated first
- **catalog**: input `format` removed from `generate-coverage-comment`;
  not deprecated first
- **catalog**: input `max-files` removed from
  `generate-coverage-comment`; not deprecated first
- **catalog**: input `rich-coverage-comment` removed from
  `reusable-publish-test-summary`; not deprecated first
- **catalog**: input `show-file-coverage` removed from
  `generate-coverage-comment`; not deprecated first
- **catalog**: input `test-counts-unavailable` removed from
  `reusable-publish-test-summary`; not deprecated first
- **catalog**: input `tests-total-excludes-skipped` removed from
  `reusable-publish-test-summary`; not deprecated first

### Fixed

- **gate**: count only the latest attempt when matrix jobs share a name (#2193)
  (b49d0c9)
- **deps**: update dependency lintro to 0.195.5 (patch) (#2189) (30acee8)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to eee9a61 (#2184)
  (c1cb219)

## [0.134.0] - 2026-12-31

### Added

- **test-shell**: run several coverage processes on one machine (#2161) (6448b00)

### Changed

- **security**: say what leaves your repository (#2179) (4b4772b)
- **ci**: retire the Python skip proof from pull request runs (#2169) (a336a9b)

### Fixed

- **test-shell**: fail when no coverage process leaves a report (#2187) (dca0c2f)
- **security**: never publish Scorecard results of a repository that is not public
  (#2180) (af59aa5)
- **release**: correct the PyPI recovery advice in failure issues (#2167) (12850cf)
- **deps**: update dependency lintro to 0.195.4 (patch) (#2166) (c318ce6)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 4485e16 (#2162)
  (a9f3d1b)
- **deps**: update dependency lintro to 0.195.3 (patch) (#2165) (ff9a177)
- **ci**: settle the points left from the reviews of 30 December (#2159) (41a067c)

## [0.133.0] - 2026-12-30

### Added

- **reports**: read the test results of Jest and Vitest (#2145) (05c86ce)
- **reports**: join the records of several jobs and add up shards (#2144) (9ffdc57)
- **reports**: add the record of a test run and its rules for numbers (#2139) (54ecfc4)
- **site**: show in the catalogue where each entry runs (#2134) (582ec3a)
- **catalog**: stop early with a clear message on GitHub Enterprise Server (#2129)
  (4df6b6c)
- **catalog**: say on which GitHub setups each workflow and action runs (#2113)
  (bb88cb4)

### Changed

- **quality**: record a decision for every shell script (#2138) (8258113)
- **release**: add the release tag protection policy and inventory (#2132) (a197285)
- **node**: name the host Bun needs in a custom network list (#2117) (9bb0b58)
- **gate**: notice the end of the last check within one or two looks (#2147) (a844317)
- **canary**: start the longest sample workflows first and ten at once (#2146) (bfa7bb7)
- **reports**: add real result files of ten more test tools (#2136) (98b2b77)
- **quality**: fail pull requests that add net Bash without a label (#2135) (88779ca)
- **reports**: add real pytest result files with a hand-written truth (#2133) (90fa800)
- **quality**: write down the script language rule and check untested Bash (#2127)
  (daf4002)
- **deps**: update dependency nextest-rs/nextest (#2126) (82dc576)
- **deps**: update peter-evans/create-pull-request action to v8.1.5 (patch) (#2068)
  (a0e0ec7)
- **deps**: catch up on Renovate updates (#2119) (c85e066)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.132.0 (minor) (#2094) (5d79cd6)
- **deps**: update dependency ajv to 8.21.0 (minor) (#2105) (fbcb675)

### Fixed

- **ci**: retry the Lintro image and name the cause of three failures (#2158) (b614307)
- **ci**: remove signed links from errors and unconfirmed examples from issues (#2157)
  (1e3bfe5)
- **canary**: check the deciding job and the commit behind each changed file (#2155)
  (2a5eed5)
- **release**: stop when the history cannot be read and check every pushed image tag
  (#2154) (af4ba5f)
- **coverage**: reject contradictory reports and incomplete conversions (#2151)
  (7323545)
- **ci**: refuse impossible runner readings and run the real Enterprise Server stops
  (#2150) (21aed68)
- **ci**: correct the Bash checks and keep dollar signs readable in reports (#2152)
  (5878467)
- **gate**: require proof before the outside test is skipped (#2149) (919a7aa)
- **tests**: stop two checks from failing at random (#2142) (58a0b96)
- **comments**: show dollar signs as written instead of as a formula (#2137) (766d2e2)
- **gate**: finish the quiet period when the time limit is reached with nothing pending
  (#2130) (3e61816)
- **test-shell**: read shard coverage through the validated reader (#2124) (8ff266e)
- **coverage**: make Istanbul merge counter safe under errexit (#2121) (bea9de9)
- **deps**: update lintro (#2116) (18088c2)
- close the gaps found in the review of 29 December (#2114) (fc54adc)
- **docker**: check out the caller repository in the per-platform health job (#2111)
  (942ed4c)
- **gate**: refuse a cancelled run that never started its jobs in this repository
  (#2109) (8c94f07)

## [0.132.0] - 2026-12-29

### Added

- **runners**: switch private repositories off Blacksmith before free minutes end
  (#2107) (f002257)
- **gate**: let repositories refuse a cancelled run that never started its jobs (#2096)
  (4deea40)
- **canary**: run the release fixtures one at a time on request (#2093) (a0989c0)

### Changed

- **test-python**: run the Python tests in parallel on 3.14 (#2106) (1d8c547)

### Fixed

- **release**: refuse wrong tags and report failed calculations and untagged releases
  (#2108) (639ba32)
- **docker**: never publish an image without checking the digest to sign (#2104)
  (ddb5d86)
- **test-shell**: never let a broken coverage report pass the shell coverage check
  (#2100) (bbcb4ab)
- **release**: hand over to a newer run when main moves during a release (#2101)
  (cdeaf8a)
- **coverage**: show the real branch coverage for Python projects (#2099) (21fe0aa)
- **test-summary**: wait longer for test results GitHub lists but does not serve yet
  (#2098) (5336215)
- **python**: isolate Pipenv settings and remove its redirect file (#2092) (d319cad)

## [0.131.1] - 2026-12-29

### Changed

- **security**: describe private consumers by count in tracked files (#2078) (ca0bb18)
- **deps**: update all major dependencies to 6.0.0 (major) (#2070) (61c7c86)
- **deps**: update dependency poetry to 2.5.4 (patch) (#2067) (0828cbf)
- **deps**: catch up on all Renovate updates (#2066) (2a5bb20)

### Fixed

- **maintenance**: report private duplication sources as counts only (#2077) (1cb41c0)
- **deps**: update dependency lintro to 0.195.1 (patch) (#2074) (783b1f6)
- **deps**: update lintro (#2039) (f6c3ade)
- **npm**: wait for platform downloads before publishing the launcher (#2072) (c60f6df)

## [0.131.0] - 2026-12-26

### Added

- **release**: check that every release channel shows the new version (#2055) (f16e790)
- **catalog**: `reusable-release-channel-check` added as `preview`

### Changed

- **release**: resume the missing files of a partially uploaded PyPI release (#2065)
  (e9207a9)
- **auto-rerun**: match a signature only when the failed job's shape agrees (#2042)
  (6319f55)

### Deprecated

- **catalog**: input `tooling-ref` on `reusable-release-channel-check`
  (#995): Delete the input; the tooling checkout follows the workflow
  pin (`job.workflow_sha`), and a diverging value now fails unless
  `tooling-ref-allow-divergence` is true (#1368)

### Fixed

- **canary**: abort dispatch on journal append failure and deduplicate run IDs in
  visibility checks (#2063) (7dc8cd6)
- **security**: guard the fixed cleanup branch like legacy ones (#2058) (0eb07a8)
- **release**: enforce version boundary and keep floating tags forward (#2060) (cce5a4c)
- **release**: match only bot-authored failure issues and one JSON document (#2061)
  (9caad1e)
- **security**: pin the repository scope of each App token mint (#2057) (aa83676)
- **auto-rerun**: read rerun budgets as base 10 so 08 cannot fail open (#2059) (9bd3a3c)
- **security**: harden SBOM report-mode staging against symlinks (#2056) (a13dd75)
- **security**: keep a cleanup branch that moved before its delete (#2045) (c8769a6)
- **release**: skip a tag already released on an ancestor commit (#2043) (55df83a)

## [0.130.1] - 2026-12-26

### Changed

- **deps**: update dependency google/osv-scanner to v2.8.1 (patch) (#2030) (b7b4e8d)

### Fixed

- **deps**: update lintro to 0.194.0 (#2038) (be68c4f)
- **deps**: update dependency astro to 7.5.3 (patch) (#2033) (ce43ca1)

## [0.130.0] - 2026-12-26

### Added

- **release**: report a run left waiting for environment approval (#2023) (fc6d474)
- **python**: support Poetry extras through the existing extras input (#2010) (ecfe0fc)
- **catalog**: `reusable-pending-approval-reporter` added as `preview`

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.129.0 (minor) (#1950) (9872cd6)
- **test-shell**: refresh the BATS duration snapshot (#2022) (3c84e32)
- **canary**: classify the pytest-results negative fixture workflows (#2021) (34f2de4)
- **deps**: update step-security/harden-runner (#1967) (09e5c73)
- **deps**: override css-select to 7 to clear domutils advisories (#2016) (ef50d76)

### Deprecated

- **catalog**: input `tooling-ref` on
  `reusable-pending-approval-reporter` (#995): Delete the input; the
  tooling checkout follows the workflow pin (`job.workflow_sha`), and a
  diverging value now fails unless `tooling-ref-allow-divergence` is
  true (#1368)

### Fixed

- **ci**: repair the four failures keeping main red (#2031) (678af68)
- **deps**: update dependency lintro to 0.193.0 (minor) (#2028) (31b94c1)
- **deps**: update dependency @anthropic-ai/claude-code to 2.1.356 (patch) (#1514)
  (e59554a)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 3e7b69f (#2017)
  (da65172)
- **security**: close cleanup PRs when the suppression file is deleted (#2024) (b385467)
- **auto-rerun**: serialise per target run and check its live attempt before a rerun
  (#2027) (b848455)
- **npm**: retry the attestation check after publish (#2026) (66d3a08)
- **release**: validate the tag input of the release failure notifier (#2025) (ea03133)
- **security**: guard every App token mint against widened permissions (#2018) (5bbb4f4)
- **sbom**: keep the lgtm-ci tooling checkout out of generated SBOMs (#2009) (5b088ac)
- **canary**: retain branches for unseen runs and preserve results after PR closure
  (#2020) (6293f2e)
- **tests**: guard against assertpy multi-arg does_not_contain false passes on strings
  (#2019) (e422a6b)
- **deps**: update dependency @openai/codex to 0.179.0 (minor) (#1969) (2425161)
- **sbom**: verify the pinned Syft archive for release assets (#2007) (6914082)

## [0.129.0] - 2026-12-22

### Added

- **setup-node**: add pnpm and split npm/pnpm caches to the Node reusables (#1992)
  (b90b6f0)

### Changed

- **sbom**: record the private-repository canary results and a Blacksmith quick start
  (#1998) (e77bcf2)

### Fixed

- **apt**: pin the runner's apt mirror list to allowed hosts (#1997) (3277a6a)

## [0.128.0] - 2026-12-22

### Added

- **python**: add Poetry 2 as a package manager for setup-python, run-pytest and
  reusable-test-python (#1990) (c30c3b7)
- **python**: add package-manager to reusable-test-python (#1988) (e231c2e)
- **python**: wire package-manager into setup-python, run-pytest and run-tests (#1987)
  (0600bc8)
- **python**: add shared package-manager library and Pipenv support in setup-python and
  run-pytest (#1986) (e10d16f)
- **setup-node**: add npm package-manager support and package-managers contract (#1985)
  (fac95ea)
- **ai-review**: give lintro a repository to fetch the PR head into, and pass review
  depth and strictness (#1978) (3f3c300)

### Changed

- **sbom** (**BREAKING** for private/internal `release-assets` callers): verification
  modes that never write to public transparency logs (#1981) (1fc6562). Private and
  internal repos now default to `github-attestation` instead of public Rekor; see
  [docs/migration/v0.128.md](docs/migration/v0.128.md) for required permissions/plan
  or opting into `digest` / `keyless-public`.
- **deps**: update dependency @playwright/test to 1.66.1 (patch) (#1991) (7645547)

### Fixed

- **deps**: update dependency lintro to 0.192.0 (minor) (#1989) (8c1217f)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 5cbee33 (#1976)
  (3df9450)
- **test-python**: pin uv version instead of latest (#1983) (51e6c05)
- **test-summary**: name junit-artifact legs after artifacts for one match (#1979)
  (d914d87)

## [0.127.0] - 2026-12-21

### Added

- **release**: auto-merge version PRs that only release tool-pin bumps (#1952) (27f3dbc)

### Changed

- **deps**: lock file maintenance (#1970) (73d4dda)
- **quality**: enable `mypy-cache` by default in the lint workflow and `run-quality`.
  Only successful default-branch pushes save cache entries (#1957).

### Fixed

- **release,security**: harden tool-pin release gate and legacy vuln-cleanup PR
  ownership (#1977) (a12208b)
- **quality**: restrict mypy cache saves to successful default-branch pushes (#1975)
  (f7b206b)
- **ci**: share one PEP 440 ordering between osv_versions and tool_pin_rules (#1966)
  (6d7a0ba)
- **security**: keep one descriptive vuln-suppression cleanup PR per repo (#1947)
  (ef7d92f)
- **quality**: persist the mypy cache across lint runs (#1956) (6c52f04)
- **test-shell**: fetch the duration snapshot commit instead of relying on checkout
  parents (#1951) (9d9ef67)
- **renovate**: land lintro bumps and release them without catch-ups (#1945) (9cd69a8)

## [0.126.0] - 2026-12-18

### Added

- **site**: add the Astro and turbo-themes docs site for GitHub Pages (#1925) (750c9be)

### Changed

- **repo**: generate workflow references and split the caller guides (#1923) (256fa47)
- **readme**: add a pinned quick start and group stable components by task (#1921)
  (12424a7)
- **deps**: catch up on all Renovate updates (#1942) (f62b3c3)
- **deps**: update dependency anchore/grype to 0.124.0 (minor) (#1941) (dee392d)
- **deps**: run site jobs on Node 26 and keep TypeScript 6 for astro check (#1809)
  (edd0058)
- **deps**: catch up on all Renovate updates (#1936) (3435166)
- **deps**: update dependency @playwright/test to 1.66.0 (minor) (#1927) (baa9108)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.125.0 (minor) (#1924) (2248109)

### Fixed

- **deps**: update astro monorepo (#1928) (0fb4f03)
- **deps**: update dependency @openai/codex to 0.177.4 (patch) (#1906) (edc964d)
- **release**: escape HTML-like placeholders in changelog entries (#1930) (8bd199c)

## [0.125.0] - 2026-12-16

### Added

- **security**: audit and prune stale Trivy image suppressions (#1911) (fc40b44)
- **docker**: honor the caller's root .trivyignore in image scans (#1910) (d9f991c)
- **tests**: compare Bash and Python ports on shared fixtures (#1905) (b7a9ee4)
- **tests**: add workflow and composite action YAML queries (#1903) (4933699)
- **playwright**: expose browser install and apt timeouts (#1900) (c0d6e57)
- **lintro**: report the effective version and source in CI (#1899) (5fa6190)
- **test-node**: let callers restrict shared dependency caching (#1891) (e29ca66)
- **catalog**: `reusable-trivyignore-check` added as `preview`

### Changed

- **sbom**: verify signed release assets before uploading (#1916) (4e17059)
- **pages**: refuse untrusted triggers in the bundled-site deployer (#1884) (729c60b)
- **pytest-results**: prove the example's producer, upload and publisher chain for each
  outcome (#1913) (ce8bb36)
- **test-shell**: measure the duration shard rollout on hosted PRs (#1915) (a3ba23f)
- **deps**: update dependency uv to 0.13.16 (patch) (#1914) (321dbb1)
- **notify**: port Slack and Discord notifications to Python (#1908) (43fbe97)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.30.0 (minor) (#1466)
  (761dca5)
- **deps**: update github-actions (#1420) (c587f42)
- **deps**: update dependency rust-cross/cargo-xwin to v0.25.0 (minor) (#1868) (975f54b)
- **release**: supersede stale version PRs when the bump grows (#1898) (f44709f)
- **test-shell**: balance coverage shards by recorded duration (#1886) (f599e25)
- **deps**: update dependency nextest-rs/nextest (#1882) (8fc89c3)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.124.0 (minor) (#1394) (7b8f89f)

### Deprecated

- **catalog**: input `concurrency-scope` on `reusable-ai-review`,
  `reusable-build-rust-binaries` (#1352): None: delete the input and set
  concurrency on the caller (AI review: the per-PR block in
  docs/reusable-workflows.md; Rust: docs/workflows/testing.md)
- **catalog**: input `tooling-ref` on `reusable-trivyignore-check`
  (#995): Delete the input; the tooling checkout follows the workflow
  pin (`job.workflow_sha`), and a diverging value now fails unless
  `tooling-ref-allow-divergence` is true (#1368)

### Fixed

- **python-release**: verify PyPI attestations against the build reusable by default
  (#1912) (3d702fd)
- **test-summary**: pass the producer's own result from every test facade (#1909)
  (121ccd2)
- **deps**: update @anthropic-ai/claude-code to 2.1.348 (#1907) (6af2fd8)
- **ci**: remove workflow-level concurrency groups from non-deploy reusables (#1904)
  (81da218)
- **security-audit**: guard the formatter's stderr and show its warnings (#1902)
  (6b3c51f)
- **apt**: soften the notice for a missing harden-runner config (#1901) (ae0030f)
- **coverage**: state the enforced per-metric thresholds in the coverage comment (#1897)
  (3b28581)
- **actions**: track both Bun lockfiles in setup-node (#1892) (41237c9)
- **coverage**: read Istanbul summaries and drop false LCOV statements (#1890) (78e5630)
- **vuln-suppression**: isolate PR checks and gate cleanup writes (#1889) (0827209)
- **docker**: isolate staging digest artifacts by image and platform (#1887) (87603a0)
- **required-check**: isolate results downloads in runner.temp (#1883) (e581249)

## [0.124.0] - 2026-12-14

### Added

- **release**: add an opt-in daily version PR window and safe bump changes (#1872)
  (02a7d6f)
- **test-summary**: name unexpected passes in results.v1 and the comment (release B)
  (#1880) (381bb1c)

## [0.123.0] - 2026-12-14

### Added

- **test-summary**: verdict-first comment layout; results.v1 readers accept
  unexpected_passes (release A) (#1874) (390d50d)
- **actions**: add pytest-results to publish a pytest report without installing anything
  (#1873) (f57b532)
- **catalog**: `pytest-results` added as `preview`

### Fixed

- **junit**: name a teardown pytest.skip as the cause of a refused report (#1875)
  (7ef8fbd)
- **test-summary**: keep the producer result when its results artifact is missing
  (#1871) (b4ac0a8)
- **log**: print log messages literally on one line and forbid echo -e in CI scripts
  (#1863) (fc8c753)

## [0.122.0] - 2026-12-12

### Added

- **run-pytest**: write a JUnit report so expected failures show their marker reasons,
  with a junit-reasons input to turn it off (#1850) (bf8be85)
- **quality**: add an opt-in tooling pin scope that holds only jobs that may carry the
  tooling App token (#1849) (fefcebe)

### Changed

- **release**: fail when a repository tracks files under the reserved tooling path
  (#1851) (1a18ead)
- **deps**: update dependency uv to 0.13.15 (patch) (#1865) (cfd38d4)
- **lint**: align Python formatting and checks at 88 columns (#1861) (cb5cfbf)

### Fixed

- **cache**: rotate uv keys once, recreate environments and fetch pre-built wheels each
  run (#1864) (b605ae6)
- **playwright**: print the version and cache path safely in run-playwright-tests
  (#1862) (8ccfe68)

## [0.121.1] - 2026-12-12

### Fixed

- **egress**: add the proven missing preset hosts and a dependency-review preset (#1848)
  (4e0006a)

## [0.121.0] - 2026-12-11

### Added

- **egress**: opt out of egress blocking with the LGTM_CI_EGRESS_POLICY variable (#1842)
  (decc25e)

### Changed

- **deps**: catch up on all Renovate updates (#1822) (d9aaeed)

### Fixed

- **junit**: accept pytest's report for an expected failure raised in teardown (#1839)
  (3e5ecc1)
- **lintro-version**: name the file and line the version check compared (#1843)
  (f402891)
- **inline-blocks**: report installer drift and workflow drift in one check run (#1838)
  (aba8e92)
- **playwright**: print the launcher's version through the safe-display helper in the
  runner check (#1840) (826085f)

## [0.120.0] - 2026-12-10

### Added

- **playwright**: add install-playwright-browsers for any launcher, such as Python
  (#1808) (d1d8d9c)
- **catalog**: `install-playwright-browsers` added as `preview`

### Changed

- **deps**: update dependency uv to 0.13.14 (patch) (#1814) (4b211b8)

## [0.119.6] - 2026-12-10

### Fixed

- **security-comment**: decide expiry of unclassified suppressions with the suppression
  check's shared rules (#1807) (ff3f59a)

## [0.119.5] - 2026-12-10

### Fixed

- **apt**: retry a pool .deb 404 on an Ubuntu archive host after a fresh update (#1810)
  (4cf7097)

## [0.119.4] - 2026-12-10

### Fixed

- **vuln-suppression**: name the cause when the cleanup PR cannot be created (#1806)
  (3abe6d7)

## [0.119.3] - 2026-12-10

### Changed

- **deps**: catch up on all Renovate updates (#1799) (6249ea4)
- **deps**: catch up on all Renovate updates (#1795) (df1986c)

### Fixed

- **maintenance**: stop the script-path pattern backtracking exponentially (#1805)
  (7194c6b)

## [0.119.2] - 2026-12-09

### Changed

- **deps**: catch up on all Renovate updates (#1792) (33208d1)

### Fixed

- **release**: stage the prepared tree when the tooling directory is gitignored (#1793)
  (a3bd589)

## [0.119.1] - 2026-12-07

### Fixed

- **deps**: catch up outstanding dependency and tooling updates (#1785) (9bed3bf)

## [0.119.0] - 2026-12-01

### Added

- **gate**: reusable re-run companion for the all-checks gate (#1769) (012b91f)
- **catalog**: `reusable-all-checks-gate-rerun` added as `preview`

### Deprecated

- **catalog**: input `tooling-ref` on `reusable-all-checks-gate-rerun`
  (#995): Delete the input; the tooling checkout follows the workflow
  pin (`job.workflow_sha`), and a diverging value now fails unless
  `tooling-ref-allow-divergence` is true (#1368)

### Fixed

- **release**: turn auto-merge off in a separate job after a red or cancelled version-PR
  run (#1780) (e525c70)

## [0.118.0] - 2026-12-01

### Added

- **release**: toolchain, hook-only egress and an output path list for the
  version-update hook (#1760) (589652d)

## [0.117.1] - 2026-11-30

### Fixed

- **release**: compute the version PR on the live default branch and fail closed on
  stale or unreadable state (#1758) (a98fc37)

## [0.117.0] - 2026-11-30

### Changed

- **sbom**: **BREAKING** — accept only expected, verified files in the release uploader
  (#1754) (a0dd82f). **Migration:** `docs/migration/v0.117.md` lists each case (file
  names outside the default list, a full re-run after a successful upload, `python3` on
  the runner) with its error message and what to set.
- **comments**: cut the lines before the first heading in one pass (#1737) (7ae3ba6)

## [0.116.5] - 2026-11-24

### Fixed

- **test-python**: bound aggregate gh calls without coreutils timeout on macOS runners
  (#1730) (4fc5f53)

## [0.116.4] - 2026-11-24

### Changed

- **test-summary**: stop the rejected tests-skipped check depending on the run's commit
  SHA (#1735) (834f5a6)

### Fixed

- **comments**: keep comment bodies out of shell traces in the poster and its tests
  (#1731) (26e53f3)

## [0.116.3] - 2026-11-21

### Fixed

- **comments**: replace a stale comment with a no-result notice when the body is over
  GitHub's 262,144-byte limit (#1715) (a275d8c)

## [0.116.2] - 2026-11-21

### Fixed

- **comments**: malformed or partial results files never render as passing (#1718)
  (a817f59)

## [0.116.1] - 2026-11-20

### Fixed

- **ci**: an automatic re-run can no longer cancel the current run, and the apt install
  timeout in the direct Playwright job is infrastructure once (#1710) (c844e70)

## [0.116.0] - 2026-11-20

### Added

- **test-summary**: count from JUnit reports with a junit-artifact input (#1709)
  (b725c24)

## [0.115.0] - 2026-11-20

### Added

- **test-summary**: count expected failures and unexpected passes in results.v1 and list
  their reasons in the comment (#1702) (9185446)
- **comments**: comment-fields, caller-supplied labelled values on every comment (#1703)
  (ffc8b47)

## [0.114.0] - 2026-11-20

### Added

- **vuln-suppression**: open the cleanup pull request with an optional GitHub App token
  (#1691) (db0c1ab)

### Fixed

- **egress-profile**: let audit and none copies pass the tooling App and inline-shell
  validators (#1699) (25529ba)
- **comments**: sanitise untrusted text in every PR comment through one shared sanitiser
  (#1681) (88b6772)

## [0.113.1] - 2026-11-20

### Fixed

- **test-summary**: show skipped tests, count pytest errors as failed and compute the
  pass rate over tests that ran (#1690) (cca30e3)
- **canary**: excuse an aggregate job whose own prepare job failed on a harden-runner
  agent (#1683) (2cd5657)

## [0.113.0] - 2026-11-20

### Changed

- **egress**: refuse harden-runner's eBPF fallback agent unless opted in, and print the
  agent's start-up error at job start (#1672) (3233932)

### Fixed

- **comments**: update only own leading-marker comments and use random output delimiters
  (#1680) (307781f)

## [0.112.3] - 2026-11-19

### Fixed

- **auto-rerun**: classify transient harden-runner agent failures as infrastructure
  (#1667) (fecd6c9)

## [0.112.2] - 2026-11-19

### Fixed

- **ci**: save the Playwright and kcov caches only from exact default-branch pushes
  (#1660) (016807a)
- **canary**: sweep stale canary refs of every candidate SHA, capped per run (#1656)
  (b3a7b26)
- **apt**: fail over across egress-allowed archive hosts through private mirror lists
  (#1665) (1c3673f)

## [0.112.1] - 2026-11-19

### Changed

- **test-shell**: cache the kcov build, save it from default-branch pushes only, bound
  the install steps (#1658) (0112e4f)

### Fixed

- **apt**: point Ubuntu archive sources at egress-allowed hosts instead of the runner
  mirror list (#1662) (51f80f0)

## [0.112.0] - 2026-11-19

### Changed

- **egress**: drop unproven preset hosts, check the attestation store daily and narrow
  the recover resume jobs (#1655) (cff9ec0)

## [0.111.1] - 2026-11-19

### Changed

- **repo**: add an AGENTS.md with the standing context for agents (#1649) (ff29c64)
- **playwright**: skip the browser install on a cache hit and install system packages
  only when missing (#1651) (8561fc0)
- **ci**: generate the custom node test reusable from the facade (#1650) (80cd6c8)
- **python**: enforce docstrings and module length in scripts/ci, fix the small gaps
  (#1648) (d742b6f)
- **python**: enforce the test standard with a shrinking baseline and convert two pilots
  (#1647) (1bdb73a)
- **ci**: enforce script files over inline shell and move the hand-written blocks
  (#1646) (ab18b1b)

### Fixed

- **canary**: prune stale refs pinned by fixture runs that never started (#1653)
  (3c10ec5)

## [0.111.0] - 2026-11-17

### Changed

- **egress**: list the results storage hosts once and embed only the presets a workflow
  accepts (#1643) (e2bc968)
- **canary**: classify the tooling App credential fixture workflows (#1641) (0d4d452)

## [0.110.0] - 2026-11-17

### Added

- **tooling**: accept the tooling App credential in the release and publish reusables
  (#1640) (af312dd)

## [0.109.0] - 2026-11-17

### Added

- **tooling**: accept the tooling App credential in the test, quality, security, gate
  and Pages reusables (#1638) (0ec8ad3)

## [0.108.0] - 2026-11-17

### Added

- **tooling**: accept the tooling App credential in the Docker and artifact-report
  reusables (#1636) (a7db498)

## [0.107.0] - 2026-11-17

### Added

- **tooling**: accept the tooling App credential in the test-family reusables (#1634)
  (8099f6a)

## [0.106.0] - 2026-11-17

### Added

- **tooling**: accept a GitHub App credential for the tooling checkout (pilot) (#1629)
  (343b76c)

## [0.105.2] - 2026-11-17

### Changed

- **test-shell**: simplify the BATS durations helper and show refused shards (#1615)
  (aef8527)

### Fixed

- **security**: remove a stale suppression only when the entry and the scan are fully
  understood (#1621) (b015528)

## [0.105.1] - 2026-11-17

### Changed

- **coverage**: measure seven more Python files under the coverage floor (#1612)
  (d6114b8)

### Fixed

- **artifacts**: retry a result download that answers a transient server error (#1610)
  (4702a0d)

## [0.105.0] - 2026-11-16

### Added

- **scripts**: route the security scripts through run_python and harden the probe
  (#1608) (67c533a)

## [0.104.0] - 2026-11-16

### Added

- **ci**: raise the Python coverage floor to 80 and count new scripts (#1599) (2c8607e)

## [0.103.0] - 2026-11-16

### Added

- **egress**: generate copies under a block, audit or none egress profile (#1600)
  (129f3a9)

### Fixed

- **canary**: dispatch a fixture again when GitHub never starts its run (#1602)
  (f14ff4b)

## [0.102.0] - 2026-11-16

### Added

- **test-shell**: record per-file BATS durations on main (#1595) (ffc6168)

## [0.101.0] - 2026-11-16

### Added

- **scripts**: fail clearly when the runner's Python is older than 3.11 (#1592)
  (01e9b0d)

## [0.100.1] - 2026-11-16

### Fixed

- **egress**: close the DNS check's parsing and decoding gaps (#1589) (0d91acb)

## [0.100.0] - 2026-11-16

### Changed

- **release**: remove the preview reusable-release-multi-ecosystem.yml (#1587) (c5e5e99)

### Removed

- **catalog**: `reusable-release-multi-ecosystem` removed (was
  `preview`)

## [0.99.0] - 2026-11-16

### Added

- **egress**: scheduled DNS check that every allow-listed host resolves (#1583)
  (7e0ddda)

### Fixed

- **egress**: reach the DNS resolver by address under harden-runner (#1586) (b2c663c)

## [0.98.8] - 2026-11-15

### Fixed

- **security**: recheck the harden-runner agent before every external write (#1580)
  (111ac1f)

## [0.98.7] - 2026-11-14

### Fixed

- **network**: back off long enough on 429/5xx in download_with_retries (#1576)
  (62af2a5)

## [0.98.6] - 2026-11-14

### Fixed

- **apt**: give every apt-get call a wall-clock deadline (#1573) (7f2be40)

## [0.98.5] - 2026-11-14

### Fixed

- **security**: fail public repositories on self-hosted runners in the harden-runner
  check (#1569) (aca5757)
- **playwright**: bound and retry the browser install so a hung download fails fast
  (#1567) (c6ff4b1)

## [0.98.4] - 2026-11-14

### Changed

- **ai-review**: keep review-state artifacts for 90 days (#1543) (7c80ef8)

### Fixed

- **test-shell**: retry shard artifact downloads and report download failures (#1565)
  (7b993b4)

## [0.98.3] - 2026-11-14

### Fixed

- **release**: release Cargo workspace members that inherit their version (#1560)
  (dacacff)

## [0.98.2] - 2026-11-14

### Fixed

- **release**: regenerate the workspace-root Cargo.lock for a member manifest (#1557)
  (35b8575)

## [0.98.1] - 2026-11-14

### Fixed

- **release**: run no caller code in the built-in version updaters (#1553) (c45ca06)

## [0.98.0] - 2026-11-13

### Added

- **release**: fold multi-ecosystem versioning into reusable-release-version-pr (#1546)
  (fbb7690)

### Changed

- **security**: verify the harden-runner agent at job start and end (#1550) (eefc758)
- **ci**: check the release twin reusables for drift (#1544) (7c9bf5a)

### Fixed

- **egress**: drop the unresolvable actions.githubusercontent.com host (#1547) (a139c3f)

## [0.97.1] - 2026-11-13

### Fixed

- **bats**: keep PARALLEL out of the bats environment under --jobs (#1541) (24c7c9f)
- **test-summary**: count shell results from bats' own report, not the console (#1540)
  (62f69eb)

## [0.97.0] - 2026-11-13

### Changed

- **npm**: remove the deprecated reusable-publish-npm.yml (#1535) (ae82449)
- **measure-actions**: freeze the clock in the persisted-pagination test (#1536)
  (494903e)
- **catalog**: refresh the consumer registry (#1534) (eecb69a)

### Removed

- **catalog**: `reusable-publish-npm` removed (was `deprecated`)

### Fixed

- **coverage**: publish coverage and test totals only from finished shards (#1533)
  (16a4fd4)

## [0.96.2] - 2026-11-13

### Changed

- **ci**: generate or shorten the last inline run: blocks (#1529) (ab2a590)

### Fixed

- **coverage**: instrument every coverage-include-path, and floor the extracted code
  (#1530) (f61a61b)

## [0.96.1] - 2026-11-13

### Changed

- **ci**: fit the last message-only steps in three lines (#1527) (cbd4316)
- **ci**: fit the readiness identity guard in three lines (#1523) (65a3801)

### Fixed

- **e2e**: keep the canary's infra retry for dead e2e-matrix shards (#1525) (77f1cd0)

## [0.96.0] - 2026-11-13

### Added

- **actions**: one apt helper with timeouts, bounded retries and third-party source
  filtering (#1507) (6b3e6f6)
- **egress**: check GitHub's results storage hosts against the presets daily (#1501)
  (fcd55b5)

### Changed

- **canary**: describe the split Docker check steps (#1521) (a56b997)
- **ci**: generate the tooling-ref guard so it never trusts its target (#1522) (3125c10)
- **ci**: generate the verified Trivy install from one tested script (#1520) (712546a)
- **ci**: ratchet inline run: blocks in workflows and actions (#1519) (32ac03a)
- **deps**: update dependency uv to 0.13.8 (patch) (#1511) (a622d12)
- **playwright**: refresh apt lists once on the Linux install path (#1512) (d81595e)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 5ec38eb (#1499)
  (2e12944)

### Fixed

- **playwright**: PR comment lists native failed tests and shows duration (#1518)
  (7351b0f)
- **e2e**: merged matrix totals sum every shard (#1517) (320f78d)
- **actions**: run-pytest sets up Python without the self-repository reference (#1515)
  (2b5cc52)
- **egress**: allow GitHub's release asset host in the playwright and npm-publish
  presets (#1513) (3e49591)
- **canary**: retry the apt helper's final network error once (#1510) (f4f251b)
- **deps**: update lintro (#1509) (3b903fe)
- **deps**: update lintro (#1508) (b832b3a)
- **deps**: update lintro (#1502) (07a7c9b)
- **canary**: treat every Docker gate fixture's check job as a downstream report (#1506)
  (9a26ba3)
- **egress**: replace the *.blob.core.windows.net wildcard with GitHub's exact results
  hosts (#1497) (18939ea)
- **deps**: update lintro (#1496) (da632db)
- **canary**: retry a fixture once on a confirmed infrastructure signature (#1494)
  (086f574)
- **deps**: update lintro (#1493) (3906357)
- **ci**: run the tests when a draft pull request is marked ready (#1491) (bb9e1cf)
- **deps**: update dependency lintro to 0.180.6 (patch) (#1489) (a12267a)

## [0.95.0] - 2026-11-12

### Added

- **tooling**: retire the tooling token allowlist; every rule applies to every reusable
  (#1490) (e249b9b)
- **release**: hand the version-update hook its tooling as a digest-checked artifact
  (#1488) (dcc5847)
- **tooling**: take the optional tooling token in the release, build and publish
  reusables (#1487) (5a31ffb)
- **tooling**: take the optional tooling token in the test, quality, security, gate and
  Pages reusables (#1485) (6bd40a9)
- **tooling**: take the optional tooling token in the Docker and artifact-report
  families (#1483) (26d9c53)
- **tooling**: take the optional tooling token in publish-test-summary and its callers
  (#1481) (47d0bed)
- **tooling**: optional tooling token for checkout-and-harden and a pilot reusable
  (#1477) (cf0c09e)

### Fixed

- **deps**: update lintro (#1486) (6a99e48)
- **deps**: update dependency lintro to 0.180.4 (patch) (#1484) (b6e93e1)
- **deps**: update lintro (#1482) (0f7f6b1)
- **deps**: update lintro (#1480) (5fcfeb8)
- **deps**: update lintro (#1479) (e13502b)

## [0.94.0] - 2026-11-11

### Changed

- **migration**: mark the version-PR token change as breaking for v0.94.0 (#1473)
  (58527d3)

### Fixed

- **pypi**: stage prepare-pypi-upload tooling from the action's own repository (#1468)
  (0b4cd66)
- **canary**: gate on the fixture's two-shard E2E matrix workflow (#1470) (149f555)
- **release**: list the version-PR write token permissions, workflows write by default
  (#1463) (dd202d8)

## [0.93.2] - 2026-11-11

### Changed

- **deps**: update dependency anchore/grype to 0.121.3 (patch) (#1416) (0f4d186)
- **deps**: update dependency anchore/syft to v1.57.1 (patch) (#1417) (8700f5a)

### Fixed

- **pages**: run configure-pages in the deploy job of reusable-deploy-site-with-reports
  (#1462) (d9584d5)
- **release**: stage the version hook delta through info/exclude (#1460) (7b9cf32)
- **test-shell**: run this repository's shell coverage on 8 shards (#1465) (0c24392)
- **test-e2e**: drop the scalar total_shards key from the E2E matrix (#1461) (ee2f20f)
- **deps**: update lintro (#1452) (3e25392)
- **deps**: update lintro (#1418) (3c0046f)

## [0.93.1] - 2026-11-09

### Fixed

- **reusables**: refuse a tooling-ref that diverges from job.workflow_sha (#1414)
  (5894f52)
- **deps**: update dependency lintro to 0.178.2 (patch) (#1411) (443ffbd)

## [0.93.0] - 2026-11-09

### Added

- **build-artifact**: resolve a default Node version from the caller checkout (#1388)
  (e1abdcc)

### Changed

- **canary**: prove reusable-all-checks-gate and reusable-required-check in the external
  fixture and promote them (#1405) (34d5ad9)
- **catalog**: `reusable-all-checks-gate` tier `preview` → `stable`
- **catalog**: `reusable-required-check` tier `preview` → `stable`

## [0.92.2] - 2026-11-09

### Fixed

- **test-summary**: omit the counts table when no test counts were parsed (#1386)
  (1cc4d9f)

## [0.92.1] - 2026-11-09

### Fixed

- **test-shell**: empty coverage shards upload markers and the coverage merge fails
  closed per shard (#1389) (8621a69)

## [0.92.0] - 2026-11-09

### Added

- **release**: document installation-token writes and accept a client-id App mint
  (#1398) (9612871)

## [0.91.2] - 2026-11-09

### Fixed

- **security-events**: grant actions: read on SARIF-uploading jobs and document it as a
  caller permission (#1387) (983d6b1)

## [0.91.1] - 2026-11-09

### Fixed

- **test-node**: gate Pages coverage staging on the upload gate (#1383) (6cf2bdb)

## [0.91.0] - 2026-11-09

### Added

- **test-shell**: configurable kcov include path and an explicit empty-coverage policy
  (#1393) (9b7c10b)

## [0.90.0] - 2026-11-09

### Added

- **publishers**: shared comment chrome for artifact-preview and artifact-report (#1399)
  (3a2ed5d)

## [0.89.0] - 2026-11-09

### Added

- **link-check**: wrap the lychee report with scan context before publishing (#1382)
  (dc67e4b)

## [0.88.2] - 2026-11-09

### Fixed

- **playwright**: fail early when @playwright/test is too old for the runner image
  (#1392) (1d6439b)

## [0.88.1] - 2026-11-09

### Fixed

- **rust**: fall back to shasum -a 256 in package-rust-binary.sh (#1379) (2835eb3)

## [0.88.0] - 2026-11-09

### Added

- **link-check,validate**: forward comment-history to the artifact-report publisher
  (#1378) (ab15581)

### Fixed

- **deps**: pin create-pull-request to v8.1.2 after upstream moved the v8 tag (#1397)
  (600941b)

## [0.87.2] - 2026-11-09

### Fixed

- **test-e2e**: checkout schemas/ with the tooling so results validation finds the
  schema (#1377) (e654798)

## [0.87.1] - 2026-11-09

### Changed

- **deps**: update dependency google/osv-scanner to v2.7.1 (patch) (#1380) (589fa84)
- **deps**: consolidated dependency catch-up (open and rate-limited Renovate updates)
  (#1362) (0b11a63)
- **deps**: update dependency anchore/grype to 0.121.2 (patch) (#1351) (19f02d9)
- **quality**: `reusable-quality-lint.yml`, `reusable-security-audit.yml` and the
  `run-quality` action default to the py-lintro 0.178.1 image (was 0.173.1), and
  `reusable-ai-review.yml` installs lintro 0.178.1 by default (#1361). Prettier now
  really runs: lintro before 0.173.4 counted Prettier's
  `Cannot use --no-config and --config together` error as a clean pass, so any
  caller with `defaults.prettier` in `.lintro-config.yaml` never had Prettier
  checked. **Migration:** expect new Prettier findings on the first run. Reformat
  once with `scripts/ci/quality/run-lintro-docker.sh` (`STEP=format`,
  `TOOLS=prettier`, `LINTRO_IMAGE` set to the new digest), review
  `defaults.prettier` (for example `singleQuote` also requotes YAML), and add
  captured fixtures and generated files to `.prettierignore`. To defer, pin
  `lintro-image` to the previous digest
  `sha256:116e60912a8c7a2002349ef096cfa93644314492751746aacdd5ef228c74306f`.
- **ai-review**, **release-recover-resume**: the hardcoded Node.js runtime moves
  from 24 to 26 LTS (npm 11.20, still above the 11.5.1 trusted-publishing floor)
  (#1361). The `node-version` input default of `reusable-publish-npm.yml` and
  `reusable-publish-npm-set.yml` stays `"24"`. **Migration:** none for callers;
  a recovery publish now runs on Node 26 even if the original publish used 24.
- **docker**: the inline Trivy installer in `reusable-docker-build.yml`,
  `reusable-docker-multiplatform-validate.yml` and
  `reusable-docker-multiplatform-publish.yml` moves from 0.70.0 to 0.76.2
  (checksums verified against the cosign-signed `checksums.txt`) (#1361).
  **Migration:** the newer scanner and database can report findings 0.70.0 did
  not; callers with `scan-exit-code: 1` should expect possible new
  CRITICAL/HIGH results on the first run.
- **deps**: syft 1.57.0, Claude Code CLI 2.1.317, Codex CLI 0.167.0,
  actions/create-github-app-token 3.3.0, amannn/action-semantic-pull-request
  6.1.2, astral-sh/setup-uv 10.3.3, docker/login-action 4.8.0,
  github/codeql-action 4.39.3, ossf/scorecard-action 2.5.0, pnpm/action-setup
  6.1.1, ruby/setup-ruby 1.336.0, sigstore/cosign-installer 4.1.3; example and
  docs pins to v0.87.0 (#1361).

### Fixed

- **ai-review**: forward GITHUB_ACTIONS and GITHUB_EVENT_NAME to the lintro review child
  (#1376) (bff3c45)

## [0.87.0] - 2026-11-05

### Added

- **post-pr-comment**: keep a collapsible run history under the latest result
  (opt-in `history` / `history-limit` / `history-summary` on the action;
  `comment-history` / `comment-history-limit` on every PR comment publisher and
  test-summary facade, default `false`) (#1346) (#1348) (e7a2f98)

### Fixed

- **canary**: re-dispatch a gate once when its fixture run died before any lgtm-ci step
  (#1184) (#1222) (d812e72)

## [0.86.0] - 2026-11-05

### Added

- **gate**: expose ignored checks and refresh after successful retries (#1292) (4f58fdc)

### Changed

- **ghcr**: lock collector counter reads in parallel collection tests (#1345) (22ab866)

### Fixed

- **ci**: stop main-push gate and push-run cancellation reds (#1289) (315b64d)

## [0.85.0] - 2026-11-05

### Added

- **maintenance**: gate tiny scripts and report near misses in the duplication scan
  (#1341) (c20ed42)

## [0.84.2] - 2026-11-05

### Changed

- **canary**: make ambiguous dispatch admission deterministic (#1336) (d392e13)

### Fixed

- **gate**: retire cancelled matrix legs after a full successful re-run (#1338)
  (a5662d8)

## [0.84.1] - 2026-11-04

### Fixed

- **canary**: reconcile ambiguous dispatch responses (#1330) (5309cab)

## [0.84.0] - 2026-11-04

### Added

- **maintenance**: report catalog subsequence candidates (#1326) (68f317a)

## [0.83.13] - 2026-11-04

### Changed

- **deps**: update lgtm-ci example and docs pins (#1325) (3a6d655)
- **deps**: update lgtm-ci example and docs pins (#1320) (9caf40e)

### Fixed

- **gate**: prove lower-ID concurrency replacements (#1328) (eed1f3f)

## [0.83.12] - 2026-11-04

### Fixed

- **release**: accept precise prepare subjects (#1323) (994006d)

## [0.83.11] - 2026-11-04

### Changed

- **deps**: update dependency anchore/syft to v1.56.0 (minor) (#1309) (5477962)

### Fixed

- **docker**: verify pinned Trivy acquisition (#1318) (8451ba6)

## [0.83.10] - 2026-11-03

### Changed

- **actions**: split rerun fixtures by behavior (#1315) (14573cf)
- **deps**: update dependency bun to 1.4.4 (patch) (#1195) (0a22a31)
- **deps**: update dependency uv to 0.13.7 (patch) (#1307) (5a46d49)
- **deps**: update dependency nextest-rs/nextest (#1306) (d23c64c)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.83.9 (patch) (#1300) (58e4211)
- **ci**: add controlled Python skip proof source (#1303) (d870056)

### Fixed

- **deps**: update dependency @anthropic-ai/claude-code to 2.1.316 (patch) (#1308)
  (b6dec6d)

## [0.83.9] - 2026-11-03

### Changed

- **ci**: cancel superseded PR runs safely (#1299) (374b781)
- **deps**: update dependency anchore/grype to 0.121.1 (patch) (#1296) (7f6a3ec)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.83.7 (minor) (#1285) (7e6ef7a)

### Fixed

- **test-python**: retain required contexts during pipeline skips (#1301) (1c4ae70)

## [0.83.8] - 2026-11-02

### Changed

- **ghcr**: bound reference collection to four workers (#1284) (66f3974)

### Fixed

- **metrics**: warn about repeated retry timing attribution (#1294) (2f7ce00)

## [0.83.7] - 2026-11-02

### Changed

- **e2e**: isolate Playwright fallback fixtures (#1286) (bdf1243)

### Fixed

- **ci**: adopt complete current-head checks gate (#1192) (33801b9)

## [0.83.6] - 2026-11-02

### Changed

- **deps**: update dependency cargo-bins/cargo-binstall to v1.26.2 (patch) (#1283)
  (8ea6570)
- **security**: isolate fallback grype fixture (#1281) (0604f19)

### Fixed

- **deps**: update dependency @openai/codex to 0.166.0 (minor) (#1242) (82eedbe)
- **ghcr**: refuse incomplete reference protection (#1277) (93ceaa8)

## [0.83.5] - 2026-11-02

### Fixed

- **egress**: allow exact Docker Hub blob redirect (#1273) (5377f25)

## [0.83.4] - 2026-11-02

### Fixed

- **docker**: bound hardener readiness before setup (#1270) (038d389)

## [0.83.3] - 2026-11-02

### Fixed

- **deps**: update dependency @anthropic-ai/claude-code to 2.1.314 (patch) (#1221)
  (85a4998)

## [0.83.2] - 2026-11-02

### Fixed

- **scanner**: ignore documentation-only dependency hints (#1267) (c884b0f)

## [0.83.1] - 2026-11-01

### Fixed

- **maintenance**: exclude catalog data from YAML units (#1265) (efd2b7f)

## [0.83.0] - 2026-11-01

### Added

- **maintenance**: add cross-repo duplication scanner (#1244) (5dd14ea)

## [0.82.4] - 2026-11-01

### Fixed

- **maintenance**: prevent cached runs starving resumes (#1262) (6c08028)

## [0.82.3] - 2026-11-01

### Fixed

- **egress**: allow shell archive HTTPS fallback (#1260) (c494bb9)

## [0.82.2] - 2026-10-31

### Fixed

- **docker**: share the standard runner-map fallback (#1256) (b581387)

## [0.82.1] - 2026-10-31

### Fixed

- **runners**: route generic control-plane jobs through runner selection (#1254)
  (df2a502)

## [0.82.0] - 2026-10-31

### Added

- **runners**: add gated free-tier runner governor (#1232) (#1249) (00c8cf6)

## [0.81.0] - 2026-10-31

### Added

- **maintenance**: add bounded Actions usage measurement (#1235) (#1245) (1fcb935)

## [0.80.0] - 2026-10-31

### Added

- **runners**: resolve reusable runners via org variable (#1231) (#1243) (d743aff)

### Changed

- **governance**: codify CI inclusion and local exceptions (#1236) (#1240) (d00fa4d)
- **runners**: `runner-image` now defaults to empty. Reusables use an explicit
  override, then the caller's `LGTM_CI_RUNNER` variable, then `ubuntu-26.04`.
  Leave it empty to follow the org runner switch; existing explicit values
  keep taking precedence (#1231).

## [0.79.3] - 2026-10-31

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.79.2 (minor) (#1229) (8f7269a)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.26.1 (minor) (#1228)
  (4905950)
- **deps**: update dependency anchore/syft to v1.55.0 (minor) (#1227) (a469f31)
- **deps**: update dependency anchore/grype to 0.121.0 (minor) (#1225) (011c1c8)
- **deps**: update dependency taiki-e/cargo-llvm-cov to v0.9.1 (minor) (#1122) (a5f21ef)

### Fixed

- **renovate**: track reusable runner-image defaults (#1230) (#1239) (a004492)

## [0.79.2] - 2026-10-29

### Changed

- **deps**: update step-security/harden-runner (#1219) (95bd26d)
- **deps**: update dependency uv to 0.13.6 (patch) (#1218) (9a07e01)

### Fixed

- **ci**: restore block egress policy (#1207) (#1223) (6cb422e)

## [0.79.1] - 2026-10-29

### Changed

- **deps**: update dependency nextest-rs/nextest (#1217) (5619288)

### Fixed

- **deps**: update dependency @openai/codex to 0.164.0 (minor) (#1162) (11b0c1d)

## [0.79.0] - 2026-10-29

### Added

- **ai**: select review auth and default CLI reviews to subscription sessions (#1212)
  (ed296d1)

### Fixed

- **ci**: reconcile cancelled dynamic jobs after same-run retry (#1211) (b9b8f9b)
- **egress**: remove invalid TestPyPI upload host (#1209) (763695f)
- **canary**: bound fan-out and split deadlines (#1213) (e13a7a3)

## [0.78.1] - 2026-10-27

### Changed

- **deps**: update dependency ubuntu to 26.04 (major) (#1183) (03ebe10)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.78.0 (minor) (#1191) (10d5bd0)
- **actionlint**: allow ubuntu-26.04 runner labels (#1190) (97e78e7)

### Fixed

- **ci**: temporarily switch harden-runner egress to audit (#1208) (d1d688b)
- **deps**: update lintro (#1193) (0d0dcaf)

## [0.78.0] - 2026-10-21

### Added

- **workflows**: add reusable-all-checks-gate for one all-checks required context
  (#1188) (14d4fea)
- **catalog**: `reusable-all-checks-gate` added as `preview`

### Changed

- **deps**: update dependency uv to 0.13.4 (patch) [security] (#1185) (91dee13)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.77.7 (patch) (#1182) (4337778)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.77.6 (patch) (#1180) (5f1a955)

### Deprecated

- **catalog**: input `tooling-ref` on `reusable-all-checks-gate` (#995):
  Delete the input; the tooling checkout follows the workflow pin
  (`job.workflow_sha`)

### Fixed

- **ci**: restore green main baseline (certifi GHSA-6q48-6c7w-9gw2, rust-toolchain v1
  pin, uv download hosts) (#1186) (d4d43d3)

## [0.77.7] - 2026-10-12

### Changed

- **deps**: update dependency uv to 0.13.0 (minor) (#1176) (72aad12)

### Fixed

- **deps**: update dependency @anthropic-ai/claude-code to 2.1.296 (patch) (#1171)
  (d471fe4)

## [0.77.6] - 2026-10-12

### Changed

- **deps**: update dependency google/osv-scanner to v2.7.0 (minor) (#1172) (56831bc)
- **deps**: update dependency lgtm-hq/lgtm-ci to v0.77.5 (#1155) (a6824d2)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.25.3 (patch) (#1170)
  (0c7420b)
- **deps**: update dependency bats-core/bats-core to v1.14.0 (minor) (#1085) (a0fb64d)

### Fixed

- **workflows**: keep reusable-scorecards publishable (#1174) (3f01aca)

## [0.77.5] - 2026-10-12

### Changed

- **migration**: clarify v0.77 tiers and arm64 egress (#1167) (0995769)

### Fixed

- **canary**: mint a repo-scoped App token for the fixture instead of a PAT (#1123)
  (#1168) (d029556)

## [0.77.4] - 2026-10-09

### Fixed

- **examples**: allow release-assets host in Rust egress lists (#1165) (0dc43e7)

## [0.77.3] - 2026-10-09

### Changed

- **deps**: update step-security/harden-runner (#1158) (4646c5e)

### Fixed

- **ci**: stop cancelling semantic PR title runs (#1163) (b7932c2)

## [0.77.2] - 2026-10-09

### Changed

- **deps**: update dependency google/osv-scanner to v2.6.0 (minor) (#1121) (139a88e)
- **renovate**: check the bats fallback through the install-bats step (#1160) (00ab399)

### Fixed

- **security**: keep Go toolchain advisories in the suppression probe (#1159) (3567274)

## [0.77.1] - 2026-10-09

### Changed

- **migration**: mark v0.77 guide released (#1154) (cd3b4bb)
- **canary**: gate recover and the Docker scan-failure probe; promote the recover
  entries (#1081) (#1150) (a39e3fe)
- **deps**: update dependency uv to 0.12.24 (patch) (#1153) (ac34a8a)
- **catalog**: `reusable-release-recover` tier `preview` → `stable`
- **catalog**: `reusable-release-recover-plan` tier `preview` → `stable`

### Fixed

- **deps**: update dependency @anthropic-ai/claude-code to 2.1.291 (patch) (#1120)
  (6e5380e)
- **lint**: ignore the retrie[s] regex fragment in typos (#1156) (f46cba1)

## [0.77.0] - 2026-10-09

### Added

- **catalog**: `reusable-docker-multiplatform-publish` added as
  `internal`
- **catalog**: `reusable-docker-multiplatform-validate` added as
  `stable`
- **catalog**: `reusable-release-recover-plan` added as `preview`
- **catalog**: `reusable-release-recover-resume` added as `internal`
- **Deprecation governance: `docs/governance.md`** (#1082). What each support
  tier promises, exact-SHA pinning (`v0` is convenience-only), the
  announce → inert shim with `::warning` → removal lifecycle, and the rule
  that a removal needs evidence that every known consumer has migrated, or a
  recorded exception; time alone never counts.
- `catalog/catalog.yml` `deprecations` records (since, issue, replacement,
  entries) for every deprecated input, output and entry point: `tooling-ref`
  on 59 reusables, the #770 publish inputs and outputs, `node-version-matrix`
  and `reusable-publish-npm`. The catalog validator requires a record for
  every input or output whose description says it is deprecated or inert, and
  `docs/catalog.md` lists them under Deprecations.
- `catalog/consumers.yml`, the known-consumer registry (repository, tracking
  issues, last verified, pins, entries used, deprecated items still used),
  refreshed by `scripts/ci/catalog/check-deprecations.sh scan --write`, and
  `catalog/deprecation-exceptions.yml` for approved removals.
- `🧭 Deprecation Gate` CI job (`check-deprecations.sh`): fails a PR that
  removes an input, output, secret or entry point while a known consumer
  still uses it, relies on consumer evidence older than 14 days, removes a
  never-deprecated item from a `stable` entry, or makes an existing `stable`
  input required, unless an exception added in that PR names the approving
  issue. The evidence is the registry on `main`; a PR cannot drop consumers
  or freshen their dates.
- `📌 Doc Pins` CI job (`scripts/ci/docs/validate-doc-pins.py`): every
  lgtm-ci reference in the README, docs and examples is a commit SHA or a
  `<sha>` placeholder.
- `catalog-release-notes` input on `reusable-release-version-pr.yml` (default
  `false`; lgtm-ci sets it): merges the catalog diff since the previous
  release (tier changes, deprecations, removals) into the generated
  CHANGELOG section.
- `warn-deprecated-workflow-input.sh` takes an optional `ISSUE` so new shims
  cite their own deprecation (default `770`, unchanged output).

### Changed

- **workflows**: split reusable-release-recover into plan and resume stages (#1081)
  (#1149) (65f3fe1)
- **workflows**: split reusable-docker-multiplatform at the push boundary (#1081)
  (#1145) (5479e74)
- **governance**: gate deprecation removal on known-consumer evidence (#1133) (f1b383a)
- **deps**: update dependency nextest-rs/nextest (#1152) (5cd35ba)
- **deps**: update github-actions (#1118) (499a5e4)
- **catalog**: `reusable-docker-multiplatform` tier `preview` → `stable`
- **catalog**: `reusable-rust-test-run` tier `preview` → `stable`
- Docs and the README pin lgtm-ci by `@<sha> # vX.Y.Z` everywhere; the
  `@main`, `@v1` and short-SHA examples are gone (#1082).

### Deprecated

- **catalog**: input `node-version-matrix` on `reusable-build-artifact`
  (#760): Pass `matrix` (a JSON array of objects) instead;
  `node-version` covers a single version
- **catalog**: output `pages-url` on `reusable-coverage` (#770): Read
  the `pages-url` output of `reusable-publish-test-results-pages`
- **catalog**: input `publish-pages` on `reusable-coverage` (#770): Call
  `reusable-publish-test-results-pages` from its own caller job
- **catalog**: input `pages-target-dir` on `reusable-test-e2e-matrix`
  (#770): Pass it as `pages-target-dir` to
  `reusable-publish-test-results-pages`
- **catalog**: input `publish-allowed-endpoints` on
  `reusable-test-e2e-matrix` (#770): Pass `allowed-endpoints` to
  `reusable-publish-test-results-pages`
- **catalog**: input `publish-egress-preset` on
  `reusable-test-e2e-matrix` (#770): Pass `egress-preset` to
  `reusable-publish-test-results-pages`
- **catalog**: input `publish-results` on `reusable-test-e2e-matrix`
  (#770): Call `reusable-publish-test-results-pages` from its own caller
  job
- **catalog**: output `report-url` on `reusable-test-e2e-matrix` (#770):
  Read the `pages-url` output of `reusable-publish-test-results-pages`
- **catalog**: `reusable-publish-npm` deprecated (#965): Call
  `reusable-publish-npm-set` with a one-package set
- **catalog**: input `upload-release-assets` on `reusable-sbom` (#770):
  Call `reusable-sbom-release-upload` from its own caller job
- **catalog**: input `tooling-ref` on 61 entries (#995): Delete the
  input; the tooling checkout follows the workflow pin
  (`job.workflow_sha`)

### Fixed

- **release**: wrap catalog release-note bullets under MD013 (#1146) (c1d6697)
- **egress**: docker preset allows the Trivy and Sigstore attestation hosts (#1143)
  (b778a79)

## [0.76.2] - 2026-10-08

### Changed

- **workflows**: generated read-only reusable-rust-test-run (#1081) (#1141) (00a4db8)
- **workflows**: generated read-only reusable-test-shell-run (#1081) (#1140) (5242357)

### Fixed

- **canary**: per-ref vuln-suppression concurrency for the fixture; check passed inputs
  (#1139) (b69f3e5)

## [0.76.1] - 2026-10-08

### Changed

- **workflows**: generated read-only reusable-test-node-run (#1081) (#1135) (bdb2807)
- **harness**: canary not_applicable / removed_by_candidate and negative probes (#1132)
  (3ed3852)

### Fixed

- **workflows**: regenerate reusable-test-node-run after the #1130 preset change (#1137)
  (16aa956)
- **egress**: allow apt mirror and CfT host in playwright preset (#1130) (249fc90)
- **actions**: read run-lighthouse report from LHCI's manifest (#1131) (0e86657)

## [0.76.0] - 2026-10-08

### Added

- **results**: normalized results.v1 contract between runners and publishers (#1125)
  (5185136)
- **Migration guide for v0.76.0: `docs/migration/v0.76.md`.** Upgrading from
  v0.75.x requires caller changes: `actions: read` on the language test
  reusables, `package-manager` on the Node runner composites, enforced egress
  presets, the isolated `version-update-script` job, `artifact-prefix` for
  repeated test calls, frozen `uv` installs and digests for tool version
  overrides. The guide lists who is affected, the symptom and the exact edit
  for each.
- `reusable-test-e2e-playwright.yml`: `reporters` input (default
  `list,json,junit,html`, must keep `json` and `html`) and
  `upload-report-when` input (`failure` default, `always` to upload the report
  on green runs). The JUnit file `playwright-results.xml` joins the report
  artifact. `parse_playwright_json` now also sets `TESTS_DURATION_MS` and
  returns 2 for a report that is not valid JSON; `merge-playwright-reports`
  skips such shard reports, counts them in a new `unparseable-count` output
  and a summary row, and sums durations in integer milliseconds (#804).
- `scripts/ci/actions/wait-for-artifacts.sh`: bounded artifact-availability
  wait (2/4/8/16/30 s backoff, 90 s budget) that the matrix aggregate jobs
  run before `aggregate-results.sh`, retrying only listing under-counts and
  HTTP 404 on a listed artifact id; over-counts, names outside the matrix and
  unrelated errors still fail at once (#803).
- `artifact-prefix` input on `reusable-test-python.yml`,
  `reusable-test-node.yml`, `reusable-test-node-custom.yml`,
  `reusable-rust-test.yml` and `reusable-test-shell.yml`, with the
  `reusable-test-e2e-matrix.yml` contract (`[A-Za-z0-9_.]+`, validated by
  `validate-artifact-prefix.sh` before any upload uses it: in an upstream
  job, or as the first step of the uploading job on
  `reusable-test-shell.yml`'s single-job path). Every coverage and result
  upload name, every download glob, the #803 availability wait and the
  summary-comment coverage handoff are built from it; the defaults are the
  language words (`python`, `node`, `node_custom`, `rust`, `shell`) so a
  single-call consumer keeps today's names. `pages-coverage-artifact-name`
  is deliberately not derived from the prefix (its default is a published
  Pages contract) and stays a per-call input. The Pages consumers
  `reusable-test-python-publish.yml` and `reusable-test-node-publish.yml`
  (and `merge-node-coverage.sh`, via `ARTIFACT_PREFIX`) take the same input
  and must be passed the same value as the test call. See "Calling a language
  test reusable twice in one run" in `docs/reusable-workflows.md` (#1091).

### Changed

- **release**: add v0.76 migration guide (#1129) (1c7587b)
- **catalog**: classify every public workflow and action by support tier with evidence
  (#1126) (13b1a2c)
- **ci**: enforce documented caller permissions, re-pin examples to v0.75.3, cover
  examples in Renovate (#1114) (ea934b1)
- **harness**: external consumer canary workflow and script (#1124) (654b6a4)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.25.2 (patch) (#1117)
  (8fb115c)
- **deps**: update dependency anchore/syft to v1.54.1 (patch) (#1116) (0dacd17)
- **deps**: update dependency anchore/grype to 0.120.1 (patch) (#1115) (485e9cf)
- **deps**: update dependency uv to 0.12.23 (patch) (#1070) (93dcf6c)
- **deps**: update dependency nextest-rs/nextest to 0.9.146 (patch) (#1069) (6ef0d84)
- **Callers that invoke one language test reusable twice in one run must
  pass a distinct `artifact-prefix` per call.** Before #1091 the second call
  overwrote the first call's `<lang>-coverage` artifact (and its
  `<lang>-results-<version>` summary when the versions matched) while the run
  stayed green; the uploads were flat names with `overwrite: true`. With
  distinct prefixes both calls keep their coverage and result summaries and
  each summary comment reads its own call's coverage. `overwrite: true`
  remains on every upload, but only as a rerun safeguard for the same call.
  `coverage-artifact-name` on the Node variants now defaults to empty, which
  resolves to `<artifact-prefix>-coverage`, so an explicitly empty value no
  longer suppresses the rich coverage comment (use `coverage: false`);
  `reusable-test-node-custom.yml`'s
  default coverage payload is therefore `node_custom-coverage` (was
  `node-custom-coverage`, `-` being the reserved separator) (#1091).
- **Callers of `reusable-test-python.yml`, `reusable-test-node.yml`,
  `reusable-rust-test.yml` and `reusable-test-shell.yml` must grant
  `actions: read`** on the calling job alongside `contents: read` and
  `pull-requests: write`. The aggregate job now reads the run's artifact
  listing with `GITHUB_TOKEN`, and a reusable workflow's permission request is
  validated statically, so a caller without the scope fails at startup. See
  "Matrix aggregation waits for the artifact listing" in
  `docs/reusable-workflows.md` (#803).
- Node runners (`run-vitest`, `run-playwright`, `run-lighthouse`) dispatch on
  `package-manager` (bun/npm/pnpm) and never install test tooling into the
  consumer project; the direct composites require `package-manager`, and
  `reusable-test-e2e.yml` / `reusable-test-e2e-matrix.yml` now honour it
  (default `npm`) instead of always running Bun — Bun projects must set
  `package-manager: bun`. Node default is 22. See the Node package-manager
  contract in `docs/workflow-contract.md` for the migration note (#1077).

### Fixed

- **rust**: runner/tool-aware Windows release leg and caller-scoped rust-build
  concurrency (#1119) (f29da75)
- **supply-chain**: single source of truth and committed checksums for supplier tool
  pins (#1113) (696e3f7)
- **python**: install with uv sync --frozen and opt-in host-scoped auth for private git
  deps (#1112) (b3db5e7)
- **security**: read lintro metadata key for suppression status, fail when probe data is
  missing (#1109) (8bdceed)
- **test**: namespace coverage and result artifacts per call with artifact-prefix
  (#1108) (2cbba29)
- **python**: fetch the default branch for tag preflight on shallow checkouts (#1107)
  (3bbe6b7)
- **release,rust**: bootstrap CHANGELOG.md, PyPI/crates egress preset, nextest junit
  path (#1106) (b272bf2)
- **ci**: bounded artifact-availability wait before matrix aggregation (#1105) (87ec3f9)
- **playwright**: one reporter set, HTML report asserted, integer duration normalization
  (#1104) (65db513)
- **coverage**: fail unsupported LCOV conversions and tolerate line-only LCOV (#1101)
  (c74c9c3)
- **node**: dispatch Vitest/Playwright/Lighthouse runners on package-manager and pin
  runtime defaults (#1102) (467ebf0)
- **sbom**: set GH_REPO on the SBOM release-asset upload step (#1100) (7362363)
- **ai-review**: bound the review below the job cap and treat a timed-out review as
  neutral (#1099) (97e1d79)
- **release**: isolate the version-update hook from the App token and scope the token to
  the caller repo (#1097) (26f4290)
- **egress**: compose harden-runner allowlists from a generated preset map at job start
  (#1094) (269b370)
- **actions**: resolve nested setup-* refs via $/ self-repository form (#1089) (966c73b)
- Playwright: `reusable-test-e2e-playwright.yml` and the `run-playwright`
  composite (`reporter: html`) emitted two `--reporter` flags; Playwright keeps
  only the last one, so the HTML report was never written while the job stayed
  green. Both now emit exactly one combined flag, pin the output locations
  through `PLAYWRIGHT_*_OUTPUT_*`, and fail the run when `playwright-report/`
  is missing afterwards. `parse_playwright_json` rounds Playwright's fractional
  `stats.duration` half-up to integer milliseconds before any Bash arithmetic,
  removing the `invalid arithmetic operator` noise from every run. Fixtures for
  JSON, JUnit, HTML+sidecar, fractional, empty, malformed, sharded and merged
  reports live under `tests/fixtures/playwright/reports/` (#804).

## [0.75.3] - 2026-10-04

### Fixed

- **reusables**: resolve tooling source from job.workflow_sha / job.workflow_repository
  (#1084) (96eb7a7)
- **deps**: update lintro (#1072) (ff43c75)

## [0.75.2] - 2026-10-03

### Changed

- **deps**: update dependency anchore/grype to 0.120.0 (minor) (#1057) (6bc1299)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.25.1 (minor) (#1050)
  (436e8f6)
- **deps**: update dependency anchore/syft to v1.54.0 (minor) (#1056) (3a4c6bc)

### Fixed

- **ci**: put supplier tool pins under Renovate and fix AI-CLI annotations (#1066)
  (e1f4fbf)
- **deps**: update lintro (#1064) (5402047)

## [0.75.1] - 2026-10-03

### Changed

- **ci**: remove dead self-hosted Renovate workflow (#1061) (5df7e80)
- **deps**: update github-actions (#1038) (4cc0caf)
- **deps**: lock file maintenance (#1055) (538c0f5)

### Fixed

- **ci**: fail matrix aggregate jobs when any test leg fails (#1059) (7f31dd8)
- **security**: sign the vuln-suppression cleanup commit and never strand its branch
  (#1047) (c94edea)
- **deps**: update lintro (#1048) (3643afc)

## [0.75.0] - 2026-09-25

### Added

- **actions**: add create-signed-commit composite action for GitHub-signed bot commits
  (#1044) (739b776)

### Changed

- **deps**: update renovatebot/github-action action to v46.3.2 (patch) (#1036) (ed8f95a)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.74.6 (patch) (#1033) (bd2752a)

### Fixed

- **deps**: update lintro (#1045) (d3b2025)
- **deps**: update lintro (#1041) (503a9dd)
- **deps**: update lintro (#1037) (6ca9618)
- **deps**: update lintro (#1035) (928e49a)
- **deps**: update lintro (#1032) (c21aabf)

## [0.74.6] - 2026-09-20

### Changed

- **deps**: update dtolnay/rust-toolchain digest to 02cb101 (#1030) (be9ccbb)
- **deps**: update dependency anchore/grype to 0.119.0 (minor) (#1025) (7b10366)
- **deps**: update dependency anchore/syft to v1.52.0 (minor) (#1026) (194346d)
- **deps**: update github-actions (#1027) (3d1e478)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.74.5 (patch) (#1023) (fd4d6d1)
- **deps**: lock file maintenance (#1029) (d7111d2)

### Fixed

- **release**: avoid authenticated preflight fetch in Python dist reusable workflow
  (#1031) (babbaa3)
- **deps**: update lintro (#1022) (be21075)

## [0.74.5] - 2026-09-17

### Changed

- **deps**: update github-actions (#954) (334eeae)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.74.4 (minor) (#958) (aac9250)

### Fixed

- **deps**: update lintro (#1019) (50d4eee)

## [0.74.4] - 2026-09-16

### Fixed

- **deps**: update lintro (#1017) (688389a)

## [0.74.3] - 2026-09-16

### Fixed

- **release**: range the version-PR changelog from the latest stable tag (#1013)
  (3f3162b)

## [0.74.2] - 2026-09-15

### Added

- **rerun**: `reusable-auto-rerun-on-infra-failure.yml` gains `protected-workflows`
  (runs of listed workflow files or names are never re-run) and
  `protected-job-pattern` (default `publish|promote|release|upload`; one matching
  failed job protects the whole run, since a `--failed` re-run cannot exclude
  jobs), both checked before any log is read and failing closed (#967)
- **rerun**: runner-acquisition failures ("The job repeatedly failed to be
  acquired") are detected from the check-run annotations of failed jobs that ran
  zero steps, since they leave no log to match; callers must grant
  `checks: read` (#967)

### Removed

- **rerun**: `Error resolving allowed domain` is no longer a built-in infra
  signature: under block-mode egress it is deterministic, and it re-ran a publish
  run into the npm approval gate (#967). Egress refusals (`connection refused`,
  `ECONNREFUSED`) are documented as never being signatures

### Fixed

- **npm**: wait for registry propagation before verifying published packages (#1002)
  (07ec2c7)
- **rerun**: never auto-rerun jobs with irreversible steps and stop treating egress
  refusals as infra failures (#1003) (0659c9c)
- **npm**: post-publish verification waits for registry propagation of the whole
  package set before the scratch install (`propagation-attempts` ×
  `propagation-delay`, default about fifteen minutes, dist-tag aware, per-package
  timing in the log) instead of five polls in thirteen seconds (#967)
- **release**: look up failure-issue labels with `gh label list` (case-insensitive);
  `gh label view` does not exist, so every failure issue was filed unlabelled (#967)

## [0.74.1] - 2026-09-15

### Fixed

- **release**: ignore prerelease tags when computing the next version (#1000) (4bc002d)

## [0.74.0] - 2026-09-15

### Added

- **npm**: let callers bind the publish job to a deployment environment (#990) (cdc7c02)
- **npm**: `reusable-publish-npm-set.yml` (and the deprecated wrapper) accept an
  optional `environment` input that binds the publish job to a deployment
  environment, so a `uses:` caller keeps its approval gate and an npm trusted
  publisher registered with an environment name keeps matching; a dry-run
  self-test lane (`npm-set-self-test.yml`) proves both shapes on every PR that
  touches the reusable (#967)

### Fixed

- **npm**: `publish-set.sh` restores executable modes on `bin/*` files and
  package.json `bin` targets before `npm pack`; the workflow-artifact handoff
  lands every file as 0644, which shipped consumers' launchers and binaries
  non-executable (#967)

## [0.73.2] - 2026-09-14

### Fixed

- **python**: accept PEP 440 prerelease versions in the Python dist validator (#988)
  (b7cedb1)

## [0.73.1] - 2026-09-14

### Deprecated

- **npm**: `reusable-publish-npm.yml` removal deferred; not before 2026-10-15
  (#965)

### Fixed

- **npm**: make the deprecated wrapper's removal target date-based (#986) (ee3d72b)

## [0.73.0] - 2026-09-14

### Added

- **release**: reusable release recovery workflow and 90-day artifact retention (#984)
  (cc3c57e)

### Changed

- **release**: `reusable-release-recover.yml` (#966) requires `tooling-ref`
  (no `github.workflow_sha` fallback: in a called workflow that SHA belongs
  to the caller's repository), takes only a complete literal
  `allowed-endpoints` for block-mode egress (no `egress-preset` /
  `allowed-endpoints-mode` inputs), and needs the `homebrew-dispatch-token`
  secret to re-send the Homebrew dispatch

## [0.72.0] - 2026-09-14

### Added

- **npm**: reusable ordered npm package-set publish with idempotent re-runs (#975)
  (dc13240)

### Deprecated

- **npm**: `reusable-publish-npm.yml` is deprecated in favour of
  `reusable-publish-npm-set.yml` and now forwards to it as a compatibility
  shim: the legacy `published`, `version` and `package-name` outputs are
  preserved, `tarball` is always empty, the set JSON is exposed as
  `published-set`, and the `npm-token` secret is refused with an error
  (trusted publishing only). Migration notes: the check name now defaults to
  `Publish to npm (deprecated wrapper)` (pass `job-name: Publish to npm` to
  keep a required status check), the publish job runs on `runner-image`
  (default `ubuntu-24.04`) instead of `ubuntu-latest`, and a live publish
  requires the forwarded `entry-workflows`, `checksums-file`, `signer-repo`
  and `signer-workflow` inputs. Removal target: v0.73.0 (#965)

### Fixed

- **npm**: move the deprecated wrapper's removal target to v0.73.0 (#983) (e4c40d5)

## [0.71.0] - 2026-09-14

### Added

- **release**: release-mode failure notifier for tag publish runs (#973) (4373254)

### Changed

- **deps**: lock file maintenance (#979) (70c4bb2)

### Fixed

- **deps**: update dependency lintro to 0.160.2 (patch) (#980) (39b4598)
- **deps**: update lintro (#978) (a0192c7)
- **deps**: update dependency lintro to 0.159.7 (patch) (#976) (aeb90ce)

## [0.70.1] - 2026-09-13

### Fixed

- **deps**: update lintro (#953) (d739bd3)

## [0.70.0] - 2026-09-13

### Added

- **release**: attest in the Python build and verify before the PyPI upload (#969)
  (32f5bb6)
- **release**: attach SHA256SUMS and keep published release assets immutable (#971)
  (9cc6e24)
- **docker**: enforce provenance and SBOM on every pushed image (#970) (29d2660)

### Changed

- **release**: add the org-wide release-security policy (#968) (d56dd0b)

## [0.69.10] - 2026-09-13

### Fixed

- **ghcr-cleanup**: pass referenced digests to jq via file, not argv (#960) (48753e0)

## [0.69.9] - 2026-09-11

### Changed

- **release**: 0.69.9 changelog (#951) (7c729f4)
- **deps**: renovate bump (#948) (65c9ab4)
- **deps**: lgtm-ci 0.69.8 pin (#946) (9934edf)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.7 (patch) (#945) (286e857)

### Fixed

- **quality-lint**: let callers disable semgrep's version check (#955) (c4fcc6f)
- **actions**: accept arm64-only homebrew dispatch payloads (#956) (cfa01a5)
- **deps**: update lintro (#950) (89530d2)
- **deps**: update lintro (#949) (048867f)
- **deps**: update lintro (#947) (3da5783)

## [0.69.8] - 2026-09-07

### Fixed

- **deps**: update lintro (#943) (230e3b3)

## [0.69.7] - 2026-09-07

### Changed

- **deps**: lock file maintenance (#940) (5ca0f83)
- **deps**: update renovatebot/github-action action to v46.2.6 (patch) (#939) (eee7d8c)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.6 (patch) (#938) (9f53c44)

### Fixed

- **deps**: update lintro (#941) (f062d05)

## [0.69.6] - 2026-09-06

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.5 (patch) (#934) (ce49314)

### Fixed

- **lint**: restore pylint and fix its findings (#936) (041d403)

## [0.69.5] - 2026-09-06

### Changed

- **rulesets**: record the full checks-podex required-context list (#932) (5817eb6)
- **deps**: update pnpm/action-setup action to v6.1.0 (minor) (#926) (1aa75de)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.4 (patch) (#929) (b205b56)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.23.0 (minor) (#931)
  (af59001)

### Fixed

- **deps**: update lintro (#930) (5cfb894)

## [0.69.4] - 2026-09-05

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.2 (patch) (#922) (e7a268e)

### Fixed

- **deps**: update lintro (#927) (b82d2e0)

## [0.69.3] - 2026-09-05

### Changed

- **deps**: update step-security/harden-runner (#916) (44bbb92)

### Fixed

- **deps**: update lintro (#925) (5631a33)
- **deps**: update lintro (#924) (7714930)
- **deps**: update lintro (#921) (9629769)

## [0.69.2] - 2026-09-04

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.69.1 (minor) (#872) (31ae71f)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.22.0 (minor) (#891)
  (59232c9)
- **deps**: update dependency anchore/grype to 0.118.0 (minor) (#908) (9f2a823)
- **deps**: update github-actions (#881) (158e865)

### Fixed

- **deps**: update lintro (#920) (ce674ee)
- **deps**: update lintro (#919) (c978a12)
- **deps**: update lintro (#917) (6cd7922)

## [0.69.1] - 2026-09-03

### Fixed

- **deps**: update lintro (#909) (be7ee29)

## [0.69.0] - 2026-08-31

### Added

- **ci**: probe raw job-log availability when --log-failed is empty (#794) (#911)
  (22d225a)

### Changed

- add Cloud Agent development environment setup (#859) (d609e22)
- **deps**: update dependency anchore/syft to v1.51.1 (patch) (#907) (a24d22c)

## [0.68.1] - 2026-08-26

### Fixed

- **ai-review**: update Cursor agent past the long headless-session hang (d273630).

## [0.68.0] - 2026-08-26

### Added

- resolve AI review model and cost from repo vars (3cfdc67)

### Fixed

- **deps**: update lintro (#884) (c23ca22)

## [0.67.0] - 2026-08-25

### Added

- **workflows**: adopt lintro review resume in reusable-ai-review (#898) (6dcec17)
- **workflows**: reusable-ai-review adopts review resume — `actions: read`,
  per-PR concurrency, consuming-repo state artifacts, and INCOMPLETE gating
  (#893). `LINTRO_AI_REVIEW=1` and the 0.131.0 pin already shipped in 0.66.0.

### Fixed

- **workflows**: review-state upload-artifact sets `overwrite: true` (#893).
- **workflows**: locate picks the newest completed review-state run
  (`unique_by(.id)` then `created_at` desc; `jq unique` had re-sorted oldest-first)
  and treats JSON `coverage.complete=false` as INCOMPLETE (no `jq //`) (#893).

## [0.66.0] - 2026-08-24

### Added

- **workflows**: force ai.review via LINTRO_AI_REVIEW — floor 0.130.0, drop consumer
  config prerequisite (#895) (dcd603d)

### Changed

- **workflows**: make explicit secrets enumeration the recommended ai-review caller
  shape (#892) (a8594f5)
- **deps**: lock file maintenance (#894) (69efecf)

## [0.65.0] - 2026-08-22

### Added

- **ci**: pilot caller for reusable-ai-review — lintro-review[bot] on this repo's PRs
  (#889) (b1189ca)

## [0.64.0] - 2026-08-22

### Added

- **workflows**: rewrite reusable-ai-review as a provider-agnostic published-lintro
  reviewer (#885) (ac1b4ae)

### Changed

- **workflows**: rewrite reusable-ai-review as a provider-agnostic published-lintro
  reviewer that posts as lintro-review[bot] (#853)

### Fixed

- **workflows**: read flow-style `ai:` mappings in reusable-ai-review provider
  resolution (#853)
- **workflows**: reject mixed-case provider overlays, gate resolution and
  egress on supported pairs, fail early without App credentials, and bound
  the Cursor agent download (#853)

## [0.63.8] - 2026-08-20

### Fixed

- **deps**: update dependency lintro to 0.123.2 (patch) (#883) (90eb7a6)
- **deps**: update lintro (#882) (33c78f0)
- **deps**: update lintro (#880) (bc29ee5)
- **deps**: update lintro (#879) (b25acf4)
- **deps**: update lintro (#877) (c7eb17e)

## [0.63.7] - 2026-08-17

### Fixed

- **ci**: shard BATS+kcov coverage in reusable-test-shell (#875) (75c607f)

## [0.63.6] - 2026-08-17

### Fixed

- **docker**: tee resource-monitor samples into the live job log (#857) (932f0aa)

## [0.63.5] - 2026-08-17

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.63.3 (patch) (#869) (75ba915)

### Fixed

- **ci**: shrink shell-tests log noise (kcov debris, annotations, LINENO) (#863)
  (16a7a7e)

## [0.63.4] - 2026-08-17

### Fixed

- **ci**: raise auto-rerun max-reruns to 3 for kill streaks (#862) (14f3d80)

## [0.63.3] - 2026-08-17

### Changed

- **deps**: lock file maintenance (#864) (f65d390)
- **deps**: update step-security/harden-runner (#840) (239e85f)
- **deps**: update dependency lgtm-hq/lgtm-ci to 0.63.2 (patch) (#861) (1248c51)
- **deps**: update astral-sh/setup-uv action to v10.0.1 (major) (#851) (79160e6)

### Fixed

- **ci**: pin grype-version to v0.117.0 in scan-vulnerabilities (#866) (42a01b4)

## [0.63.2] - 2026-08-16

### Changed

- **deps**: update dependency lgtm-hq/lgtm-ci to 0.63.1 (minor) (#807) (6450b1e)
- **deps**: update github-actions (#822) (9109623)
- **deps**: update dependency anchore/syft to v1.51.0 (minor) (#767) (3fcf4c0)

### Fixed

- **deps**: update lintro (#858) (c03d421)

## [0.63.1] - 2026-08-12

### Changed

- **deps**: lock file maintenance (#846) (d7d7d72)
- **deps**: lock file maintenance (#835) (1408604)
- **deps**: update docker/login-action action to v4.5.2 (patch) (#820) (8489f6b)

### Fixed

- **deps**: update lintro (#850) (adc8cc8)
- **deps**: update lintro (#848) (c705d22)
- **deps**: update lintro (#847) (f0b4a00)
- **deps**: update lintro (#845) (eb07293)
- **deps**: update lintro (#844) (53b0a0a)
- **deps**: update lintro (#843) (41aca21)
- **deps**: update lintro (#842) (d79cfd4)
- **deps**: update lintro (#841) (5862dcb)
- **deps**: update lintro (#839) (413b4d5)
- **deps**: update lintro (#838) (b4c2caf)
- **deps**: update lintro (#837) (d59b2fd)
- **deps**: update lintro (#836) (c1b86fe)
- **deps**: update lintro (#834) (e5d3d57)
- **deps**: update lintro (#832) (42df847)
- **deps**: update lintro (#831) (e2d6db4)
- **deps**: update lintro (#830) (dafae66)
- **deps**: update lintro (#829) (24e5543)
- **deps**: update lintro (#828) (7c8c43f)
- **deps**: update dependency lintro to 0.96.0 (minor) (#827) (7821f09)
- **deps**: update lintro (#826) (fdd53cc)
- **deps**: update lintro (#824) (8419afd)
- **deps**: update lintro (#823) (9ce3221)
- **deps**: update lintro (#821) (d7ddf03)
- **deps**: update lintro (#819) (129ad26)
- **deps**: update lintro (#818) (6a0817c)
- **deps**: update dependency lintro to 0.93.1 (patch) (#815) (9a4ddfb)

## [0.63.0] - 2026-07-27

### Added

- **quality-lint**: publish a structured lint report so callers can classify
  tool-execution timeouts (#814) (0e85915)

## [0.62.1] - 2026-07-27

### Fixed

- **deps**: update lintro (#813) (5a8332f)
- **deps**: update lintro (#812) (5eca67c)
- **deps**: update lintro (#810) (6313cf4)

## [0.62.0] - 2026-07-27

### Added

- **ci**: split the Pages publish and SBOM release-asset jobs into their own reusable
  workflows (#796) (779b0bd)

## [0.61.1] - 2026-07-27

### Fixed

- **ci**: bump example and onboarding pins to v0.59.30, finish #730 (#802) (3a747ff)

## [0.61.0] - 2026-07-27

### Added

- **workflows**: make reusable-build-artifact toolchain-agnostic (#795) (aa2ce5f)

## [0.60.0] - 2026-07-27

### Added

- **workflows**: add opt-in tagged retention to reusable-ghcr-cleanup (#797) (2a2c42e)

## [0.59.31] - 2026-07-27

### Fixed

- **ci**: pass prune reference set to jq via file, not argument list (#798) (6ecf5e5)

## [0.59.30] - 2026-07-27

### Changed

- **deps**: update renovatebot/github-action action to v46.1.21 (patch) (#791) (de330ad)
- **deps**: lock file maintenance (#789) (10fac98)

### Fixed

- **deps**: update lintro (#790) (077ac44)

## [0.59.29] - 2026-07-26

### Fixed

- **ci**: remove unreachable coverage merge step from reusable-test-python (#781)
  (2eea77c)
- **deps**: update lintro (#786) (885dc0e)

## [0.59.28] - 2026-07-26

### Fixed

- **release**: merge changelog PR references on every dedup path (#780) (e247555)

## [0.59.27] - 2026-07-26

### Fixed

- **deps**: update dependency lintro to 0.91.53 (patch) (#783) (6c1eeb1)
- **ci**: stop auto-rerun hanging in a quadratic bash expansion (#784) (a17bdbe)

## [0.59.26] - 2026-07-26

### Fixed

- **ci**: namespace the e2e-matrix Pages target-dir per call (#779) (6310cf3)

## [0.59.25] - 2026-07-26

### Changed

- **ci**: classify the scopes reusable-sbom and the Pages publishers force on callers
  (#771) (29aa57b)

### Fixed

- **deps**: update dependency lintro to 0.91.51 (patch) (#774) (c5688ab)
- **release**: match changelog duplicates by feature subject (#757) (f0f5366)

## [0.59.24] - 2026-07-26

### Fixed

- **docker**: stop flaky type=gha cache export from failing builds (#755) (d4fa6b8)

## [0.59.23] - 2026-07-26

### Fixed

- **release**: make create-github-release rerun-safe (#758) (6b69e17)
- **deps**: update dependency lintro to 0.91.49 (patch) (#769) (777a5c5)

## [0.59.22] - 2026-07-26

### Fixed

- **ci**: make the auto-rerun safety net non-fatal on every log-fetch outcome (#749)
  (efbc8c4)

## [0.59.21] - 2026-07-26

### Fixed

- **ci**: namespace e2e-matrix artifacts with artifact-prefix (#752) (54afb09)

## [0.59.20] - 2026-07-26

### Fixed

- **sbom**: retry syft install so a transient CDN 5xx cannot kill a consumer release
  (#751) (550f323)

## [0.59.19] - 2026-07-26

### Fixed

- **ci**: drop unused actions:write from reusable-test-python aggregate (#753) (0983cc4)
- **deps**: update dependency lintro to 0.91.48 (patch) (#762) (c8064c5)

## [0.59.18] - 2026-07-26

### Fixed

- **ci**: warn on failed quality-lint report upload during job failure (#750) (628b8b0)

## [0.59.17] - 2026-07-26

### Fixed

- **deps**: update lintro (#747) (473a5da)

## [0.59.16] - 2026-07-25

### Changed

- **ci**: document the permissions reusable workflows actually request (#733) (9f884d9)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 8e9e659 (#742)
  (c502f06)

### Fixed

- **ci**: auto-rerun on the single-sourced cosign OIDC markers (#744) (3cdb904)

## [0.59.15] - 2026-07-25

### Fixed

- **ci**: eliminate reusable-workflow artifact name collisions (#728)
  (8e895bb). **Consumer-visible:** three reusable workflows change their
  **default** artifact name — `reusable-site-quality.yml` `lychee-report` →
  `site-lychee-report`, `reusable-test-node-custom.yml` `node-coverage` →
  `node-custom-coverage`, and `reusable-test-e2e.yml`
  `playwright-report-<run_id>` → `e2e-report-<run_id>`. Consumers that download
  these artifacts by name must adopt the new name or pin the old one via the
  matching input (`link-report-artifact-name`, `coverage-artifact-name`,
  `report-artifact-name`). `pages-coverage-artifact-name` deliberately keeps its
  `coverage-html` default on both Node workflows, so a caller enabling Pages
  coverage on both in one run must override one of them.

## [0.59.14] - 2026-07-25

### Fixed

- **ci**: retry transient OIDC failures on cosign sign-blob paths (#732) (8862932)

## [0.59.13] - 2026-07-25

### Fixed

- **ci**: retry failed-job log fetch and report unavailable logs as inconclusive (#723)
  (acdf8e0)

## [0.59.12] - 2026-07-25

### Fixed

- **deps**: update lintro (#718) (6245e47)
- **ci**: retry transient OIDC failures when cosign-signing images (#722) (8a163ef)

## [0.59.11] - 2026-07-25

### Fixed

- **reusable-quality-lint**: overwrite linting-report so retries publish the
  authoritative run (#724) (deb8687)

## [0.59.10] - 2026-07-25

### Fixed

- **ci**: dogfood auto-rerun on transient infra failures (#709) (28b98e2)

## [0.59.9] - 2026-07-25

### Changed

- **deps**: update dependency cargo-bins/cargo-binstall to v1.21.1 (patch) (#713)
  (51951b6)

### Fixed

- **deps**: update lintro (#712) (435dc39)
- **deps**: update lintro (#710) (5684cec)
- **deps**: update dependency lintro to 0.91.32 (patch) (#707) (b3e285c)

## [0.59.8] - 2026-07-24

### Fixed

- **reusable-quality-lint**: make report upload non-fatal instead of classifying its
  failures (#696) (a66497e)
- **deps**: update lintro (#704) (0b12601)

## [0.59.7] - 2026-07-24

### Fixed

- **deps**: update lintro (#701) (b8c7afe)
- **release**: declare workflows scope on auto-tag App token (#699) (d89e313)

## [0.59.6] - 2026-07-24

### Changed

- **deps**: update docker/login-action action to v4.5.1 (patch) (#693) (b451db8)

### Fixed

- **deps**: update dependency lintro to 0.91.22 (patch) (#695) (1ff70fe)

## [0.59.5] - 2026-07-24

### Changed

- **deps**: update github-actions (#679) (61ae56e)

### Fixed

- **deps**: update lintro (#692) (8852491)
- **deps**: update lintro (#690) (ecbef50)

## [0.59.4] - 2026-07-24

### Changed

- **changelog**: consolidate duplicate 0.56.0 and 0.57.0 feature entries (#653)
  (bd1ecef)

### Fixed

- **deps**: update lintro (#689) (67a4fb7)
- **deps**: update lintro (#687) (71395f3)

## [0.59.3] - 2026-07-24

### Changed

- **rulesets**: add Deploy Shell Tests to a private repository's required checks (#673)
  (0b4fdbd)
- **rulesets**: record shell test checks for a private repository (#672) (188786e)
- **rulesets**: register checks for two private repositories (#668) (a108c0f)
- **deps**: update github/codeql-action action to v4.37.3 (patch) (#675) (8d62a84)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to 05ab962 (#667)
  (fcd3f6e)
- **deps**: update all major dependencies (major) (#665) (81e7ccf)
- **deps**: update github-actions (#671) (c52295e)
- **deps**: update actions/checkout action to v7.0.1 (patch) (#662) (a55a48b)

### Fixed

- **deps**: update lintro (#685) (bce0d37)
- **deps**: update lintro (#684) (ddbe2c3)
- **deps**: update lintro (#683) (2960e40)
- **deps**: update lintro (#682) (7c01473)
- **deps**: update lintro (#680) (0e8df84)
- **deps**: update lintro (#678) (3d4317b)
- **deps**: update lintro (#677) (35e771d)
- **deps**: update lintro (#674) (cdce862)

## [0.59.2] - 2026-07-21

### Fixed

- **bundle**: resolve fallback workflow runs via per-workflow endpoint (#664) (1157151)
- **deps**: update lintro (#661) (d837a69)

## [0.59.1] - 2026-07-20

### Changed

- **rulesets**: register hass-turbo-themes in org ruleset registry (#655) (a605494)
- refresh spotify-curator ruleset registry after repo went public (#625) (9a7197d)
- register checks-spotify-curator in org ruleset registry (#621) (9773f2d)
- **deps**: update renovatebot/github-action action to v46.1.20 (patch) (#658) (6ab10c1)

### Fixed

- **release**: make auto-tag scripts idempotent on rerun (#660) (875a3b5)
- **deps**: update lintro (#652) (d3a0881)
- **deps**: update lintro (#650) (f50044a)
- **deps**: update lintro (#622) (79f3487)

## [0.59.0] - 2026-07-17

### Added

- **actions**: add notify-slack and notify-discord composite actions (#618) (a147d05)

## [0.58.1] - 2026-07-17

### Fixed

- **deps**: update dependency lintro to 0.80.8 (patch) (#616) (4022d0d)

## [0.58.0] - 2026-07-17

### Added

- **ci**: add pipeline-skip input to reusable-test-python (#578) (f9ffb78)

## [0.57.1] - 2026-07-17

### Fixed

- **deps**: update lintro (#612) (847c34d)

## [0.57.0] - 2026-07-17

### Added

- **workflows**: add `reusable-test-e2e-playwright.yml` for Playwright E2E
  (versioned browser cache, project/grep filters, failure-only report upload,
  `playwright` egress preset) (#521, #596)
  (41d350e)

### Fixed

- **deps**: update dependency lintro to 0.80.6 (patch) (#609) (d82d1e3)

## [0.56.0] - 2026-07-17

### Added

- **workflows**: add `reusable-build-artifact.yml` for Node build + artifact
  handoff with optional post-build test and JSON version matrix (#522, #593)
  (9387288)

## [0.55.0] - 2026-07-17

### Added

- **sbom**: add release-assets mode to reusable-sbom (#606) (4a1acdc)

## [0.54.6] - 2026-07-17

### Fixed

- **ci**: omit coverage sections when coverage is disabled (#595) (20e80b3)

## [0.54.5] - 2026-07-17

### Fixed

- **release**: dedupe Unreleased changelog bullets against generated commits (#591)
  (63e01cd)

## [0.54.4] - 2026-07-17

### Fixed

- **ci**: bound BATS kcov coverage hangs with timeouts (#588) (d8071c9)

## [0.54.3] - 2026-07-17

### Fixed

- **ci**: pass COVERAGE env to node test summary staging step (#584) (016f2c2)

## [0.54.2] - 2026-07-17

### Changed

- **contract**: document v0.50.0 harden-runner egress semantics and merge-queue-safe
  required-check guidance (#582) (3784007)
- **scripts**: add Google-style docstrings to fix-sparse-checkout-scripts.py functions
  (#581) (9ecdb33)
- **deps**: update ghcr.io/lgtm-hq/py-lintro:latest docker digest to d56b40b (#598)
  (3afe2bf)
- **deps**: update github-actions (#587) (e923839)
- **ci**: extract remaining inline shell into scripts/ci (#589) (d491fda)
- **test**: move bats sample inputs into tests/fixtures (#594) (a0d3494)
- **test**: extract shared _install_health_mocks helper for docker health bats suites
  (#583) (50f04df)
- **docker**: add unset-TAGS coverage for health-check-local script (#590) (4885bfa)

### Fixed

- **test**: raise bats_require_minimum_version to 1.7.0 in test_registry.bats (#585)
  (098507a)

## [0.54.1] - 2026-07-16

### Changed

- **deps**: update actions/setup-node action to v7.0.0 (major) (#574) (efa8cd3)
- **deps**: update github-actions (#573) (011f59e)
- **deps**: update dependency cargo-bins/cargo-binstall to v1.21.0 (minor) (#576)
  (6e48c7c)

### Fixed

- **deps**: update lintro (#586) (a75e9f0)
- **deps**: update lintro (#575) (2d1f9d0)

## [0.54.0] - 2026-07-13

### Added

- **docker**: surface blocked-egress signatures on build failure (#568) (b83bf56)
- **ci**: reusable auto-rerun for transient infra failures (#569) (0731adc)

- **ci**: reusable auto-rerun of failed jobs on transient infra failure
  signatures (lgtm-hq/Rustume#463)
- **docker**: surface blocked-egress signatures on build failure — the reusable
  Docker build workflows now scan the failed build's log for blocked-egress
  signatures (DNS failures, apk I/O errors, i/o timeouts, buildkit rpc errors),
  emit `::error::` annotations naming the likely-blocked host, and write a
  "Possible blocked egress" step-summary section (upstream half of
  lgtm-hq/Rustume#459)

### Fixed

- **release**: pin repo checkout to triggering commit in release reusables (#572)
  (3a60e5a)
- **deps**: update lintro (#567) (22935de)
- **release**: pin repository checkout in auto-tag and version-PR reusables to
  the triggering commit — an unpinned checkout raced commits landing after the
  trigger, making guard-release-commit skip legitimate release tags
  (observed: lgtm-hq/Rustume v0.29.1 wedge)

## [0.53.1] - 2026-07-13

### Changed

- **docker**: ratchet BATS coverage for step scripts (#555) (7db279c)

### Fixed

- **actions**: support Windows Git Bash in setup-rust binstall (#557) (8a82754)

## [0.53.0] - 2026-07-13

### Changed

- **api**: cut release for deprecated-input hard-cut (#553) (3fa2189)
- **api**: remove deprecated compat inputs (#551) (9dafb17)
- **deps**: update renovatebot/github-action action to v46.1.19 (patch) (#552) (4ca7bff)
- **deps**: lock file maintenance (#550) (ad3641b)
- **release**: cut a version for the #551 deprecated-input hard-cut (conventional
  `chore` alone does not bump)

### Removed

- **workflows**: hard-cut deprecated / kept-for-compat inputs (#540):
  - `reusable-rust-test.yml` `toolchain` (use `rust-toolchain`)
  - `reusable-quality-lint.yml` `lintro-tools` (use `tools`)
  - `reusable-validate.yml` `name` (use `job-name`)
  - `validate-action-pinning` `allow-org-versions` (use `allow-tag-exceptions`)
  - `reusable-scorecards.yml` no-op `tooling-ref`, `allowed-endpoints-mode`,
    `egress-preset`
  - `reusable-test-e2e.yml` ignored `publish-results`
- **workflows**: `reusable-docker.yml` is the supported Docker entry point
  (compat-only framing dropped; focused reusables remain available)

### Fixed

- **test**: isolate cargo-llvm-cov absence check from Homebrew PATH pollution

## [0.52.9] - 2026-07-12

### Fixed

- **release**: skip version-PR updates when merge-queued (#546) (745c154)

## [0.52.8] - 2026-07-12

### Fixed

- **sbom**: scope contents:write to release-asset upload job (#545) (0f75b46)

## [0.52.7] - 2026-07-12

### Changed

- **pages**: replace stale publish-test-results v0.23.0 pin (#543) (7fa7c61)
- **changelog**: move verify-tags default flip to v0.48.2 (#542) (f8eaa28)

### Fixed

- **test**: harden port flake and registry empty-name assertions (#544) (f4b9751)

## [0.52.6] - 2026-07-12

### Fixed

- **deps**: update dependency lintro to 0.78.2 (patch) (#538) (3303f38)

## [0.52.5] - 2026-07-12

### Changed

- **org**: registry reflects 📌 pinning canon for Rustume and holy-grail (#537) (e5efe82)

### Fixed

- **ci**: avoid lychee-action output conflict in link-check (#531) (c316f06)

## [0.52.4] - 2026-07-12

### Changed

- **org**: full ruleset registry after emoji canon rollout (#519) (92a7ec2)
- **org**: register checks-turbo-themes and checks-holy-grail rulesets (#513) (173379f)
- **ci**: adopt canonical emoji check names (#516) (506e239)
- **renovate**: drop rules superseded by org preset (#508) (24147c0)

### Fixed

- **workflows**: drop composites from scorecards job for publish allowlist (#535)
  (b9bc7b1)
- **egress**: add release-assets CDN to github-tooling preset (#534) (4c77593)
- **workflows**: always run lintro-version check on PRs (#536) (da20db0)
- **deps**: update lintro (#509) (26663e8)

## [0.52.3] - 2026-07-11

### Fixed

- **ci**: grant contents:write for SBOM release asset upload (#505) (39073e8)

## [0.52.2] - 2026-07-11

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#502) (e1c75fa)

## [0.52.1] - 2026-07-11

### Changed

- **ci**: ratchet BATS coverage for release + docker digest scripts (#500) (009cff3)

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#485) (a902dde)

## [0.52.0] - 2026-07-10

### Changed

- **deps**: track harden-runner SHA pins outside workflows via Renovate (#496) (e9fdfc6)
- **workflows**: **BREAKING** — `reusable-sbom.yml` now defaults
  `fail-on-severity` to `critical` instead of `""` (#480). Consumers that relied
  on advisory-only scans (generate + scan without failing the job) must opt out
  explicitly with `fail-on-severity: ""` (or `none`). Coordinate consumer repos
  before adopting a release that includes this change.

### Removed

- **release**: remove dead `create-version-pr.sh` monolith and its BATS suite (#481)

## [0.51.0] - 2026-07-10

### Added

- **org**: add list-rulesets.sh discovery helper (#490) (3281354)
- **quality**: extend validate-static-job-names to flag any expression-based name with
  if (#488) (8093712)
- **ci**: wire main-failure-notifier into ci.yml (#489) (0f7413f)

## [0.50.3] - 2026-07-10

### Changed

- **workflows**: migrate reusable-ai-review to checkout-and-harden composite (#486)
  (59c8ebd)

### Fixed

- **ci**: address unresolved bot review feedback from PRs #385, #391, #423 (#487)
  (1ca24c5)

## [0.50.2] - 2026-07-10

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#472) (a2b9597)

## [0.50.1] - 2026-07-10

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#470) (2d963a5)

## [0.50.0] - 2026-07-10

### Added

- **ci**: align reusable npm publish with OIDC trusted publishing + Node 24 (#465)
  (cd59086)

### Changed

- **actions**: wrap dorny/paths-filter in detect-changes (#468) (2ddc8b4)

- **security**: invoke `step-security/harden-runner@v2.20.0` as a direct workflow
  step in all hardened reusables so the action `pre` hook installs the egress
  agent (#412, #420)
- **security**: bake default egress-preset endpoints into each reusable's
  `allowed-endpoints` input so harden-runner `pre` (job start) receives a
  non-empty allowlist (#412, #420)

### Removed

- **security**: remove the local `.github/actions/harden-runner` composite
  `action.yml` (directory keeps `resolve-egress-endpoints.sh` + `lib/` for
  resolve-egress-allowlist) (#412, #420)

### Fixed

- **security**: restore harden-runner pre hook via direct step-security invocation
  (#467) (ba6c707)
- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#464) (255fd45)
- **security**: allow Ubuntu apt mirrors on shell-test jobs so kcov install
  works under real harden-runner block policy
- **security**: pass harden-runner allowlists as space-separated endpoints
  (YAML `>` folded scalars); newline-separated `|` lists were ignored by the
  agent, leaving only a stub `github.com` policy
- **security**: run `step-security/harden-runner` as the first job step so its
  `main` applies the allowlist before checkout (`pre` alone left a stub policy
  that blocked github.com)
- **security**: restore egress enforcement on GitHub-hosted runners — nesting
  step-security inside the `.lgtm-ci-tooling` local composite skipped `pre`,
  leaving `egress-policy: block` inert and emitting
  "`pre` execution is not supported" (#412, #420)
- **security**: feed `step-security/harden-runner` allowlists from workflow
  inputs (or literals), not `steps.*.outputs` — the action `pre` hook runs at
  job start before step outputs exist, so output-based allowlists were empty
  and blocked all egress including `github.com` (#412, #420)

## [0.49.0] - 2026-07-09

### Added

- **quality**: enforce per-job timeout-minutes with documented exception list (#460)
  (8e5cd1b)
- **docker**: add exact-tags backfill mode to reusable-docker (#449) (3574276)

### Changed

- restructure documentation - split excessive README into organized docs (#453)
  (5d7b407)
- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#463) (0f17d22)
- **workflows**: split reusable-docker.yml into focused workflows (#461) (8104b09)
- **deps**: update lycheeverse/lychee-action to v2.9.0 (minor) (#462) (3312cb7)

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#458) (34dd9ee)
- **workflows**: fail or skip on missing node-custom coverage summary (#444) (4f3852e)
- **actions**: byte-cap file-breakdown comment against GitHub size limit (#450)
  (6193843)
- **pages**: delete stale same-run Pages artifacts before upload (#451) (af2b2bb)
- **release**: wrap generated changelog lines to 88 columns (#452) (e9e4246)

## [0.48.2] - 2026-07-09

### Changed

- **security**: default `verify-tags` to `true` in the
  `validate-action-pinning` action and `reusable-validate-action-pinning.yml`
  workflow (#369). A lying `sha # vX.Y.Z` comment whose SHA does not resolve to
  the commented tag now fails validation by default instead of passing silently.

  **Migration**: consumers who cannot reach the GitHub API at scan time
  (offline/air-gapped runners, or token-restricted environments where `gh api`
  tag resolution is unavailable) must opt out by passing `verify-tags: false`.
  Callers that already relied on the API being reachable need no change; tag
  resolution failures are reported as warnings, not hard failures.

  Note: this breaking default flip shipped in tag v0.48.2 (compare
  [v0.48.1...v0.48.2](https://github.com/lgtm-hq/lgtm-ci/compare/v0.48.1...v0.48.2))
  despite originally being listed under Unreleased / later misattributed to v0.49.0.

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#442) (bf6db91)

## [0.48.1] - 2026-07-08

### Fixed

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#203) (10e5d0a)

## [0.48.0] - 2026-07-07

### Added

- **docker**: add source-ref and tag-latest inputs for historical backfill (#438) (e7aa42f)

## [0.47.1] - 2026-07-07

### Changed

- add SECURITY.md and .gitattributes (#150) (d26317e)
- **deps**: update actions/attest to v4.1.1 (#237) (1a9ca31)
- **deps**: update digest (#358) (127a2fe)
- **deps**: update actions/cache to v6.1.0 (major) (major) (#359) (39c4afc)

### Fixed

- **docker**: stop orphaning multi-arch index children; verify publish (#434) (5396861)

## [0.47.0] - 2026-07-07

### Added

- **workflows**: add reusable main-failure notifier (#426) (b7a10dc)
- **actions**: add detect-changes for required-check-safe conditional workflows (#425) (d6c8c3b)
- **ci**: add merge_group triggers for merge queue support (#423) (4071c9b)
- **workflows**: add reusable-ai-review for org-wide AI code review (#418) (4a1a0f0)
- **workflows**: add PR file breakdown comment reusable workflow (#403) (402d720)
- **network**: enforce TLS floor and add opt-in cert pinning to downloads (#402) (a481956)
- **workflows**: make reusable-deploy-pages a hardened deploy-only workflow (#414) (b3d77af)
- **workflows**: add reusable-publish-artifact-preview for artifact download links (#413) (fde7561)
- **workflows**: add timeout-minutes input to remaining reusables (#393) (f1dfc16)
- **security**: enable verify-tags in own action-pinning validation (#385) (6a43077)

- **quality**: script-to-BATS-test coverage ratchet (#370):
  `scripts/ci/quality/validate-script-test-coverage.sh` requires every
  `scripts/ci` entrypoint (excluding `lib/`) to be referenced by a BATS test,
  with known-untested scripts tracked in
  `scripts/ci/quality/script-test-coverage-allowlist.txt` (seeded with 53
  entries, ratcheted down to 42 in this change). Wired into the BATS
  integration suite via `tests/bats/integration/test_script_test_coverage.bats`
- **tests**: first tranche of BATS tests for release/publish entrypoints
  (#370): `create-tag.sh`, `create-github-release.sh`,
  `configure-git-remote.sh`, `enable-auto-merge.sh`, `publish-npm.sh`,
  `publish-gem.sh`, `wait-for-package.sh`, `validate-package.sh`,
  `egress-audit.sh`, `verify-attestation.sh`, `docker-login.sh`
- **actions**: `checkout-and-harden` composite — shared reusable-workflow
  preamble that checks out lgtm-ci tooling into `.lgtm-ci-tooling/`, resolves
  the egress allowlist, and hardens the runner in one step; outputs
  `allowed-endpoints` and `scripts-dir` (#379)

### Changed

- **release**: document consumer upgrade path for KAC-aligned changelog generator (#401) (5dee3eb)
- **onboarding**: add consumer onboarding guide (#400) (17483d2)
- **examples**: add consumer starter workflows (#391) (39849b9)
- **security**: document self-gating limitation and repo hygiene (#387) (232d999)
- **tests**: replace real org-ruleset fixture with synthetic data (#428) (887c2cd)
- **actions**: create shared checkout-and-harden composite action (#411) (f5def99)
- **lib**: make aggregators fail explicitly on missing modules (#406) (7bb3b2f)
- **quality**: add script-to-BATS-test ratchet and first test tranche (#409) (c206017)
- **org**: document ruleset check paths and add sync tooling (no committed JSON) (#404) (d2455f7)
- **docker**: split build-docker.sh into per-step scripts (#392) (0463233)
- **scripts**: parameterize near-duplicate language-family scripts (#396) (501268f)
- **catalog**: remove dead inputs, unreferenced actions, and dead scripts (#394) (65e571c)
- **log**: remove legacy un-namespaced color constant aliases (#390) (5b9d39a)

- **workflows**: **BREAKING** — `reusable-deploy-pages.yml` is now a hardened
  **deploy-only** workflow (#410). The caller builds the site and runs
  `actions/upload-pages-artifact` in a prior job, then calls this workflow with
  `needs: <build-job>` to deploy the named artifact via `actions/deploy-pages`.
  The build-related inputs (`source-path`, `build-command`, `node-version`,
  `package-manager`, `working-directory`, `frozen-lockfile`) are removed and the
  in-workflow `build` job is gone; the concurrency group is shared with the
  other Pages publishers
  (`pages-${{ github.repository }}-${{ github.ref }}`). Callers that relied on
  the old build+deploy behavior should migrate to
  `reusable-deploy-site-with-reports.yml` (which still builds and deploys).
- **workflows**: 65 job preambles across 40 reusable workflows now use a
  bootstrap sparse checkout of `.github/actions/checkout-and-harden` plus a
  single `Checkout and harden` step instead of the four-step
  checkout → resolve → harden sequence; sparse-checkout paths are preserved
  per workflow via `sparse-checkout-extra`. Exempt (unchanged): the release
  dual-checkout workflows (`reusable-release-auto-tag`,
  `reusable-release-version-pr`), the tiered Rust workflows where
  `validate-runner-policy` runs between checkout and resolve
  (`reusable-build-rust-binaries`, `reusable-publish-rust-release`), and
  `reusable-validate-lintro-version` (bootstrap/fallback checkout flow) (#379)
- **scripts**: parameterize near-duplicate language-family scripts (#372):
  `aggregate-{node,python,rust}-results.sh` merged into `aggregate-results.sh`
  (`RESULTS_DIR`), `write-{node,python,rust}-summary.sh` merged into
  `write-test-summary.sh` (`MATRIX_KEY`/`MATRIX_VALUE`), and
  `generate-{node,python}-matrix.sh` plus `generate-rust-toolchain-matrix.sh`
  merged into `generate-version-matrix.sh` (`MATRIX_KEY`, `DEFAULT_VERSION`,
  `VERSIONS_INPUT`, optional `FIRST_VERSION_OUTPUT`). Node matrix generation
  now deduplicates repeated versions, matching Python and Rust behavior.

### Deprecated

- **workflows**: `node-version` input on `reusable-publish-npm.yml` is now a
  documented no-op kept for caller compatibility; it is no longer forwarded
  to the publish-npm action (#371)

### Removed

- **actions**: no-op inputs `config-file` (run-tests) and `node-version`
  (publish-npm) — declared but never interpolated in any step (#371)
- **actions**: unreferenced `docker-metadata` and `resolve-tooling-ref`
  composite actions — logic is inlined in `reusable-docker.yml` and the
  reusable workflows' `tooling-ref` expressions respectively (#371)
- **scripts**: dead CI scripts with no action/workflow/script references:
  `bump-harden-runner-action-ref.sh` (+ its `migrate-egress-via-tooling-checkout.py`
  one-time migration), `skip-fork-pr-comment.sh`, `actionlint-check.sh`,
  `shellcheck-report.sh`, `check-release-needed.sh`, `fail-on-coverage.sh`,
  `utils.sh` aggregator, and the `ghcr.sh` barrel, along with their BATS
  tests where present (#371)
- **log**: legacy un-namespaced color constant aliases (`RED`, `GREEN`, `YELLOW`,
  `BLUE`, `NC`) from `scripts/ci/lib/log.sh` (#383). Consumers sourcing `log.sh`
  must migrate to the namespaced `LGTM_CI_*` names (e.g. `LGTM_CI_RED`,
  `LGTM_CI_NC`).
- **python**: `[tool.pytest.ini_options]` and pytest-only dev dependencies
  (`pytest`, `assertpy`, `pytest-timeout`, `pytest-xdist`) from
  `pyproject.toml` — the repository has no Python test suite; its Python
  helpers are exercised through the BATS suite (#370)

### Fixed

- **ci**: unblock path-filtered required check + repair detect-changes action (#432) (0d5757e)
- **workflows**: report semantic-title check on merge_group events (#430) (c199d68)
- **release**: re-lock uv.lock after version bump in release-version-pr (#378) (6a6a520)
- **security**: fail scan-vulnerabilities on missing or unparseable grype results (#388) (84a5db2)
- **supply-chain**: pin anchore and cargo-binstall installer downloads (#384) (f0616af)
- **release**: peel annotated tag when updating floating tag (#386) (bd25337)
- **deps**: cover all lintro digest pins in renovate custom manager (#389) (b19d43a)
- **actions**: BSD/macOS-incompatible `\s` regex escapes in the
  name-extraction pipelines of `publish-npm.sh`, `publish-gem.sh`, and
  `validate-package.sh` replaced with POSIX `[[:space:]]` (#370)

## [0.46.0] - 2026-06-20

### Added

- **ci**: close adoption gaps blocking py-lintro reusable workflow migration (#364) (1ea1da7)
- **ghcr**: referenced-digest protection and ephemeral build-cache tag pruning in
  `reusable-ghcr-cleanup.yml` (#363)
- **workflows**: `cleanup-pr-labels` input on `reusable-vuln-suppression-check.yml`
  (#363)

### Changed

- **ghcr**: `keep-latest` default is now `0` (delete all eligible untagged versions)
  (#363)
- **ghcr**: use `updated_at` for age and keep-latest sorting to avoid
  deleting recently refreshed versions (#363)
- **ghcr**: ephemeral tag pattern matches any suffix, not just numeric (#363)
- **security**: vuln suppression cleanup removes stale and expired entries via PR;
  expired entries cause workflow failure for manual review (#363)

### Fixed

- **actions**: fix `SCRIPTS_DIR` resolution across composite actions using
  `GITHUB_ACTION_PATH` (#363)
- **ghcr**: protect root tagged digest in referenced-digest collection (#363)
- **ghcr**: fix empty referenced-digests array producing `[""]` in jq filter (#363)
- **security**: fail workflow when existing cleanup PR masks new expired
  suppressions (#363)

## [0.45.2] - 2026-06-19

### Fixed

- **ci**: map pytest coverage formats for publish-test-summary (#361) (fd885a5)

## [0.45.1] - 2026-06-12

### Fixed

- preserve monorepo paths in node-coverage test-summary artifacts (#354) (3ef9b40)
- **workflows**: stage `node-coverage` test-summary artifacts under
  `node-coverage-staged/` so monorepo `working-directory` paths are preserved
  when downloaded by `reusable-publish-test-summary.yml`
- **scripts**: add `stage-node-coverage-test-summary.sh` with missing-file skip
  so failed test runs do not error when coverage was never written

## [0.45.0] - 2026-06-12

### Added

- **actions**: add trigger-homebrew-update dispatch action (#351) (f02bfc5)

## [0.44.1] - 2026-06-11

### Fixed

- thread working-directory into node-coverage summary path (#349) (b90e2e5)

## [0.44.0] - 2026-06-10

### Added

- **workflows**: unify test reusables — compat/coverage contract (#345) (743656b)
- **workflows**: compat/coverage contract validation for Rust, Node, and Python
  test reusables (#340)
- **workflows**: Rust runtime matrix via `rust-toolchain` / `rust-toolchains`
  with prepare/aggregate jobs (#340)
- **actions**: `test-suite-name` on `generate-coverage-comment` for distinct PR
  coverage headings (#340)

### Changed

- **workflows**: unify Node publish onto `publish-test-summary` →
  `reusable-publish-test-summary.yml`; closes #292 (#340)
- **workflows**: rich coverage headings append `test-suite-name` when set
  (`## 📊 Code Coverage Report — {name}`) (#340)
- Callers combining multi-runtime matrices (`python-versions`, `node-versions`,
  `rust-toolchains`) with `coverage: true` or `publish-test-summary: true` will
  fail validation until split into separate compat and coverage jobs (#340)
- Node per-version coverage comment markers (`{marker}-{version}`) are removed
  with matrix publish (#340)
- Rich coverage PR comment headings now include the suite name when
  `test-suite-name` / `job-name` is wired through; upsert `comment-marker`
  values are unchanged (#340)

### Deprecated

- **workflows**: Rust `toolchain` input — use `rust-toolchain` instead (#340)

### Removed

- **workflows**: Node `publish-test-summary-coverage` inline matrix publish jobs
  (#340)
- **scripts**: `prepare-coverage-test-summary.sh` (superseded by
  `test-suite-name` on `generate-coverage-comment`) (#340)

## [0.43.1] - 2026-06-10

### Fixed

- **release**: align changelog generator with Keep a Changelog sections (#344) (db268ab)

## [0.43.0] - 2026-06-09

### Added

- **workflows**: standardize runner-image and runner-map contract (#339) (6712308)
- **ci**: `validate-runner-contract.sh` and BATS contract tests for runner-image
  and runner-map policy (#338)

### Changed

- **workflows**: standardize `runner-image` across script-backed reusables with
  `ubuntu-24.04` default; add missing inputs and complete multi-job wiring (#338)
- **docs**: document `runner-map`, runner pinning exceptions, and consumer
  guidance in workflow contract (#338)

## [0.42.0] - 2026-06-09

### Features

- **workflows**: add reusable Docker health check testing between build and publish (#336) (1e6e8c9)

### Other Changes

- **release**: validate CHANGELOG-only caller for phase 6.1 (#55) (#335) (e2bd11f)

### Previously Unreleased

- **workflows**: optional detached-container health check in `reusable-docker.yml`
  gates publish on runtime validation (`health-check-cmd`, `health-check-port`,
  `health-check-timeout`) (#65)

## [0.41.0] - 2026-06-09

### Features

- **ci**: add reusable-vuln-suppression-check for stale OSV suppression cleanup (#332) (f9aeaff)

## [0.40.1] - 2026-06-08

### Bug Fixes

- **ci**: reusable-scorecards missing results_file breaks SARIF output (#331) (40f6e87)

## [0.40.0] - 2026-06-08

### Features

- **workflows**: add reusable-site-quality for docs site CI (#307 §2) (#327) (9a72ee4)

### Previously Unreleased

- **workflows**: add `reusable-site-quality` for Astro docs build, lychee link
  check, and mixed Node/Python site tests (#307)

- **workflows**: forward `package-manager` to site-quality Node install steps

- **workflows**: resolve first `lychee-path` for site artifact uploads

- **workflows**: upload `lychee-report` artifact on link-check failure in
  `reusable-site-quality`

- **workflows**: reject unsafe `build-env` lines in `reusable-site-quality`
  (`apply-build-env.sh` blocks `GITHUB_ENV` heredoc injection)

## [0.39.0] - 2026-06-08

### Features

- **ci**: add reusable-security-audit for lintro osv-scanner audits (#325) (c8ca808)

### Previously Unreleased

- **workflows**: add `reusable-security-audit` and
  `reusable-publish-security-audit-comment` for lintro/osv-scanner Docker audits
  with PR comment publish (#307)

## [0.38.0] - 2026-06-08

### Features

- **ci**: add per-language CodeQL build modes to reusable-codeql (#323) (5dd24bf)

### Documentation

- **ci**: document CodeQL build-mode and action-only reusable contracts (#321) (affec75)

### Other Changes

- **deps**: update digest (#322) (a493ad6)

## [0.37.0] - 2026-06-07

### Features

- **ci**: add Cargo auto-tag support for reusable-release-auto-tag (#319) (2888798)

### Previously Unreleased

- **ci**: Cargo auto-tag support in `reusable-release-auto-tag` with
  `version-source`, `version-file`, and `skip-if-unchanged` inputs (#307)

## [0.36.0] - 2026-06-07

### Features

- **ci**: block-only Rust release builds with OS-aware harden-runner (#317) (1fb3824)

### Other Changes

- **ci**: egress resolver and GITHUB_OUTPUT hygiene (#316) (063c7e4)

### Previously Unreleased

- **ci**: `validate-runner-policy` composite with `strict`, `hardened`, and
  `permissive` tiers (#313)

- **ci**: `rust-release` egress preset for cross-compile release builds (#313)

- **ci**: `reusable-build-rust-binaries` and `reusable-publish-rust-release`
  workflows with Linux-only strict tier (#313)

- **release**: `build-rust-binary.sh`, `package-rust-binary.sh`, and Cargo tag
  verification scripts (#313)

- **ci**: `harden-runner` Linux pre-step guarded with `runner.os == 'Linux'` (#313)

- **ci**: release reusables use `validate-runner-policy` before conditional
  harden-runner (#313)

- **ci**: replace O(n²) egress endpoint dedupe with an O(n) awk pass while
  preserving first-seen order

- **ci**: centralize `GITHUB_OUTPUT` / `GITHUB_ENV` multiline delimiter helpers
  and validate output keys before writing

- **ci**: reject newline injection in `add_github_path`; relative paths remain
  silently ignored (legacy behavior)

- **release**: external callers upgrading reusable release workflows must grant
  `actions: read` and `issues: write` on the caller job when using the default
  `report-failures: true`, or set `report-failures: false` to opt out

- **ci**: `setup-rust-nextest.sh` passes `--force` when reinstalling mismatched
  crate versions (#307, #313)

- **release**: declare `local -a labels` in `collect_existing_issue_label_args`
  to avoid leaking into global scope

- **ci**: `validate-runner-policy` rejects `egress-policy: audit` on `strict` and
  `hardened` tiers; release reusables default to block-only (#313)

## [0.35.0] - 2026-06-07

### Features

- **release**: surface reusable release workflow failures (#311) (dbbe6fc)

### Bug Fixes

- **release**: grant caller permissions for report-release-failure job (#314) (103e0b1)

### Previously Unreleased

- **release**: optional failure reporting for `reusable-release-version-pr` and
  `reusable-release-auto-tag` — step summary context plus deduplicated GitHub
  issues when release jobs fail on the default branch (#207)

- **release**: grant caller permissions for `report-release-failure` follow-up
  jobs so release workflows validate at startup (#312)

- **release**: deduplicate failure issues by title and visible tracking key
  instead of HTML comment search alone; fall back to tracking-key search when
  title search fails

- **release**: `report-failures` defaults to `true`; external callers must grant
  `actions: read` and `issues: write` on the caller job or pass
  `report-failures: false`

## [0.34.1] - 2026-06-06

### Bug Fixes

- **release**: sign release PR commits and request CODEOWNER review from release bot (#309) (9caa2b3)

## [0.34.0] - 2026-06-06

### Features

- **ci**: implement comprehensive version-drift prevention (#303) (a08c1c8)

## [0.33.0] - 2026-06-06

### Features

- **workflows**: unify semantic PR title on amannn reusable with PR comments (#305) (1c24827)

### Previously Unreleased

- **ci**: `reusable-semantic-pr-title` posts marker-based failure comments by default,
  with new `post-failure-comment`, `comment-marker`, and `max-length` inputs (#304).

- **ci**: dogfood semantic PR title validation via `.github/workflows/semantic-pr-title.yml`
  (#304).

- **ci**: `reusable-semantic-pr-title` requests `pull-requests: write` for PR comment
  upserts; callers using `post-failure-comment: false` may grant `read` only (#304).

- **Breaking:** Removed composite `semantic-pr-title` action and
  `scripts/ci/actions/semantic-pr-title.sh`. Migrate callers to
  `reusable-semantic-pr-title.yml` (#304).

## [0.32.4] - 2026-06-05

### Bug Fixes

- **ci**: pass github.token to composite actions that call gh (#300) (1199f97)

## [0.32.3] - 2026-06-05

### Bug Fixes

- **ci**: include scripts/ci/ in tooling sparse checkouts (#295) (19fb482)

## [0.32.2] - 2026-06-05

### Bug Fixes

- **ci**: pipe bundle workflow lookups through jq instead of gh api --arg (#297) (577b556)

## [0.32.1] - 2026-06-04

### Bug Fixes

- **ci**: include scripts/ci in coverage test summary sparse checkout (#290) (7bac65c)

## [0.32.0] - 2026-06-04

### Features

- **ci**: unify PR test/coverage summary publishing (#281) (#282) (f2b6c9c)

### Previously Unreleased

- **`reusable-publish-test-summary.yml`**: single workflow to publish test summaries for
  language test reusables and `reusable-coverage` (rich coverage table or test totals).

- **Breaking:** Renamed workflow input `post-pr-comment` → `publish-test-summary`; removed
  `coverage-pr-comment` and related marker/title inputs on Node reusables.

- **Breaking:** Renamed poster jobs to `publish-test-summary` / `publish-test-summary-coverage`
  (display name: Publish test summary).

- **Breaking:** Replaced `reusable-test-pr-comment.yml` and `reusable-coverage-pr-comment.yml`
  with `reusable-publish-test-summary.yml`.

- Rust/Python/coverage workflows use `generate-coverage-comment` for test summaries when
  coverage artifacts are available.

- Renamed `generate-test-comment.sh` → `generate-test-summary.sh` and
  `prepare-coverage-comment.sh` → `prepare-coverage-test-summary.sh`.

- **Breaking:** Renamed `prebuilt-comment-file` → `prebuilt-test-summary-file` on
  `reusable-publish-test-summary.yml`.

- Node matrix coverage artifacts use `node-coverage-test-summary` (was
  `node-coverage-pr-comment`).

- **Breaking:** Renamed `reusable-quality-pr-comment.yml` →
  `reusable-publish-quality-summary.yml`; caller job `quality-pr-comment` →
  `publish-quality-summary`.

- **Breaking:** Renamed `reusable-artifact-pr-comment.yml` →
  `reusable-publish-artifact-report.yml`; input `comment-file` → `report-file`.

- **Breaking:** Renamed `comment-on-failure` → `publish-validation-report` on
  `reusable-validate.yml`; validation artifact `validation-comment` →
  `validation-report`.

- **Breaking:** Renamed `comment-on-pr` → `publish-link-check-report` on
  `reusable-link-check.yml`.

- **Breaking:** `draft-pr-skip` default is now `true` on Python, Node, and Shell test
  reusables (aligned with Rust).

- `reusable-test-pr-comment.yml`, `reusable-coverage-pr-comment.yml`,
  `reusable-quality-pr-comment.yml`, `reusable-artifact-pr-comment.yml`,
  `generate-coverage-pr-comment.sh`, `generate-test-comment.sh`.

- Node reusables no longer require `post-pr-comment: true` when posting coverage-only
  summaries (`coverage-pr-comment: true` + `post-pr-comment: false` previously posted nothing).

## [0.31.0] - 2026-06-04

### Features

- **ci**: load egress composites via .lgtm-ci-tooling checkout (#280) (34293bb)

### Bug Fixes

- **ci**: retain egress composites in release tooling sparse checkout (#288) (13bcaaf)

### Previously Unreleased

- **workflows**: load `harden-runner` and `resolve-egress-allowlist` from an early
  `.lgtm-ci-tooling` sparse checkout instead of caller-local `./.github/actions/...`
  so cross-repo reusables work without vendoring (#279)

- **docs**: align README, actions catalog, workflow-contract, and examples with the
  `.lgtm-ci-tooling` egress pattern (#279)

## [0.30.1] - 2026-06-04

### Bug Fixes

- **harden-runner**: resolve egress before step-security pre-hook (#277) (7af7421)

### Previously Unreleased

- **actions**: `resolve-egress-allowlist` composite for preset/explicit egress resolution
  before `harden-runner` (#276)

- **egress**: `allowed-endpoints-mode` (`replace` | `append`) with deduped merge when
  appending project endpoints to presets (#276)

- **workflows**: Reusables resolve egress in a prior workflow step, then pass
  `steps.egress.outputs['allowed-endpoints']` into `harden-runner` (#276)

- **workflows**: Reusables accept `allowed-endpoints-mode` (default `replace`) (#276)

- **actions**: `harden-runner` passes `inputs['allowed-endpoints']` to step-security
  so the pre-hook receives the allowlist (fixes v0.30.0 blocking all egress) (#276)

## [0.30.0] - 2026-06-02

### Features

- **ci**: default reusable workflows to block egress with documented allowlist presets (#268) (295f6fe)

### Previously Unreleased

- **workflows**: Reusable workflows default `egress-policy` to `block`; add
  `egress-preset` (`github-minimal`, `github-pages`, `github-tooling`, `docker`,
  `playwright`, `pypi`, `rubygems`, `npm-publish`, `quality`, `sbom`, `scorecard`)
  resolved via `harden-runner` composite (#204). **Breaking:**
  callers that relied on audit defaults must set `egress-policy: audit` or pass
  `egress-preset` / `allowed-endpoints`.

- **actions**: Self-contained `harden-runner` bundle; reusables use
  `uses: ./.github/actions/harden-runner` (same-repo composite; manifest file is
  release bookkeeping only) (#204).

- **workflows**: Workflow-specific default presets (`docker`, `playwright`,
  `quality`, `pypi`, `rubygems`, `npm-publish`); summary/report publish jobs use
  `github-minimal` only (#204).

- **workflows**: `quality` preset covers full Docker-based `lintro chk` egress
  (GHCR, Docker Hub, PyPI, npm/crates, semgrep/OSV, tooling hosts) (#204).

- **workflows**: `reusable-quality-lint.yml` adds `timeout-minutes` (default 45) and
  defaults `egress-preset: quality` (#204).

- **workflows**: Most reusables default `egress-preset: github-tooling` for GitHub
  checkout/API under block (#204).

- **docs**: Egress preset catalog and SBOM example in `workflow-contract.md` (#204)

- **egress**: Add `github-pages` preset (`actions.githubusercontent.com` OIDC) for
  Pages deploy workflows; `reusable-test-e2e-matrix` publish job uses
  `publish-egress-preset` (#204).

- **egress**: Fail `resolve-egress-endpoints` when `egress-policy: block` has no
  allowlist or preset (#204).

## [0.29.2] - 2026-06-02

### Bug Fixes

- **ci**: set GH_TOKEN in reusable-github-release workflow (#273) (610c158)

## [0.29.1] - 2026-05-31

### Bug Fixes

- **ci**: split upload-pypi-oidc so pypa publish runs at caller level (#270) (c908c40)

### Previously Unreleased

- **actions**: `prepare-pypi-upload` composite for PyPI upload preparation (#269)

- **ci**: PyPI OIDC upload contract split — callers invoke
  `pypa/gh-action-pypi-publish` at workflow step level (#269)

- **actions**: `upload-pypi-oidc` — use `prepare-pypi-upload` plus caller-level
  `pypa/gh-action-pypi-publish` (#269)

- **ci**: nested `pypa/gh-action-pypi-publish` no longer resolves to
  `ghcr.io/lgtm-hq/lgtm-ci` (#269)

## [0.29.0] - 2026-05-31

### Features

- **ci**: finalize PyPI publish contract (#168 §5) (#266) (f9bdede)

### Previously Unreleased

- **examples**: `publish-python-release.yml` canonical caller template for PyPI tag
  releases (#168 §5)

- **ci**: `upload-pypi-oidc` fails upload validation when twine check cannot run
  (`VALIDATE_STRICT=true`) (#168 §5)

- **docs**: PyPI upload egress allowlist includes artifact download hosts (#168 §5)

## [0.28.0] - 2026-05-30

### Features

- **workflows**: add reusable-required-check for org ruleset gates (#168 §4) (#264) (8023cce)

### Previously Unreleased

- **workflows**: `reusable-required-check.yml` org-ruleset gate for branch-protection check
  names that differ from the reusable workflow `job-name`

- **ci**: `assert-required-check.sh` for reusable required-check upstream validation

- **ci**: `validate-static-job-names.sh` detects dynamic expressions in YAML block-scalar
  `job.name` continuations (#168 §12 guardrail)

## [0.27.0] - 2026-05-30

### Features

- **ci**: unify Rust test and coverage behind reusable-rust-test (#168 §13) (#261) (afddf97)

### Bug Fixes

- **ci**: hybrid job display names for skipped matrix jobs (#168 §12) (#263) (d4a5331)

### Previously Unreleased

- **rust**: `setup-rust-nextest.sh`, `run-rust-nextest.sh`, `run-rust-nextest-coverage.sh`,
  and `parse-rust-test-results.sh` (JUnit + optional LCOV) for unified Rust CI

- **examples**: `examples/nextest-ci.toml` profile for consumer `.config/nextest.toml`

- **workflows**: `reusable-test-node-custom.yml` for package-manager custom test commands

- **ci**: `validate-static-job-names.sh` and BATS contract tests for job display name policy

- **workflows**: `reusable-rust-test.yml` is the single entry point for Rust tests;
  `coverage: true` runs `cargo llvm-cov nextest` once; `coverage: false` runs
  `cargo nextest` only. PR summaries and reports align with Python via `reusable-test-pr-comment`
  (#168 §13)

- **workflows**: hybrid job display names (#168 §12) — `reusable-test-node.yml` is
  Vitest-only; custom commands use `reusable-test-node-custom.yml`; static inner
  names for Python, Docker per-platform, and E2E matrix jobs; `job-name` drives
  Vitest/custom check labels

- **workflows**: `test-command` on `reusable-test-node.yml` — use
  `reusable-test-node-custom.yml`

- **workflows**: `reusable-test-rust-test.yml`, `reusable-test-rust-coverage.yml`,
  `reusable-rust-coverage.yml`, `reusable-test-rust.yml`

- **scripts**: `run-cargo-test.sh`, `parse-cargo-test-results.sh`, `setup-rust-coverage.sh`,
  `run-rust-coverage.sh`

- **workflows**: skipped matrix jobs no longer show unevaluated `job.name` expressions
  in the GitHub checks UI (#168 §12)

## [0.26.0] - 2026-05-30

### Features

- **workflows**: add reusable Rust test workflow for cargo test (#258) (d7d5a7b)

### Previously Unreleased

- **workflows**: `reusable-rust-test` and `reusable-test-rust-test` for workspace
  `cargo test` with PR summaries and reports (#68). Clippy, rustfmt, and security scans remain
  in `reusable-quality-lint` (lintro).

## [0.25.0] - 2026-05-30

### Features

- **ci**: Pages Model B coverage HTML artifacts for Rust and Node reusables (#256) (1fb4bfe)

### Previously Unreleased

- **workflows**: `reusable-test-node` matrix job display names are now static
  (`Node.js tests (Vitest)` / `Node.js tests (custom command)`). Update branch
  protection required checks that matched the previous `inputs.job-name`-based
  names when upgrading.

## [0.24.1] - 2026-05-30

### Bug Fixes

- **ci**: checkout tooling for setup-python in upload-pypi-oidc (#252) (c6c2bf8)

## [0.24.0] - 2026-05-29

### Previously Unreleased

Target release: **v0.24.0** (breaking; `feat(ci)!`).

- **actions**: `build-python-package` and `upload-pypi-oidc` composites for PyPI
  releases (#248)
- **workflows**: `reusable-build-python-dist.yml` — build artifact only (#248)
- **ci**: PyPI OIDC upload must run in caller workflow jobs, not cross-repo
  reusables (#248)
- **workflows**: `reusable-publish-pypi.yml`, `reusable-publish-pypi-release.yml`
  (#248)
- **actions**: `publish-pypi` (#248)

### Breaking changes

- **ci**: split PyPI build/upload for OIDC (#248) (#249) (435f9a2)

| Removed                                  | Use instead                                           |
| ---------------------------------------- | ----------------------------------------------------- |
| `reusable-publish-pypi-release.yml`      | `reusable-build-python-dist.yml` + `upload-pypi-oidc` |
| `reusable-publish-pypi.yml`              | Same split; `test-pypi: true` on upload action        |
| `publish-pypi` action                    | `build-python-package` + `upload-pypi-oidc`           |
| `publish-pypi.sh`                        | `python-dist.sh`                                      |
| `github-environment` on reusable `with:` | `environment:` on caller upload job                   |

See [docs/python-release-publish.md](docs/python-release-publish.md).

## [0.23.1] - 2026-05-29

### Bug Fixes

- **ci**: validate PyPI dist with uv run twine (#246) (5661832)

### Previously Unreleased

- **docs**: document full PyPI publish egress (ghcr.io, setup-python hosts) and
  `github-environment` input for trusted publishing (#246)
- **workflows**: `reusable-publish-pypi-release.yml` adds `github-environment`
  input for publish-job OIDC environments (#246)
- **ci**: validate PyPI dist with twine when available, or
  `uv run --with twine twine check` when only uv is present;
  `validate_pypi_package` warns and skips validation when neither tool is
  available (replaces PEP 668-breaking `uv pip install --system twine`) (#246)

## [0.23.0] - 2026-05-28

### Features

- **ci**: merge existing Pages site when multiple publishers deploy (#244) (ea34cc2)

### Previously Unreleased

- **actions**: optional `merge-existing-site` and `base-site-path` inputs on
  `publish-test-results` to merge existing Pages content before deploy (#225)

## [0.22.0] - 2026-05-28

### Features

- **ci**: bundle workflow artifacts into unified Pages site deploy (#242) (657ee6b)

### Previously Unreleased

- **workflows**: `reusable-deploy-site-with-reports.yml` for Model B Pages (site +
  bundled CI report artifacts) (#226)
- **actions**: `bundle-workflow-artifacts` composite and manifest-driven bundling
  script (#226)
- **docs**: Model A vs Model B in `docs/pages-publishing.md`; turbo-themes example
  manifest in `examples/bundle-manifest-turbo-themes.json` (#226)
- **release**: quote-safe glob expansion for release asset preflight and uploads
  (#232)
- **workflows**: download Python dist artifacts before setup-python in publish job
  (#232)
- **workflows**: create GitHub releases via `gh` in `reusable-github-release.yml`
  (#232)
- **workflows**: fail publish-pypi validate when twine cannot be installed (#232)

## [0.21.0] - 2026-05-27

### Features

- **workflows**: consolidate Python release publish reusables (#239) (4c96f35)

### Previously Unreleased

- **workflows**: `reusable-publish-pypi-release.yml` and
  `reusable-github-release.yml` for split Python release publishing (#232)
- **docs**: Python release publishing guide (`docs/python-release-publish.md`) (#232)
- **workflows**: `reusable-publish-pypi.yml` installs Python via `setup-python`
  before building (#232)

## [0.20.0] - 2026-05-27

### Features

- **workflows**: split PR-comment into dedicated reusables (#231) (#236) (720c9b5)

### Previously Unreleased

- **workflows**: `reusable-quality-lint.yml`, `reusable-publish-quality-summary.yml`,
  `reusable-coverage-pr-comment.yml`, and `reusable-publish-artifact-report.yml` (#231)
- **workflows**: split PR-comment jobs into dedicated reusables for least-privilege
  callers (#231)
- **workflows**: `reusable-quality.yml` orchestrator — invoke
  `reusable-quality-lint.yml` and `reusable-publish-quality-summary.yml` directly (#231)

## [0.19.3] - 2026-05-27

### Bug Fixes

- **workflows**: reusable-test-node test-custom checkout and Vitest 3 parse (#234) (26f993c)

## [0.19.2] - 2026-05-26

### Bug Fixes

- **ci**: use newline-delimited types in reusable-semantic-pr-title (#229) (f396eef)

## [0.19.1] - 2026-05-26

### Bug Fixes

- publish test results with official GitHub Pages actions (#223) (a240f51)

### Previously Unreleased

- **docs**: GitHub Pages publishing guide (`docs/pages-publishing.md`)
- **ci**: migrate `publish-test-results` from `peaceiris/actions-gh-pages` to official
  `configure-pages` / `upload-pages-artifact` / `deploy-pages` (#224)
- **workflows**: align Pages publish jobs (`reusable-test-*-publish`, `reusable-coverage`,
  `reusable-test-e2e-matrix`) with `github-pages` environment, OIDC permissions, and
  shared concurrency group
- **workflows**: unify `reusable-deploy-pages` concurrency with other Pages publishers
- **actions**: `publish-test-results` inputs `target-branch`, `keep-history`, and
  `retention-days` (peaceiris-only; no consumers)
- **ci**: unblock org repos where third-party Pages actions are denied (#224)

## [0.19.0] - 2026-05-25

### Features

- **ci**: require Renovate version comments on all SHA-pinned actions (#221) (17f9944)

## [0.18.4] - 2026-05-25

### Bug Fixes

- **ci**: reverse checkout order in test publish workflows for Pages deploy (#218) (862b139)

### Previously Unreleased

- **workflows**: reverse checkout order in test publish workflows so Pages deploy keeps tooling (#218)

## [0.18.3] - 2026-05-25

### Bug Fixes

- **ci**: resolve 3 main-branch failures after v0.18.2 adoption (#215) (e62885b)

### Other Changes

- **deps**: update digest (#213) (970c50a)

## [0.18.2] - 2026-05-24

### Bug Fixes

- **workflows**: merge per-version coverage artifacts for publish workflow (#211) (46c9a7a)

## [0.18.1] - 2026-05-24

### Bug Fixes

- **ci**: map host user and pass tool-options in run-lintro-docker (#206) (3631024)

## [0.18.0] - 2026-05-24

### Features

- **workflows**: add Python version matrix and expose lintro-image input (#201) (80dbd2f)

### Other Changes

- **deps**: update docker/build-push-action to v7.2.0 (minor) (#192) (aced4dd)

## [0.17.2] - 2026-05-22

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#185) (be997f8)

## [0.17.1] - 2026-05-22

### Bug Fixes

- **docker**: skip attestations when loading images locally (#197) (5200f16)

## [0.17.0] - 2026-05-22

### Features

- **docker**: enterprise-grade reusable Docker workflow enhancements (#194) (49cf79a)

### Previously Unreleased

- **workflows**: enterprise Docker CI enhancements for `reusable-docker.yml` (#193)
  - `validate-on-pr` — native split builds on PRs without registry push
  - `scan-exit-code` — block PRs on CRITICAL/HIGH Trivy findings
  - `cache-registry-ref` — registry cache fallback when GHA cache evicts
  - `cosign-sign` — keyless Sigstore image signing on push
  - `no-cache` — clean release builds without cache layers
  - Build observability via `$GITHUB_STEP_SUMMARY`

## [0.16.0] - 2026-05-20

### Features

- **workflows**: release standardized workflow contract (5e69e53)

### Bug Fixes

- **workflows**: swap checkout order in auto-assign to prevent clean wipe (39f296a)

### Other Changes

- standardize reusable workflow contract (#190) (028dc37)
- **deps**: update actions/dependency-review-action to v5.0.0 (major) (major) (#184) (5177dd6)
- **deps**: update actions/dependency-review-action to v4.9.0 (minor) (#183) (613b159)

## [0.15.0] - 2026-05-19

### Features

- **workflows**: add Rust workspace test reusable and consumer release extensions (#187) (11e23b4)

### Other Changes

- **deps**: update digest (#186) (a2033ae)

### Previously Unreleased

- **workflows**: `reusable-test-rust` for Cargo workspace build and `llvm-cov`
  coverage with PR summaries and reports (compose with `reusable-test-node` for frontends)
- **workflows**: extend `reusable-test-node` with `job-name`, `test-command`,
  and `coverage-pr-comment` for Vitest/Istanbul coverage reports
- **docs**: Rust testing guide (`docs/rust-testing.md`)
- **workflows**: `reusable-quality` accepts `egress-policy` and
  `allowed-endpoints` for hardened-runner passthrough
- **workflows**: `reusable-release-version-pr` adds `auto-merge-patch-only`,
  `release-branch-prefix`, and configurable release branch naming

## [0.14.0] - 2026-05-16

### Features

- **workflows**: standardize reusable workflows (#181) (d452d20)

## [0.13.4] - 2026-05-16

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#166) (68c7168)

### Other Changes

- **deps**: Update github/codeql-action action to v4.35.5 (#167) (71f2d86)

## [0.13.3] - 2026-05-15

### Bug Fixes

- repair Renovate custom manager config (#164) (bd880bc)

### Other Changes

- extract reusable release workflow helpers (#162) (7944462)
- centralize reusable test PR summaries and reports (#161) (984ebff)
- standardize Lintro Quality Checks reusable workflow (#160) (88ffb0f)
- run lintro via full py-lintro docker image (#147) (a64d972)

## [0.13.2] - 2026-05-15

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#155) (3b5c4b8)

### Other Changes

- **deps**: Update step-security/harden-runner action to v2.19.3 (#157) (8330615)
- **deps**: Lock file maintenance (#156) (880cd58)

## [0.13.1] - 2026-05-14

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#151) (422fdd6)

### Other Changes

- **deps**: update digest (#146) (88a328e)
- **deps**: update actions/create-github-app-token to v3.2.0 (minor) (#143) (61b1f1c)
- **deps**: update rubygems/configure-rubygems-credentials to v2.0.0 (major) (#135) (daf090a)

## [0.13.0] - 2026-05-14

### Features

- add unified coverage report comments (#152) (2d4fef5)

## [0.12.3] - 2026-05-12

### Bug Fixes

- make Docker build helper executable (#144) (5855bd4)

### Other Changes

- **deps**: update digest (#142) (e0dc2d6)
- **deps**: update digest (#140) (7bf1e96)

## [0.12.2] - 2026-05-10

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#133) (05d289b)

### Other Changes

- **deps**: update actions/labeler to v6.1.0 (minor) (#132) (a4a958d)

## [0.12.1] - 2026-05-10

### Bug Fixes

- **docker**: adopt cross-repo tooling checkout in reusable-docker (#138) (070cf3a)

### Other Changes

- **deps**: update digest (#136) (e4a33c3)
- **deps**: update digest (#134) (c923a2b)
- **deps**: update actions/setup-node to v6.4.0 (minor) (#131) (9c45c24)
- **deps**: update digest (#130) (68d7e31)
- **deps**: update astral-sh/setup-uv to v8.1.0 (minor) (#129) (bd46a80)

## [0.12.0] - 2026-04-17

### Features

- **docker**: add per-platform smoke tests before manifest merge (#127) (34758dd)

## [0.11.0] - 2026-04-16

### Features

- **docker**: support configurable per-platform runners to eliminate QEMU emulation (#123) (e13f578)

### Other Changes

- **deps**: update actions/cache to v5.0.5 (#124) (db0f9db)
- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#117) (ae3c968)
- **deps**: update digest (#121) (ab6e78a)
- **deps**: update actions/upload-pages-artifact to v5.0.0 (major) (#120) (52fb285)
- **deps**: update actions/attest-build-provenance to v4.1.0 (major) (major) (#119) (b986562)
- **deps**: update actions/attest-build-provenance to v2.4.0 (minor) (#118) (38b62d9)

## [0.10.2] - 2026-04-07

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#115) (477bd1a)

### Other Changes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#114) (cc5940b)

## [0.10.1] - 2026-04-06

### Bug Fixes

- **deps**: update ghcr.io/lgtm-hq/py-lintro digest (#104) (c34c5e8)

### Other Changes

- **ecosystems**: fix JSON default parsing and add config override tests (#113) (ff446f9)
- **deps**: update digest (#112) (ae47852)

## [0.10.0] - 2026-04-05

### Features

- **workflows**: add reusable release-version-pr with ecosystem-based version sync (#105) (8292382)

### Bug Fixes

- **actions**: refresh stale pinned SHAs after upstream tag rewrites (#109) (23bb227)
- **workflows**: avoid self-deadlock between caller and reusable concurrency (#108) (403f1aa)

### Other Changes

- **workflows**: harden reusable-release-auto-tag and align with version-pr (#107) (45015e3)
- standardize Renovate config with org-wide shared preset (#101) (87a3c1a)

## [0.9.0] - 2026-04-02

### Features

- **ci**: request review from CODEOWNER on bot-opened PRs (#99) (514c40e)

## [0.8.2] - 2026-03-22

### Bug Fixes

- **actions**: pin setup-trivy by SHA after upstream tag deletion (#95) (7baf38a)

## [0.8.1] - 2026-03-06

### Bug Fixes

- **ci**: fix changelog blank lines and Docker write permissions (#92) (ffeb674)
- **lint**: align enforce.line_length with tool configs (#91) (28a9850)
- **ci**: enforce lintro version consistency between Docker and pyproject (#90) (dcb5e93)
- **ci**: use proseWrap preserve to fix version PR prettier failure (#89) (c8aa55e)
- **ci**: propagate App token to release creation for event triggering (#88) (125c485)

## [0.8.0] - 2026-02-21

### Features

- add reusable GHCR cleanup workflow (#82) (0fb74a0)

## [0.7.0] - 2026-02-21

### Features

- add validate-action-pinning composite action (#81) (b401224)

## [0.6.4] - 2026-02-21

### Bug Fixes

- replace awk TOML parsing with Python tomllib (#80) (eb673af)

## [0.6.3] - 2026-02-21

### Bug Fixes

- add Renovate rule for container image digest pinning (#79) (e1d20a3)

## [0.6.2] - 2026-02-20

### Bug Fixes

- **actions**: normalize Windows paths in all composite actions (#77) (f31059e)

## [0.6.1] - 2026-02-20

### Bug Fixes

- **actions**: resolve secure-checkout path failure on Windows runners (#75) (27529c3)

### Documentation

- revamp README to match org standards (#72) (64dc59a)

### Other Changes

- add Renovate workflow (#71) (17e64ec)

## [0.6.0] - 2026-02-11

### Features

- **workflows**: add reusable release-auto-tag workflow (#60) (5d22dcb)

### Bug Fixes

- **release**: deduplicate changelog when same version is re-created (#63) (b7fef51)
- **workflows**: use github.sha as default tooling-ref in auto-tag workflow (#62) (b911193)

### Other Changes

- **release**: version 0.6.0 (#61) (3c6f9e9)

## [0.5.1] - 2026-02-10

### Bug Fixes

- **workflows**: fall back to full CODEOWNERS list when author is sole candidate (#58) (28790e7)

## [0.5.0] - 2026-02-10

### Features

- **workflows**: add reusable pr-auto-assign and pr-labeler (#53) (fd59e18)

## [0.4.1] - 2026-02-10

### Bug Fixes

- **lint**: add markdownlint config for MD013/MD024 (#50) (0073e65)
- **release**: lintro Docker permissions and v0.51.0 update (#49) (7e8aed1)
- **release**: let lintro auto-detect tools for fmt and chk (#48) (96bad24)
- **release**: add lintro formatting to version PR workflow (#47) (5cdd1e0)

## [0.4.0] - 2026-02-09

### Features

- **release**: adopt two-stage release-PR workflow (#43) (a3a0bba)

### Bug Fixes

- **release**: prevent changelog data loss in version PR workflow (#45) (974b2e1)

### Previously Unreleased

- Comprehensive BATS shell testing infrastructure ([#37])
- Advanced CI features including Docker, deploy-pages, and Homebrew workflows ([#12])
- Testing and publishing infrastructure with PyPI, npm, and gem support ([#11])
- Comprehensive testing and coverage infrastructure ([#8])
- SBOM generation and supply chain security actions ([#7])
- Release automation actions and reusable workflow ([#6])
- Quality workflow and linting infrastructure ([#5])
- PR comment and coverage reporting composite actions ([#4])
- Security composite actions with runner hardening and egress audit ([#3])
- Setup composite actions for Python, Node, Rust, and environment ([#2])
- Foundation structure and core shell libraries ([#1])

[Unreleased]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.138.1...HEAD
[0.138.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.138.0...v0.138.1
[0.138.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.137.0...v0.138.0
[0.137.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.136.0...v0.137.0
[0.136.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.135.2...v0.136.0
[0.135.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.135.1...v0.135.2
[0.135.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.135.0...v0.135.1
[0.135.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.134.0...v0.135.0
[0.134.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.133.0...v0.134.0
[0.133.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.132.0...v0.133.0
[0.132.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.131.1...v0.132.0
[0.131.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.131.0...v0.131.1
[0.131.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.130.1...v0.131.0
[0.130.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.130.0...v0.130.1
[0.130.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.129.0...v0.130.0
[0.129.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.128.0...v0.129.0
[0.128.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.127.0...v0.128.0
[0.127.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.126.0...v0.127.0
[0.126.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.125.0...v0.126.0
[0.125.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.124.0...v0.125.0
[0.124.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.123.0...v0.124.0
[0.123.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.122.0...v0.123.0
[0.122.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.121.1...v0.122.0
[0.121.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.121.0...v0.121.1
[0.121.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.120.0...v0.121.0
[0.120.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.6...v0.120.0
[0.119.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.5...v0.119.6
[0.119.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.4...v0.119.5
[0.119.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.3...v0.119.4
[0.119.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.2...v0.119.3
[0.119.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.1...v0.119.2
[0.119.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.119.0...v0.119.1
[0.119.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.118.0...v0.119.0
[0.118.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.117.1...v0.118.0
[0.117.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.117.0...v0.117.1
[0.117.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.5...v0.117.0
[0.116.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.4...v0.116.5
[0.116.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.3...v0.116.4
[0.116.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.2...v0.116.3
[0.116.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.1...v0.116.2
[0.116.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.116.0...v0.116.1
[0.116.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.115.0...v0.116.0
[0.115.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.114.0...v0.115.0
[0.114.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.113.1...v0.114.0
[0.113.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.113.0...v0.113.1
[0.113.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.112.3...v0.113.0
[0.112.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.112.2...v0.112.3
[0.112.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.112.1...v0.112.2
[0.112.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.112.0...v0.112.1
[0.112.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.111.1...v0.112.0
[0.111.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.111.0...v0.111.1
[0.111.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.110.0...v0.111.0
[0.110.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.109.0...v0.110.0
[0.109.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.108.0...v0.109.0
[0.108.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.107.0...v0.108.0
[0.107.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.106.0...v0.107.0
[0.106.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.105.2...v0.106.0
[0.105.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.105.1...v0.105.2
[0.105.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.105.0...v0.105.1
[0.105.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.104.0...v0.105.0
[0.104.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.103.0...v0.104.0
[0.103.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.102.0...v0.103.0
[0.102.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.101.0...v0.102.0
[0.101.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.100.1...v0.101.0
[0.100.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.100.0...v0.100.1
[0.100.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.99.0...v0.100.0
[0.99.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.8...v0.99.0
[0.98.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.7...v0.98.8
[0.98.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.6...v0.98.7
[0.98.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.5...v0.98.6
[0.98.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.4...v0.98.5
[0.98.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.3...v0.98.4
[0.98.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.2...v0.98.3
[0.98.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.1...v0.98.2
[0.98.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.98.0...v0.98.1
[0.98.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.97.1...v0.98.0
[0.97.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.97.0...v0.97.1
[0.97.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.96.2...v0.97.0
[0.96.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.96.1...v0.96.2
[0.96.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.96.0...v0.96.1
[0.96.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.95.0...v0.96.0
[0.95.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.94.0...v0.95.0
[0.94.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.93.2...v0.94.0
[0.93.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.93.1...v0.93.2
[0.93.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.93.0...v0.93.1
[0.93.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.92.2...v0.93.0
[0.92.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.92.1...v0.92.2
[0.92.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.92.0...v0.92.1
[0.92.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.91.2...v0.92.0
[0.91.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.91.1...v0.91.2
[0.91.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.91.0...v0.91.1
[0.91.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.90.0...v0.91.0
[0.90.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.89.0...v0.90.0
[0.89.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.88.2...v0.89.0
[0.88.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.88.1...v0.88.2
[0.88.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.88.0...v0.88.1
[0.88.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.87.2...v0.88.0
[0.87.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.87.1...v0.87.2
[0.87.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.87.0...v0.87.1
[0.87.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.86.0...v0.87.0
[0.86.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.85.0...v0.86.0
[0.85.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.84.2...v0.85.0
[0.84.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.84.1...v0.84.2
[0.84.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.84.0...v0.84.1
[0.84.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.13...v0.84.0
[0.83.13]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.12...v0.83.13
[0.83.12]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.11...v0.83.12
[0.83.11]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.10...v0.83.11
[0.83.10]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.9...v0.83.10
[0.83.9]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.8...v0.83.9
[0.83.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.7...v0.83.8
[0.83.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.6...v0.83.7
[0.83.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.5...v0.83.6
[0.83.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.4...v0.83.5
[0.83.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.3...v0.83.4
[0.83.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.2...v0.83.3
[0.83.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.1...v0.83.2
[0.83.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.83.0...v0.83.1
[0.83.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.82.4...v0.83.0
[0.82.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.82.3...v0.82.4
[0.82.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.82.2...v0.82.3
[0.82.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.82.1...v0.82.2
[0.82.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.82.0...v0.82.1
[0.82.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.81.0...v0.82.0
[0.81.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.80.0...v0.81.0
[0.80.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.79.3...v0.80.0
[0.79.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.79.2...v0.79.3
[0.79.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.79.1...v0.79.2
[0.79.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.79.0...v0.79.1
[0.79.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.78.1...v0.79.0
[0.78.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.78.0...v0.78.1
[0.78.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.7...v0.78.0
[0.77.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.6...v0.77.7
[0.77.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.5...v0.77.6
[0.77.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.4...v0.77.5
[0.77.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.3...v0.77.4
[0.77.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.2...v0.77.3
[0.77.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.1...v0.77.2
[0.77.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.77.0...v0.77.1
[0.77.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.76.2...v0.77.0
[0.76.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.76.1...v0.76.2
[0.76.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.76.0...v0.76.1
[0.76.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.75.3...v0.76.0
[0.75.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.75.2...v0.75.3
[0.75.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.75.1...v0.75.2
[0.75.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.75.0...v0.75.1
[0.75.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.6...v0.75.0
[0.74.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.5...v0.74.6
[0.74.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.4...v0.74.5
[0.74.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.3...v0.74.4
[0.74.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.2...v0.74.3
[0.74.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.1...v0.74.2
[0.74.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.74.0...v0.74.1
[0.74.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.73.2...v0.74.0
[0.73.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.73.1...v0.73.2
[0.73.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.73.0...v0.73.1
[0.73.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.72.0...v0.73.0
[0.72.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.71.0...v0.72.0
[0.71.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.70.1...v0.71.0
[0.70.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.70.0...v0.70.1
[0.70.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.10...v0.70.0
[0.69.10]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.9...v0.69.10
[0.69.9]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.8...v0.69.9
[0.69.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.7...v0.69.8
[0.69.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.6...v0.69.7
[0.69.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.5...v0.69.6
[0.69.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.4...v0.69.5
[0.69.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.3...v0.69.4
[0.69.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.2...v0.69.3
[0.69.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.1...v0.69.2
[0.69.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.69.0...v0.69.1
[0.69.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.68.1...v0.69.0
[0.68.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.68.0...v0.68.1
[0.68.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.67.0...v0.68.0
[0.67.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.66.0...v0.67.0
[0.66.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.65.0...v0.66.0
[0.65.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.64.0...v0.65.0
[0.64.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.8...v0.64.0
[0.63.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.7...v0.63.8
[0.63.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.6...v0.63.7
[0.63.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.5...v0.63.6
[0.63.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.4...v0.63.5
[0.63.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.3...v0.63.4
[0.63.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.2...v0.63.3
[0.63.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.1...v0.63.2
[0.63.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.63.0...v0.63.1
[0.63.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.62.1...v0.63.0
[0.62.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.62.0...v0.62.1
[0.62.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.61.1...v0.62.0
[0.61.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.61.0...v0.61.1
[0.61.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.60.0...v0.61.0
[0.60.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.31...v0.60.0
[0.59.31]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.30...v0.59.31
[0.59.30]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.29...v0.59.30
[0.59.29]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.28...v0.59.29
[0.59.28]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.27...v0.59.28
[0.59.27]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.26...v0.59.27
[0.59.26]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.25...v0.59.26
[0.59.25]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.24...v0.59.25
[0.59.24]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.23...v0.59.24
[0.59.23]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.22...v0.59.23
[0.59.22]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.21...v0.59.22
[0.59.21]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.20...v0.59.21
[0.59.20]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.19...v0.59.20
[0.59.19]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.18...v0.59.19
[0.59.18]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.17...v0.59.18
[0.59.17]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.16...v0.59.17
[0.59.16]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.15...v0.59.16
[0.59.15]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.14...v0.59.15
[0.59.14]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.13...v0.59.14
[0.59.13]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.12...v0.59.13
[0.59.12]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.11...v0.59.12
[0.59.11]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.10...v0.59.11
[0.59.10]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.9...v0.59.10
[0.59.9]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.8...v0.59.9
[0.59.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.7...v0.59.8
[0.59.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.6...v0.59.7
[0.59.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.5...v0.59.6
[0.59.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.4...v0.59.5
[0.59.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.3...v0.59.4
[0.59.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.2...v0.59.3
[0.59.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.1...v0.59.2
[0.59.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.59.0...v0.59.1
[0.59.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.58.1...v0.59.0
[0.58.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.58.0...v0.58.1
[0.58.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.57.1...v0.58.0
[0.57.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.57.0...v0.57.1
[0.57.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.56.0...v0.57.0
[0.56.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.55.0...v0.56.0
[0.55.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.6...v0.55.0
[0.54.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.5...v0.54.6
[0.54.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.4...v0.54.5
[0.54.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.3...v0.54.4
[0.54.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.2...v0.54.3
[0.54.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.1...v0.54.2
[0.54.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.54.0...v0.54.1
[0.54.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.53.1...v0.54.0
[0.53.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.53.0...v0.53.1
[0.53.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.9...v0.53.0
[0.52.9]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.8...v0.52.9
[0.52.8]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.7...v0.52.8
[0.52.7]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.6...v0.52.7
[0.52.6]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.5...v0.52.6
[0.52.5]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.4...v0.52.5
[0.52.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.3...v0.52.4
[0.52.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.2...v0.52.3
[0.52.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.1...v0.52.2
[0.52.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.52.0...v0.52.1
[0.52.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.51.0...v0.52.0
[0.51.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.50.3...v0.51.0
[0.50.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.50.2...v0.50.3
[0.50.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.50.1...v0.50.2
[0.50.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.50.0...v0.50.1
[0.50.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.49.0...v0.50.0
[0.49.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.48.2...v0.49.0
[0.48.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.48.1...v0.48.2
[0.48.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.48.0...v0.48.1
[0.48.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.47.1...v0.48.0
[0.47.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.47.0...v0.47.1
[0.47.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.46.0...v0.47.0
[0.46.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.45.2...v0.46.0
[0.45.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.45.1...v0.45.2
[0.45.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.45.0...v0.45.1
[0.45.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.44.1...v0.45.0
[0.44.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.44.0...v0.44.1
[0.44.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.43.1...v0.44.0
[0.43.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.43.0...v0.43.1
[0.43.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.42.0...v0.43.0
[0.42.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.41.0...v0.42.0
[0.41.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.40.1...v0.41.0
[0.40.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.40.0...v0.40.1
[0.40.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.39.0...v0.40.0
[0.39.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.38.0...v0.39.0
[0.38.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.37.0...v0.38.0
[0.37.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.36.0...v0.37.0
[0.36.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.35.0...v0.36.0
[0.35.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.34.1...v0.35.0
[0.34.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.34.0...v0.34.1
[0.34.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.33.0...v0.34.0
[0.33.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.32.4...v0.33.0
[0.32.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.32.3...v0.32.4
[0.32.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.32.2...v0.32.3
[0.32.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.32.1...v0.32.2
[0.32.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.32.0...v0.32.1
[0.32.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.31.0...v0.32.0
[0.31.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.30.1...v0.31.0
[0.30.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.30.0...v0.30.1
[0.30.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.29.2...v0.30.0
[0.29.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.29.1...v0.29.2
[0.29.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.29.0...v0.29.1
[0.29.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.28.0...v0.29.0
[0.28.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.27.0...v0.28.0
[0.27.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.26.0...v0.27.0
[0.26.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.24.1...v0.25.0
[0.24.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.24.0...v0.24.1
[0.24.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.23.1...v0.24.0
[0.23.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.23.0...v0.23.1
[0.23.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.19.3...v0.20.0
[0.19.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.19.2...v0.19.3
[0.19.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.19.1...v0.19.2
[0.19.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.19.0...v0.19.1
[0.19.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.18.4...v0.19.0
[0.18.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.18.3...v0.18.4
[0.18.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.18.2...v0.18.3
[0.18.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.18.1...v0.18.2
[0.18.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.17.2...v0.18.0
[0.17.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.17.1...v0.17.2
[0.17.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.13.4...v0.14.0
[0.13.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.13.3...v0.13.4
[0.13.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.13.2...v0.13.3
[0.13.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.13.1...v0.13.2
[0.13.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.13.0...v0.13.1
[0.13.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.12.3...v0.13.0
[0.12.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.12.2...v0.12.3
[0.12.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.12.1...v0.12.2
[0.12.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.12.0...v0.12.1
[0.12.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.10.2...v0.11.0
[0.10.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.10.1...v0.10.2
[0.10.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.8.2...v0.9.0
[0.8.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.6.4...v0.7.0
[0.6.4]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.6.3...v0.6.4
[0.6.3]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.6.2...v0.6.3
[0.6.2]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/lgtm-hq/lgtm-ci/compare/v0.3.0...v0.4.0
[#37]: https://github.com/lgtm-hq/lgtm-ci/pull/37
[#12]: https://github.com/lgtm-hq/lgtm-ci/pull/12
[#11]: https://github.com/lgtm-hq/lgtm-ci/pull/11
[#8]: https://github.com/lgtm-hq/lgtm-ci/pull/8
[#7]: https://github.com/lgtm-hq/lgtm-ci/pull/7
[#6]: https://github.com/lgtm-hq/lgtm-ci/pull/6
[#5]: https://github.com/lgtm-hq/lgtm-ci/pull/5
[#4]: https://github.com/lgtm-hq/lgtm-ci/pull/4
[#3]: https://github.com/lgtm-hq/lgtm-ci/pull/3
[#2]: https://github.com/lgtm-hq/lgtm-ci/pull/2
[#1]: https://github.com/lgtm-hq/lgtm-ci/pull/1
