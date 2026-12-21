#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Canonical egress allowlist presets for reusable workflows
#
# Usage:
#   source "$(dirname "${BASH_SOURCE[0]}")/presets.sh"
#   egress_preset_endpoints quality
#   egress_preset_names
#
# This file is the single source of truth. Reusable workflows do NOT read it
# at run time: step-security/harden-runner installs its agent in the action
# pre hook, before any step (and therefore before any checkout) runs, so the
# allowlist must be a literal at job start. scripts/ci/egress/render-presets.sh
# renders the presets a workflow accepts into a JSON map, and
# scripts/ci/egress/sync-workflow-presets.sh writes that map into each
# reusable workflow's `env.LGTM_CI_EGRESS_PRESETS`; the workflow selects a
# preset by expression (`fromJSON(env.LGTM_CI_EGRESS_PRESETS)[...]`). GitHub's
# results storage hosts are carried once per workflow, beside the map, and
# appended by that expression for the presets that include them (#1623). A
# BATS test re-renders and diffs every workflow, so edit presets here, run
# the sync script, and commit both (#913).
#
# Host lists use printf continuations (not readonly arrays) so kcov attributes
# coverage when a preset is resolved during BATS runs.

[[ -n "${_LGTM_CI_EGRESS_PRESETS_LOADED:-}" ]] && return 0
readonly _LGTM_CI_EGRESS_PRESETS_LOADED=1

# Every preset name egress_preset_endpoints accepts, one per line, in render
# order. Keep this list and the case arms of egress_preset_own_endpoints in
# sync; test_presets.bats asserts that each listed name resolves and that no
# arm is unlisted.
egress_preset_names() {
	printf '%s\n' \
		github-minimal \
		github-results \
		github-tooling \
		dependency-review \
		github-pages \
		docker \
		playwright \
		pypi \
		python-dist \
		rubygems \
		npm-publish \
		quality \
		build-artifact \
		shell-test \
		sbom \
		sbom-private \
		sbom-upload \
		sbom-upload-private \
		scorecard \
		osv-scanner \
		ai-review \
		ghcr-cleanup \
		rust-release \
		release-recover \
		release-version-pr \
		external-canary \
		duplication-scan \
		results-hosts-drift \
		egress-dns-check \
		runner-governor
}

# The only hosts a caller of reusable-release-version-pr.yml may add, through
# its hook-allowed-endpoints input, to the tokenless version-update-hook job
# (#1753). They are never added to a preset or to any other job. Exact
# host:443 entries, one per line.
#
# Adding a host to this list is an OWNER DECISION (security posture): code
# fetched from these hosts runs in the hook job and can write into the
# release pull request. Each entry needs a measured need and a review of
# what the host accepts besides downloads:
#   - registry.npmjs.org:443: `npm install` / `bun install` of the caller's
#     lockfile. The registry also accepts publishes with an attacker's own
#     token, so it is a possible outbound channel; the job holds no secret.
#   - release-assets.githubusercontent.com:443: the Bun and Node downloads of
#     oven-sh/setup-bun and actions/setup-node (GitHub release assets). It is
#     already in the release-version-pr preset (github-tooling); a caller on
#     github-minimal or a replace-mode list needs it here.
# scripts/ci/egress/render-presets.sh --with-hook-approved renders this list
# into env.LGTM_CI_EGRESS_HOOK_APPROVED of the workflows that read it, and the
# generated input validator (scripts/ci/bootstrap/validate-hook-inputs.sh)
# refuses any other entry before a token is minted.
egress_hook_approved_endpoints() {
	printf '%s\n' \
		registry.npmjs.org:443 \
		release-assets.githubusercontent.com:443
}

