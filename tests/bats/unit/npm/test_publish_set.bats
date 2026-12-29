#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Unit tests for scripts/ci/actions/npm/publish-set.sh (#965)
#
# npm is mocked; node is real (package.json fixtures). Call-log assertions
# read the mock's journal file.

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/npm/publish-set.sh"

setup() {
	setup_temp_dir
	save_path
	export PROJECT_ROOT
	export SCRIPT
	export HOME="$BATS_TEST_TMPDIR"
	export NPM_CONFIG_USERCONFIG="$HOME/.npmrc"
	export DOWNLOAD_ATTEMPTS=2
	export CALLS="${BATS_TEST_TMPDIR}/npm_calls.log"
	: >"$CALLS"
	# Deterministic and instant: no real sleeping in tests.
	export RETRY_DELAY=0
	export MAX_DELAY=0
	# Package fixtures: two platform packages and a meta package.
	export PACKAGES_DIR="${BATS_TEST_TMPDIR}/npm-dist"
	mkdir -p "$PACKAGES_DIR/platform-a" "$PACKAGES_DIR/platform-b" "$PACKAGES_DIR/meta"
	printf '{"name":"@lgtm-hq/pkg-platform-a","version":"1.2.3"}\n' >"$PACKAGES_DIR/platform-a/package.json"
	printf '{"name":"@lgtm-hq/pkg-platform-b","version":"1.2.3"}\n' >"$PACKAGES_DIR/platform-b/package.json"
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3"}\n' >"$PACKAGES_DIR/meta/package.json"
}

teardown() {
	restore_path
	teardown_temp_dir
}

# Journal one line per npm invocation: "<verb> <args...>".
make_npm_mock() {
	local case_body="$1"
	local mock_bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$mock_bin"
	cp "$PROJECT_ROOT/tests/fixtures/npm-set/fake-registry.sh" "$mock_bin/curl"
	printf '#!/usr/bin/env bash\nexit 0\n' >"$mock_bin/sleep"
	chmod +x "$mock_bin/curl" "$mock_bin/sleep"
	cat >"${mock_bin}/npm" <<NPMMOCK
#!/usr/bin/env bash
echo "npm [\$PWD] \$*" >> '${CALLS}'
case "\$*" in
${case_body}
	*) echo "npm: unexpected call: \$*" >&2; exit 99;;
esac
NPMMOCK
	chmod +x "${mock_bin}/npm"
	if [[ ":$PATH:" != *":${mock_bin}:"* ]]; then
		export PATH="${mock_bin}:$PATH"
	fi
}

# Mirrors npm's 404 shape: the E404 text must arrive on stderr for the
# script's redirect-order-sensitive capture. Exported so the generated mock
# (a separate bash process) can call it; the E404 test below proves it does.
not_published_reply() {
	echo "npm error code E404" >&2
	echo "npm error 404 Not Found - GET https://registry.npmjs.org/$1" >&2
	exit 1
}
export -f not_published_reply

@test "publish-set: passes bash syntax check" {
	run bash -n "$SCRIPT"
	assert_success
}

@test "publish-set: dry-run publishes every package with --dry-run and never inspects the registry" {
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	: >"$output_file"
	export GITHUB_OUTPUT="$output_file"
	export ORDER='["platform-a", "platform-b", "meta"]'
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice; exit 0";;
			*view*|*dist-tag*) echo "unexpected registry read in dry-run" >&2; exit 99;;
	'

	run bash "$SCRIPT"
	assert_success
	run grep -c "publish --access" "$CALLS"
	assert_output 3
	# Order matters: platform packages first, meta package last (the mock
	# journals $PWD, since publish args never name the package directory).
	run awk '/\/platform-a/{a=NR} /\/platform-b/{b=NR} /\/meta/{m=NR} END{exit !(a && b && m && a < b && b < m)}' "$CALLS"
	assert_success
	refute_output --partial "Skipping"
	# No registry read of any kind: not the pre-check, not dist-tag, not the
	# post-publish integrity lookup (the mock's journal is the proof).
	run grep -Ec "] view|] dist-tag|^GET " "$CALLS"
	assert_output 0
	# Without a registry read the recorded integrity is null, never a guess,
	# and a rehearsal is reported as dry-run, never as published.
	run grep -c '"integrity":null' "$output_file"
	assert_output 1
	run grep -o '"status":"dry-run"' "$output_file"
	assert_line --index 2 '"status":"dry-run"'
	run grep -F '"status":"published"' "$output_file"
	assert_failure
	run grep -F '"integrity":"' "$output_file"
	assert_failure
}

