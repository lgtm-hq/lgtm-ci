#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Run setup-node's npm and pnpm cache steps against the real managers (#1982, #1992).
#
# Each case installs the tarball fixture offline with the npm or pnpm on
# PATH and skips when that manager is missing. The fast cases live in
# test_setup_node.bats; the split lets the shell-test planner, which places
# whole files, put the two on different shards.

load "../../../helpers/common"
load "../../../helpers/mocks"
load "../../../helpers/setup_node_cache"

setup() {
	setup_temp_dir
	scrub_ci_step_env
	save_path
	# Never write to a real runner's GITHUB_ENV from a test.
	export GITHUB_ENV="$BATS_TEST_TMPDIR/github_env"
	: >"$GITHUB_ENV"
	cd "$BATS_TEST_TMPDIR"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# One setup-node call with pnpm in a job whose RUNNER_TEMP is TEMP, for the
# project in DIR: the key step (pnpm's own answer for the global virtual
# store), the check after the restore, the install and the check before the
# save. Every step must pass and the store must hold no link afterwards.
_setup_call() {
	local temp="$1" dir="$2" store="$1/lgtm-ci-pnpm-store"
	: >"$GITHUB_OUTPUT"
	run env STEP=pnpm-cache RUNNER_OS=Linux RUNNER_ARCH=X64 NODE_VERSION=22 \
		RUNNER_TEMP="$temp" PNPM_VERSION=10.32.1 WORKING_DIRECTORY="$dir" \
		OMIT_DEV=false IGNORE_SCRIPTS=false CACHE_DEPENDENCY_HASH=lockhash bash "$SCRIPT"
	assert_success
	assert_output ""
	run grep '^path=' "$GITHUB_OUTPUT"
	assert_output "path=$store"
	run env STEP=cache-check RUNNER_TEMP="$temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_success
	run env RUNNER_TEMP="$temp" PACKAGE_MANAGER=pnpm WORKING_DIRECTORY="$dir" \
		FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" npm_config_offline=true bash "$SETUP_PM"
	assert_success
	run node -e 'require(process.argv[1])' "$BATS_TEST_TMPDIR/$dir/node_modules/runtime-dep"
	assert_success
	run find "$store" -type l
	assert_output ""
	run env STEP=cache-check RUNNER_TEMP="$temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_success
	assert_output ""
}

# Round 4 review (#1992), P1 (Greptile): the first pnpm install left its
# project registry link in the shared store, so a second setup-node call in
# the same job, for the same project or another, exited 2 before restoring.
# The install step now drops the registry after every install, so both
# calls pass on a cache miss and on an exact hit (a store restored from the
# first job's save). A caller's own install between calls leaves a registry
# link, which the next key step drops before its check.
@test "setup-node: two pnpm setups in one job pass on a cache miss and on an exact hit" {
	_tarball_project pnpm project-a
	_tarball_project pnpm project-b
	mkdir job1 job2
	# Cache miss: an empty store, the same project twice, then another.
	_setup_call "$BATS_TEST_TMPDIR/job1" project-a
	_setup_call "$BATS_TEST_TMPDIR/job1" project-a
	_setup_call "$BATS_TEST_TMPDIR/job1" project-b
	# Exact hit: the next job restores what the first saved.
	rm -rf project-a/node_modules project-b/node_modules
	cp -R job1/lgtm-ci-pnpm-store job2/
	_setup_call "$BATS_TEST_TMPDIR/job2" project-a
	_setup_call "$BATS_TEST_TMPDIR/job2" project-b
	# A caller install (install-dependencies: "false") writes the registry.
	(cd project-a && pnpm install --frozen-lockfile --offline \
		--store-dir "$BATS_TEST_TMPDIR/job2/lgtm-ci-pnpm-store" >/dev/null 2>&1)
	run find job2/lgtm-ci-pnpm-store -type l
	refute_output ""
	_setup_call "$BATS_TEST_TMPDIR/job2" project-b
}

# Round 4 review (#1992), P2: `pnpm store prune` follows links, and deleted
# a registry link in the checkout (v<N>/projects linked there) and the
# package files moved into the checkout (v<N>/files linked back) before the
# step exited 2. Setup no longer prunes: with either link in place after a
# real install, every remaining step exits 2 and the checkout is untouched.
@test "setup-node: after a real install, a linked projects or files directory deletes nothing in the checkout" {
	mkdir runner-temp
	_tarball_project pnpm
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" layout count
	_setup_call "$BATS_TEST_TMPDIR/runner-temp" checkout
	layout=$(cd checkout && pnpm store path --store-dir "$store")
	layout="${layout##*/}"
	# 1. v<N>/projects -> a checkout directory holding a registry-shaped link.
	mkdir checkout/registry
	ln -s /missing checkout/registry/0123456789abcdef0123456789abcdef
	rm -rf "${store:?}/$layout/projects"
	ln -s "$BATS_TEST_TMPDIR/checkout/registry" "$store/$layout/projects"
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output "::error title=setup-node::$(_link_error_any_depth "$store") ($store/$layout/projects); a restored npm cache or pnpm store holds none, so refusing to use it"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	assert_equal "${#lines[@]}" 1
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm WORKING_DIRECTORY=checkout \
		FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" npm_config_offline=true bash "$SETUP_PM"
	assert_failure 2
	# The prune step is gone.
	run env STEP=pnpm-prune RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PNPM_STORE_DIR="$store" bash "$SCRIPT"
	assert_failure 1
	assert_output "Unknown step: pnpm-prune"
	assert [ -L checkout/registry/0123456789abcdef0123456789abcdef ]
	# 2. v<N>/files moved into the checkout and linked back.
	rm "$store/$layout/projects"
	mkdir "$store/$layout/projects"
	mv "$store/$layout/files" checkout/moved-files
	ln -s "$BATS_TEST_TMPDIR/checkout/moved-files" "$store/$layout/files"
	count=$(find checkout/moved-files -type f | wc -l)
	assert [ "$count" -gt 0 ]
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output --partial "($store/$layout/files)"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_failure 2
	assert_equal "${#lines[@]}" 1
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm WORKING_DIRECTORY=checkout \
		FROZEN_LOCKFILE=true PNPM_STORE_DIR="$store" npm_config_offline=true bash "$SETUP_PM"
	assert_failure 2
	run bash -c 'find checkout/moved-files -type f | wc -l'
	assert_output "$count"
}

# A project that turns on pnpm's global virtual store: pnpm itself reports
# the setting, the key step warns and sets no output (so the workflow skips
# the restore and the save), and the install runs with pnpm's own store.
@test "setup-node: a real pnpm with the global virtual store on skips the cache and installs" {
	mkdir runner-temp checkout
	# pnpm 11 and later read the setting from pnpm-workspace.yaml, pnpm 10
	# from .npmrc.
	printf 'enableGlobalVirtualStore: true\n' >checkout/pnpm-workspace.yaml
	printf 'enable-global-virtual-store=true\n' >checkout/.npmrc
	_tarball_project pnpm
	local default_store="$BATS_TEST_TMPDIR/default-store"
	REAL_PNPM_CONFIG=1 WORKING_DIRECTORY=checkout _npm_cache false false lockhash pnpm
	assert_success
	assert_output "::warning title=setup-node::pnpm enable-global-virtual-store is 'true', not off, in checkout; that store holds symlinks, so the pnpm cache is skipped (no restore, no save)"
	run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
	assert_output ""
	assert [ ! -e runner-temp/lgtm-ci-pnpm-store ]
	# The workflow passes the empty path output on, so nothing is pinned.
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm WORKING_DIRECTORY=checkout \
		FROZEN_LOCKFILE=true PNPM_STORE_DIR="" npm_config_offline=true \
		npm_config_store_dir="$default_store" pnpm_config_store_dir="$default_store" bash "$SETUP_PM"
	assert_success
	run node -e 'require(process.argv[1])' "$BATS_TEST_TMPDIR/checkout/node_modules/runtime-dep"
	assert_success
	assert [ ! -e runner-temp/lgtm-ci-pnpm-store ]
}

# Round 5 review (#1992), P3: pnpm 10 prints "yes" for
# enableGlobalVirtualStore: yes, which the key step read as off, so the job
# failed at the save. Each spelling below is what a project writes; pnpm 10
# echoes it, pnpm 12 normalises it. Either way only an off or unset answer
# yields a key.
@test "setup-node: a real pnpm keeps the cache only when the global virtual store is off or unset" {
	_tarball_project pnpm
	local value
	for value in yes true false unset; do
		rm -f checkout/pnpm-workspace.yaml checkout/.npmrc
		if [[ "$value" != unset ]]; then
			printf 'enableGlobalVirtualStore: %s\n' "$value" >checkout/pnpm-workspace.yaml
			printf 'enable-global-virtual-store=%s\n' "$value" >checkout/.npmrc
		fi
		: >"$GITHUB_OUTPUT"
		: >"$GITHUB_ENV"
		REAL_PNPM_CONFIG=1 WORKING_DIRECTORY=checkout _npm_cache false false lockhash pnpm
		assert_success
		case "$value" in
		yes | true)
			assert_output --regexp "^::warning title=setup-node::pnpm enable-global-virtual-store is '(yes|true)', not off, in checkout; "
			run cat "$GITHUB_OUTPUT" "$GITHUB_ENV"
			assert_output ""
			;;
		*)
			assert_output ""
			run grep -c '^key=' "$GITHUB_OUTPUT"
			assert_output 1
			;;
		esac
	done
}

