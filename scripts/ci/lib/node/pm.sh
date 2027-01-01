#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Package-manager dispatch for the Node runner scripts (#1077)
#
# Usage:
#   source "$(dirname "${BASH_SOURCE[0]}")/node/pm.sh"
#   PACKAGE_MANAGER=npm pm_run test
#   pm_exec playwright install chromium
#   pm_has vitest || die "install vitest as a devDependency"
#
# Every helper dispatches on $PACKAGE_MANAGER, which must be one of
# bun | npm | pnpm. The manager is never inferred from lockfiles (#181): an
# empty value fails with "package-manager is required for execution actions"
# and an unknown value fails naming it; both exit 2 so callers can tell a
# contract violation apart from a tool failure.
#
# Per-manager command table (run / exec / add-dev / has):
#
#   bun   bun run <script>   bun x --no-install     bun add -d        bun pm ls
#   npm   npm run <script>   npx --no-install <bin> npm install -D    npm ls --json
#   pnpm  pnpm run <script>  pnpm exec <bin>        pnpm add -D       pnpm ls --json
#
# pm_exec only runs binaries already in the installed tree: `npx --no-install`,
# `pnpm exec`, and `bun x --no-install` all refuse to install a missing one
# (npx may still query the registry to resolve the name before refusing).
# `bun x` rather than `bun run` because `bun run <name>` prefers a package.json
# script of that name over node_modules/.bin, and a project `lhci`/`vitest`
# script would be invoked with the runner's arguments appended. Without
# `--bun` the binary keeps its Node runtime. That is what keeps a missing
# devDependency an actionable failure (pm_has) instead of a silent install
# into the consumer's project.

[[ -n "${_LGTM_CI_NODE_PM_LOADED:-}" ]] && return 0
readonly _LGTM_CI_NODE_PM_LOADED=1

# Validate $PACKAGE_MANAGER and print the normalised name.
# Usage: manager=$(pm_require) || exit $?
pm_require() {
	local manager="${PACKAGE_MANAGER:-}"
	case "$manager" in
	bun | npm | pnpm)
		printf '%s\n' "$manager"
		;;
	"")
		echo "package-manager is required for execution actions (bun, npm, pnpm)" >&2
		return 2
		;;
	*)
		echo "Unsupported package manager: $manager (expected bun, npm, pnpm)" >&2
		return 2
		;;
	esac
}

# Set PM_INSTALL_FLAGS to the install arguments for the named boolean options
# OMIT_DEV and IGNORE_SCRIPTS (#1835). Each must be "true" or "false"; unset
# means false, but an explicitly empty value is rejected like any other
# non-boolean. npm takes `--omit=dev` and `--ignore-scripts`; pnpm takes
# `--prod` and `--ignore-scripts`; Bun rejects both. There is no free-form
# argument input, so a caller cannot pass a registry or a config file. Expand
# the result as "${PM_INSTALL_FLAGS[@]}", never unquoted.
# Usage: pm_install_flags || exit $?; npm ci ${PM_INSTALL_FLAGS[@]+"${PM_INSTALL_FLAGS[@]}"}
pm_install_flags() {
	local manager spec var ours input flag value omit=--omit=dev
	manager=$(pm_require) || return $?
	[[ "$manager" == pnpm ]] && omit=--prod
	PM_INSTALL_FLAGS=()
	for spec in "OMIT_DEV:omit-dev:${omit}" IGNORE_SCRIPTS:ignore-scripts:--ignore-scripts; do
		IFS=: read -r var input flag <<<"$spec"
		ours="LGTM_CI_${var}"
		value="${!ours-${!var-false}}"
		case "$value" in
		false) continue ;;
		true) ;;
		*)
			echo "${input} must be true or false, got: ${value}" >&2
			return 2
			;;
		esac
		if [[ "$manager" == bun ]]; then
			echo "${input} is supported with package-manager npm or pnpm, not bun" >&2
			return 2
		fi
		PM_INSTALL_FLAGS+=("$flag")
	done
}