@test "publish-set: an order that resolves to no packages fails instead of publishing nothing" {
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	: >"$output_file"
	export GITHUB_OUTPUT="$output_file"
	make_npm_mock '*) echo "unexpected npm call" >&2; exit 99;;'

	export ORDER='[]'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "resolved to no packages"

	export ORDER='  ,  '
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "resolved to no packages"

	run grep -c "" "$CALLS"
	assert_output 0
	run grep -F "published=" "$output_file"
	assert_failure
}

@test "publish-set: comma-separated order works and bad entries fail loudly" {
	export ORDER="platform-a, meta"
	make_npm_mock '
			*publish*--dry-run*) exit 0;;
			*view*|*dist-tag*) exit 99;;
	'
	run bash "$SCRIPT"
	assert_success
	run grep -c "publish --access" "$CALLS"
	assert_output 2

	export ORDER="platform-a missing-pkg"
	make_npm_mock '*publish*) exit 0;;'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "missing-pkg/package.json not found"
}

@test "publish-set: live rerun skips published packages and reconciles without a write when the tag already matches" {
	export ORDER='["platform-a", "meta"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) exit 0;;
			*@lgtm-hq/pkg@1.2.3*version*) exit 0;;
			*dist-tag\ ls*platform-a*) echo "latest: 1.2.3";;
			*dist-tag\ ls*@lgtm-hq/pkg*) echo "latest: 1.2.3";;
			*dist-tag\ add*) echo "unexpected dist-tag write" >&2; exit 99;;
			*publish*) echo "unexpected publish" >&2; exit 99;;
			*view*dist.integrity*) echo sha512-integrity-skipped;;
	'

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "Skipping @lgtm-hq/pkg-platform-a@1.2.3"
	assert_output --partial "nothing to reconcile"
	run grep -c "] dist-tag add" "$CALLS"
	assert_output 0
	run grep -c "publish --access" "$CALLS"
	assert_output 0
	refute_output --partial "npm error"
}

@test "publish-set: conflict is an idempotent success and reconciles the tag with a write" {
	export ORDER='["platform-a"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) not_published_reply @lgtm-hq/pkg-platform-a;;
			*dist-tag\ ls*) echo "latest: 1.0.0";;
			*dist-tag\ add*) exit 0;;
			*publish*) echo "npm error code EPUBLISHCONFLICT" >&2; echo "npm error cannot publish over the previously published versions" >&2; exit 1;;
			*view*dist.integrity*) echo sha512-abc;;
	'

	run bash "$SCRIPT"
	assert_success
	assert_output --partial "idempotent success"
	assert_output --partial "Reconciling dist-tag 'latest' for @lgtm-hq/pkg-platform-a@1.2.3"
	run grep -c "publish --access" "$CALLS"
	assert_output 1
}

@test "publish-set: transient publish failure retries and succeeds" {
	export ORDER='["platform-a"]'
	export LIVE=1
	local -i attempt=0
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) not_published_reply @lgtm-hq/pkg-platform-a;;
			*publish*)
				if [ -f "'"$CALLS"'.p1" ]; then exit 0; fi
				touch "'"$CALLS"'.p1"
				echo "npm error code TLOG_CREATE_ENTRY_ERROR" >&2; exit 1;;
			*dist-tag\ ls*) echo "latest: 1.2.3";;
			*dist-tag\ add*) exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	run grep -c "publish --access" "$CALLS"
	assert_output 2
}

