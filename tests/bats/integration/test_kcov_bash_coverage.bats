#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Detect silent coverage loss after Bash ANSI-C quoted xtrace output.

load "../../helpers/common"

setup() {
	setup_temp_dir
	command -v kcov >/dev/null 2>&1 || skip "kcov is not installed"
}

teardown() {
	teardown_temp_dir
}

@test "kcov: covers code after ANSI-C quoted strings with escaped apostrophes" {
	local probe="$BATS_TEST_TMPDIR/probe.sh"
	cat >"$probe" <<'EOF'
#!/usr/bin/env bash
# Bash 5.3 traces this like Bats 1.14's saved_traps=$(trap -p INT ERR DEBUG).
saved_traps=$(printf "line\n\047quoted\047")
printf 'after ANSI-C quote\n'
printf 'still covered\n'
EOF

	# Isolate this collector from an outer coverage run's injected preamble
	# and trace FD. The fixture still uses the runner's actual Bash version.
	run env -u BASH_ENV -u BASH_XTRACEFD -u LD_PRELOAD -u KCOV_BASH_USE_DEBUG_TRAP \
		timeout --kill-after=2s 30s kcov --cobertura \
		--include-path="$probe" "$BATS_TEST_TMPDIR/coverage" "$probe"
	assert_success
	assert_output --partial 'after ANSI-C quote'
	assert_output --partial 'still covered'

	# Test execution can succeed even when kcov silently discards these hits.
	run python3 - "$BATS_TEST_TMPDIR/coverage/cov.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
lines = {int(line.attrib["number"]): int(line.attrib["hits"])
         for line in root.findall(".//class/lines/line")}
for number in (4, 5):
    assert lines.get(number, 0) > 0, f"executed line {number} lost coverage: {lines}"
PY
	assert_success
}

@test "kcov: the list measures those scripts alone, also one that no test ran (#2178)" {
	mkdir -p "$BATS_TEST_TMPDIR/checkout/lib"
	cd "$BATS_TEST_TMPDIR/checkout"
	printf '#!/usr/bin/env bash\nprintf "ran\\n"\n' >lib/a.sh
	printf '#!/usr/bin/env bash\nprintf "never\\n"\n' >lib/unrun.pyramid.sh
	printf '#!/usr/bin/env python3\nprint("sh")\n' >lib/a.sh.py
	printf '# How to share\n' >lib/README.md
	printf '#!/usr/bin/env bash\nbash lib/a.sh\n' >driver.sh
	chmod +x driver.sh
	GITHUB_WORKSPACE="$PWD" COVERAGE_INCLUDE_PATHS=lib python3 -I \
		"$PROJECT_ROOT/scripts/ci/actions/bats_coverage_scope.py" >scope.json
	local -a args=()
	while IFS= read -r arg; do args+=("$arg"); done < <(
		python3 -c 'import json, sys
sys.path.insert(0, sys.argv[1])
import bats_coverage_scope as scopes
print(*scopes.kcov_args(scopes.Scope(**json.load(open("scope.json")))), sep="\n")' \
			"$PROJECT_ROOT/scripts/ci/actions"
	)

	run env -u BASH_ENV -u BASH_XTRACEFD -u LD_PRELOAD -u KCOV_BASH_USE_DEBUG_TRAP \
		timeout --kill-after=2s 30s kcov --cobertura "${args[@]}" out ./driver.sh
	assert_success

	run grep -o 'filename="[^"]*"' out/cov.xml
	assert_line 'filename="a.sh"'
	assert_line 'filename="unrun.pyramid.sh"'
	assert_equal "${#lines[@]}" 2
}

@test "kcov: one comma-separated --include-path measures every listed directory" {
	# Repeated --include-path flags keep only the last one (#1450); the list
	# form run-bats-tests.sh builds must instrument both directories.
	mkdir -p "$BATS_TEST_TMPDIR/a" "$BATS_TEST_TMPDIR/b"
	printf '#!/usr/bin/env bash\nprintf "a ran\\n"\n' >"$BATS_TEST_TMPDIR/a/a.sh"
	printf '#!/usr/bin/env bash\nprintf "b ran\\n"\n' >"$BATS_TEST_TMPDIR/b/b.sh"
	printf '#!/usr/bin/env bash\nbash "%s"\nbash "%s"\n' \
		"$BATS_TEST_TMPDIR/a/a.sh" "$BATS_TEST_TMPDIR/b/b.sh" >"$BATS_TEST_TMPDIR/driver.sh"
	chmod +x "$BATS_TEST_TMPDIR/driver.sh"
	local list="$BATS_TEST_TMPDIR/a,$BATS_TEST_TMPDIR/b"

	run env -u BASH_ENV -u BASH_XTRACEFD -u LD_PRELOAD -u KCOV_BASH_USE_DEBUG_TRAP \
		timeout --kill-after=2s 30s kcov --cobertura \
		--bash-parse-files-in-dir="$list" --include-path="$list" \
		"$BATS_TEST_TMPDIR/coverage" "$BATS_TEST_TMPDIR/driver.sh"
	assert_success
	assert_output --partial 'a ran'
	assert_output --partial 'b ran'

	run python3 - "$BATS_TEST_TMPDIR/coverage/cov.xml" <<'PY'
import sys
import xml.etree.ElementTree as ET

root = ET.parse(sys.argv[1]).getroot()
names = sorted(c.attrib["filename"].rsplit("/", 1)[-1] for c in root.iter("class"))
assert "a.sh" in names and "b.sh" in names, names
PY
	assert_success
}
