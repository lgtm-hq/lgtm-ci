#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Python environment with uv, or Pipenv or Poetry on a
# uv-installed interpreter
#
# Required environment variables:
#   STEP - Which step to run: validate, uv-version, python-install,
#          python-version, pm-cache, deps, or prune
#   PYTHON_VERSION - Python version to install (required for python-install
#                    step); under pipenv or poetry it also picks the
#                    interpreter the python-version and deps steps use
#
# Optional environment variables:
#   PYTHON_PACKAGE_MANAGER - uv (default; also when empty), pipenv or poetry; checked
#                            before any step runs (scripts/ci/lib/python/pm.sh,
#                            #1972)
#   EXTRAS - Comma-separated extras of the project to install (validate,
#            pm-cache and deps steps, e.g. "dev,full"): uv sync --extra or
#            poetry sync --extras, one per name. Every name is checked
#            (py_pm_extras in pm.sh); under poetry an empty element fails
#            too, and under pipenv any non-empty value (even " , ") does
#   CACHE_HIT - Whether actions/cache restored the exact primary key (prune step)
#   CACHE_OS, CACHE_ARCH - Runner OS and architecture for the cache (python-install)
#
# The validate step runs first, before any download: the selector, then
# EXTRAS and CACHE_MODE (read-write, restore-only or off; the last two
# need pipenv or poetry, since uv's cache has no modes). It exits 2 on any
# other value and writes the output package-manager.
#
# The pm-cache step (pipenv and poetry) keys the download cache at
# py_pm_cache_dir: <manager>-v1-<PLATFORM>-<manager version>-
# <RESOLVED_PYTHON_VERSION>-<sha256 of Pipfile.lock or poetry.lock>. With
# extras the Python version is followed by _extras-<sha256 of the names>
# (py_pm_extras_key), so installs that differ in extras never share an
# entry, by exact key or by restore-keys; without them the key is as it
# was. It writes the outputs path, key, restore-keys (the key prefix with
# cache-mode read-write, else empty) and save (true when CACHE_MODE is
# read-write and INSTALL_DEPENDENCIES is true). Before writing them it
# checks the directory (a symlink at it or at a subdirectory pm.sh uses
# fails the step) and then exports the manager's cache variables
# (PIP_CACHE_DIR and PIPENV_CACHE_DIR, or POETRY_CACHE_DIR) to GITHUB_ENV,
# so a later caller install uses the restored caches. With CACHE other
# than true, cache-mode off, no PLATFORM, no resolved version or no
# lockfile it writes nothing, and the cache is skipped.
#
# The deps step always installs with `uv sync --frozen` (#1021). A plain
# `uv sync` validates the lockfile against pyproject.toml first and, when it
# finds the lock out of date (a version bump that skipped `uv lock`, for
# example), re-resolves the whole project. That re-resolution fetches EVERY
# locked git source, including dependency groups the job never installs, and
# on a cold uv cache a private host without credentials fails the job with
# "could not read Username for 'https://github.com'". `--frozen` installs the
# committed lockfile verbatim, so only the groups being installed are ever
# fetched. Keeping the lockfile current is the consumer's job (`uv lock
# --check` in its own CI).
#
# Under pipenv the deps step runs `pipenv verify` and `pipenv sync --dev`,
# under poetry `poetry check --lock` and `poetry sync` (with `--extras
# NAME` per extra), into a venv in the
# job's private state directory under RUNNER_TEMP
# (pm.sh), exports that directory as LGTM_CI_PYTHON_PM_HOME for
# run-pytest, puts the venv on the job's PATH as VIRTUAL_ENV, and writes
# the outputs package-manager, package-manager-version, run-prefix and
# venv-path; it also exports PYTHON_PACKAGE_MANAGER. The interpreter
# still comes from `uv python install`; the python-version step reports
# the uv-managed interpreter for PYTHON_VERSION that deps installs with
# (py_pm_python), not whatever `uv python find` picks in the checkout. The other steps are the same for both.

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"
# shellcheck source=../lib/python/pm.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/python/pm.sh"

: "${STEP:?STEP is required}"
PY_PM="$(py_pm_validate)" || exit $?

