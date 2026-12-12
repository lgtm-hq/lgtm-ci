#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Rust environment
#
# Required environment variables:
#   STEP - Which step to run: version, cargo-env, or binstall

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${STEP:?STEP is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$STEP" in
version)
	rustc_version=$(rustc --version | awk '{print $2}')
	cargo_version=$(cargo --version | awk '{print $2}')
	set_github_output rustc "$rustc_version"
	set_github_output cargo "$cargo_version"
	echo "rustc version: $rustc_version"
	echo "cargo version: $cargo_version"
	;;

cargo-env)
	# Use sparse registry protocol for faster downloads
	echo "CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse" >>"$GITHUB_ENV"
	# Incremental compilation is not useful in CI
	echo "CARGO_INCREMENTAL=0" >>"$GITHUB_ENV"
	# More readable backtraces
	echo "RUST_BACKTRACE=short" >>"$GITHUB_ENV"
	;;

binstall)
	if ! command -v cargo-binstall &>/dev/null; then
		# Pinned release binary download (no pipe-to-bash of main-branch
		# script). cargo-binstall publishes no sha256 checksum files, so
		# the archive is verified against the digest committed in
		# scripts/ci/versions.env (#1096).
		# shellcheck source=../lib/supply_chain.sh
		source "$SCRIPT_DIR/../lib/supply_chain.sh"
		# shellcheck source=../versions.env
		source "$SCRIPT_DIR/../versions.env"
		CARGO_BINSTALL_VERSION="${CARGO_BINSTALL_VERSION:-$DEFAULT_CARGO_BINSTALL_VERSION}"
		echo "Installing cargo-binstall v${CARGO_BINSTALL_VERSION}..."

		os=$(uname -s)
		arch=$(uname -m)
		binary="cargo-binstall"
		case "$os" in
		Linux)
			case "$arch" in
			x86_64) target="x86_64-unknown-linux-musl" ;;
			aarch64 | arm64) target="aarch64-unknown-linux-musl" ;;
			*)
				echo "Unsupported architecture: $arch"
				exit 1
				;;
			esac
			ext="tgz"
			;;
		Darwin)
			target="universal-apple-darwin"
			ext="zip"
			;;
		MINGW* | MSYS* | CYGWIN*)
			# windows-latest runners execute bash steps under Git Bash,
			# where uname -s reports MINGW64_NT-<version> (or MSYS/CYGWIN
			# variants).
			case "$arch" in
			x86_64) target="x86_64-pc-windows-msvc" ;;
			aarch64 | arm64) target="aarch64-pc-windows-msvc" ;;
			*)
				echo "Unsupported architecture: $arch"
				exit 1
				;;
			esac
			ext="zip"
			binary="cargo-binstall.exe"
			;;
		*)
			echo "Unsupported OS: $os"
			exit 1
			;;
		esac

		url="https://github.com/cargo-bins/cargo-binstall/releases/download/v${CARGO_BINSTALL_VERSION}/cargo-binstall-${target}.${ext}"
		tmpdir=$(mktemp -d)
		trap 'rm -rf "$tmpdir"' EXIT

		echo "Downloading pinned release: $url"
		curl -L --proto '=https' --tlsv1.2 -sSf -o "$tmpdir/cargo-binstall.$ext" "$url"
		supply_chain_verify_sha256 "$tmpdir/cargo-binstall.$ext" \
			"CARGO_BINSTALL_SHA256_$(supply_chain_var_suffix "$target")" \
			"$CARGO_BINSTALL_VERSION" "$DEFAULT_CARGO_BINSTALL_VERSION"

		if [[ "$ext" == "tgz" ]]; then
			tar -xzf "$tmpdir/cargo-binstall.$ext" -C "$tmpdir"
		else
			unzip -q "$tmpdir/cargo-binstall.$ext" -d "$tmpdir"
		fi

		install_dir="${CARGO_HOME:-$HOME/.cargo}/bin"
		mkdir -p "$install_dir"
		install -m 0755 "$tmpdir/$binary" "$install_dir/$binary"
		echo "cargo-binstall v${CARGO_BINSTALL_VERSION} installed to $install_dir"
	else
		echo "cargo-binstall already installed"
	fi
	;;

*)
	echo "Unknown step: $STEP"
	exit 1
	;;
esac
