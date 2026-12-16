#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/actions/check-pages-commit-current.sh, run by
#          reusable-deploy-pages.yml inside its serialised publish job
#          (MODE=enforce) and by the docs site's gate (MODE=decide).

load "../../../helpers/common"
load "../../../helpers/mocks"

SCRIPT="${PROJECT_ROOT}/scripts/ci/actions/check-pages-commit-current.sh"
A="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
B="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

setup() {
	setup_temp_dir
	save_path
	export FIXTURES="${BATS_TEST_TMPDIR}/gh"
	mkdir -p "$FIXTURES" "${BATS_TEST_TMPDIR}/bin"
	export GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/output"
	: >"$GITHUB_OUTPUT"
	export CANDIDATE_SHA="$A" REPOSITORY="lgtm-hq/lgtm-ci" BRANCH="main"
	export CURRENT_PATHS=$'docs/*\napps/site/*\n'
	unset MODE
	cat >"${BATS_TEST_TMPDIR}/bin/gh" <<'EOF'
#!/usr/bin/env bash
args=("$@")
filter=""
endpoint=""
for ((i = 1; i < ${#args[@]}; i++)); do
	case "${args[$i]}" in
	--jq) filter="${args[$((i + 1))]}"; i=$((i + 1)) ;;
	--paginate) echo "no pagination" >&2; exit 8 ;;
	*) endpoint="${args[$i]}" ;;
	esac
done
case "$endpoint" in
*/git/ref/heads/*) file="$FIXTURES/ref.json" ;;
*/compare/*) file="$FIXTURES/compare.json" ;;
*/git/trees/*) sha="${endpoint##*/git/trees/}"; file="$FIXTURES/tree-${sha%%\?*}.json" ;;
*) echo "unexpected endpoint $endpoint" >&2; exit 9 ;;
esac
[[ -f "$file" ]] || { echo "no fixture for $endpoint" >&2; exit 7; }
if [[ -n "$filter" ]]; then jq -r "$filter" "$file"; else cat "$file"; fi
EOF
	chmod +x "${BATS_TEST_TMPDIR}/bin/gh"
	export PATH="${BATS_TEST_TMPDIR}/bin:$PATH"
}

teardown() {
	restore_path
	teardown_temp_dir
}

_head() { printf '{"object":{"sha":"%s"}}\n' "$1" >"$FIXTURES/ref.json"; }
_ahead() { printf '{"status":"%s"}\n' "${1:-ahead}" >"$FIXTURES/compare.json"; }
_tree() { # SHA [truncated] -- "path blob" pairs on stdin
	jq -Rn --argjson truncated "${2:-false}" '
		{truncated: $truncated,
		 tree: [inputs | select(length > 0) | split(" ") | {path: .[0], type: "blob", sha: .[1]}]}' \
		>"$FIXTURES/tree-$1.json"
}
_files() { printf '%s\n' "docs/README.md ${1:-1111}" "apps/site/package.json 3333" "README.md ${2:-9999}"; }

@test "check-pages-commit-current: the branch head is current without reading trees" {
	_head "$A"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "is the head of main"
}

@test "check-pages-commit-current: a delayed candidate whose docs were replaced fails closed in enforce mode" {
	# A passed its gate, B changed the docs and moved main, A reached the publish job late.
	_head "$B"
	_ahead
	_files 1111 | _tree "$A"
	_files 2222 | _tree "$B"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "::error title=Pages commit check::main moved to ${B}, which changed docs/README.md"
	assert_output --partial "is superseded and is not published"
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
}

@test "check-pages-commit-current: an unrelated later commit keeps the candidate current" {
	_head "$B"
	_ahead
	_files 1111 9999 | _tree "$A"
	_files 1111 8888 | _tree "$B"
	run bash "$SCRIPT"
	assert_success
	assert_output --partial "no site file differs from the candidate"
}

@test "check-pages-commit-current: decide mode writes publish instead of failing" {
	_head "$B"
	_ahead
	_files 1111 | _tree "$A"
	_files 2222 | _tree "$B"
	run env MODE=decide bash "$SCRIPT"
	assert_success
	assert_output --partial "::warning title=Pages commit superseded::"
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=false"
	: >"$GITHUB_OUTPUT"
	_head "$A"
	run env MODE=decide bash "$SCRIPT"
	assert_success
	assert_equal "$(cat "$GITHUB_OUTPUT")" "publish=true"
}