# Split EXTRAS into PY_PM_EXTRAS, or exit 2 on a value the manager cannot
# install (pm.sh). The validate, pm-cache and deps steps all run it, so
# none of them trusts another to have checked.
parse_extras() {
	py_pm_extras "$PY_PM" "${EXTRAS:-}" || exit $?
}

case "$STEP" in
validate)
	parse_extras
	case "${CACHE_MODE-read-write}" in
	read-write) ;;
	restore-only | off)
		if [[ "$PY_PM" == "uv" ]]; then
			echo "::error title=Invalid cache-mode::cache-mode ${CACHE_MODE} needs package-manager pipenv or poetry; use cache: false for uv" >&2
			exit 2
		fi
		;;
	*)
		printf '::error title=Invalid cache-mode::cache-mode must be read-write, restore-only or off, got %q\n' "$CACHE_MODE" >&2
		exit 2
		;;
	esac
	set_github_output package-manager "$PY_PM"
	;;

pm-cache)
	if [[ "$PY_PM" == "uv" ]]; then
		echo "pm-cache: uv uses its own cache step" >&2
		exit 2
	fi
	parse_extras
	if [[ "${CACHE:-}" != "true" || "${CACHE_MODE:-}" == "off" ]]; then
		echo "${PY_PM} cache off"
		exit 0
	fi
	hash="$(py_pm_lock_hash "$PY_PM")"
	if [[ -z "${PLATFORM:-}" || ! "${RESOLVED_PYTHON_VERSION:-}" =~ ^[0-9][A-Za-z0-9.+-]*$ ]]; then
		echo "Skipping ${PY_PM} cache because the runner platform or Python version is unknown"
		exit 0
	fi
	if [[ -z "$hash" ]]; then
		echo "::warning title=${PY_PM} cache skipped::No $(py_pm_lockfile "$PY_PM") in working-directory; the ${PY_PM} cache is skipped"
		exit 0
	fi
	extras_part="$(py_pm_extras_key ${PY_PM_EXTRAS[@]+"${PY_PM_EXTRAS[@]}"})"
	prefix="$(py_pm_cache_prefix "$PY_PM")-${PLATFORM}-$(py_pm_tool_version "$PY_PM")-${RESOLVED_PYTHON_VERSION}${extras_part}-"
	save=false
	if [[ "$CACHE_MODE" == "read-write" && "${INSTALL_DEPENDENCIES:-}" == "true" ]]; then
		save=true
	fi
	restore_keys=""
	[[ "$CACHE_MODE" != "read-write" ]] || restore_keys="$prefix"
	# Check the directory before the restore step extracts into it: a
	# symlink at it or at a subdirectory would send the archive elsewhere,
	# and without install-dependencies the install check never runs.
	# py_pm_install checks it again before the manager runs.
	_py_pm_cache "$PY_PM" || exit 1
	set_github_output path "$PY_PM_CACHE"
	set_github_output key "${prefix}${hash}"
	set_github_output restore-keys "$restore_keys"
	set_github_output save "$save"
	# A later caller install (install-dependencies false, say) uses the
	# restored caches too.
	if [[ "$PY_PM" == "poetry" ]]; then
		set_github_env POETRY_CACHE_DIR "$PY_PM_CACHE"
	else
		set_github_env PIP_CACHE_DIR "${PY_PM_CACHE}/pip"
		set_github_env PIPENV_CACHE_DIR "${PY_PM_CACHE}/pipenv"
	fi
	;;

uv-version)
	version=$(uv --version | awk '{print $2}')
	set_github_output version "$version"
	echo "uv version: $version"
	;;

python-install)
	: "${PYTHON_VERSION:?PYTHON_VERSION is required}"
	uv python install "$PYTHON_VERSION"
	echo "Python $PYTHON_VERSION installed"

	# Outside Actions there is no cache step to consume the platform output.
	if [[ -z "${GITHUB_OUTPUT:-}" ]]; then
		exit 0
	fi

	# Source-built wheels depend on the image's C library. Reuse the kcov
	# image and release identity, or ImageOS alone on runners without os-release.
	script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
	# shellcheck source=../lib/testing/kcov_cache.sh
	source "$script_dir/../lib/testing/kcov_cache.sh"
	image="$(kcov_cache_os_part)"
	image="${image:-${ImageOS:-}}"
	if [[ "$image" =~ ^[A-Za-z0-9._-]+$ && -n "${CACHE_OS:-}" && -n "${CACHE_ARCH:-}" ]]; then
		echo "platform=$CACHE_OS-$CACHE_ARCH-$image" >>"$GITHUB_OUTPUT"
	else
		echo "Skipping uv cache because the runner platform is unknown"
	fi
	;;

