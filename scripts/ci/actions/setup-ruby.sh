#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Setup Ruby environment with bundler
#
# Required environment variables:
#   STEP - Which step to run: ruby-version, bundler-version, bundle-config, or deps

set -euo pipefail

# shellcheck source=../lib/github/output.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/github/output.sh"

: "${STEP:?STEP is required}"

case "$STEP" in
ruby-version)
	version=$(ruby -e 'print RUBY_VERSION')
	set_github_output version "$version"
	echo "Ruby version: $version"
	;;

bundler-version)
	# Bundler 4 prints only the number, older ones "Bundler version" before it.
	version=$(bundle --version | awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^[0-9]+\.[0-9]/) { print $i; exit } }')
	set_github_output version "$version"
	echo "Bundler version: ${version:-unknown, because bundle --version names none}"
	;;

bundle-config)
	# Install gems locally in vendor/bundle for caching
	bundle config set --local path 'vendor/bundle'
	# Use parallel jobs for faster installs
	bundle config set --local jobs 4
	# Retry failed network requests
	bundle config set --local retry 3
	echo "Bundler configured: path=vendor/bundle, jobs=4, retry=3"
	;;

deps)
	if [[ -f "Gemfile" ]] || [[ -f "Gemfile.lock" ]] || [[ -f "gems.rb" ]]; then
		echo "Installing dependencies with bundle install..."
		bundle install
	else
		echo "No Gemfile found, skipping install"
	fi
	;;

*)
	echo "Unknown step: $STEP"
	exit 1
	;;
esac