# An exact SemVer 2.0 version without build metadata: MAJOR.MINOR.PATCH with
# no leading zeros, then an optional pre-release of dot-separated non-empty
# identifiers, where a numeric one has no leading zero either. The brackets
# list every character instead of using ranges, which some locales widen
# beyond ASCII (a local LC_ALL=C is no fix: bash 5.3 on macOS then sometimes
# returns non-zero from the function).
_PM_ALNUM='0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'
_PM_NUM='(0|[123456789][0123456789]*)'
_PM_SEMVER_ID="(${_PM_NUM}|[${_PM_ALNUM}-]*[${_PM_ALNUM:10}-][${_PM_ALNUM}-]*)"
readonly _PM_SEMVER="${_PM_NUM}\.${_PM_NUM}\.${_PM_NUM}(-${_PM_SEMVER_ID}(\.${_PM_SEMVER_ID})*)?"
unset _PM_ALNUM _PM_NUM _PM_SEMVER_ID

# The whole packageManager value setup accepts, matched against jq's JSON
# encoding of it, quotes included: pnpm@<exact version>, then optionally
# +sha256.<64 hex> or +sha512.<128 hex>, in lower case. Corepack hashes the
# download with the named algorithm and compares Node's hex digest, which is
# lower case and exactly that long, so any other suffix could never verify.
# In the JSON encoding a newline, tab or other control character is a
# backslash escape, which nothing here allows; command substitution cannot
# strip it first, and bash's =~ anchors $ only at the end of the string.
# BASH_REMATCH[1] is the version.
readonly _PM_PNPM_SPEC="^\"pnpm@(${_PM_SEMVER})(\+sha256\.[0123456789abcdef]{64}|\+sha512\.[0123456789abcdef]{128})?\"\$"

# Print the exact pnpm version DIR/package.json declares in packageManager.
# Returns 2 when packageManager is not pnpm@<exact version>, or when
# devEngines.packageManager names another manager or another version:
# pnpm/action-setup prefers devEngines, so a conflict would install a pnpm
# the project never declared.
# Usage: version=$(pm_pnpm_declared_version DIR) || exit $?
pm_pnpm_declared_version() {
	local manifest="${1:-.}/package.json" declared version
	declared=$(jq -c '.packageManager' "$manifest" 2>/dev/null || true)
	if [[ ! "$declared" =~ $_PM_PNPM_SPEC ]]; then
		echo "package-manager pnpm needs \"packageManager\": \"pnpm@<exact version>\" in ${manifest} (an optional +sha256.<64 hex> or +sha512.<128 hex> integrity suffix is allowed, a range, tag or flag is not); pnpm/action-setup reads the version there" >&2
		return 2
	fi
	version="${BASH_REMATCH[1]}"
	if ! jq -e --arg version "$version" '
		.devEngines.packageManager // []
		| (if type == "array" then . else [.] end)
		| all(type == "object" and .name == "pnpm"
			and ((has("version") | not) or .version == $version))' \
		"$manifest" >/dev/null 2>&1; then
		echo "devEngines.packageManager in ${manifest} conflicts with \"packageManager\": \"pnpm@${version}\"; pnpm/action-setup would install the devEngines version. Name pnpm at ${version} there too, or remove it" >&2
		return 2
	fi
	printf '%s\n' "$version"
}

# Check that the pnpm on PATH, run in DIR, is the version DIR/package.json
# declares, so setup never goes on with a pnpm the project did not pin.
# Prints the version; returns 2 on any disagreement.
# Usage: pm_pnpm_verify_version DIR || exit $?
pm_pnpm_verify_version() {
	local dir="${1:-.}" version actual
	version=$(pm_pnpm_declared_version "$dir") || return $?
	# Ignore the project's .pnpmfile.cjs, which pnpm 10 runs even here; the
	# install still loads it.
	actual=$(cd "$dir" && npm_config_ignore_pnpmfile=true pnpm --version) || actual=""
	if [[ "$actual" != "$version" ]]; then
		# One line, so a stray newline cannot start a workflow command.
		actual="${actual//[$'\r\n']/ }"
		echo "pnpm in ${dir} reports version '${actual}', but packageManager declares ${version}; refusing to install with it" >&2
		return 2
	fi
	printf '%s\n' "$version"
}

# Every ASCII control character (bash strings cannot hold NUL). A cache
# directory or RUNNER_TEMP holding one is rejected: command substitution
# strips trailing newlines, so such a path could compare equal to another.
printf -v _PM_CONTROL '%b' '\001\002\003\004\005\006\007\010\011\012\013\014\015\016\017\020\021\022\023\024\025\026\027\030\031\032\033\034\035\036\037\177'
readonly _PM_CONTROL

