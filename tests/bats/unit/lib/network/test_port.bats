#!/usr/bin/env bats
# SPDX-License-Identifier: MIT
# Purpose: Tests for scripts/ci/lib/network/port.sh

load "../../../../helpers/common"
load "../../../../helpers/mocks"

setup() {
	setup_temp_dir
	save_path
	export LIB_DIR
	export BATS_TEST_TMPDIR
}

teardown() {
	if [[ -n "${PORT_HOLDER:-}" ]]; then
		kill "$PORT_HOLDER" 2>/dev/null || true
	fi
	restore_path
	teardown_temp_dir
}

# Get a port from the system and keep it until teardown; sets PORT. Other test
# files run on this machine at the same time (#1431), and none of them can get
# the port meanwhile. "bound" does not listen, so every check reads the port as
# free; "listening" accepts connections. Reading the pipe waits for the port.
# Usage: reserve_port bound|listening
reserve_port() {
	local pipe="$BATS_TEST_TMPDIR/port"
	mkfifo "$pipe"
	python3 -c '
import signal, socket, sys
s = socket.socket()
s.bind(("127.0.0.1", 0))
if sys.argv[1] == "listening":
    s.listen()
with open(sys.argv[2], "w", encoding="utf-8") as pipe:
    print(s.getsockname()[1], file=pipe)
signal.pause()
' "$1" "$pipe" >/dev/null 2>&1 3>&- &
	PORT_HOLDER=$!
	read -r PORT <"$pipe"
	export PORT
}

# =============================================================================
# port_available tests
# =============================================================================

@test "port_available: returns true for valid high port" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available "$PORT" && echo "available"'
	assert_success
	assert_output --partial "available"
}

@test "port_available: returns false for invalid port (negative)" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available -1 2>&1'
	assert_failure
	assert_output --partial "Invalid port"
}

@test "port_available: returns false for invalid port (zero)" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available 0 2>&1'
	assert_failure
	assert_output --partial "Invalid port"
}

@test "port_available: returns false for invalid port (too high)" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available 65536 2>&1'
	assert_failure
	assert_output --partial "Invalid port"
}

@test "port_available: returns false for empty port" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available "" 2>&1'
	assert_failure
	assert_output --partial "Invalid port"
}

@test "port_available: returns false for non-numeric port" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available "abc" 2>&1'
	assert_failure
	assert_output --partial "Invalid port"
}

@test "port_available: accepts valid port 1" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available 1'
	# Should not fail on validation (may or may not be available)
	[[ "$status" -eq 0 || "$status" -eq 1 ]]
}

@test "port_available: accepts valid port 65535" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && port_available 65535'
	# Should not fail on validation (may or may not be available)
	[[ "$status" -eq 0 || "$status" -eq 1 ]]
}

# =============================================================================
# wait_for_port tests
# =============================================================================

@test "wait_for_port: succeeds when port is already free" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port "$PORT" 1 0.1 2>&1'
	assert_success
	assert_output --partial "Port ${PORT} is now free"
}

@test "wait_for_port: uses default timeout of 5 seconds" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port "$PORT" 2>&1'
	assert_success
	# Should complete quickly since port is free
	assert_output --partial "Waiting for port ${PORT}"
}

@test "wait_for_port: logs waiting message" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port "$PORT" 1 0.1 2>&1'
	assert_success
	assert_output --partial "Waiting for port ${PORT} to be released"
}

# =============================================================================
# wait_for_port_listen tests
# =============================================================================

@test "wait_for_port_listen: succeeds when a listener is already bound" {
	reserve_port listening
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port_listen "$PORT" 2 0.1 2>&1'
	assert_success
	assert_output --partial "Port ${PORT} is accepting connections"
}

@test "wait_for_port_listen: fails when no listener is bound" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port_listen "$PORT" 1 0.1 2>&1'
	assert_failure
	assert_output --partial "Port ${PORT} not ready after"
}

@test "wait_for_port_listen: logs waiting message" {
	reserve_port bound
	run bash -c 'source "$LIB_DIR/network/port.sh" && wait_for_port_listen "$PORT" 1 0.1 2>&1'
	assert_output --partial "Waiting for port ${PORT} to accept connections"
}

# =============================================================================
# Function export tests
# =============================================================================

@test "port.sh: exports port_available function" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && bash -c "port_available 50000"'
	assert_success
}

@test "port.sh: exports wait_for_port function" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && bash -c "wait_for_port 50001 1 0.1" 2>&1'
	assert_success
}

# =============================================================================
# Guard pattern tests
# =============================================================================

@test "port.sh: can be sourced multiple times without error" {
	run bash -c '
		source "$LIB_DIR/network/port.sh"
		source "$LIB_DIR/network/port.sh"
		source "$LIB_DIR/network/port.sh"
		port_available 50002 2>/dev/null && echo "ok"
	'
	assert_success
	assert_output "ok"
}

@test "port.sh: sets _LGTM_CI_NETWORK_PORT_LOADED guard" {
	run bash -c 'source "$LIB_DIR/network/port.sh" && echo "${_LGTM_CI_NETWORK_PORT_LOADED}"'
	assert_success
	assert_output "1"
}
