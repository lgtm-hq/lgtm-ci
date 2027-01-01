#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Python package-manager dispatch for setup-python.sh and
# run-pytest.sh (#1972)
#
# Usage:
#   source "$(dirname "${BASH_SOURCE[0]}")/../lib/python/pm.sh"
#   manager=$(py_pm_validate) || exit $?
#   py_pm_extras "$manager" "$EXTRAS" || exit $?
#   py_pm_install "$manager" ${PY_PM_EXTRAS[@]+"${PY_PM_EXTRAS[@]}"}
#   py_pm_has "$manager" pytest_cov || die "add pytest-cov to the lockfile"
#   py_pm_exec "$manager" pytest tests
#
# The manager comes from $PYTHON_PACKAGE_MANAGER, never from PACKAGE_MANAGER:
# that name selects the Node manager (scripts/ci/lib/node/pm.sh), and a job
# that sets it for Node must not change how Python installs. Unset or empty
# means uv, the default, so a caller that passes an empty input keeps uv;
# whitespace, `auto` and unknown values exit 2. The manager is never
# inferred from lockfiles (#181): a project with both a Pipfile.lock and a
# uv.lock would switch installers and caches silently.
#
#   uv      install in setup-python.sh (uv sync --frozen, #1021)
#           exec    uv run --frozen <bin>
#   pipenv  install pipenv verify, then pipenv sync --dev
#           exec    <venv>/bin/<bin>, never `pipenv run`
#   poetry  install poetry env use, poetry check --lock, then poetry sync
#           (main and every non-optional group, the project itself
#           included; poetry.lock is never rewritten), with one
#           --extras NAME per requested extra (#2004)
#           exec    <venv>/bin/<bin>, never `poetry run`
#
# Extras (py_pm_extras) are the project's own optional dependency sets
# (PEP 508 extras), which uv and Poetry install and Pipenv cannot: pipenv
# sync has no extras flag, so a non-empty value fails there. Every name is
# checked before any download and reaches the manager as its own quoted
# array element, never as a string a flag could hide in.
#
# uv's install stays in setup-python.sh's deps step, where the #1021
# contract test pins it; py_pm_install handles every other manager.
#
# Pipenv and Poetry state lives in one private directory per job, made by
# mktemp -d (mode 0700) under $RUNNER_TEMP and handed to later steps as
# $LGTM_CI_PYTHON_PM_HOME. A value that is not such a directory fails
# closed, and no predictable path is ever trusted. tools/, venvs/ and
# projects/ must be real directories directly inside it (no symlink), and
# every path used under them must resolve to the same place with no
# symlink on the way, checked again before each use, so a state directory
# with one of them redirected elsewhere fails closed too. Inside it:
#   tools/<manager>-<sha256>  Pipenv or Poetry from scripts/ci/python-tools/
#                          <manager>/requirements.txt, installed with
#                          --require-hashes --only-binary :all:. The name is
#                          the lock's sha256, so a changed pin always
#                          installs afresh.
#   venvs/                 WORKON_HOME or POETRY_VIRTUALENVS_PATH: every
#                          project environment
#   poetry/config, poetry/data
#                          POETRY_CONFIG_DIR and POETRY_DATA_DIR, so no
#                          user-level Poetry config or plugin is read
#   poetry/virtualenv      VIRTUALENV_APP_DATA, virtualenv's own cache, and
#                          beside it VIRTUALENV_CONFIG_FILE (never written),
#                          so no user-level virtualenv.ini is read.
#                          poetry/ and each of these must be a real
#                          directory too, checked before every Poetry call.
#   projects/<manager>-<sha256>
#                          the environment one manager set up for one
#                          project directory (sha256 of its path).
#                          py_pm_venv reads only the record of the manager
#                          it is asked for, never $VIRTUAL_ENV, so a Pipenv
#                          run cannot pick up Poetry's environment of the
#                          same directory, or the reverse.
# The interpreter is the uv-managed one `uv python find --system
# --managed-python` resolves for $PYTHON_VERSION (py_pm_python), so no
# active or checked-in venv is picked; setup-python's python-version step
# reports the same interpreter, and the environment's Python version is
# checked against it.
#
# Pipenv's download caches (PIP_CACHE_DIR, PIPENV_CACHE_DIR) and Poetry's
# (POETRY_CACHE_DIR) live in py_pm_cache_dir: a fixed directory under
# $RUNNER_TEMP that setup-python's cache steps restore and save, so no
# project setting or job variable can
# point them into the workspace or at a virtual environment.
#
# Every pipenv call runs with a fixed environment: PIPENV_DONT_LOAD_ENV=1
# so a .env file in the checkout cannot set the job's variables,
# PIPENV_IGNORE_VIRTUALENVS=1 and no VIRTUAL_ENV so an active venv is never
# reused, PIPENV_VENV_IN_PROJECT=0 so a checked-in .venv directory is never
# used, PIPENV_PIPFILE at the install root so no parent Pipfile is found,
# and PIPENV_SYSTEM unset so nothing installs into the interpreter itself.
# Pipenv still follows a .venv file (a path or name inside it), so a .venv
# file or symlink fails the install before Pipenv runs, and the environment
# Pipenv reports must be a directory directly under venvs/ before it is
# used or exported. Pipenv inherits no VIRTUALENV_* settings. Its virtualenv
# app data and config stay under pipenv/ in the job directory. Pipenv
# 2026.19 writes a .venv redirect on creation. Check it against Pipenv's
# ownership records before --venv and the verified environment afterwards.
#
# Every poetry call runs with --no-plugins and --project at the install
# root, and with a fixed environment that outranks the project's
# poetry.toml: POETRY_VIRTUALENVS_CREATE=true so nothing installs into the
# interpreter itself, POETRY_VIRTUALENVS_IN_PROJECT=false so a checked-in
# .venv (directory, file or symlink) is never used,
# POETRY_VIRTUALENVS_PATH at venvs/, system site-packages off,
# POETRY_NO_INTERACTION=1, the keyring off and no VIRTUAL_ENV. Poetry
# reads no .env file. The environment Poetry reports must be a directory
# directly under venvs/, as with Pipenv.
#
# Poetry passes every key of the project's [virtualenvs.options] table to
# virtualenv as a flag, and no environment variable can remove one. A key
# such as app-data, extra-search-dir, try-first-with or creator would let
# the project choose where virtualenv writes its cache (the checkout, say),
# the wheels it seeds from or the interpreter it tries first. So a
# poetry.toml setting any key but always-copy, no-pip and
# system-site-packages, or one of those to anything but true or false,
# fails the install (exit 2) before Poetry runs
# (poetry_options.py beside this file reads it). virtualenv itself runs
# with no inherited VIRTUALENV_* variable, its app data in poetry/virtualenv
# and its config file in the job directory.