# GitHub's own Actions results storage accounts: the hosts behind job logs,
# job summaries, workflow artifacts (actions/upload-artifact and
# download-artifact v4+) and the Actions cache. Exact hosts, never a
# wildcard over blob.core.windows.net: anyone can create an Azure storage
# account under that domain, so a wildcard would let a compromised step upload
# a token to an account an attacker controls (#1495). test_presets.bats
# rejects a `*.` entry on that domain (and on the other public-registration
# domains it lists) in any preset.
#
# Source, checked 2026-11-12: `GET https://api.github.com/meta`,
# `.domains.actions`, lists exactly productionresultssa0-19, 30-49 and
# 100-199 (140 hosts; every one resolved). The 30-49 and 100-199 ranges were
# added on 2026-10-22, https://github.blog/changelog/2026-10-22-meta-api-endpoints-updated-for-actions-blob-storage/
# ("If you allow individual hosts, add the new hosts to avoid interruptions to
# job summaries and logs"). Observed redirect targets in this repository:
# productionresultssa4, 11 and 13. The docs page "About self-hosted runners"
# (docs.github.com/en/actions/reference/runners/self-hosted-runners) still
# lists only the wildcard, so the meta API is the authority for the range.
#
# When GitHub adds a shard, a job routed to it is blocked by harden-runner and
# fails visibly (an "unavailable" log probe or a failed artifact download),
# never silently. .github/workflows/results-hosts-drift.yml compares this
# list with /meta daily and opens a tracking issue on a difference (#1498).
# The fix is to add the new range here and to the expected
# ranges in test_presets.bats, then re-run
# scripts/ci/egress/sync-workflow-presets.sh. Sorted in numeric order, as the
# meta API lists them; printf (not an array) keeps kcov coverage attribution.
egress_github_results_storage_endpoints() {
	printf 'productionresultssa%s.blob.core.windows.net:443\n' \
		{0..19} {30..49} {100..199}
}

# The presets whose allow-list includes GitHub's results storage, one per
# line. Their own hosts (egress_preset_own_endpoints) never list the storage
# hosts: each workflow carries those once, under
# env.LGTM_CI_EGRESS_RESULTS_STORAGE, and the expression that indexes the
# preset map appends them for the names in
# env.LGTM_CI_EGRESS_RESULTS_STORAGE_PRESETS (#1623).
egress_results_storage_preset_names() {
	printf '%s\n' \
		github-results \
		npm-publish \
		release-recover
}

# Succeeds when the named preset includes GitHub's results storage.
# The list is captured whole rather than read from a pipe: returning on the
# first match while the writer still printed made printf fail with EPIPE
# ("write error: Broken pipe") on runners that ignore SIGPIPE.
egress_preset_uses_results_storage() {
	local preset="${1:?preset name required}" names
	names="$(egress_results_storage_preset_names)"
	[[ $'\n'"$names"$'\n' == *$'\n'"$preset"$'\n'* ]]
}

# GitHub's artifact attestation store: the host `gh attestation verify`
# downloads each Sigstore bundle from (release-recover and npm-publish).
# Exact host on blob.core.windows.net, never a wildcard (#1495). It is not
# in GET /meta.
#
# Evidence, checked 2026-11-19 (#1644):
# - GitHub's own API names it: GET /repos/{owner}/{repo}/attestations/{digest}
#   answers each attestation with a `bundle_url` on this host (for example
#   the gh v2.105.0 linux_amd64 release asset in cli/cli).
# - gh fetches that URL whenever it is set, and reads the inline `bundle`
#   only when it is empty: fetchBundleFromAttestations in
#   pkg/cmd/attestation/api/client.go (cli/cli v2.105.0, lines 196-231).
# - Fixture recover run 44441118528: gh reached it in the plan and the GitHub
#   Release resume jobs.
# - Checked again 2026-12-11 (#1824): both attestations of that gh v2.105.0
#   asset answer a bundle_url on this host. gh v2.105.0 is commit
#   e1219499a578b69e3437adaa31cd60614e23c802.
#
# .github/workflows/results-hosts-drift.yml checks daily that `bundle_url`
# still points at this host (scripts/ci/maintenance/attestation-store-drift.sh)
# and opens a tracking issue when it does not.
egress_github_attestation_store_endpoints() {
	printf '%s\n' tmaproduction.blob.core.windows.net:443
}