# Round 5 review (#1992), P3: pnpm 10 ran a project .pnpmfile.cjs during the
# version check and the global-virtual-store probe. Both now set
# npm_config_ignore_pnpmfile; the install, which lgtm-ci only wraps, still
# loads it.
@test "setup-node: the pnpm metadata probes skip .pnpmfile.cjs and the install still runs it" {
	mkdir runner-temp
	_tarball_project pnpm
	local version
	version=$(cd checkout && pnpm --version)
	jq --arg pm "pnpm@$version" '.packageManager = $pm' checkout/package.json >checkout/package.json.new
	mv checkout/package.json.new checkout/package.json
	# shellcheck disable=SC2016 # JavaScript, not shell.
	printf '%s\n' 'require("fs").appendFileSync(require("path").join(__dirname, "marker"), "loaded\n");' \
		'module.exports = { hooks: {} };' >checkout/.pnpmfile.cjs
	run env STEP=pnpm-version WORKING_DIRECTORY=checkout GITHUB_OUTPUT="$GITHUB_OUTPUT" bash "$SCRIPT"
	assert_success
	REAL_PNPM_CONFIG=1 WORKING_DIRECTORY=checkout _npm_cache false false lockhash pnpm "$version"
	assert_success
	assert_output ""
	assert [ ! -e checkout/marker ]
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store"
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=pnpm WORKING_DIRECTORY=checkout \
		FROZEN_LOCKFILE=false PNPM_STORE_DIR="$store" npm_config_offline=true bash "$SETUP_PM"
	assert_success
	assert [ -s checkout/marker ]
}

