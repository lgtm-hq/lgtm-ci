#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for rs_gh_failure_kind in scripts/ci/lib/release_prs.sh
# (#910): which gh failures the hold-auto-merge job may retry. gh's stderr is
# classified line by line, by the form of each line, never by a repository
# name, URL or path in it; a refusal is terminal whatever else the text says;
# a secondary rate limit is told apart from a refusal or a primary rate limit
# by GitHub's documented message.

load "../../../helpers/common"

LIB_DIR="${PROJECT_ROOT}/scripts/ci/lib"

# Classify <stderr> (printf %b: \n starts a new line).
kind() {
	run bash -c 'source "$1/log.sh"; source "$1/release_state.sh"; source "$1/release_prs.sh"
		rs_gh_failure_kind "$(printf "%b" "$2")"' _ "$LIB_DIR" "$1"
	assert_success
}

# gh's message when it cannot read its configuration directory <dir>.
config_refusal() {
	printf 'warning: failed to load config: open %s/config.yml: permission denied\\n' "$1"
	printf 'failed to create root command: failed to read configuration: open %s/config.yml: permission denied' "$1"
}

@test "a 5xx is transient in the client's own forms" {
	local message
	for message in "gh: HTTP 502" "gh: Server Error (HTTP 500)" \
		"HTTP 503: Service Unavailable (https://api.github.com/graphql)" \
		"HTTP 504 (https://api.github.com/repos/acme/widget/pulls/44)"; do
		kind "$message"
		assert_output "transient"
	done
}