# Internal: set _PM_PHYSICAL to DIR's physical path with every byte kept (a
# trailing newline included), or return 1 when DIR cannot be entered. It
# sets a variable because a second command substitution would strip the
# newline again.
_pm_physical_path() {
	_PM_PHYSICAL=$(cd -- "$1" 2>/dev/null && pwd -P && printf x) || return 1
	_PM_PHYSICAL="${_PM_PHYSICAL%x}"
	_PM_PHYSICAL="${_PM_PHYSICAL%$'\n'}"
}

# Internal: the checks on DIR itself. DIR is made when missing; it must then
# be a real directory (not a symlink) whose physical path is directly inside
# RUNNER_TEMP's, and neither path may hold a control character.
_pm_check_cache_root() {
	local dir="${1:?pm_check_cache_dir: directory required}" temp real=""
	if [[ "$dir" == *["$_PM_CONTROL"]* || "${RUNNER_TEMP:-}" == *["$_PM_CONTROL"]* ]]; then
		echo "cache directory or RUNNER_TEMP contains a control character; refusing to use it" >&2
		return 2
	fi
	if ! _pm_physical_path "${RUNNER_TEMP:?pm_check_cache_dir: RUNNER_TEMP is required}"; then
		echo "RUNNER_TEMP is not a directory: ${RUNNER_TEMP}" >&2
		return 2
	fi
	temp="$_PM_PHYSICAL"
	if [[ "$temp" == *["$_PM_CONTROL"]* ]]; then
		echo "RUNNER_TEMP resolves to a path with a control character; refusing to use it" >&2
		return 2
	fi
	if [[ ! -L "$dir" && ! -e "$dir" ]]; then
		mkdir -- "$dir" 2>/dev/null || true
	fi
	if [[ ! -L "$dir" && -d "$dir" ]] && _pm_physical_path "$dir"; then
		real="$_PM_PHYSICAL"
	fi
	if [[ -z "$real" || "$real" != "${temp}/${dir##*/}" ]]; then
		echo "cache directory ${dir} is a symlink, not a directory, or not directly inside RUNNER_TEMP; refusing to use it" >&2
		return 2
	fi
}

# Check DIR, the runner-owned npm cache or pnpm store, before a cache restore
# extracts into it, right after the restore, before each install and before
# a save. DIR must be a real directory directly inside RUNNER_TEMP
# (_pm_check_cache_root), and the tree inside it must hold no symlink,
# wherever it points, and no FIFO, socket or device: npm's cache never has
# one, and pnpm's store has none once its project registry is gone
# (pm_drop_pnpm_registry, after every install). A link would send the
# install's writes, and a later restore or save, out of the directory; a
# special file has no place in either cache. Hardlinks, Windows junctions and
# a swap after the check are not covered.
# Usage: pm_check_cache_dir DIR || exit $?
pm_check_cache_dir() {
	local dir="${1:?pm_check_cache_dir: directory required}" link="" status=""
	_pm_check_cache_root "$dir" || return $?
	# find stops at the first hit (-quit, GNU and BSD) and never prints an
	# empty path, so an empty record marks the end of its list and the record
	# after it is find's exit status: a tree it cannot read completely fails
	# closed too. The reader drains whatever follows a hit, so the writer
	# never meets a closed pipe (a "printf: write error: Broken pipe" on
	# Linux otherwise reached the error message).
	{
		IFS= read -r -d '' link || link=""
		if [[ -n "$link" ]]; then
			status="link"
			cat >/dev/null
		else
			IFS= read -r -d '' status || status=""
		fi
	} < <(
		find "$dir" -mindepth 1 \( -type l -o -type p -o -type s -o -type b -o -type c \) -print0 -quit 2>/dev/null
		printf '\0%s\0' "$?"
	)
	if [[ "$status" == link ]]; then
		echo "cache directory ${dir} contains a symlink or special file (${link//["$_PM_CONTROL"]/?}); a restored npm cache or pnpm store holds none, so refusing to use it" >&2
		return 2
	fi
	if [[ "$status" != 0 ]]; then
		echo "cache directory ${dir} could not be read completely; refusing to use it" >&2
		return 2
	fi
}