[[ -n "${_LGTM_CI_PYTHON_PM_LOADED:-}" ]] && return 0
readonly _LGTM_CI_PYTHON_PM_LOADED=1

_PY_PM_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly PY_PM_PIPENV_REQUIREMENTS="${_PY_PM_DIR}/../../python-tools/pipenv/requirements.txt"
readonly PY_PM_POETRY_REQUIREMENTS="${_PY_PM_DIR}/../../python-tools/poetry/requirements.txt"
readonly PY_PM_PIPENV_REDIRECT="${_PY_PM_DIR}/pipenv_redirect.py"
readonly PY_PM_POETRY_OPTIONS="${_PY_PM_DIR}/poetry_options.py"
# The name error titles use for the manager at work (py_pm_install and
# py_pm_venv set it).
_PY_PM_NAME=Pipenv

# Validate MANAGER (default $PYTHON_PACKAGE_MANAGER, unset or empty meaning
# uv) and print the normalised name.
# Usage: manager=$(py_pm_validate) || exit $?
py_pm_validate() {
	local manager="${1-${LGTM_CI_PYTHON_PACKAGE_MANAGER-${PYTHON_PACKAGE_MANAGER-}}}"
	case "${manager:-uv}" in
	uv | pipenv | poetry)
		printf '%s\n' "${manager:-uv}"
		;;
	auto)
		echo "::error title=Unsupported package manager::package-manager: auto is not supported; name the manager that owns the lockfile (uv, pipenv, poetry)" >&2
		return 2
		;;
	*)
		printf '::error title=Unsupported package manager::Unsupported Python package manager: %q (expected uv, pipenv, poetry)\n' "$manager" >&2
		return 2
		;;
	esac
}