python-version)
	# `uv run` locks and syncs the project first, which on a cold cache
	# re-resolves a stale lock (the #1021 failure) before any install step.
	# Ask uv for the interpreter instead and query it directly.
	if [[ "$PY_PM" == "uv" ]]; then
		version=$("$(uv python find)" --version | awk '{print $2}')
	else
		# The uv-managed interpreter the deps step installs with, never a
		# checked-in .venv or an active VIRTUAL_ENV (pm.sh).
		python="$(py_pm_python "$PY_PM")"
		version="$(py_pm_python_version "$python")"
	fi
	set_github_output version "$version"
	echo "Python version: $version"
	;;

deps)
	parse_extras
	if [[ "$PY_PM" != "uv" ]]; then
		py_pm_install "$PY_PM" ${PY_PM_EXTRAS[@]+"${PY_PM_EXTRAS[@]}"}
		# run-pytest finds this project's venv through the private state
		# directory, never through VIRTUAL_ENV.
		set_github_env LGTM_CI_PYTHON_PM_HOME "$LGTM_CI_PYTHON_PM_HOME"
		# Later steps run the venv's executables as they are: run-prefix is
		# empty because the venv is on PATH.
		set_github_env VIRTUAL_ENV "$PY_PM_VENV"
		# Later pm.sh steps without their own selector (run-pytest in
		# reusable-test-python) use the same manager; uv exports nothing.
		set_github_env PYTHON_PACKAGE_MANAGER "$PY_PM"
		add_github_path "$(py_pm_venv_bin "$PY_PM_VENV")"
		set_github_output package-manager "$PY_PM"
		set_github_output package-manager-version "$(py_pm_tool_version "$PY_PM")"
		set_github_output run-prefix ""
		set_github_output venv-path "$PY_PM_VENV"
		echo "${PY_PM} environment: $PY_PM_VENV"
	elif [[ -f "pyproject.toml" ]] || [[ -f "uv.lock" ]]; then
		# In a uv workspace the lockfile lives at the workspace root, which
		# may be an ancestor of working-directory; look upwards before
		# deciding there is no lock.
		lockfile_found=false
		dir="$PWD"
		while :; do
			if [[ -f "$dir/uv.lock" ]]; then
				lockfile_found=true
				break
			fi
			[[ "$dir" == "/" ]] && break
			dir="$(dirname "$dir")"
		done
		if [[ "$lockfile_found" != "true" ]]; then
			# No committed lockfile: resolve once so --frozen has something
			# to install from. This is the only path that resolves in CI;
			# commit uv.lock to make installs reproducible and offline-safe.
			echo "::warning title=uv.lock missing::No uv.lock found; resolving dependencies in CI. Commit uv.lock for frozen installs."
			uv lock
		fi
		echo "Installing dependencies with uv sync --frozen..."
		if ((${#PY_PM_EXTRAS[@]} > 0)); then
			# One --extra per name py_pm_extras split and checked.
			UV_ARGS=()
			for extra in "${PY_PM_EXTRAS[@]}"; do
				UV_ARGS+=("--extra" "$extra")
			done
			uv sync --frozen "${UV_ARGS[@]}"
		else
			uv sync --frozen
		fi
	elif [[ -f "requirements.txt" ]]; then
		echo "Installing from requirements.txt..."
		uv pip install -r requirements.txt
	else
		echo "No dependency file found, skipping install"
	fi
	;;

prune)
	# actions/cache saves at job end only on a miss or a fallback restore.
	if [[ "${UV_LINK_MODE:-}" == "symlink" ]]; then
		echo "Skipping prune because the environment links into the uv cache"
	elif [[ "${CACHE_HIT:-}" != "true" ]]; then
		uv cache prune --ci || echo "::warning::uv cache prune --ci failed"
	fi
	;;

*)
	echo "Unknown step: $STEP"
	exit 1
	;;
esac
