#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Identify the npm entry saved by actions/setup-node for restore-only.
# Match setup-node v7.2.0's main.ts, cache-utils.ts and cache-restore.ts.
# The action inspects the workspace root even for a nested test project.
# Emit no key if it would not cache npm or we cannot identify the exact entry.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${RUNNER_OS:?RUNNER_OS is required}"
cd "${GITHUB_WORKSPACE:?GITHUB_WORKSPACE is required}"

key=$(
	node --input-type=commonjs <<'NODE'
const fs = require('fs');
const { createHash } = require('crypto');

let pkg;
try {
  pkg = JSON.parse(fs.readFileSync('package.json', 'utf8'));
} catch {
  process.exit(0);
}

const dev = pkg?.devEngines?.packageManager;
const managers = Array.isArray(dev) ? dev : [dev];
const npm = name => typeof name === 'string' && /^(\^)?npm(@.*)?$/.test(name);
if (!managers.some(pm => npm(pm?.name)) && !npm(pkg?.packageManager)) {
  process.exit(0);
}

const files = fs.readdirSync('.');
const lock = ['package-lock.json', 'npm-shrinkwrap.json', 'yarn.lock']
  .find(name => files.includes(name));
if (!lock || !fs.lstatSync(lock).isFile()) process.exit(0);

// @actions/glob hashFiles hashes the concatenated binary file digests.
const digest = createHash('sha256').update(fs.readFileSync(lock)).digest();
const hash = createHash('sha256').update(digest).digest('hex');
console.log(`node-cache-${process.env.RUNNER_OS}-${process.arch}-npm-${hash}`);
NODE
)
[[ -n "$key" ]] || exit 0

if ! path=$(npm config get cache) || [[ -z "$path" ]]; then
	echo "::warning::Could not determine npm cache directory, skipping restore"
	exit 0
fi
set_github_output path "$path"
set_github_output key "$key"