# Check that the install root holds the files the manager installs from:
# Pipfile and Pipfile.lock for pipenv, pyproject.toml and poetry.lock for
# poetry. A missing one fails naming any other manager's files found there,
# since that usually means the wrong package-manager or working-directory.
# Returns 2 on a missing file.
# Usage: py_pm_require MANAGER [ROOT]
py_pm_require() {
	local manager="${1:?py_pm_require: manager required}" root="${2:-$PWD}"
	local f name lock_cmd need=() missing=() others=()
	case "$manager" in
	uv) return 0 ;;
	pipenv) need=(Pipfile Pipfile.lock) name=Pipenv lock_cmd="pipenv lock" ;;
	poetry) need=(pyproject.toml poetry.lock) name=Poetry lock_cmd="poetry lock" ;;
	*)
		py_pm_validate "$manager" >/dev/null || return $?
		return 0
		;;
	esac
	for f in "${need[@]}"; do
		[[ -f "${root}/${f}" ]] || missing+=("$f")
	done
	((${#missing[@]} == 0)) && return 0
	for f in pyproject.toml uv.lock Pipfile Pipfile.lock poetry.lock requirements.txt; do
		[[ " ${need[*]} " != *" ${f} "* && -f "${root}/${f}" ]] && others+=("$f")
	done
	local msg="package-manager: ${manager} needs ${need[0]} and ${need[1]} in ${root}; missing ${missing[*]}."
	if ((${#others[@]} > 0)); then
		msg+=" Found ${others[*]} there instead: set package-manager to the manager that owns those files, or commit a ${need[1]} (${lock_cmd})."
	else
		msg+=" Commit both (${lock_cmd}), or point working-directory at the directory that holds them."
	fi
	echo "::error title=${name} lockfile missing::${msg}" >&2
	return 2
}

# Internal: true when NAME is a PEP 508 extra name: ASCII letters, digits,
# ".", "_" and "-", starting and ending with a letter or digit, so it is
# never empty and never reads as a flag.
_py_pm_extra_ok() {
	local LC_ALL=C
	[[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?$ ]]
}

# Internal: fail (2) when MANAGER cannot install the extras NAME...: any
# name at all under pipenv, an empty or invalid one under uv or poetry.
# Usage: _py_pm_extras_ok MANAGER [NAME...]
_py_pm_extras_ok() {
	local manager="$1" name shown
	shift
	(($# > 0)) || return 0
	if [[ "$manager" == pipenv ]]; then
		echo "::error title=Extras not supported::package-manager: pipenv takes no extras: pipenv sync has no extras flag. Declare the extra on the dependency's entry in the Pipfile (requests = {version = \"*\", extras = [\"socks\"]}), run pipenv lock, and leave extras empty" >&2
		return 2
	fi
	for name in "$@"; do
		if [[ -z "$name" ]]; then
			echo "::error title=Invalid extras::extras has an empty element (a leading, trailing or doubled comma, or only blanks); with package-manager: ${manager} name each extra once, separated by commas" >&2
			return 2
		fi
		if ! _py_pm_extra_ok "$name"; then
			shown="$(printf '%q' "$name")"
			printf '::error title=Invalid extras::%s is not an extra name: use letters, digits, ".", "_" and "-", starting and ending with a letter or digit\n' "${shown//%/%25}" >&2
			return 2
		fi
	done
}

# Split the comma-separated extras VALUE into the array PY_PM_EXTRAS and
# check every name, before any download. Returns 2 on a value the manager
# cannot install. Run it in the current shell, not in $(...).
#   uv      read as its deps step always read it, so no existing caller
#           changes: the first line only, spaces removed, blank elements
#           skipped ("dev, full,," is dev and full)
#   poetry  spaces around a name are dropped; an empty element (" , ", a
#           trailing comma) fails, so a mistyped value never passes as no
#           extras
#   pipenv  any non-empty value fails, blanks and commas included
# Usage: py_pm_extras MANAGER VALUE
py_pm_extras() {
	local manager="${1:?py_pm_extras: manager required}" value="${2-}" item rest
	local -a items=()
	PY_PM_EXTRAS=()
	manager="$(py_pm_validate "$manager")" || return $?
	[[ -n "$value" ]] || return 0
	case "$manager" in
	pipenv)
		_py_pm_extras_ok "$manager" "$value"
		return
		;;
	uv)
		IFS=',' read -ra items <<<"$value"
		for item in ${items[@]+"${items[@]}"}; do
			item="${item// /}"
			[[ -z "$item" ]] || PY_PM_EXTRAS+=("$item")
		done
		;;
	*)
		rest="${value},"
		while [[ -n "$rest" ]]; do
			item="${rest%%,*}"
			rest="${rest#*,}"
			item="${item#"${item%%[! ]*}"}"
			PY_PM_EXTRAS+=("${item%"${item##*[! ]}"}")
		done
		;;
	esac
	if ! _py_pm_extras_ok "$manager" ${PY_PM_EXTRAS[@]+"${PY_PM_EXTRAS[@]}"}; then
		PY_PM_EXTRAS=()
		return 2
	fi
}

# Print the part extras NAME... add to a manager's cache key: nothing
# without a name, so the key keeps its bytes, else "_extras-" and the sha256
# of the names in normalised form (PEP 685: lower case, runs of ".", "_" and
# "-" as one "-"), sorted and without duplicates. Two spellings or orders of
# one set share an entry; two different sets never do.
# Usage: part=$(py_pm_extras_key [NAME...])
py_pm_extras_key() {
	(($# > 0)) || return 0
	local names
	names="$(printf '%s\n' "$@" | LC_ALL=C tr '[:upper:]' '[:lower:]' | LC_ALL=C sed -E 's/[._-]+/-/g' | LC_ALL=C sort -u)" || return 1
	local digest
	digest="$(printf '%s\n' "$names" | _py_pm_sha256)" || return 1
	printf '_extras-%s\n' "$digest"
}

# Print the lockfile that keys a manager's dependency cache.
# Usage: py_pm_lockfile MANAGER
py_pm_lockfile() {
	case "${1:?py_pm_lockfile: manager required}" in
	uv) echo "uv.lock" ;;
	pipenv) echo "Pipfile.lock" ;;
	poetry) echo "poetry.lock" ;;
	*) py_pm_validate "$1" >/dev/null ;;
	esac
}

# Print the cache key prefix for a manager. uv keeps its uv-v3 identity;
# a new manager starts at v1 and bumps it when its cache layout changes.
# Usage: py_pm_cache_prefix MANAGER
py_pm_cache_prefix() {
	case "${1:?py_pm_cache_prefix: manager required}" in
	uv) echo "uv-v3" ;;
	pipenv) echo "pipenv-v1" ;;
	poetry) echo "poetry-v1" ;;
	*) py_pm_validate "$1" >/dev/null ;;
	esac
}

# Print the download-cache directory of a manager other than uv: a fixed
# path under $RUNNER_TEMP, the one setup-python's cache steps restore and
# save, or the job's private state directory outside Actions.
# Usage: dir=$(py_pm_cache_dir MANAGER)
py_pm_cache_dir() {
	local manager="${1:?py_pm_cache_dir: manager required}"
	manager="$(py_pm_validate "$manager")" || return $?
	if [[ "$manager" == uv ]]; then
		echo "py_pm_cache_dir: uv keeps its own cache" >&2
		return 2
	fi
	if [[ -n "${RUNNER_TEMP:-}" ]]; then
		printf '%s/lgtm-ci-%s-cache\n' "${RUNNER_TEMP%/}" "$manager"
	else
		printf '%s/cache\n' "${LGTM_CI_PYTHON_PM_HOME:?py_pm_cache_dir: no RUNNER_TEMP or state directory}"
	fi
}

# Print the sha256 of the manager's lockfile in ROOT (default $PWD), or
# nothing when there is none.
# Usage: hash=$(py_pm_lock_hash MANAGER [ROOT])
py_pm_lock_hash() {
	local lock
	lock="$(py_pm_lockfile "${1:?py_pm_lock_hash: manager required}")" || return $?
	lock="${2:-$PWD}/${lock}"
	[[ -f "$lock" && ! -L "$lock" ]] || return 0
	_py_pm_sha256 <"$lock"
}

