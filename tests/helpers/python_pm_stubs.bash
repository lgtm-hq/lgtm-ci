#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Recording stubs of uv, a Python interpreter and Pipenv for the
# scripts/ci/lib/python/pm.sh tests (#1972)
#
# python_pm_stubs writes into BATS_TEST_TMPDIR/bin:
#   uv      records "$*" to mock_calls_uv. `python find` prints the fake
#           interpreter; `venv DIR` makes DIR/bin/python; `pip install` drops
#           the Pipenv stub into the venv it targets; `run` exits
#           MOCK_UV_RUN_EXIT.
#   python  (fakepython) answers pm.sh's probes: its version is
#           FAKE_PY_VERSION (FAKE_VENV_VERSION inside a project venv), it is
#           older than 3.11 when FAKE_PY_OLD=1, and it finds the modules
#           listed in FAKE_MODULES.
#   pipenv  records "$*" and the environment pm.sh fixes to
#           mock_calls_pipenv; `verify` exits MOCK_VERIFY_EXIT; `--venv`
#           makes and prints a project venv under WORKON_HOME.
# Nothing here touches the network or a real package manager.
#
# Usage: load "../../../helpers/python_pm_stubs"; python_pm_stubs

python_pm_stubs() {
	local bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$bin"
	export PYTHON_PM_FAKEPY="${bin}/fakepython"
	export PYTHON_PM_CALLS="${BATS_TEST_TMPDIR}/mock_calls"
	: >"${PYTHON_PM_CALLS}_uv"
	: >"${PYTHON_PM_CALLS}_pipenv"

	cat >"$PYTHON_PM_FAKEPY" <<'PY'
#!/usr/bin/env bash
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
} >>"${PYTHON_PM_CALLS}_pipenv"
case "${1:-}" in
verify) exit "${MOCK_VERIFY_EXIT:-0}" ;;
--venv)
	mkdir -p "${WORKON_HOME}/project-abc/bin"
	cp "$PYTHON_PM_FAKEPY" "${WORKON_HOME}/project-abc/bin/python"
	echo "${WORKON_HOME}/project-abc"
	;;
esac
PIPENV

	cat >"${bin}/uv" <<'UV'
#!/usr/bin/env bash
echo "$*" >>"${PYTHON_PM_CALLS}_uv"
case "$1 ${2:-}" in
"--version "*) echo "uv 0.14.0" ;;
"python find") echo "$PYTHON_PM_FAKEPY" ;;
"run "*) exit "${MOCK_UV_RUN_EXIT:-0}" ;;
"venv "*)
	mkdir -p "${!#}/bin"
	cp "$PYTHON_PM_FAKEPY" "${!#}/bin/python"
	;;
"pip install")
	while [[ $# -gt 0 && "$1" != --python ]]; do shift; done
	cp "${PYTHON_PM_FAKEPY%/*}/pipenv-stub" "${2%/*}/pipenv"
	;;
esac
exit 0
UV
	chmod +x "$PYTHON_PM_FAKEPY" "${bin}/pipenv-stub" "${bin}/uv"
	if [[ ":$PATH:" != *":${bin}:"* ]]; then
		export PATH="${bin}:$PATH"
	fi
}

# Print the recorded calls of one stub (uv or pipenv).
python_pm_calls() {
	cat "${PYTHON_PM_CALLS}_$1"
}
