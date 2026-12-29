#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Recording stubs of uv, a Python interpreter, Pipenv and Poetry
# for the scripts/ci/lib/python/pm.sh tests (#1972)
#
# python_pm_stubs writes into BATS_TEST_TMPDIR/bin:
#   uv      records "$*" to mock_calls_uv. `python find` prints the fake
#           interpreter; `venv DIR` makes DIR/bin/python (DIR/Scripts/
#           python.exe with FAKE_WINDOWS=1, as uv does on Windows);
#           `pip install` records the requirements' pipenv or poetry pin
#           to mock_calls_<tool>_pin and drops that tool's stub next to the
#           --python it targets (pipenv.exe beside python.exe); `run`
#           exits MOCK_UV_RUN_EXIT.
#   python  (fakepython) answers pm.sh's probes: its version is
#           FAKE_PY_VERSION (FAKE_VENV_VERSION inside a project venv), it is
#           older than 3.11 when FAKE_PY_OLD=1, and it finds the modules
#           listed in FAKE_MODULES. The poetry.toml and Pipenv redirect
#           checks run on the real python3 found before the stubs went
#           on PATH (PYTHON_PM_REAL_PYTHON).
#   pipenv  records "$*" and the environment pm.sh fixes to
#           mock_calls_pipenv, and its own path to mock_calls_pipenv_exe;
#           `verify` exits MOCK_VERIFY_EXIT; `sync` and `--venv` make the
#           project venv WORKON_HOME/<project dir name>-abc with python and
#           a pytest that records its arguments to mock_calls_venv_pytest
#           and exits MOCK_PYTEST_EXIT; `--venv` prints it, or
#           MOCK_PIPENV_VENV when set. MOCK_REDIRECT simulates a .venv
#           left by sync, including failures and unexpected replacements.
#   poetry  records "$*", the POETRY_* environment pm.sh fixes and every
#           VIRTUALENV_* variable it sees to mock_calls_poetry, and each
#           argument as <arg> on the call's line of mock_calls_poetry_argv,
#           so a test can tell two arguments from one holding a space;
#           `check` exits MOCK_CHECK_EXIT; `sync` (with or without
#           `--extras`) and
#           `env info` make the project venv
#           POETRY_VIRTUALENVS_PATH/<project dir name>-abc-py3.12 (the same
#           python and pytest as Pipenv's); `env info --path` prints it, or
#           MOCK_POETRY_VENV when set.
# Nothing here touches the network or a real package manager.
#
# Usage: load "../../../helpers/python_pm_stubs"; python_pm_stubs