# Print the version of the manager lgtm-ci installs: uv's as found on PATH,
# pipenv's and poetry's from their hash-locked requirements files.
# Usage: py_pm_tool_version MANAGER
py_pm_tool_version() {
	case "${1:?py_pm_tool_version: manager required}" in
	uv) uv --version | awk '{print $2}' ;;
	pipenv | poetry) sed -n "s/^${1}==\([^ ]*\).*/\1/p" "$(_py_pm_requirements "$1")" ;;
	*) py_pm_validate "$1" >/dev/null ;;
	esac
}

# Internal: the name of pipenv or poetry in messages.
_py_pm_display() {
	case "$1" in
	pipenv) echo Pipenv ;;
	poetry) echo Poetry ;;
	esac
}

# Internal: the hash-locked requirements file of pipenv or poetry.
_py_pm_requirements() {
	case "$1" in
	pipenv) printf '%s\n' "$PY_PM_PIPENV_REQUIREMENTS" ;;
	poetry) printf '%s\n' "$PY_PM_POETRY_REQUIREMENTS" ;;
	esac
}

# Print a venv's executable directory (Scripts on Windows).
# Usage: py_pm_venv_bin VENV
py_pm_venv_bin() {
	if [[ ! -d "$1/bin" && -d "$1/Scripts" ]]; then
		printf '%s/Scripts\n' "$1"
	else
		printf '%s/bin\n' "$1"
	fi
}

# Internal: print the path of executable NAME in VENV, NAME.exe when the
# venv has one (Windows). Call it only once the venv exists.
# Usage: _py_pm_venv_exe VENV NAME
_py_pm_venv_exe() {
	local dir
	dir="$(py_pm_venv_bin "$1")"
	if [[ -f "${dir}/$2.exe" ]]; then
		printf '%s/%s.exe\n' "$dir" "$2"
	else
		printf '%s/%s\n' "$dir" "$2"
	fi
}

# Internal: the sha256 of stdin, as lowercase hex.
_py_pm_sha256() {
	local sum
	if command -v sha256sum >/dev/null 2>&1; then
		sum="$(sha256sum)" || return 1
	else
		sum="$(shasum -a 256)" || return 1
	fi
	printf '%s\n' "${sum%% *}"
}

# Internal: true when DIR is a private state directory of this library: a
# real directory (no symlink) named lgtm-ci-python-pm.*, owned by the
# current user and closed to everyone else. Windows runners have no Unix
# owner or mode to check.
_py_pm_home_ok() {
	local dir="$1"
	[[ -n "$dir" && -d "$dir" && ! -L "$dir" && "${dir##*/}" == lgtm-ci-python-pm.* ]] || return 1
	case "${OSTYPE:-}" in
	msys* | cygwin* | win32*) return 0 ;;
	esac
	[[ -O "$dir" ]] || return 1
	local mode
	mode="$(ls -ld "$dir")" || return 1
	[[ "$mode" == drwx------* ]]
}

# Internal: set LGTM_CI_PYTHON_PM_HOME to the job's private state directory,
# making one under $RUNNER_TEMP when the job has none yet. A value that is
# not a private directory of this library fails rather than being used.
# Run it in the current shell, not in $(...).
_py_pm_home() {
	local home="${LGTM_CI_PYTHON_PM_HOME:-}" base
	if [[ -n "$home" ]]; then
		if ! _py_pm_home_ok "$home"; then
			printf '::error title=Untrusted %s state::LGTM_CI_PYTHON_PM_HOME=%q is not a private lgtm-ci-python-pm.* directory (a real directory, owned by this user, mode 0700); refusing to use it\n' "$_PY_PM_NAME" "$home" >&2
			return 1
		fi
	else
		base="${RUNNER_TEMP:-${TMPDIR:-/tmp}}"
		home="$(umask 077 && mktemp -d "${base%/}/lgtm-ci-python-pm.XXXXXXXX")" || return 1
		chmod 700 "$home" || return 1
	fi
	home="$(cd "$home" && pwd -P)" || return 1
	local sub
	for sub in tools venvs projects; do
		[[ -e "${home}/${sub}" || -L "${home}/${sub}" ]] || mkdir "${home}/${sub}" || return 1
	done
	_py_pm_state_ok "$home" || return 1
	export LGTM_CI_PYTHON_PM_HOME="$home"
}

# Internal: true when DIR is a real directory (no symlink) whose physical
# path is DIR itself, so no component on the way is a symlink.
_py_pm_real_dir() {
	[[ -d "$1" && ! -L "$1" && "$(cd "$1" 2>/dev/null && pwd -P)" == "$1" ]]
}

# Internal: check that tools/, venvs/ and projects/ are real directories
# directly inside the canonical state directory HOME, failing naming the
# first one that is not (a symlink to elsewhere, say).
# Usage: _py_pm_state_ok [HOME]
_py_pm_state_ok() {
	local home="${1:-${LGTM_CI_PYTHON_PM_HOME:?}}" sub
	for sub in tools venvs projects; do
		if ! _py_pm_real_dir "${home}/${sub}"; then
			printf '::error title=Untrusted %s state::%q is not a real directory inside %q (a symlink or a path elsewhere); refusing to use it\n' "$_PY_PM_NAME" "${home}/${sub}" "$home" >&2
			return 1
		fi
	done
}

# Internal: an interpreter's full version (3.12.9).
_py_pm_python_version() {
	"$1" -I -c 'import platform; print(platform.python_version())' </dev/null
}