@test "publish-set: E404 pre-check is classified as absent, not as a lookup failure" {
	export ORDER='["platform-a"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) not_published_reply @lgtm-hq/pkg-platform-a;;
			*publish*) exit 0;;
			*view*dist.integrity*) echo sha512-new;;
	'

	run bash "$SCRIPT"
	assert_success
	# A working E404 reply takes the silent "absent → publish" path; the
	# "could not verify" warning would mean the mock function was not found.
	refute_output --partial "could not verify"
	refute_output --partial "command not found"
	run grep -c "publish --access" "$CALLS"
	assert_output 1
}

@test "publish-set: unclassified dist-tag write failure records drift and fails after the loop" {
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	: >"$output_file"
	export GITHUB_OUTPUT="$output_file"
	export ORDER='["platform-a", "meta"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) exit 0;;
			*dist-tag\ ls*platform-a*) echo "latest: 1.0.0";;
			*dist-tag\ add*) echo "npm error something entirely unexpected" >&2; exit 1;;
			*publish*) exit 0;;
			*view*) exit 1;;
	'

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "unclassified error"
	assert_output --partial "dist-tag drift remains"
	run grep -F "dist_tag_drift=true" "$output_file"
	assert_success
	# The meta package still published before the deferred failure.
	run grep -c "publish --access" "$CALLS"
	assert_output 1
}

@test "publish-set: non-retryable auth failure stops without retrying" {
	export ORDER='["platform-a"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) not_published_reply @lgtm-hq/pkg-platform-a;;
			*publish*) echo "npm error code E403" >&2; echo "npm error forbidden" >&2; exit 1;;
			*) exit 0;;
	'

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "non-retryable auth/validation error"
	run grep -c "publish --access" "$CALLS"
	assert_output 1
}

@test "publish-set: OIDC dist-tag write rejection records drift, publishes the rest, then fails" {
	export ORDER='["platform-a", "meta"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) exit 0;;
			*dist-tag\ ls*platform-a*) echo "latest: 1.0.0";;
			*dist-tag\ add*) echo "npm error code E403" >&2; echo "npm error forbidden" >&2; exit 1;;
			*publish*) exit 0;;
			*view*) exit 1;;
	'

	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "npm trusted publishing (OIDC) tokens are publish-scoped"
	# The meta package still published after platform-a's drift.
	run grep -c "publish --access" "$CALLS"
	assert_output 1
}

@test "publish-set: writes published JSON and drift flag to GITHUB_OUTPUT" {
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	: >"$output_file"
	export GITHUB_OUTPUT="$output_file"
	export ORDER='["platform-a"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) exit 0;;
			*dist-tag\ ls*) echo "latest: 1.2.3";;
			*publish*) exit 0;;
			*view*dist.integrity*) echo sha512-out;;
	'

	run bash "$SCRIPT"
	assert_success
	run grep -F 'published=[{"name":"@lgtm-hq/pkg-platform-a","version":"1.2.3","status":"skipped","integrity":"sha512-out"}]' "$output_file"
	assert_success
	run grep -F "dist_tag_drift=false" "$output_file"
	assert_success
}

@test "publish-set: manifest of results marks skipped packages" {
	local output_file="${BATS_TEST_TMPDIR}/github-output"
	: >"$output_file"
	export GITHUB_OUTPUT="$output_file"
	export ORDER='["platform-a"]'
	export LIVE=1
	make_npm_mock '
			*@lgtm-hq/pkg-platform-a@1.2.3*version*) exit 0;;
			*dist-tag\ ls*) echo "latest: 1.2.3";;
			*view*dist.integrity*) echo sha512-skip;;
			*publish*) echo "unexpected" >&2; exit 99;;
	'

	run bash "$SCRIPT"
	assert_success
	run grep -F '"status":"skipped"' "$output_file"
	assert_success
}