python_pm_stubs() {
	local bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$bin"
	if [[ -z "${PYTHON_PM_REAL_PYTHON:-}" ]]; then
		PYTHON_PM_REAL_PYTHON="$(command -v python3)"
		export PYTHON_PM_REAL_PYTHON
	fi
	export PYTHON_PM_FAKEPY="${bin}/fakepython"
	export PYTHON_PM_CALLS="${BATS_TEST_TMPDIR}/mock_calls"
	: >"${PYTHON_PM_CALLS}_uv"
	: >"${PYTHON_PM_CALLS}_pipenv"
	: >"${PYTHON_PM_CALLS}_pipenv_exe"
	: >"${PYTHON_PM_CALLS}_pipenv_pin"
	: >"${PYTHON_PM_CALLS}_poetry"
	: >"${PYTHON_PM_CALLS}_poetry_argv"
	: >"${PYTHON_PM_CALLS}_poetry_pin"

	cat >"$PYTHON_PM_FAKEPY" <<'PY'
#!/usr/bin/env bash
case "${2:-}" in
*/poetry_options.py | */pipenv_redirect.py) exec "${PYTHON_PM_REAL_PYTHON:?}" "$@" ;;
esac
version="${FAKE_PY_VERSION:-3.12.9}"
[[ "$0" != */venvs/* ]] || version="${FAKE_VENV_VERSION:-$version}"
case "${3:-}" in
*python_version*) echo "$version" ;;
*version_info*) exit "${FAKE_PY_OLD:-0}" ;;
*find_spec*) [[ " ${FAKE_MODULES:-} " == *" ${4:-} "* ]] ;;
esac
PY

	cat >"${bin}/pipenv-stub" <<'PIPENV'
#!/usr/bin/env bash
{
	echo "$*"
	echo "  env DONT_LOAD_ENV=${PIPENV_DONT_LOAD_ENV:-} IGNORE_VIRTUALENVS=${PIPENV_IGNORE_VIRTUALENVS:-} NOSPIN=${PIPENV_NOSPIN:-} VENV_IN_PROJECT=${PIPENV_VENV_IN_PROJECT:-} SYSTEM=${PIPENV_SYSTEM:-} VIRTUAL_ENV=${VIRTUAL_ENV:-}"
	echo "  env PIPFILE=${PIPENV_PIPFILE:-} WORKON_HOME=${WORKON_HOME:-}"
	echo "  env PIP_CACHE_DIR=${PIP_CACHE_DIR:-} PIPENV_CACHE_DIR=${PIPENV_CACHE_DIR:-}"
	printf '  env'
	env | grep '^VIRTUALENV_' | LC_ALL=C sort | sed 's/^/ /' | tr -d '\n'
	printf '\n'
} >>"${PYTHON_PM_CALLS}_pipenv"
echo "$0" >>"${PYTHON_PM_CALLS}_pipenv_exe"
project="${PIPENV_PIPFILE%/Pipfile}"
venv="${WORKON_HOME}/${project##*/}-abc"
make_venv() {
	mkdir -p "${venv}/bin"
	cp "$PYTHON_PM_FAKEPY" "${venv}/bin/python"
	printf '#!/usr/bin/env bash\necho "$*" >"${PYTHON_PM_CALLS}_venv_pytest"\necho "venv=$VIRTUAL_ENV"\nexit "${MOCK_PYTEST_EXIT:-0}"\n' >"${venv}/bin/pytest"
	chmod +x "${venv}/bin/pytest"
}
case "${1:-}" in
verify) exit "${MOCK_VERIFY_EXIT:-0}" ;;
sync)
	make_venv
	[[ -n "${MOCK_REDIRECT:-}" ]] || exit 0
	if [[ "$MOCK_REDIRECT" == directory ]]; then
		mkdir .venv && touch .venv/keep
		exit $?
	fi
	if [[ "$MOCK_REDIRECT" == symlink ]]; then
		ln -s "$MOCK_OUTSIDE" .venv
		exit $?
	fi
	target="$venv"
	[[ "$MOCK_REDIRECT" != outside ]] || target="$MOCK_OUTSIDE"
	[[ "$MOCK_REDIRECT" != other ]] || project="$project/other"
	printf '%s' "$project" >"$venv/.project"
	printf '%s\n' "$target" >.venv
	[[ "$MOCK_REDIRECT" != extra ]] || printf '\n' >>.venv
	cp .venv "${PYTHON_PM_CALLS}_redirect"
	rm -f "$venv/.pipenv-redirect"
	[[ "$MOCK_REDIRECT" != unrecorded ]] || exit 0
	"$PYTHON_PM_REAL_PYTHON" -I -c 'import os; s = os.lstat(".venv"); print(f"{s.st_dev}:{s.st_ino}:{s.st_mtime_ns}", end="")' >"$venv/.pipenv-redirect"
	[[ "$MOCK_REDIRECT" != failed ]] || exit 1
	;;
--venv)
	if [[ "${MOCK_REDIRECT:-}" == replaced ]]; then
		mv .venv .venv.old
		cp .venv.old .venv
	fi
	make_venv
	echo "${MOCK_PIPENV_VENV:-$venv}"
	;;
esac
PIPENV

	cat >"${bin}/poetry-stub" <<'POETRY'