# Internal: a uv-managed interpreter, never one from $VIRTUAL_ENV or a .venv
# in the checkout (--system), and no uv config from the checkout.
# Usage: _py_pm_python [VERSION]
_py_pm_python() {
	env -u VIRTUAL_ENV uv python find --system --managed-python --no-config "$@"
}

# Print the interpreter a manager other than uv installs with: the
# uv-managed one for $PYTHON_VERSION (any, when unset). setup-python's
# python-version and deps steps both use it, so the version it reports is
# the one the environment runs.
# Usage: py=$(py_pm_python MANAGER)
py_pm_python() {
	local manager="${1:?py_pm_python: manager required}"
	manager="$(py_pm_validate "$manager")" || return $?
	if [[ "$manager" == uv ]]; then
		echo "py_pm_python: uv finds its interpreter with uv python find" >&2
		return 2
	fi
	_py_pm_python ${PYTHON_VERSION:+"$PYTHON_VERSION"}
}

# Print an interpreter's full version (3.12.9).
# Usage: py_pm_python_version PYTHON
py_pm_python_version() {
	_py_pm_python_version "${1:?py_pm_python_version: interpreter required}"
}

# Internal: install MANAGER (pipenv or poetry) from its hash-locked
# requirements into tools/<manager>-<sha256 of the lock> and set PY_PM_TOOL
# to its executable. A tool directory is reused only when its install
# finished for this exact lock. Both tools run on Python 3.11 or newer; an
# older project interpreter gets a uv-managed 3.12 for the tool.
# Usage: _py_pm_tool MANAGER PROJECT_PYTHON
_py_pm_tool() {
	local manager="$1" project_py="$2" req sum tool py marker
	req="$(_py_pm_requirements "$manager")"
	sum="$(_py_pm_sha256 <"$req")" || return 1
	_py_pm_state_ok || return 1
	tool="${LGTM_CI_PYTHON_PM_HOME:?}/tools/${manager}-${sum}"
	marker="${tool}/.lgtm-ci-installed"
	# An existing tool directory and marker are reused only as real
	# directory and file, never through a symlink.
	if [[ -L "$tool" ]] || { [[ -e "$tool" ]] && ! _py_pm_real_dir "$tool"; } ||
		[[ -L "$marker" || (-e "$marker" && ! -f "$marker") ]]; then
		printf '::error title=Untrusted %s state::%q is not a %s install lgtm-ci made (a symlink or not a real directory); refusing to use it\n' "$_PY_PM_NAME" "$tool" "$_PY_PM_NAME" >&2
		return 1
	fi
	if [[ "$(cat "$marker" 2>/dev/null)" != "$sum" ]]; then
		py="$project_py"
		if ! "$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' </dev/null; then
			uv python install 3.12 >&2 || return 1
			py="$(_py_pm_python 3.12)" || return 1
		fi
		echo "Installing ${manager} $(py_pm_tool_version "$manager") from its hash-locked requirements..."
		rm -rf "$tool"
		uv venv --quiet --no-config --clear --python "$py" "$tool" || return 1
		# verified-by: --require-hashes checks every wheel against the sha256 committed in requirements.txt
		uv pip install --quiet --no-config --python "$(_py_pm_venv_exe "$tool" python)" \
			--require-hashes --only-binary :all: -r "$req" || return 1
		printf '%s\n' "$sum" >"${tool}/.lgtm-ci-installed"
	fi
	# Only now that the venv exists: Windows venvs use Scripts/, not bin/.
	PY_PM_TOOL="$(_py_pm_venv_exe "$tool" "$manager")"
	if ! _py_pm_real_dir "${PY_PM_TOOL%/*}" || [[ -L "$PY_PM_TOOL" || ! -f "$PY_PM_TOOL" || ! -x "$PY_PM_TOOL" ]]; then
		echo "::error title=${_PY_PM_NAME} missing::The hash-locked install left no ${manager} executable in ${tool}" >&2
		return 1
	fi
}

# Internal: run pipenv for the project at $PWD with the fixed environment
# described at the top of this file.
_py_pm_pipenv() {
	local dir="${LGTM_CI_PYTHON_PM_HOME:?}/pipenv" sub name unset=()
	for sub in "$dir" "$dir/virtualenv"; do
		[[ -L "$sub" || -e "$sub" ]] || mkdir "$sub" || return 1
		if ! _py_pm_real_dir "$sub"; then
			printf '::error title=Untrusted Pipenv state::%q is not a real directory inside the job directory\n' "$sub" >&2
			return 1
		fi
	done
	# virtualenv needs no config. Never read a planted file or link.
	if [[ -L "$dir/virtualenv.ini" || -e "$dir/virtualenv.ini" ]]; then
		echo "::error title=Untrusted Pipenv state::Unexpected virtualenv.ini in the job directory" >&2
		return 1
	fi
	for name in $(compgen -e); do
		if [[ "$name" == VIRTUALENV_* ]]; then
			unset+=(-u "$name")
		fi
	done
	env -u VIRTUAL_ENV -u PIPENV_SYSTEM -u PIPENV_ACTIVE -u PIPENV_PYTHON \
		-u PIPENV_CUSTOM_VENV_NAME ${unset[@]+"${unset[@]}"} \
		PIPENV_DONT_LOAD_ENV=1 PIPENV_IGNORE_VIRTUALENVS=1 PIPENV_NOSPIN=1 \
		PIPENV_YES=1 PIPENV_VENV_IN_PROJECT=0 PIPENV_PIPFILE="${PWD}/Pipfile" \
		VIRTUALENV_APP_DATA="$dir/virtualenv" VIRTUALENV_CONFIG_FILE="$dir/virtualenv.ini" \
		WORKON_HOME="${LGTM_CI_PYTHON_PM_HOME:?}/venvs" \
		PIP_CACHE_DIR="${PY_PM_CACHE:?}/pip" PIPENV_CACHE_DIR="${PY_PM_CACHE:?}/pipenv" \
		"$PY_PM_TOOL" "$@"
}