@test "publish-set: restores executable modes on bin/ files and package.json bin targets before packing" {
	# Workflow artifacts land every file as 0644; npm pack would record that
	# mode, so a consumer's launcher/binary must be repaired before publish.
	export ORDER='["platform-a", "meta"]'
	mkdir -p "$PACKAGES_DIR/platform-a/bin" "$PACKAGES_DIR/meta/cli"
	printf 'binary\n' >"$PACKAGES_DIR/platform-a/bin/tool"
	printf '#!/usr/bin/env node\n' >"$PACKAGES_DIR/meta/cli/launcher.js"
	printf 'not a bin\n' >"$PACKAGES_DIR/meta/README.md"
	chmod 0644 "$PACKAGES_DIR/platform-a/bin/tool" "$PACKAGES_DIR/meta/cli/launcher.js" "$PACKAGES_DIR/meta/README.md"
	# The meta package declares its launcher outside bin/ via the "bin" map.
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3","bin":{"pkg":"cli/launcher.js"}}\n' >"$PACKAGES_DIR/meta/package.json"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	[[ -x "$PACKAGES_DIR/platform-a/bin/tool" ]]
	[[ -x "$PACKAGES_DIR/meta/cli/launcher.js" ]]
	# Only bin files are touched; other package files keep their mode.
	[[ ! -x "$PACKAGES_DIR/meta/README.md" ]]
	assert_output --partial "restored executable mode on platform-a/bin/tool"
	assert_output --partial "restored executable mode on meta/cli/launcher.js"
	# The repair happens before the publish (pack) call of that package.
	run awk '
		/restored executable mode on platform-a\/bin\/tool/ { fix = NR }
		/==> Publishing platform-a/ { pub = NR }
		END { exit !(fix && pub && fix < pub) }
	' <<<"$output"
	assert_success
}

@test "publish-set: restores the mode of a string-form package.json bin target" {
	export ORDER='["meta"]'
	mkdir -p "$PACKAGES_DIR/meta"
	printf '#!/usr/bin/env node\n' >"$PACKAGES_DIR/meta/cli.js"
	chmod 0644 "$PACKAGES_DIR/meta/cli.js"
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3","bin":"cli.js"}\n' >"$PACKAGES_DIR/meta/package.json"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	[[ -x "$PACKAGES_DIR/meta/cli.js" ]]
	assert_output --partial "restored executable mode on meta/cli.js"
}

@test "publish-set: never chmods a package.json bin target outside the package" {
	# A crafted manifest must not turn the mode repair into a write outside
	# the package: absolute paths, traversal and escaping symlinks are ignored.
	export ORDER='["meta"]'
	mkdir -p "$PACKAGES_DIR/meta"
	printf 'outside\n' >"$PACKAGES_DIR/outside.sh"
	printf 'elsewhere\n' >"$BATS_TEST_TMPDIR/elsewhere.sh"
	chmod 0644 "$PACKAGES_DIR/outside.sh" "$BATS_TEST_TMPDIR/elsewhere.sh"
	ln -s "$BATS_TEST_TMPDIR/elsewhere.sh" "$PACKAGES_DIR/meta/link.js"
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3","bin":{"a":"../outside.sh","b":"%s","c":"link.js"}}\n' \
		"$BATS_TEST_TMPDIR/elsewhere.sh" >"$PACKAGES_DIR/meta/package.json"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	[[ ! -x "$PACKAGES_DIR/outside.sh" ]]
	[[ ! -x "$BATS_TEST_TMPDIR/elsewhere.sh" ]]
	assert_output --partial "ignoring package.json bin target '../outside.sh'"
	assert_output --partial "ignoring package.json bin target '$BATS_TEST_TMPDIR/elsewhere.sh'"
	refute_output --partial "restored executable mode"
}

@test "publish-set: accepts a relative PACKAGES_DIR (the packages-dir: npm caller shape)" {
	# require('npm/x/package.json') is a module lookup, not a path: the first
	# self-test run of the reusable failed on exactly this (#967).
	export ORDER='["meta"]'
	mkdir -p "$PACKAGES_DIR/meta"
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3"}\n' >"$PACKAGES_DIR/meta/package.json"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	cd "$(dirname "$PACKAGES_DIR")" || return 1
	PACKAGES_DIR="$(basename "$PACKAGES_DIR")" run bash "$SCRIPT"
	assert_success
	refute_output --partial "Cannot find module"
	assert_output --partial "==> Publishing meta"
}