#!/usr/bin/env bash
{
	echo "$*"
	echo "  env NO_INTERACTION=${POETRY_NO_INTERACTION:-} CREATE=${POETRY_VIRTUALENVS_CREATE:-} IN_PROJECT=${POETRY_VIRTUALENVS_IN_PROJECT:-} SYSTEM_SITE=${POETRY_VIRTUALENVS_OPTIONS_SYSTEM_SITE_PACKAGES:-} KEYRING=${POETRY_KEYRING_ENABLED:-} VIRTUAL_ENV=${VIRTUAL_ENV:-}"
	echo "  env VIRTUALENVS_PATH=${POETRY_VIRTUALENVS_PATH:-} CACHE_DIR=${POETRY_CACHE_DIR:-}"
	echo "  env CONFIG_DIR=${POETRY_CONFIG_DIR:-} DATA_DIR=${POETRY_DATA_DIR:-}"
	printf '  env'
	env | grep '^VIRTUALENV_' | LC_ALL=C sort | sed 's/^/ /' | tr -d '\n'
	printf '\n'
} >>"${PYTHON_PM_CALLS}_poetry"
{
	printf '<%s>' "$@"
	printf '\n'
} >>"${PYTHON_PM_CALLS}_poetry_argv"
project=""
args=()
while [[ $# -gt 0 ]]; do
	case "$1" in
	--project) project="$2" && shift ;;
	--no-plugins | --no-ansi) ;;
	*) args+=("$1") ;;
	esac
	shift
done
venv="${POETRY_VIRTUALENVS_PATH}/${project##*/}-abc-py3.12"
make_venv() {
	mkdir -p "${venv}/bin"
	cp "$PYTHON_PM_FAKEPY" "${venv}/bin/python"
	printf '#!/usr/bin/env bash\necho "$*" >"${PYTHON_PM_CALLS}_venv_pytest"\necho "venv=$VIRTUAL_ENV"\nexit "${MOCK_PYTEST_EXIT:-0}"\n' >"${venv}/bin/pytest"
	chmod +x "${venv}/bin/pytest"
}
case "${args[*]}" in
"check --lock") exit "${MOCK_CHECK_EXIT:-0}" ;;
sync | "sync --extras "*) make_venv ;;
"env info --path")
	make_venv
	echo "${MOCK_POETRY_VENV:-$venv}"
	;;
esac
POETRY

	cat >"${bin}/uv" <<'UV'
#!/usr/bin/env bash
echo "$*" >>"${PYTHON_PM_CALLS}_uv"
case "$1 ${2:-}" in
"--version "*) echo "uv 0.14.0" ;;
"python find") echo "$PYTHON_PM_FAKEPY" ;;
"run "*) exit "${MOCK_UV_RUN_EXIT:-0}" ;;
"venv "*)
	if [[ "${FAKE_WINDOWS:-}" == 1 ]]; then
		mkdir -p "${!#}/Scripts"
		cp "$PYTHON_PM_FAKEPY" "${!#}/Scripts/python.exe"
	else
		mkdir -p "${!#}/bin"
		cp "$PYTHON_PM_FAKEPY" "${!#}/bin/python"
	fi
	;;
"pip install")
	req="${!#}"
	tool=pipenv
	grep -q '^poetry==' "$req" && tool=poetry
	grep -m1 "^${tool}==" "$req" >>"${PYTHON_PM_CALLS}_${tool}_pin"
	while [[ $# -gt 0 && "$1" != --python ]]; do shift; done
	exe="$tool"
	[[ "$2" != *.exe ]] || exe="${tool}.exe"
	cp "${PYTHON_PM_FAKEPY%/*}/${tool}-stub" "${2%/*}/${exe}"
	;;
esac
exit 0
UV
	chmod +x "$PYTHON_PM_FAKEPY" "${bin}/pipenv-stub" "${bin}/poetry-stub" "${bin}/uv"
	if [[ ":$PATH:" != *":${bin}:"* ]]; then
		export PATH="${bin}:$PATH"
	fi
}

# Print the recorded calls of one stub (uv, pipenv, pipenv_exe, pipenv_pin,
# poetry, poetry_argv, poetry_pin).
python_pm_calls() {
	cat "${PYTHON_PM_CALLS}_$1"
}