# Internal: run poetry for the project at $PWD with the fixed environment
# described at the top of this file. Its config and data directories live
# in the job's state directory under poetry/.
_py_pm_poetry() {
	local dir="${LGTM_CI_PYTHON_PM_HOME:?}/poetry" sub name unset=()
	# poetry/ first, then each child inside it: every one a real directory
	# (made when missing), never a symlink or a file, so no Poetry config,
	# data or virtualenv cache is read from or written to elsewhere.
	for sub in "" /config /data /virtualenv; do
		[[ -e "${dir}${sub}" || -L "${dir}${sub}" ]] || mkdir "${dir}${sub}" || true
		if ! _py_pm_real_dir "${dir}${sub}"; then
			printf '::error title=Untrusted Poetry state::%q is a symlink or not a directory lgtm-ci made; refusing to use it\n' "${dir}${sub}" >&2
			return 1
		fi
	done
	for name in $(compgen -e); do
		if [[ "$name" == VIRTUALENV_* ]]; then
			unset+=(-u "$name")
		fi
	done
	env -u VIRTUAL_ENV -u POETRY_ACTIVE ${unset[@]+"${unset[@]}"} \
		POETRY_NO_INTERACTION=1 POETRY_VIRTUALENVS_CREATE=true \
		POETRY_VIRTUALENVS_IN_PROJECT=false \
		POETRY_VIRTUALENVS_OPTIONS_SYSTEM_SITE_PACKAGES=false \
		POETRY_VIRTUALENVS_PATH="${LGTM_CI_PYTHON_PM_HOME}/venvs" \
		POETRY_CONFIG_DIR="${dir}/config" POETRY_DATA_DIR="${dir}/data" \
		POETRY_CACHE_DIR="${PY_PM_CACHE:?}" POETRY_KEYRING_ENABLED=false \
		VIRTUALENV_APP_DATA="${dir}/virtualenv" VIRTUALENV_CONFIG_FILE="${dir}/virtualenv.ini" \
		"$PY_PM_TOOL" --no-plugins --no-ansi --project "$PWD" "$@"
}

# Internal: fail (exit 2) when the project's poetry.toml sets a virtualenv
# option other than always-copy, no-pip and system-site-packages, sets one
# of those to anything but true or false, or cannot be read. It runs on the
# interpreter of the Poetry install (3.11 or newer), before any Poetry
# call. poetry_options.py exits 0 for an acceptable file and 3 (keys on
# stdout, each a Python repr) for a refused one; the exit status decides,
# never the output, which command substitution trims. See the top of this
# file.
_py_pm_poetry_options() {
	[[ -e poetry.toml || -L poetry.toml ]] || return 0
	local py refused rc=0
	py="$(_py_pm_venv_exe "${PY_PM_TOOL%/*/*}" python)"
	refused="$("$py" -I "$PY_PM_POETRY_OPTIONS" "${PWD}/poetry.toml" </dev/null)" || rc=$?
	((rc != 0)) || return 0
	if ((rc != 3)); then
		printf '::error title=Unsupported Poetry virtualenv options::%q cannot be read as TOML; refusing to run Poetry with it\n' "${PWD}/poetry.toml" >&2
		return 2
	fi
	refused="${refused//%/%25}"
	refused="${refused//$'\n'/, }"
	printf '::error title=Unsupported Poetry virtualenv options::%s/poetry.toml sets virtualenvs.options %s; Poetry passes these to virtualenv, where they can put its app data, seed wheels or interpreter in the checkout. lgtm-ci accepts only always-copy, no-pip and system-site-packages there, each true or false: remove the others\n' "$PWD" "$refused" >&2
	return 2
}

# Internal: set PY_PM_CACHE to the manager's cache directory, made with
# pip/ and pipenv/ (pipenv) or artifacts/ and cache/ (poetry) inside. A
# symlink at any of them fails closed, so a planted link cannot send
# downloads, a cache restore or a later cache save elsewhere.
# setup-python.sh's pm-cache step runs it before the restore.
# Usage: _py_pm_cache MANAGER
_py_pm_cache() {
	local dir sub subs=(/pip /pipenv)
	_PY_PM_NAME="$(_py_pm_display "$1")"
	dir="$(py_pm_cache_dir "$1")" || return 1
	[[ "$1" != poetry ]] || subs=(/artifacts /cache)
	for sub in "" "${subs[@]}"; do
		if [[ -L "${dir}${sub}" ]] || ! mkdir -p "${dir}${sub}"; then
			printf '::error title=Untrusted %s cache::%q is a symlink or cannot be created; refusing to use it\n' "$_PY_PM_NAME" "${dir}${sub}" >&2
			return 1
		fi
	done
	PY_PM_CACHE="$dir"
}

# Internal: fail when $PWD/.venv is a file or symlink. Pipenv reads a
# path or a name from a .venv file even with PIPENV_VENV_IN_PROJECT=0 and
# would build the environment wherever it points.
_py_pm_reject_venv_pointer() {
	if [[ -L .venv || (-e .venv && ! -d .venv) ]]; then
		echo "::error title=Project .venv pointer::${PWD}/.venv is a file or symlink, which Pipenv follows to choose the environment. lgtm-ci keeps Pipenv environments in its own job directory; remove .venv from the checkout." >&2
		return 2
	fi
}

# Internal: before --venv can follow a new .venv, verify Pipenv's
# ownership records and print the redirect identity. With that identity
# and the checked environment, remove only the same file.
_py_pm_pipenv_redirect() {
	local py
	_py_pm_state_ok || return 1
	py="$(_py_pm_venv_exe "${PY_PM_TOOL%/*/*}" python)"
	if ! "$py" -I "$PY_PM_PIPENV_REDIRECT" "$LGTM_CI_PYTHON_PM_HOME/venvs" "$@" </dev/null; then
		echo "::error title=Untrusted Pipenv redirect::Cannot verify or remove the .venv file created during pipenv sync; refusing to use it" >&2
		return 1
	fi
}