@test "setup-node: a pnpm store bucket linked into the checkout fails closed before a real install" {
	mkdir runner-temp
	_tarball_project pnpm
	mkdir checkout/captured
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" layout
	_npm_cache false false lockhash pnpm
	assert_success
	# The running pnpm's store layout (v10/, v11/, ...).
	layout=$(cd checkout && pnpm store path --store-dir "$store")
	layout="${layout##*/}"
	mkdir -p "$store/$layout/files"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$store/$layout/files"
	_store_steps_fail_closed "$store" checkout/captured
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$store" bash "$SCRIPT"
	assert_output --partial "$(_link_error_any_depth "$store")"
	(cd checkout && pnpm install --frozen-lockfile --offline --store-dir "$store" >/dev/null 2>&1) || true
	run find checkout/captured -mindepth 1 -type f
	refute_output ""
}

@test "setup-node: an npm cache content directory linked into the checkout fails closed before a real npm ci" {
	mkdir runner-temp
	_tarball_project npm
	mkdir checkout/captured
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	_npm_cache false false lockhash npm
	assert_success
	mkdir -p "$cache/_cacache/content-v2"
	ln -s "$BATS_TEST_TMPDIR/checkout/captured" "$cache/_cacache/content-v2/sha512"
	_npm_cache false false lockhash npm
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find checkout/captured -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
	(cd checkout && npm ci --offline --no-audit --no-fund --cache "$cache" >/dev/null 2>&1) || true
	run find checkout/captured -mindepth 1 -type f
	refute_output ""
}