@test "publish-set: a quote-bearing package directory is a path, never JavaScript" {
	# PACKAGES_DIR and the order entries are caller strings; they reach node
	# as argv, so a name like it's-meta cannot break or extend the expression.
	export ORDER='["it'"'"'s-meta"]'
	mkdir -p "$PACKAGES_DIR/it's-meta"
	printf '{"name":"@lgtm-hq/pkg","version":"1.2.3","bin":{"pkg":"cli.js"}}\n' >"$PACKAGES_DIR/it's-meta/package.json"
	printf '#!/usr/bin/env node\n' >"$PACKAGES_DIR/it's-meta/cli.js"
	chmod 0644 "$PACKAGES_DIR/it's-meta/cli.js"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	[[ -x "$PACKAGES_DIR/it's-meta/cli.js" ]]
	refute_output --partial "SyntaxError"
	assert_output --partial "==> Publishing it's-meta"
}

@test "publish-set: leaves already-executable bin files alone" {
	export ORDER='["platform-a"]'
	mkdir -p "$PACKAGES_DIR/platform-a/bin"
	printf 'binary\n' >"$PACKAGES_DIR/platform-a/bin/tool"
	chmod 0755 "$PACKAGES_DIR/platform-a/bin/tool"
	make_npm_mock '
			*publish*--dry-run*) echo "npm notice"; exit 0;;
	'

	run bash "$SCRIPT"
	assert_success
	refute_output --partial "restored executable mode"
	[[ -x "$PACKAGES_DIR/platform-a/bin/tool" ]]
}

@test "publish-set: wait for all platform downloads before the meta publish" {
	export LIVE=1 ORDER="platform-a platform-b platform-c meta" FAULT=late
	mkdir "$PACKAGES_DIR/platform-c"
	printf '{"name":"@lgtm-hq/pkg-platform-c","version":"1.2.3"}\n' >"$PACKAGES_DIR/platform-c/package.json"
	make_npm_mock '
			*view*) exit 1;;
			*publish*) echo "https://search.sigstore.dev/?logIndex=130";;
	'
	run bash "$SCRIPT"
	assert_success
	run awk '
		/platform-a\] publish/ {a=NR}
		/platform-b\] publish/ {b=NR}
		/platform-c\] publish/ {c=NR}
		/^GET .*platform-c.*tgz/ {lc=NR; nc++}
		/^GET .*platform-a.*tgz/ {la=NR; na++}
		/^GET .*platform-b.*tgz/ {lb=NR; nb++}
		/\/meta\] publish/ {last=NR}
		END {exit !(a && a<b && b<c && c<lb && lb<lc && lc<la && la<last && na==2 && nb==1 && nc==1)}
	' "$CALLS"
	assert_success
}

@test "publish-set: a missing tarball keeps the previous launcher and reports partial results" {
	export LIVE=1 ORDER="platform-a,meta" FAULT=missing GITHUB_OUTPUT="$BATS_TEST_TMPDIR/out"
	make_npm_mock '
			*view*) exit 1;;
			*publish*) echo "https://search.sigstore.dev/?logIndex=130";;
	'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "@lgtm-hq/pkg-platform-a@1.2.3"
	assert_output --partial "2 attempts"
	assert_output --partial "logIndex=130"
	assert_output --partial "tarball HTTP 404"
	assert_output --partial "::error::"
	run grep -F 'meta] publish' "$CALLS"
	assert_failure
	run grep -F '"status":"published"' "$GITHUB_OUTPUT"
	assert_success
}