# Remove pnpm's project registry from STORE, then check STORE like
# pm_check_cache_dir. The registry (v<digits>/projects/<name>) is the store's
# only symlinks: each records a project that used the store, for
# `pnpm store prune`, which setup never runs. It is removed after every
# install setup runs and before every cache restore, so a second setup in
# the same job, for the same project or another, finds a store with no link.
# Only direct leaf links in a real projects directory under a real
# v<digits> directory are removed, never followed (find does not descend
# into a linked directory); a link anywhere else, a linked v<digits> or
# projects, or a layout name that is not v plus digits (vendor/, v1a/) stays
# and fails the check.
# Usage: pm_drop_pnpm_registry STORE || exit $?
pm_drop_pnpm_registry() {
	local store="${1:?pm_drop_pnpm_registry: store required}"
	_pm_check_cache_root "$store" || return $?
	# The second -path drops any first component with a non-digit after
	# its v; -path's * can match "/", but only inside that component here,
	# because the depth fixes /projects/ as the second.
	if ! (cd -- "$store" &&
		find . -mindepth 3 -maxdepth 3 -type l \
			-path './v[0123456789]*/projects/*' \
			! -path './v*[!0123456789]*/projects/*' -delete); then
		echo "could not remove the pnpm project registry from ${store}; refusing to use it" >&2
		return 2
	fi
	pm_check_cache_dir "$store"
}

# Run a package.json script through the selected manager.
# Usage: pm_run <script> [args...]
pm_run() {
	local script="${1:?pm_run: script name required}"
	shift
	local manager
	manager=$(pm_require) || return $?

	case "$manager" in
	bun) bun run "$script" "$@" ;;
	npm) npm run "$script" -- "$@" ;;
	pnpm) pnpm run "$script" "$@" ;;
	esac
}

# Set PM_EXEC_ARGV to the command pm_exec runs, for a caller that hands the
# command to a function as its launcher (playwright_install_browsers, #1432).
# Usage: pm_exec_argv <bin> [args...] && "${PM_EXEC_ARGV[@]}"
pm_exec_argv() {
	local bin="${1:?pm_exec_argv: binary name required}"
	shift
	local manager
	manager=$(pm_require) || return $?

	case "$manager" in
	bun) PM_EXEC_ARGV=(bun x --no-install "$bin" "$@") ;;
	npm) PM_EXEC_ARGV=(npx --no-install "$bin" "$@") ;;
	pnpm) PM_EXEC_ARGV=(pnpm exec "$bin" "$@") ;;
	esac
}

# Execute a locally installed binary through the selected manager.
# Usage: pm_exec <bin> [args...]
pm_exec() {
	pm_exec_argv "$@" || return $?
	"${PM_EXEC_ARGV[@]}"
}

# Add one or more devDependencies through the selected manager. The runner
# scripts do not call this (test tooling is a consumer prerequisite); it is
# here so a caller that wants to mutate a project does so with the manager it
# declared, never with a hard-coded one.
# Usage: pm_add_dev <pkg> [pkg...]
pm_add_dev() {
	[[ $# -gt 0 ]] || {
		echo "pm_add_dev: at least one package required" >&2
		return 2
	}
	local manager
	manager=$(pm_require) || return $?

	case "$manager" in
	bun) bun add -d "$@" ;;
	npm) npm install --save-dev "$@" ;;
	pnpm) pnpm add -D "$@" ;;
	esac
}

# Check whether a package is installed in the project tree, as reported by
# the selected manager. Returns 0 when present, 1 when absent, 2 on a
# contract violation. Each listing command is wrapped in `{ ...; } || true`
# because callers run under `set -o pipefail` and every manager exits
# non-zero for tree problems unrelated to the package being asked about;
# only the parsed output decides.
# Usage: pm_has <pkg>
pm_has() {
	local pkg="${1:?pm_has: package name required}"
	local manager
	manager=$(pm_require) || return $?

	case "$manager" in
	bun)
		# `bun pm ls` prints one tree line per top-level package, e.g.
		# "├── vitest@3.2.4"; the leading space keeps "vitest@" from matching
		# inside a scoped name such as "@vitest/coverage-v8@3.2.4".
		{ bun pm ls 2>/dev/null || true; } | grep -qF -- " ${pkg}@"
		;;
	npm)
		# `npm ls <pkg>` exits non-zero for any tree problem, not only an
		# absent package, so read the JSON and ignore the exit code.
		{ npm ls --json --depth=0 "$pkg" 2>/dev/null || true; } |
			jq -e --arg pkg "$pkg" '(.dependencies // {}) | has($pkg)' >/dev/null
		;;
	pnpm)
		# `pnpm ls --json` returns one object per project; a hit in either
		# dependency map counts.
		{ pnpm ls --json --depth 0 "$pkg" 2>/dev/null || true; } |
			jq -e --arg pkg "$pkg" '
				any(.[]?;
					((.dependencies // {}) | has($pkg))
					or ((.devDependencies // {}) | has($pkg)))' >/dev/null
		;;
	esac
}