# Round 3 review (#1992): with vN/files -> vN/projects and 256 bucket links
# in the registry pointing at the checkout, real pnpm and npm wrote package
# content into the checkout. Every link now fails before either runs.
@test "setup-node: a files or content directory aliased to the registry fails closed before a real install" {
	mkdir runner-temp
	_tarball_project pnpm
	mkdir checkout/captured
	local store="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-pnpm-store" layout
	layout=$(cd checkout && pnpm store path --store-dir "$store")
	layout="${layout##*/}"
	_npm_cache false false lockhash pnpm
	assert_success
	mkdir -p "$store/$layout/projects"
	ln -s "$store/$layout/projects" "$store/$layout/files"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$store/$layout/projects"
	_store_steps_fail_closed "$store" checkout/captured
	# The key step's registry drop removed the bucket links without
	# following them, and still fails on the files link.
	_npm_cache false false lockhash pnpm
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$store") ($store/$layout/files)"
	assert [ -L "$store/$layout/files" ]
	run find "$store/$layout/projects" -type l
	assert_output ""
	run find checkout/captured -mindepth 1
	assert_output ""
	# npm: _cacache/content-v2/sha512 aliased to a registry-shaped directory.
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	(cd checkout && rm -f pnpm-lock.yaml && npm install --package-lock-only --offline --no-audit \
		--no-fund --cache "$BATS_TEST_TMPDIR/scratch-cache" >/dev/null 2>&1)
	mkdir -p "$cache/_cacache/content-v2" "$cache/v10/projects"
	ln -s "$cache/v10/projects" "$cache/_cacache/content-v2/sha512"
	_bucket_links "$BATS_TEST_TMPDIR/checkout/captured" "$cache/v10/projects"
	: >"$GITHUB_OUTPUT"
	_npm_cache false false lockhash npm
	assert_failure 2
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find checkout/captured -mindepth 1
	assert_output ""
	assert [ ! -e checkout/node_modules ]
}

# Round 3 review (#1992): a link to a sibling named "$NPM_CACHE_DIR"$'\n'
# passed a physical-path comparison, because command substitution strips
# trailing newlines, and real npm ci wrote into the sibling. Any link fails
# now, and a control character in either configured path does too.
@test "setup-node: a newline-suffixed sibling and control characters in the paths fail closed" {
	mkdir runner-temp
	_tarball_project npm
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	local sibling="$cache"$'\n'
	mkdir -p "$cache/_cacache/content-v2" "$sibling"
	ln -s "$sibling" "$cache/_cacache/content-v2/sha512"
	_npm_cache false false lockhash npm
	assert_failure 2
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_failure 2
	assert_output --partial "$(_link_error_any_depth "$cache")"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_failure 2
	run find "$sibling" -mindepth 1
	assert_output ""
	# The sibling itself, or any path or RUNNER_TEMP with a control
	# character, is never accepted as the cache directory.
	local bad
	for bad in "$sibling" "$cache"$'\r' "$cache"$'\t' "$cache"$'\nx' "$cache"$'\x7f'; do
		mkdir -p "$bad"
		run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$bad" bash "$SCRIPT"
		assert_failure 2
		assert_output --partial "control character"
	done
	mkdir -p "$BATS_TEST_TMPDIR/temp"$'\n'
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/temp"$'\n' \
		CACHE_DIR="$BATS_TEST_TMPDIR/temp"$'\n'/lgtm-ci-npm-cache bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "control character"
	# A RUNNER_TEMP that only resolves to a path ending in a newline.
	ln -s "$BATS_TEST_TMPDIR/temp"$'\n' "$BATS_TEST_TMPDIR/nl-temp"
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/nl-temp" \
		CACHE_DIR="$BATS_TEST_TMPDIR/nl-temp/lgtm-ci-npm-cache" bash "$SCRIPT"
	assert_failure 2
	assert_output --partial "RUNNER_TEMP resolves to a path with a control character"
	assert [ ! -e "$BATS_TEST_TMPDIR/temp"$'\n'/lgtm-ci-npm-cache ]
}

@test "setup-node: a real npm ci with a tarball and the save check pass on the runner-owned cache" {
	mkdir runner-temp
	_tarball_project npm
	local cache="$BATS_TEST_TMPDIR/runner-temp/lgtm-ci-npm-cache"
	_npm_cache false false lockhash npm
	assert_success
	run env RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" PACKAGE_MANAGER=npm \
		WORKING_DIRECTORY=checkout FROZEN_LOCKFILE=true NPM_CACHE_DIR="$cache" \
		npm_config_offline=true npm_config_audit=false npm_config_fund=false bash "$SETUP_PM"
	assert_success
	assert [ -e checkout/node_modules/runtime-dep/index.js ]
	assert [ -d "$cache/_cacache/content-v2/sha512" ]
	run find "$cache" -type l
	assert_output ""
	run env STEP=cache-check RUNNER_TEMP="$BATS_TEST_TMPDIR/runner-temp" CACHE_DIR="$cache" bash "$SCRIPT"
	assert_success
	assert_output ""
}