@test "check-pages-commit-current: without CURRENT_PATHS only the head is current" {
	_head "$B"
	run env CURRENT_PATHS= bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "main moved to ${B}"
}

@test "check-pages-commit-current: a head that does not contain the candidate supersedes it" {
	_head "$B"
	_ahead behind
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "is not ahead of the candidate (behind)"
}

@test "check-pages-commit-current: a truncated tree fails closed in both modes" {
	_head "$B"
	_ahead
	_files | _tree "$A"
	_files | _tree "$B" true
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "The tree of ${B} is truncated or unreadable"
	run env MODE=decide bash "$SCRIPT"
	assert_failure 1
	assert_equal "$(cat "$GITHUB_OUTPUT")" ""
}

_malformed_head_tree() { # one watched blob, a malformed entry, then an added docs file
	printf '%s\n' '{"truncated": false, "tree": [
		{"path": "docs/README.md", "type": "blob", "sha": "1111"},
		42,
		{"path": "docs/added.md", "type": "blob", "sha": "7777"}]}' >"$FIXTURES/tree-$1.json"
}

@test "check-pages-commit-current: a tree jq fails on halfway fails closed in enforce mode" {
	_head "$B"
	_ahead
	printf 'docs/README.md 1111\n' | _tree "$A"
	_malformed_head_tree "$B"
	# jq really prints the first row before it fails on the number.
	run jq -r '.tree[] | select(.type == "blob") | .path' "$FIXTURES/tree-${B}.json"
	assert_failure
	assert_line "docs/README.md"
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "The tree of ${B} is truncated or unreadable"
	refute_output --partial "no site file differs"
}

@test "check-pages-commit-current: a tree jq fails on halfway fails closed in decide mode, never publish=true" {
	_head "$B"
	_ahead
	printf 'docs/README.md 1111\n' | _tree "$A"
	_malformed_head_tree "$B"
	run env MODE=decide bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "The tree of ${B} is truncated or unreadable"
	run grep -c '^publish=' "$GITHUB_OUTPUT"
	assert_output "0"
	# The candidate's own tree failing the same way is refused too.
	_malformed_head_tree "$A"
	printf 'docs/README.md 1111\n' | _tree "$B"
	run env MODE=decide bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "The tree of ${A} is truncated or unreadable"
	run grep -c '^publish=' "$GITHUB_OUTPUT"
	assert_output "0"
}

@test "check-pages-commit-current: a tab in a watched filename does not hide a changed blob" {
	_head "$B"
	_ahead
	jq -n '{truncated: false, tree: [{path: "docs/a\tb.md", type: "blob", sha: "1111"}]}' \
		>"$FIXTURES/tree-${A}.json"
	jq -n '{truncated: false, tree: [{path: "docs/a\tb.md", type: "blob", sha: "2222"}]}' \
		>"$FIXTURES/tree-${B}.json"
	run env MODE=decide bash "$SCRIPT"
	assert_success
	assert_output --partial "is not published"
	run grep -F 'publish=false' "$GITHUB_OUTPUT"
	assert_success
	run bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "is superseded"
}

@test "check-pages-commit-current: a newline in a watched filename fails closed in both modes" {
	_head "$B"
	_ahead
	jq -n '{truncated: false, tree: [{path: "docs/a\nb.md", type: "blob", sha: "1111"}]}' \
		>"$FIXTURES/tree-${A}.json"
	jq -n '{truncated: false, tree: [{path: "docs/a\nb.md", type: "blob", sha: "1111"}]}' \
		>"$FIXTURES/tree-${B}.json"
	run env MODE=decide bash "$SCRIPT"
	assert_failure 1
	run grep -c '^publish=' "$GITHUB_OUTPUT"
	assert_output "0"
	run bash "$SCRIPT"
	assert_failure 1
}

@test "check-pages-commit-current: rejects malformed input before calling the API" {
	run env CANDIDATE_SHA=abc bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "not a full commit SHA"
	run env BRANCH='main;x' bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "BRANCH is malformed"
	run env MODE=maybe bash "$SCRIPT"
	assert_failure 1
	assert_output --partial "MODE must be enforce or decide"
}