# GitHub's own Sigstore instance: the Fulcio and timestamp authority that
# actions/attest signs with when the repository is not public (private and
# internal repositories). Public repositories sign with the public-good
# instance (fulcio.sigstore.dev, rekor.sigstore.dev) instead, which the
# presets that attest list themselves. Composed by every preset whose
# workflow runs actions/attest-build-provenance or actions/attest (#1824).
#
# Evidence, checked 2026-12-11 (#1824): actions/attest-build-provenance
# 4d101475d8b20a2381f78447822ac1eab6504dd8 (v4.2.2, pinned in this
# repository) runs actions/attest 508db95dd578ae2727ebd6217d5ba78e4fbda05d
# (v4.2.1, action.yml line 95). Its dist/index.js picks the `github`
# instance for any repository whose visibility is not `public`
# (lines 120505-120519) and builds https://fulcio.githubapp.com and
# https://timestamp.githubapp.com for github.com (buildGitHubEndpoints,
# lines 120520-120530).
egress_github_private_sigstore_endpoints() {
	printf '%s\n' \
		fulcio.githubapp.com:443 \
		timestamp.githubapp.com:443
}

# Every host a job hardened with the named preset may reach: the preset's own
# hosts, plus GitHub's results storage for the presets that include it. This
# is the effective allow-list; the workflows carry it in two parts (see
# scripts/ci/egress/render-presets.sh).
egress_preset_endpoints() {
	local preset="${1:?preset name required}"
	egress_preset_own_endpoints "$preset" || return 1
	if egress_preset_uses_results_storage "$preset"; then
		egress_github_results_storage_endpoints
	fi
}

