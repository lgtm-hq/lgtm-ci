#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Fail a workflow step with a captured command exit code.

set -euo pipefail

# shellcheck source=../lib/annotation.sh
source "$(dirname "${BASH_SOURCE[0]}")/../lib/annotation.sh"

if [[ ! ${EXIT_CODE+x} ]]; then
	echo "::error::EXIT_CODE not set"
	exit 1
fi

if [[ ! "$EXIT_CODE" =~ ^[0-9]+$ ]]; then
	github_annotation "::error::Invalid exit code: $EXIT_CODE"
	exit 1
fi

if [[ "$EXIT_CODE" -gt 255 ]]; then
	github_annotation "::error::Exit code out of range: $EXIT_CODE (expected 0-255)"
	exit 1
fi

if [[ "$EXIT_CODE" -ne 0 ]]; then
	github_annotation "::error::Command failed with exit code $EXIT_CODE"
	exit "$EXIT_CODE"
fi