@test "publish-set: skip and conflict paths cannot bypass the platform check" {
	export LIVE=1 ORDER='["platform-a","meta"]'
	make_npm_mock '
			*version*) if [[ "$MODE" == skip ]]; then exit 0; fi; exit 1;;
			*publish*) echo EPUBLISHCONFLICT; exit 1;;
			*dist-tag*) echo "latest: 1.2.3";;
			*view*) exit 1;;
	'
	for MODE in skip conflict; do
		export MODE
		for FAULT in redirect foreign corrupt transport; do
			export FAULT
			: >"$CALLS"
			run bash "$SCRIPT"
			assert_failure
			case "$FAULT" in
			redirect) assert_output --partial "tarball HTTP 302" ;;
			foreign) assert_output --partial "missing or mismatched installer metadata" ;;
			corrupt) assert_output --partial "tarball integrity mismatch" ;;
			transport) assert_output --partial "tarball curl exit 28" ;;
			esac
			assert_output --partial "was not checked for @lgtm-hq/pkg-platform-a@1.2.3"
			run grep -E 'example.invalid|meta\] publish|@lgtm-hq/pkg(@| )' "$CALLS"
			assert_failure
		done
	done
}

@test "publish-set: a restricted set never requests public registry downloads" {
	export LIVE=1 ORDER="platform-a meta" ACCESS=restricted PROVENANCE=0
	make_npm_mock '
			*view*) exit 1;;
			*publish*) exit 0;;
	'
	run bash "$SCRIPT"
	assert_success
	run grep -c '^GET ' "$CALLS"
	assert_output 0
}

@test "publish-set: after a conflict wait for propagation before reconciling tags" {
	export LIVE=1 ORDER="platform-a meta" FAULT=delayed
	make_npm_mock '
			*view*) exit 1;;
			*publish*) if [[ "$PWD" == */platform-a ]]; then echo EPUBLISHCONFLICT; exit 1; fi; exit 0;;
			*dist-tag\ ls*) echo "latest: 1.2.3";;
	'
	run bash "$SCRIPT"
	assert_success
	refute_output --partial "was not checked for"
	run awk '
		/^GET .*platform-a$/ {metadata++}
		/^GET .*tgz/ {download=NR}
		/dist-tag ls/ {tag=NR}
		/dist-tag add/ {writes++}
		/meta\] publish/ {launcher=NR}
		END {exit !(metadata==2 && download && download<tag && tag<launcher && !writes)}
	' "$CALLS"
	assert_success
}

@test "publish-set: single live package makes no download requests" {
	export LIVE=1 ORDER=meta
	make_npm_mock '
			*view*) exit 1;;
			*publish*) exit 0;;
	'
	run bash "$SCRIPT"
	assert_success
	run grep -c '^GET ' "$CALLS"
	assert_output 0
}

@test "publish-set: deadline during backoff cannot start or count another round" {
	export FAULT=missing DOWNLOAD_ATTEMPTS=45
	make_npm_mock '*) exit 99;;'
	# Simulate time passing in the child shell without a real 20-minute wait.
	run bash -c '
		sleep() { SECONDS=$((SECONDS + 1200)); }
		source "$1" "@lgtm-hq/pkg-platform-a" "1.2.3" "130"
	' _ "${SCRIPT%/*}/wait-for-downloads.sh"
	assert_failure
	assert_output --partial "1 attempt"
	assert_output --partial "tarball HTTP 404"
	run grep -c '^GET ' "$CALLS"
	assert_output 2
}

@test "publish-set: download check uses the registry version for accepted spellings" {
	make_npm_mock '*) exit 99;;'
	for version in 1.2.3+build.1 v1.2.3 =1.2.3 =v1.2.3 " 1.2.3 "; do
		run bash "${SCRIPT%/*}/wait-for-downloads.sh" "@lgtm-hq/pkg-platform-a" "$version" ""
		assert_success
	done
	run grep -c 'pkg-platform-a-1.2.3.tgz' "$CALLS"
	assert_output 5
}

@test "publish-set: a later publish failure reports earlier unchecked platform tags" {
	export LIVE=1 ORDER="platform-a platform-b meta"
	make_npm_mock '
			*view*platform-a*version*) exit 0;;
			*view*) exit 1;;
			*publish*) echo E403; exit 1;;
	'
	run bash "$SCRIPT"
	assert_failure
	assert_output --partial "E403"
	assert_output --partial "was not checked for @lgtm-hq/pkg-platform-a@1.2.3"
	run grep -E 'dist-tag|meta\] publish|^GET ' "$CALLS"
	assert_failure
}