# The hosts a preset lists itself, without GitHub's results storage.
egress_preset_own_endpoints() {
	local preset="${1:?preset name required}"

	case "$preset" in
	github-minimal)
		# summary/report publish jobs: GitHub API, tooling checkout, and workflow artifacts.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443
		;;
	github-results)
		# github-minimal plus GitHub's results blob storage
		# (reusable-auto-rerun-on-infra-failure, reusable-all-checks-gate).
		# `GET /actions/jobs/{id}/logs` answers 302 straight to a sharded
		# productionresultssa<N>.blob.core.windows.net host, so
		# without it every #794 ingestion probe dies at the network layer and
		# the evidence table reads "unavailable" for every job — a uniform
		# failure indistinguishable from "the raw endpoint has nothing". Kept
		# out of github-minimal: no other publish job needs blob egress (#911).
		# The exact hosts, their source and what happens when GitHub adds a
		# shard: egress_github_results_storage_endpoints above (#1495).
		egress_preset_own_endpoints github-minimal
		;;
	github-tooling)
		# release-assets.githubusercontent.com: GitHub release-asset CDN — actions
		# that download release binaries (e.g. codeql-action CLI bundle) redirect
		# here; absent it, toolcache misses fail under block policy (#517).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			uploads.github.com:443 \
			pipelines.actions.githubusercontent.com:443
		;;
	dependency-review)
		# Default of reusable-dependency-review.yml (#1824): github-tooling plus
		# the OpenSSF Scorecard lookups of actions/dependency-review-action
		# (bbc44d14a204704ccc493733616cd1e93a0321ec, v5.0.1, pinned there).
		# show-openssf-scorecard defaults to true (src/schemas.ts line 116,
		# src/main.ts lines 184-186), and the action is not given that input.
		# For every added dependency it reads the Scorecard API
		# (src/scorecard.ts lines 52-56, dist/index.js line 1499) and, when
		# GitHub's API has no source repository for the package, asks deps.dev
		# for it first (src/scorecard.ts lines 29-31 and 71-73,
		# dist/index.js line 1515).
		egress_preset_own_endpoints github-tooling
		printf '%s\n' \
			api.securityscorecards.dev:443 \
			api.deps.dev:443
		;;
	github-pages)
		# GitHub Pages deploy/publish (OIDC + artifact upload).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443
		;;
	docker)
		# Docker image pull/push (reusable-docker.yml), plus what the family's
		# optional steps reach under block mode (#1081):
		# - `scan`: GitHub Releases (verified pinned Trivy binary) and
		#   mirror.gcr.io (Trivy DB). Scanner steps disable update notices and
		#   telemetry, so neither obsolete get.trivy.dev nor check.trivy.dev
		#   is needed; unresolvable allowlist hosts break hardener startup.
		# - provenance/SBOM attestation on push, when enabled:
		#   token.actions.githubusercontent.com (OIDC) and the Sigstore
		#   public-good hosts for public repositories (proven by the external
		#   fixture), fulcio/timestamp.githubapp.com for private ones (GitHub's
		#   Sigstore instance, chosen by actions/attest; not fixture-proven).
		# Keyless `cosign-sign` uses the same OIDC/Fulcio/Rekor/TUF hosts; it
		# is expected to work but the fixture does not sign yet.
		# Docker Hub's S3 blob redirect below was explicitly denied by the fixture
		# hardener during the BuildKit pull (#1269). Docker's published
		# allow-list (docs.docker.com/desktop/setup/allow-list/) names only
		# production.cloudfront.docker.com for layers, but registry-1.docker.io
		# picks the blob host per request: dockerd and buildkitd fetched layers
		# from it on 2026-11-18 (fixture run 44399433058, job 135138107035;
		# also readonly-docker runs 44395918650 and 44400535369). Exact host
		# only: the bucket name is Docker's, a wildcard on the S3 domains would
		# admit anyone's bucket (test_presets.bats, #1644).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			github-releases.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			token.actions.githubusercontent.com:443 \
			ghcr.io:443 \
			pkg-containers.githubusercontent.com:443 \
			docker.io:443 \
			registry-1.docker.io:443 \
			auth.docker.io:443 \
			production.cloudflare.docker.com:443 \
			production.cloudfront.docker.com:443 \
			docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443 \
			mirror.gcr.io:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			timestamp.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443
		egress_github_private_sigstore_endpoints
		;;
	playwright)
		# Playwright browser downloads + package managers (reusable-test-e2e*.yml).
		# release-assets.githubusercontent.com: GitHub release downloads redirect
		# there, e.g. oven-sh/setup-bun's bun-linux-x64.zip on a cold cache
		# (fixture run 43020328220, #1467).
		# cdn.playwright.dev: the browser download mirror of every Playwright
		# release since 1.50 (PLAYWRIGHT_CDN_MIRRORS in
		# packages/playwright-core/src/server/registry/index.ts, v1.63.0 lines
		# 48-50, unchanged in v1.65.1). Releases up to 1.49 used
		# playwright*.azureedge.net instead; those hosts were removed (#1644),
		# and the default ubuntu-26.04 runner needs 1.61 or newer anyway.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			registry.npmjs.org:443 \
			bun.sh:443 \
			cdn.playwright.dev:443 \
			storage.googleapis.com:443 \
			archive.ubuntu.com:80 \
			archive.ubuntu.com:443 \
			azure.archive.ubuntu.com:80 \
			security.ubuntu.com:80 \
			security.ubuntu.com:443
		# archive.ubuntu.com/security.ubuntu.com use :80 for apt HTTP mirrors in CI images;
		# GitHub-hosted runners resolve apt to azure.archive.ubuntu.com, which
		# `playwright install-deps` needs for browser system packages (#1103).
		# The runner's /etc/apt/apt-mirrors.txt falls back to
		# https://archive.ubuntu.com and https://security.ubuntu.com when the
		# Azure mirror fails (fixture run 43038650658), hence :443 (#1432).
		# cdn.playwright.dev redirects Chrome-for-Testing builds to
		# storage.googleapis.com/chrome-for-testing-public/... (path-style), so a
		# bucket-scoped host (<bucket>.storage.googleapis.com) cannot match; the
		# whole GCS host is the narrowest entry a host-level allowlist can express.
		# Accepted risk: it reaches any GCS bucket, so job code (e.g. a package
		# postinstall) could write to one it controls. Callers without Chromium
		# can drop it with allowed-endpoints in replace mode.
		;;
	pypi)
		# PyPI / TestPyPI (python dist, wait-for-package).
		# TestPyPI uploads use test.pypi.org/legacy/; upload.test.pypi.org
		# does not resolve and breaks harden-runner DNS initialization (#1206).
		# releases.astral.sh + release-assets.githubusercontent.com: setup-uv
		# (via the setup-python composite) downloads the uv binary from the
		# Astral mirror, falling back to GitHub Releases, whenever the pinned
		# uv version is not already in the runner tool cache.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			release-assets.githubusercontent.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			pypi.org:443 \
			files.pythonhosted.org:443 \
			releases.astral.sh:443 \
			test.pypi.org:443 \
			upload.pypi.org:443
		;;
	python-dist)
		# Python dist build + Sigstore attestation (reusable-build-python-dist.yml).
		# pypi plus the keyless-signing hosts; #992 tracks folding the
		# Sigstore/OIDC hosts into the pypi preset itself.
		# TUF: every Sigstore client these presets serve fetches the trust root
		# from tuf-repo-cdn.sigstore.dev, never the legacy GCS bucket
		# sigstore-tuf-root.storage.googleapis.com (removed, #1644):
		# sigstore-go DefaultMirror (pkg/tuf/options.go line 32 at v1.3.0,
		# which cosign v3.1.4 from cosign-installer v4.1.3 uses; gh attestation
		# uses sigstore-go too), sigstore-js packages/tuf mirrorURL default
		# (actions/attest*), and the deprecated sigstore/sigstore pkg/tuf
		# (v1.11.1 in cosign), whose Mirror() maps the bucket URLs to the CDN
		# (client.go lines 46-52 and 91). Fixture rust-release-build run
		# 44441339984 reached only fulcio and rekor. The same holds for sbom and
		# rust-release.
		# token.actions.githubusercontent.com: the build-provenance predicate
		# of actions/attest (508db95, v4.2.1, which the pinned
		# attest-build-provenance v4.2.2 runs) reads the OIDC token's claims and
		# verifies them against the issuer's keys: GET
		# https://token.actions.githubusercontent.com/.well-known/openid-configuration
		# and its jwks_uri (dist/index.js lines 122195-122205, issuer from
		# getIssuer, lines 122219-122231) (#1824). GitHub's own Sigstore hosts
		# for a repository that is not public:
		# egress_github_private_sigstore_endpoints above.
		egress_preset_own_endpoints pypi
		printf '%s\n' \
			token.actions.githubusercontent.com:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			timestamp.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443 \
			oauth2.sigstore.dev:443
		egress_github_private_sigstore_endpoints
		;;
	rubygems)
		# RubyGems publish (reusable-publish-gem.yml). setup-ruby downloads Ruby
		# from ruby-builder releases (release-assets) when the image lacks it.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			rubygems.org:443 \
			api.rubygems.org:443 \
			index.rubygems.org:443 \
			release-assets.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443
		;;
	npm-publish)
		# npm publish + Sigstore attestation (reusable-publish-npm-set.yml).
		# oauth2.sigstore.dev + token.actions.githubusercontent.com are required
		# for OIDC trusted publishing / provenance token exchange.
		# pipelines.actions.githubusercontent.com + GitHub's results storage
		# (productionresultssa<N>.blob.core.windows.net) are the artifact
		# service: the publish job downloads the built tarball from the
		# preceding build job. The exact hosts, their source and what happens
		# when GitHub adds a shard: egress_github_results_storage_endpoints
		# above (#1495).
		# release-assets.githubusercontent.com: setup-node's cold-cache Node
		# download from actions/node-versions releases redirects there (#1467).
		# GitHub's attestation store: the Verify artifacts step
		# (scripts/ci/actions/npm/verify-artifacts.sh) runs `gh attestation
		# verify` on every file, which fetches each Sigstore bundle from it;
		# the evidence is at egress_github_attestation_store_endpoints above
		# (#1824).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			token.actions.githubusercontent.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443
		printf '%s\n' \
			registry.npmjs.org:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443 \
			oauth2.sigstore.dev:443
		egress_github_attestation_store_endpoints
		;;
	quality)
		# Docker-based lintro chk (py-lintro docker-ci dogfooding lint; py-lintro#939).
		# Docker Hub image pulls use the same exact blob redirect as docker (#1269).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			release-assets.githubusercontent.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			github-releases.githubusercontent.com:443 \
			ghcr.io:443 \
			pkg-containers.githubusercontent.com:443 \
			docker.io:443 \
			registry-1.docker.io:443 \
			auth.docker.io:443 \
			production.cloudflare.docker.com:443 \
			production.cloudfront.docker.com:443 \
			docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443 \
			pypi.org:443 \
			files.pythonhosted.org:443 \
			static.rust-lang.org:443 \
			bun.sh:443 \
			astral.sh:443 \
			releases.astral.sh:443 \
			sh.rustup.rs:443 \
			deb.debian.org:80 \
			registry.npmjs.org:443 \
			crates.io:443 \
			static.crates.io:443 \
			index.crates.io:443 \
			semgrep.dev:443 \
			metrics.semgrep.dev:443 \
			api.osv.dev:443 \
			api.deps.dev:443
		;;
	build-artifact)
		# reusable-build-artifact.yml: the setup host and ecosystem registry
		# of every vetted toolchain (bun/node, uv/PyPI, rustup/crates), so any
		# `toolchain` value builds with no egress configuration.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			release-assets.githubusercontent.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			github-releases.githubusercontent.com:443 \
			bun.sh:443 \
			nodejs.org:443 \
			registry.npmjs.org:443 \
			pypi.org:443 \
			files.pythonhosted.org:443 \
			astral.sh:443 \
			releases.astral.sh:443 \
			static.rust-lang.org:443 \
			sh.rustup.rs:443 \
			crates.io:443 \
			static.crates.io:443 \
			index.crates.io:443
		;;
	shell-test)
		# reusable-test-shell.yml: github-tooling plus the Ubuntu apt mirrors
		# (bats/kcov install). archive/security use :80 for apt HTTP mirrors in
		# CI images, with HTTPS fallbacks for archive/security.
		egress_preset_own_endpoints github-tooling
		printf '%s\n' \
			archive.ubuntu.com:80 \
			archive.ubuntu.com:443 \
			azure.archive.ubuntu.com:80 \
			security.ubuntu.com:80 \
			security.ubuntu.com:443
		;;
	sbom-upload)
		# verify-blob checks the bundle's embedded log proof using Sigstore
		# trust metadata. No OIDC, Fulcio or Rekor API access is needed.
		egress_preset_own_endpoints github-tooling
		echo tuf-repo-cdn.sigstore.dev:443
		;;
	sbom-upload-private)
		# reusable-sbom-release-upload.yml without keyless verification (#1960):
		# no public Sigstore host. github-attestation runs `gh attestation verify
		# --bundle --no-public-good`, which reads GitHub's own trust root from its
		# TUF mirror (GitHubTUFMirror in cli/cli
		# pkg/cmd/attestation/verification/tuf.go); digest needs no extra host.
		egress_preset_own_endpoints github-tooling
		echo tuf-repo.github.com:443
		;;
	sbom-private)
		# reusable-sbom.yml in release-assets mode without keyless signing
		# (#1960): sbom minus every public Sigstore host, so nothing can reach
		# the public Rekor log. github-attestation signs with GitHub's own
		# instance (in sbom already) and, like python-dist, verifies the OIDC
		# token against token.actions.githubusercontent.com (#1824).
		egress_preset_own_endpoints sbom | grep -v '\.sigstore\.dev:'
		echo token.actions.githubusercontent.com:443
		;;
	sbom)
		# SBOM + Grype scan + Sigstore attestation/cosign + release asset upload.
		# oauth2.sigstore.dev is required for keyless cosign OIDC in release-assets
		# mode (#524); uploads.github.com for gh release upload.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			release-assets.githubusercontent.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			uploads.github.com:443 \
			anchore.io:443 \
			get.anchore.io:443 \
			toolbox-data.anchore.io:443 \
			grype.anchore.io:443 \
			pipelines.actions.githubusercontent.com:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			timestamp.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443 \
			oauth2.sigstore.dev:443
		# Attesting a repository that is not public (#1824).
		egress_github_private_sigstore_endpoints
		;;
	scorecard)
		# OpenSSF Scorecard (reusable-scorecards.yml).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443 \
			gcr.io:443 \
			api.osv.dev:443 \
			api.scorecard.dev:443 \
			api.securityscorecards.dev:443
		;;
	osv-scanner)
		# Direct osv-scanner binary install + scan (reusable-vuln-suppression-check).
		egress_preset_own_endpoints github-tooling
		printf '%s\n' \
			api.osv.dev:443 \
			api.deps.dev:443
		;;
	ai-review)
		# AI code review (reusable-ai-review.yml): GitHub checkout/tooling + gh PR
		# diff API and uv/PyPI install of pinned lintro[ai]. Provider inference
		# hosts are NOT in this baseline — reusable-ai-review.yml appends them
		# inline at harden time from the visible (input → Actions variable)
		# pair; egress_ai_review_provider_endpoints below is the canonical
		# matrix those inline lists are cross-checked against.
		# raw.githubusercontent.com is required (astral setup-uv/self-checks fetch
		# from it — its omission previously broke py-lintro's dogfood workflow).
		egress_preset_own_endpoints github-tooling
		printf '%s\n' \
			pypi.org:443 \
			files.pythonhosted.org:443 \
			astral.sh:443 \
			releases.astral.sh:443
		;;
	ghcr-cleanup)
		# Default of reusable-ghcr-cleanup.yml (#1824): github-tooling plus the
		# GHCR registry. With protect-referenced (default true) the cleanup
		# exchanges the token for a registry token and reads tagged manifests
		# and their referrers from ghcr.io (scripts/ci/lib/ghcr/registry.sh:
		# ghcr_exchange_registry_token line 147, manifests line 179, referrers
		# line 271; called from scripts/ci/actions/ghcr-cleanup.sh lines
		# 101-128). Without it the token exchange fails and every run skips
		# the prune with "registry auth failed" while the job stays green.
		# Not pkg-containers.githubusercontent.com: only manifests are read,
		# never layer blobs.
		egress_preset_own_endpoints github-tooling
		printf '%s\n' ghcr.io:443
		;;
	rust-release)
		# Rust cross-compile release builds (reusable-build-rust-binaries.yml).
		# Minimal base: GitHub checkout/tooling, Rust/crates, cross Docker, apt, Sigstore.
		# release-assets.githubusercontent.com is where github.com/<repo>/releases/
		# download/ redirects; install-cross.sh, install-cargo-xwin.sh and the
		# setup-rust binstall step fetch their digest-verified release archives
		# from it (#1096). aka.ms and download.visualstudio.microsoft.com are
		# where xwin fetches the Windows SDK and CRT manifest and payloads for
		# the MSVC leg (#1076).
		# Cross Docker pulls need the same exact Docker Hub blob redirect (#1269).
		# The Ubuntu archive hosts serve musl-tools; :443 covers the runner
		# mirror list's HTTPS fallbacks (fixture run 43039395926, #1432).
		egress_preset_own_endpoints github-minimal
		printf '%s\n' \
			raw.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			aka.ms:443 \
			download.visualstudio.microsoft.com:443 \
			static.rust-lang.org:443 \
			sh.rustup.rs:443 \
			crates.io:443 \
			static.crates.io:443 \
			index.crates.io:443 \
			ghcr.io:443 \
			pkg-containers.githubusercontent.com:443 \
			docker.io:443 \
			registry-1.docker.io:443 \
			auth.docker.io:443 \
			production.cloudflare.docker.com:443 \
			production.cloudfront.docker.com:443 \
			docker-images-prod.s3.dualstack.us-east-1.amazonaws.com:443 \
			archive.ubuntu.com:80 \
			archive.ubuntu.com:443 \
			azure.archive.ubuntu.com:80 \
			security.ubuntu.com:80 \
			security.ubuntu.com:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			timestamp.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443
		# Attesting a repository that is not public (#1824).
		egress_github_private_sigstore_endpoints
		;;
	release-recover)
		# reusable-release-recover.yml: the registry probes (PyPI, npm, GHCR),
		# the GitHub API + artifact service, release-asset upload, and the npm
		# resume (registry + Sigstore). Artifact and log downloads land on
		# GitHub's results storage: egress_github_results_storage_endpoints
		# above has the exact hosts, their source and what happens when GitHub
		# adds a shard (#1495). `gh attestation verify` (verify-recovery-artifacts)
		# fetches each Sigstore bundle from GitHub's attestation store:
		# egress_github_attestation_store_endpoints below (#1547, #1644).
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			uploads.github.com:443
		egress_github_attestation_store_endpoints
		printf '%s\n' \
			token.actions.githubusercontent.com:443 \
			codeload.github.com:443 \
			objects.githubusercontent.com:443 \
			raw.githubusercontent.com:443 \
			release-assets.githubusercontent.com:443 \
			pipelines.actions.githubusercontent.com:443
		printf '%s\n' \
			pypi.org:443 \
			registry.npmjs.org:443 \
			fulcio.sigstore.dev:443 \
			rekor.sigstore.dev:443 \
			tuf-repo-cdn.sigstore.dev:443 \
			oauth2.sigstore.dev:443 \
			ghcr.io:443 \
			pkg-containers.githubusercontent.com:443
		;;
	release-version-pr)
		# Default of reusable-release-version-pr.yml: github-tooling plus every
		# registry an ecosystem bump script reaches under block policy.
		# `ecosystems: python` / kind `pep621` `pip install tomlkit` when the
		# runner lacks it (PyPI, #1093); `ecosystems: rust` installs the
		# toolchain via dtolnay/rust-toolchain (static.rust-lang.org, also
		# where rust.sh's `rustup toolchain install` fetches a channel pinned
		# in the caller's rust-toolchain.toml, #1545) and
		# runs `cargo generate-lockfile` against the sparse index
		# (index.crates.io). crates.io / static.crates.io are not strictly
		# needed by those two commands; they stay for parity with the
		# rust-release and build-artifact presets so a cargo that falls back
		# to the git index or fetches a .crate does not fail opaquely. node,
		# ruby, swift, dart and kotlin edit files in place with no registry
		# access. The `manifests` kinds (npm|raw|gemspec|pep621) only reach
		# PyPI.
		egress_preset_own_endpoints github-tooling
		printf '%s\n' \
			pypi.org:443 \
			files.pythonhosted.org:443 \
			static.rust-lang.org:443 \
			crates.io:443 \
			static.crates.io:443 \
			index.crates.io:443
		;;
	runner-governor)
		# Installer + CLI backend from v0.5.3; audit dispatch still required.
		egress_preset_own_endpoints github-minimal
		printf '%s\n' \
			clireleases.blacksmith.sh:443 \
			backend.blacksmith.sh:443
		;;
	external-canary)
		# .github/workflows/external-consumer-canary.yml (#1074): the canary
		# only talks to the GitHub API (fixture branch, dispatches, run polling)
		# and clones its own scripts over github.com. Nothing else, so a
		# compromised candidate cannot use the canary job as an egress path.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443
		;;
	duplication-scan)
		# Org blob reads and lgtm-ci issue reconciliation; no source execution.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443
		;;
	results-hosts-drift)
		# .github/workflows/results-hosts-drift.yml (#1498): checkout over
		# github.com, GET /meta and the tracking issue over api.github.com.
		# Deliberately none of the results storage hosts it compares.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443
		;;
	egress-dns-check)
		# .github/workflows/egress-dns-check.yml (#1548): checkout over
		# github.com, the tracking issue over api.github.com, and dns.google,
		# the DNS-over-HTTPS resolver the harden-runner agent queries first.
		# Not its fallback cloudflare-dns.com: a run that cannot reach Google
		# fails closed (#1585). Deliberately none of the hosts it checks: an
		# unresolvable host here would make the agent revert and leave this
		# very job unhardened.
		printf '%s\n' \
			github.com:443 \
			api.github.com:443 \
			dns.google:443
		;;
	*)
		echo "unknown egress preset: $preset" >&2
		return 1
		;;
	esac
}

# Canonical harden-runner host matrix for one (provider, transport) pair.
# This function is NOT on the production harden path: harden-runner runs
# before any checkout, so reusable-ai-review.yml appends provider hosts via
# generated literal workflow expressions instead. ai_review_matrix.sh owns all
# tuple capabilities and hosts; sync_ai_review_matrix.py renders job-start egress.
# Incomplete/unsupported tuples grant no provider egress.
egress_ai_review_provider_endpoints() {
	# shellcheck source=../ai_review_matrix.sh
	source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/ai_review_matrix.sh"
	ai_review_matrix_field "${1:-}" "${2:-}" "${3-$(ai_review_default_auth "${1:-}" "${2:-}")}" 8 | tr ' ' '\n'
}