@test "a 5xx outside the client's forms is terminal" {
	local message
	for message in "gh: retried after (HTTP 502) twice" "gh: Server Error (HTTP 500) at /tmp/x" \
		"gh: HTTP 502 cached in /tmp/i/o timeout" \
		"error: HTTP 503 in /tmp/cache" "HTTP 503: Service Unavailable" \
		"warning: HTTP 502: Bad Gateway (https://api.github.com/graphql)"; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "a dropped connection or timeout in Go's transport form is transient" {
	local message
	for message in \
		'Get "https://api.github.com/repos/acme/widget/pulls": EOF' \
		'Post "https://api.github.com/graphql": EOF' \
		'Post "https://api.github.com/graphql": unexpected EOF' \
		'Get "https://api.github.com/repos/acme/widget/pulls": read tcp 10.0.0.1:5000->140.82.1.1:443: read: EOF' \
		'Get "https://api.github.com/repos/acme/widget/pulls": dial tcp 140.82.1.1:443: i/o timeout' \
		'Post "https://api.github.com/graphql": net/http: TLS handshake timeout' \
		'Post "https://api.github.com/graphql": context deadline exceeded' \
		'Get "https://api.github.com/repos/acme/widget/pulls": context deadline exceeded (Client.Timeout exceeded while awaiting headers)' \
		'Get "https://api.github.com/repos/acme/widget/pulls": read tcp 10.0.0.1:5000->140.82.1.1:443: read: connection reset by peer' \
		'Post "https://api.github.com/graphql": http2: server sent GOAWAY and closed the connection; LastStreamID=1, ErrCode=NO_ERROR, debug=""' \
		'unexpected EOF'; do
		kind "$message"
		assert_output "transient"
	done
}

@test "a transport phrase that is not the cause at the end of Go's form is terminal" {
	local message
	for message in \
		'read tcp 10.0.0.1:5000->140.82.1.1:443: read: connection reset by peer' \
		'http2: server sent GOAWAY and closed the connection' \
		'Get "https://api.github.com/repos/acme/widget/pulls": open /tmp/i/o timeout/EOF/config.yml: no such file or directory' \
		'Get "https://api.github.com/repos/acme/widget/pulls": open /tmp/connection reset by peer/x: is a directory' \
		'Get "https://api.github.com/repos/acme/widget/pulls": open /tmp/old EOF/config.yml: no such file or directory' \
		'Post "https://api.github.com/graphql": open /tmp/a i/o timeout b/x: not a directory' \
		'Get "https://api.github.com/repos/acme/EOF": x509: certificate signed by unknown authority' \
		'Get "https://api.github.com/repos/acme/widget/pulls": net/http: request canceled (Client.Timeout exceeded while awaiting headers)' \
		'Get "https://api.github.com/repos/acme/widget/pulls": SEOF' \
		'Get "https://api.github.com/a b": EOF' \
		'Post "https://api.github.com/graphql": http2: server sent GOAWAY and closed the connections' \
		'unexpected EOF in /tmp/x' \
		'open /tmp/unexpected EOF' \
		' unexpected EOF' \
		'EOF'; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "a local permission refusal is terminal, even under a path holding transport words" {
	kind "$(config_refusal "/tmp/cfg/i/o timeout")"
	assert_output "terminal"
	kind "$(config_refusal "/tmp/context deadline exceeded/EOF")"
	assert_output "terminal"
	kind 'Get "https://api.github.com/repos/acme/widget/pulls": open /tmp/x: permission denied'
	assert_output "terminal"
}

@test "GitHub's secondary rate limit message in the client's API forms is rate-limited" {
	local message
	for message in \
		"gh: You have exceeded a secondary rate limit. Please wait a few minutes before you try again. (HTTP 403)" \
		"gh: You have exceeded a secondary rate limit and have been temporarily blocked from content creation. (HTTP 429)" \
		"HTTP 403: You have exceeded a secondary rate limit. (https://api.github.com/graphql)" \
		"GraphQL: You have exceeded a secondary rate limit. Please wait a few minutes before you try again. (disablePullRequestAutoMerge)" \
		"gh: You have triggered an abuse detection mechanism. Please wait a few minutes before you try again. (HTTP 403)"; do
		kind "$message"
		assert_output "rate-limited"
	done
}

@test "the secondary rate limit message outside the client's API forms is terminal" {
	local message
	for message in "warning: You have exceeded a secondary rate limit" \
		"open /tmp/You have exceeded a secondary rate limit/config.yml: no such file or directory" \
		'Get "https://api.github.com/x": you have triggered an abuse detection mechanism'; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "a refusal or an authentication error is terminal" {
	local message
	for message in \
		"gh: Resource not accessible by integration (HTTP 403)" \
		"HTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/widget/pulls)" \
		"GraphQL: Resource not accessible by integration (disablePullRequestAutoMerge)" \
		"gh: Bad credentials (HTTP 401)" \
		"gh: Requires authentication (HTTP 401)" \
		"gh: Not Found (HTTP 404)" \
		"gh: Validation Failed (HTTP 422)"; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "a refusal is terminal even when its text also holds transient words" {
	local refusal message
	for refusal in "Resource not accessible by integration" "Bad credentials" \
		"Requires authentication" "Must have admin rights to Repository." "permission denied"; do
		for message in \
			"gh: ${refusal}; You have exceeded a secondary rate limit (HTTP 403)" \
			"GraphQL: ${refusal} (HTTP 502, i/o timeout, unexpected EOF)" \
			"HTTP 502: ${refusal} (https://api.github.com/graphql)" \
			"Post \"https://api.github.com/graphql\": EOF\\ngh: ${refusal} (HTTP 403)"; do
			kind "$message"
			assert_output "terminal"
		done
	done
}

@test "a refusal of a repository, branch or URL ending in /EOF stays terminal" {
	local message
	for message in \
		"HTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/EOF)" \
		"HTTP 404: Not Found (https://api.github.com/repos/acme/widget/branches/release/EOF)" \
		"gh: HTTP 403 (https://api.github.com/repos/acme/EOF)" \
		"GraphQL: Could not resolve to a Repository with the name 'acme/EOF'. (repository)"; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "a warning line before the error does not change the verdict" {
	kind 'A new release of gh is available: 2.1.0 -> 2.2.0\nPost "https://api.github.com/graphql": EOF'
	assert_output "transient"
	kind 'warning: failed to load config: open /tmp/x/config.yml: no such file or directory\ngh: HTTP 502'
	assert_output "transient"
	kind 'A new release of gh is available\ngh: You have exceeded a secondary rate limit. (HTTP 403)'
	assert_output "rate-limited"
	kind 'A new release of gh is available\ngh: Not Found (HTTP 404)'
	assert_output "terminal"
	kind 'Get "https://api.github.com/repos/acme/widget/pulls": EOF\r'
	assert_output "transient"
}

@test "a primary rate limit and a bare 403 or 429 are terminal: they cannot be told from a refusal" {
	local message
	for message in "gh: API rate limit exceeded for installation ID 123. (HTTP 403)" \
		"gh: API rate limit exceeded for installation ID 123. (HTTP 429)" \
		"gh: HTTP 403" "gh: HTTP 429" "HTTP 429 (https://api.github.com/graphql)"; do
		kind "$message"
		assert_output "terminal"
	done
}

@test "transient words in a repository name, URL or path never make a failure transient" {
	local name
	for name in timeout timed-out Timeout unexpected-EOF EOF connection-reset i-o-timeout \
		secondary-rate-limit HTTP-502 http_503 submitted-too-quickly abuse; do
		kind "HTTP 404: Not Found (https://api.github.com/repos/acme/${name}/pulls?state=open)"
		assert_output "terminal"
		kind "gh: HTTP 403 (https://api.github.com/repos/${name}/${name}/pulls/44)"
		assert_output "terminal"
		kind "HTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/${name}/pulls)"
		assert_output "terminal"
	done
}

@test "an empty or unknown message is terminal" {
	local message
	for message in "" "gh: something unexpected happened" "GraphQL: Something went wrong while executing your query. This may be the result of a timeout"; do
		kind "$message"
		assert_output "terminal"
	done
}

# rs_gh_read with a stub gh on PATH whose stderr is <stderr> (printf %b);
# the context argument holds transient words, which must never count.
read_with_context() {
	local bin="${BATS_TEST_TMPDIR}/bin"
	mkdir -p "$bin"
	printf '%b\n' "$1" >"${BATS_TEST_TMPDIR}/gh.stderr"
	printf '#!/usr/bin/env bash\ncat "%s/gh.stderr" >&2\nexit 1\n' "$BATS_TEST_TMPDIR" >"$bin/gh"
	chmod +x "$bin/gh"
	run env PATH="${bin}:${PATH}" RS_RETRY_TRANSIENT=1 GITHUB_OUTPUT="${BATS_TEST_TMPDIR}/out" bash -c \
		'source "$1/log.sh"; source "$1/release_state.sh"; source "$1/release_prs.sh"
		rs_gh_read "lookup failed" "$2" api repos/acme/x 2>&1' \
		_ "$LIB_DIR" "could not list acme/timeout after HTTP 502, i/o timeout, a secondary rate limit"
}

@test "rs_gh_read classifies gh's message only, never its own context" {
	read_with_context "gh: Not Found (HTTP 404)"
	assert_failure 1
	assert_output --partial "::error title=lookup failed::could not list acme/timeout after"
	refute_output --partial "::warning"
	read_with_context "gh: HTTP 502"
	assert_failure 2
	assert_output --partial "::warning title=lookup failed (transient)::"
	read_with_context "gh: You have exceeded a secondary rate limit. (HTTP 403)"
	assert_failure 3
	assert_output --partial "::warning title=lookup failed (rate limited)::"
}

@test "rs_gh_read keeps gh's lines apart: a config path holding i/o timeout is a refusal" {
	read_with_context "$(config_refusal "/tmp/cfg/i/o timeout")"
	assert_failure 1
	assert_output --partial "::error title=lookup failed::"
	assert_output --partial "config.yml: permission denied"
	refute_output --partial "::warning"
	read_with_context 'A new release of gh is available\nGet "https://api.github.com/repos/acme/x": EOF'
	assert_failure 2
	assert_output --partial "::warning title=lookup failed (transient)::"
}