# Internal: print VENV's physical path when it is a real directory
# directly under the job's venvs/ (no symlink on the way, venvs/ itself
# included) whose bin/ (Scripts/) is a real directory inside it, else fail
# naming it. Files in bin/, such as python linking to the interpreter, are
# not checked.
# Usage: _py_pm_owned_venv VENV
_py_pm_owned_venv() {
	local venv="$1" root="${LGTM_CI_PYTHON_PM_HOME:?}/venvs" real bin
	_py_pm_state_ok || return 1
	if [[ -n "$venv" && -d "$venv" && ! -L "$venv" ]]; then
		real="$(cd "$venv" && pwd -P)" || return 1
		if [[ "$real" == "${root}/"* && "${real#"${root}/"}" != */* ]] && _py_pm_real_dir "$real"; then
			bin="$(py_pm_venv_bin "$real")"
			if _py_pm_real_dir "$bin"; then
				printf '%s\n' "$real"
				return 0
			fi
			printf '::error title=%s environment outside the job directory::%q is not a real directory inside %q (a symlink or missing); refusing to use it\n' "$_PY_PM_NAME" "$bin" "$real" >&2
			return 1
		fi
	fi
	printf '::error title=%s environment outside the job directory::%q is not an environment lgtm-ci created under %s; refusing to use it\n' "$_PY_PM_NAME" "$venv" "$root" >&2
	return 1
}

# Internal: the projects/ record of MANAGER's environment for project
# directory DIR. The manager is part of the name, so a lookup for one
# manager never finds another's environment.
# Usage: _py_pm_record MANAGER DIR
_py_pm_record() {
	printf '%s/projects/%s-%s\n' "${LGTM_CI_PYTHON_PM_HOME:?}" "$1" "$(printf '%s' "$2" | _py_pm_sha256)"
}

# Install the project's locked dependencies at $PWD and set PY_PM_VENV to
# the environment they went into. Not for uv (see the top of this file).
# Each EXTRA is one extra of the project to install as well (poetry only;
# py_pm_extras builds the list). The names are checked here again, before
# any download, and a pipenv install with one returns 2.
# Usage: py_pm_install MANAGER [EXTRA...]
py_pm_install() {
	local manager="${1:?py_pm_install: manager required}" py want got venv record tmp extra
	local label="poetry sync" had_dir=false redirect="" sync_failed=false
	local -a extras=("${@:2}") sync_args=()
	case "$manager" in
	pipenv | poetry)
		_PY_PM_NAME="$(_py_pm_display "$manager")"
		_py_pm_extras_ok "$manager" ${extras[@]+"${extras[@]}"} || return $?
		py_pm_require "$manager" || return $?
		if [[ "$manager" == pipenv ]]; then
			_py_pm_reject_venv_pointer || return $?
			[[ ! -d .venv ]] || had_dir=true
		fi
		_py_pm_home || return 1
		_py_pm_cache "$manager" || return 1
		py="$(py_pm_python "$manager")" || return 1
		_py_pm_tool "$manager" "$py" || return 1
		if [[ "$manager" == pipenv ]]; then
			echo "Checking Pipfile.lock against Pipfile with pipenv verify..."
			_py_pm_reject_venv_pointer || return $?
			_py_pm_pipenv verify || return 1
			_py_pm_reject_venv_pointer || return $?
			echo "Installing dependencies with pipenv sync --dev..."
			_py_pm_pipenv sync --dev --python "$py" || sync_failed=true
			# Pipenv 2026.19 can create the redirect even if a later
			# dependency fails. Never let --venv follow an unknown file.
			# A directory made by a dependency's build is not a redirect.
			if [[ "$had_dir" == true ]]; then
				_py_pm_reject_venv_pointer || return $?
			elif [[ -L .venv || (-e .venv && ! -d .venv) ]]; then
				redirect="$(_py_pm_pipenv_redirect)" || return 1
			fi
			[[ "$sync_failed" == false || -n "$redirect" ]] || return 1
			venv="$(_py_pm_pipenv --venv)" || return 1
		else
			_py_pm_poetry_options || return $?
			# env use first, so neither check nor sync makes an environment
			# with whatever interpreter Poetry would find on its own.
			_py_pm_poetry env use "$py" || return 1
			echo "Checking poetry.lock against pyproject.toml with poetry check --lock..."
			_py_pm_poetry check --lock || return 1
			# One --extras per name, each its own array element.
			for extra in ${extras[@]+"${extras[@]}"}; do
				sync_args+=(--extras "$extra")
			done
			((${#sync_args[@]} == 0)) || label+=" ${sync_args[*]}"
			echo "Installing dependencies with ${label}..."
			_py_pm_poetry sync ${sync_args[@]+"${sync_args[@]}"} || return 1
			venv="$(_py_pm_poetry env info --path)" || return 1
		fi
		venv="$(_py_pm_owned_venv "$venv")" || return 1
		if [[ -n "$redirect" ]]; then
			_py_pm_pipenv_redirect "$redirect" "$venv" || return 1
			[[ "$sync_failed" == false ]] || return 1
		elif [[ "$manager" == pipenv ]]; then
			_py_pm_reject_venv_pointer || return $?
		fi
		PY_PM_VENV="$venv"
		want="$(_py_pm_python_version "$py")" || return 1
		got="$(_py_pm_python_version "$(_py_pm_venv_exe "$PY_PM_VENV" python)")" || return 1
		if [[ "$want" != "$got" ]]; then
			echo "::error title=${_PY_PM_NAME} interpreter mismatch::The ${_PY_PM_NAME} environment runs Python ${got}, not the requested ${want} (${py})" >&2
			return 1
		fi
		_py_pm_state_ok || return 1
		record="$(_py_pm_record "$manager" "$(pwd -P)")" || return 1
		if [[ -L "$record" || (-e "$record" && ! -f "$record") ]]; then
			printf '::error title=Untrusted %s state::%q is not a record lgtm-ci wrote; refusing to use it\n' "$_PY_PM_NAME" "$record" >&2
			return 1
		fi
		# A fresh temporary file, so nothing planted at a fixed name is
		# followed.
		tmp="$(umask 077 && mktemp "${record%/*}/.record.XXXXXXXX")" || return 1
		printf '%s\n' "$PY_PM_VENV" >"$tmp" && mv -f "$tmp" "$record"
		;;
	uv)
		echo "py_pm_install: uv installs through setup-python.sh's deps step" >&2
		return 2
		;;
	*)
		py_pm_validate "$manager" >/dev/null || return $?
		;;
	esac
}

# Print the environment setup-python made for the project at $PWD: the
# nearest directory upwards with a Pipfile (pipenv) or pyproject.toml
# (poetry), as the manager finds it, looked up
# in the job's projects/ records. $VIRTUAL_ENV is never consulted, so
# another project's or an unrelated venv cannot stand in.
# Usage: venv=$(py_pm_venv MANAGER)
py_pm_venv() {
	local manager="${1:?py_pm_venv: manager required}" dir record marker=Pipfile
	manager="$(py_pm_validate "$manager")" || return $?
	if [[ "$manager" == uv ]]; then
		echo "py_pm_venv: uv runs through uv run --frozen and has no environment here" >&2
		return 2
	fi
	local hint="run setup-python with package-manager: ${manager} and this working-directory first"
	if [[ -z "${LGTM_CI_PYTHON_PM_HOME:-}" ]]; then
		echo "::error title=No Python environment::No ${manager} environment found; ${hint}" >&2
		return 1
	fi
	_PY_PM_NAME="$(_py_pm_display "$manager")"
	[[ "$manager" != poetry ]] || marker=pyproject.toml
	_py_pm_home || return 1
	dir="$(pwd -P)"
	while [[ ! -f "${dir}/${marker}" ]]; do
		if [[ -z "$dir" || "$dir" == / ]]; then
			echo "::error title=No Python environment::No ${marker} in $(pwd -P) or above; ${hint}" >&2
			return 1
		fi
		dir="${dir%/*}"
		dir="${dir:-/}"
	done
	_py_pm_state_ok || return 1
	record="$(_py_pm_record "$manager" "$dir")" || return 1
	if [[ ! -f "$record" || -L "$record" ]]; then
		echo "::error title=No Python environment::No ${manager} environment for ${dir}; ${hint}" >&2
		return 1
	fi
	_py_pm_owned_venv "$(cat "$record")"
}

# Run an executable installed in the project environment, keeping its exit
# status. uv goes through `uv run --frozen`; other managers run the file in
# the venv directly, so no manager re-reads .env or re-resolves anything.
# Usage: py_pm_exec MANAGER BIN [ARGS...]
py_pm_exec() {
	local manager="${1:?py_pm_exec: manager required}" bin="${2:?py_pm_exec: binary required}"
	shift 2
	local venv exe
	py_pm_validate "$manager" >/dev/null || return $?
	if [[ "$manager" == uv ]]; then
		uv run --frozen "$bin" "$@"
		return
	fi
	venv="$(py_pm_venv "$manager")" || return 1
	exe="$(_py_pm_venv_exe "$venv" "$bin")"
	if [[ ! -x "$exe" ]]; then
		echo "::error title=Missing executable::${bin} is not installed in the ${manager} environment (${venv}); add it to the lockfile" >&2
		return 127
	fi
	VIRTUAL_ENV="$venv" PATH="${exe%/*}:${PATH}" "$exe" "$@"
}

# Check whether a module is importable in the project environment. Returns
# 0 when present, 1 when absent, 2 on a contract violation.
# Usage: py_pm_has MANAGER MODULE
py_pm_has() {
	local manager="${1:?py_pm_has: manager required}" module="${2:?py_pm_has: module required}" venv
	if [[ ! "$module" =~ ^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$ ]]; then
		echo "py_pm_has: not a module name: $module" >&2
		return 2
	fi
	py_pm_validate "$manager" >/dev/null || return $?
	if [[ "$manager" == uv ]]; then
		uv run --frozen python -c "import ${module}" 2>/dev/null
		return
	fi
	venv="$(py_pm_venv "$manager")" || return 2
	"$(_py_pm_venv_exe "$venv" python)" -I -c \
		'import importlib.util, sys; sys.exit(importlib.util.find_spec(sys.argv[1]) is None)' \
		"$module" </dev/null 2>/dev/null
}
